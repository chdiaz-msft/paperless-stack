"""Offline adapter tests; intercept prepared requests before transport."""

import json
from unittest import TestCase
from unittest.mock import patch

import pytest
import requests

from documents.paperless import Client, PaperlessError


def response(data: object, status: int = 200) -> requests.Response:
    reply = requests.Response()
    reply.status_code = status
    reply._content = data if isinstance(data, bytes) else json.dumps(data).encode()
    return reply


class PaperlessTests(TestCase):
    def setUp(self) -> None:
        transport = patch.object(requests.Session, "send")
        self.send = transport.start()
        self.addCleanup(transport.stop)
        self.client = Client("https://example.invalid/paperless/", "synthetic")

    def test_upload_and_poll(self) -> None:
        pdf = b"%PDF-1.7\n\xff"
        self.send.side_effect = [
            response("job"),
            response([{"task_id": "job", "status": "STARTED"}]),
            response(
                {
                    "results": [
                        {"task_id": "other", "status": "SUCCESS", "related_document": 1},
                        {"task_id": "job", "status": "SUCCESS", "related_document": "12"},
                    ]
                }
            ),
        ]
        assert self.client.upload(pdf, "sample.pdf") == "job"
        req = self.send.call_args.args[0]
        assert req.method == "POST"
        assert req.url == "https://example.invalid/paperless/api/documents/post_document/"
        assert req.headers["Authorization"] == "Token synthetic"
        assert b'name="document"; filename="sample.pdf"' in req.body
        assert pdf in req.body
        assert self.client.task("job")["status"] == "pending"
        assert self.send.call_args.args[0].url.endswith("/tasks/?task_id=job")
        assert self.client.task("job") == {"status": "success", "document_id": 12, "error": None}

    def test_failed_task_never_adopts_existing_document(self) -> None:
        for text, code in [
            ("Duplicate of sample.pdf", "duplicate"),
            ("Duplicate in trash", "trash"),
            ("Unexpected failure in sample.pdf", "task_failed"),
        ]:
            with self.subTest(code=code):
                self.send.return_value = response(
                    [
                        {
                            "task_id": "job",
                            "status": "FAILURE",
                            "related_document": 12,
                            "result": text,
                        }
                    ]
                )
                assert self.client.task("job") == {"status": "failed", "document_id": None, "error": code}

    def test_unresolved_task_is_not_success(self) -> None:
        self.send.side_effect = [
            response([]),
            response([{"task_id": "job", "status": "SUCCESS"}]),
        ]
        for code in ("task_not_found", "invalid_id"):
            with pytest.raises(PaperlessError, match=code):
                self.client.task("job")

    def test_api_v10_consumption_requires_exactly_one_document(self) -> None:
        self.send.side_effect = [
            response([{"task_id": "job", "status": "success", "related_document_ids": ids}]) for ids in ([12], [12, 13])
        ]
        assert self.client.task("job")["document_id"] == 12
        with pytest.raises(PaperlessError, match="ambiguous_document"):
            self.client.task("job")

    def test_original_and_partial_update(self) -> None:
        pdf = b"%PDF-1.7\n\x00\xff"
        self.send.side_effect = [response(pdf), response(b"", 204)]
        assert self.client.original(12) == pdf
        assert self.send.call_args.args[0].url.endswith("/documents/12/download/?original=true")
        self.client.update(12, {"tags": [4]})
        req = self.send.call_args.args[0]
        assert req.method == "PATCH"
        assert req.url.endswith("/documents/12/")
        assert json.loads(req.body) == {"tags": [4]}

    def test_errors_remain_distinct_and_no_resubmission(self) -> None:
        self.send.side_effect = [
            requests.Timeout(),
            response({}, 403),
            response({}, 404),
            response({}, 302),
            response(b"<html>login</html>"),
        ]
        with pytest.raises(PaperlessError, match="timeout"):
            self.client.upload(b"%PDF-", "sample.pdf")
        assert self.send.call_count == 1
        for code in ("http_403", "http_404", "http_302", "invalid_pdf"):
            with pytest.raises(PaperlessError, match=code):
                self.client.original(12)

    def test_grants_checked_per_operation_without_cache(self) -> None:
        user = response({"results": [{"username": "reader", "id": 7, "is_active": True}]})
        doc = response(
            {
                "id": 12,
                "permissions": {
                    "view": {"users": [7]},
                    "change": {"groups": [7], "users": [9]},
                },
            }
        )
        self.send.side_effect = [user, doc, user, doc, user, response({}, 403)]
        assert self.client.allowed(12, "reader")
        assert self.send.call_args.args[0].url.endswith("/documents/12/?full_perms=true")
        assert not self.client.allowed(12, "reader", change=True)
        assert not self.client.allowed(12, "reader")

    def test_unresolved_identity_or_grants_deny(self) -> None:
        user = {"username": "reader", "id": 1, "is_active": True}
        for replies in [
            [requests.Timeout()],
            [response([{**user, "username": "Reader"}])],
            [response([{**user, "is_active": False}])],
            [response([user, user])],
            [response([user]), response({"id": 12, "owner": 1})],
            [response([user]), response({"id": 12, "permissions": {"view": {"users": [True]}}})],
        ]:
            self.send.side_effect = replies
            assert not self.client.allowed(12, "reader")
