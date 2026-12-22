"""Server-side Paperless-ngx adapter. Callers must authorize each operation.

Never retry a submission automatically: a timeout can follow a successful ingest.
"""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.models import Response

Params = Mapping[str, str | int]
Files = Mapping[str, tuple[str, bytes, str]]


class PaperlessError(RuntimeError):
    """A safe error code, without response bodies, credentials or document data."""


def _id(value: str | int | None) -> int:
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or value <= 0:
        raise PaperlessError("invalid_id")
    return value


def _failure(message: object) -> str:
    text = str(message).lower()
    if "trash" in text:
        return "trash"
    if "duplicate" in text or "already exists" in text:
        return "duplicate"
    return "task_failed"


class Client:
    def __init__(self, url: str, token: str) -> None:
        base = urlsplit(url)
        if (
            base.scheme not in ("http", "https")
            or not base.hostname
            or base.username is not None
            or base.query
            or base.fragment
            or not token
            or any(c.isspace() for c in token)
        ):
            raise ValueError("Invalid Paperless configuration")
        self._base = url.rstrip("/") + "/api/"
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.headers["Authorization"] = f"Token {token}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Params | None = None,
        files: Files | None = None,
        json: object = None,
    ) -> Response:
        try:
            response = self._session.request(
                method,
                self._base + path,
                params=params,
                files=files,
                json=json,
                timeout=(5, 60),
                allow_redirects=False,
            )
        except requests.Timeout:
            raise PaperlessError("timeout") from None
        except requests.RequestException:
            raise PaperlessError("transport_error") from None
        if not HTTPStatus.OK <= response.status_code < HTTPStatus.MULTIPLE_CHOICES:
            if response.status_code in (HTTPStatus.BAD_REQUEST, HTTPStatus.CONFLICT) and method == "POST":
                reason = _failure(response.text)
                if reason != "task_failed":
                    raise PaperlessError(reason)
            raise PaperlessError(f"http_{response.status_code}")
        return response

    def _json(
        self,
        method: str,
        path: str,
        *,
        params: Params | None = None,
        files: Files | None = None,
        json: object = None,
    ) -> Any:  # noqa: ANN401 -- untrusted JSON; every caller validates its shape
        response = self._request(method, path, params=params, files=files, json=json)
        try:
            return response.json()
        except ValueError:
            raise PaperlessError("invalid_response") from None

    def upload(self, pdf: bytes, filename: str) -> str:
        task_id = self._json(
            "POST",
            "documents/post_document/",
            files={"document": (filename, pdf, "application/pdf")},
        )
        if not isinstance(task_id, str) or not task_id.strip():
            raise PaperlessError("missing_task_id")
        return task_id

    def task(self, task_id: str) -> dict[str, Any]:
        rows = self._json("GET", "tasks/", params={"task_id": task_id})
        if isinstance(rows, dict):
            rows = rows.get("results")
        if not isinstance(rows, list):
            raise PaperlessError("invalid_response")
        matches = [r for r in rows if isinstance(r, dict) and r.get("task_id") == task_id]
        if len(matches) != 1:
            raise PaperlessError("task_not_found" if not matches else "ambiguous_task")
        row = matches[0]
        status = str(row.get("status")).upper()
        result: dict[str, Any] = {"status": "pending", "document_id": None, "error": None}
        if status == "SUCCESS":
            # API v10 returns a list, even for single-document consumption.
            ids = row.get("related_document_ids", [row.get("related_document")])
            if not isinstance(ids, list) or len(ids) != 1:
                raise PaperlessError("ambiguous_document")
            result.update(status="success", document_id=_id(ids[0]))
        elif status in ("FAILURE", "REVOKED", "FAILED"):
            result.update(status="failed", error=_failure(row.get("result_data", row.get("result"))))
        elif status not in ("PENDING", "RECEIVED", "STARTED", "RETRY"):
            raise PaperlessError("unknown_task_status")
        return result

    def original(self, document_id: int | None) -> bytes:
        response = self._request("GET", f"documents/{_id(document_id)}/download/", params={"original": "true"})
        if b"%PDF-" not in response.content[:1024]:
            raise PaperlessError("invalid_pdf")
        return response.content

    def detail(self, document_id: int | None) -> dict[str, Any]:
        doc_id = _id(document_id)
        doc = self._json("GET", f"documents/{doc_id}/", params={"full_perms": "true"})
        if not isinstance(doc, dict) or _id(doc.get("id")) != doc_id:
            raise PaperlessError("invalid_response")
        return doc

    def update(self, document_id: int | None, payload: dict[str, Any]) -> None:
        self._request("PATCH", f"documents/{_id(document_id)}/", json=payload)

    def allowed(self, document_id: int | None, username: str, change: bool = False) -> bool:
        """Require an exact active user and a direct grant, not service access."""
        if not isinstance(username, str) or not username.strip():
            return False
        try:
            page = self._json("GET", "users/", params={"username": username})
            users = page["results"] if isinstance(page, dict) else page
            if not isinstance(users, list):
                return False
            matches = [user for user in users if user["username"] == username]
            if len(matches) != 1 or matches[0]["is_active"] is not True:
                return False
            user_id = _id(matches[0]["id"])
            permissions = self.detail(document_id)["permissions"]
            grants = permissions["change" if change else "view"]["users"]
            return isinstance(grants, list) and any(type(grant) is int and grant == user_id for grant in grants)
        except (PaperlessError, KeyError, TypeError, ValueError):
            return False
