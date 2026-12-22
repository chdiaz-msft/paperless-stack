"""Read-only local repository probe and explicitly authorized synthetic model calls."""

import argparse
import base64
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from dotenv import dotenv_values
from PIL import Image, ImageDraw
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "phase1" / ".local"
METADATA_ENDPOINTS = ("document_types", "custom_fields", "tags", "correspondents", "tasks")
CONTROL_TAGS = {
    "paperless-gpt-auto", "paperless-gpt-manual", "paperless-gpt-ocr-auto",
    "paperless-gpt-ocr-complete",
}
REQUIRED_PATHS = {
    "/api/documents/": "get",
    "/api/documents/{id}/": "get",
    "/api/documents/{id}/download/": "get",
    "/api/documents/post_document/": "post",
    "/api/tasks/": "get",
    "/api/tasks/{id}/": "get",
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, headers=None, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {})
    started = time.monotonic()
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as response:
            body = response.read(32 * 1024 * 1024 + 1)
            if len(body) > 32 * 1024 * 1024:
                return {"status": "response_too_large"}, None
            return {
                "http": response.status,
                "content_type": response.headers.get_content_type(),
                "seconds": round(time.monotonic() - started, 3),
            }, body
    except urllib.error.HTTPError as exc:
        return {"http": exc.code, "error": "HTTPError"}, None
    except (OSError, urllib.error.URLError) as exc:
        return {"error": type(exc).__name__}, None


def repository():
    env = dotenv_values(ROOT / "paperless-gpt" / ".env")
    token = os.environ.get("PAPERLESS_API_TOKEN") or env.get("PAPERLESS_API_TOKEN")
    if not token:
        return {"error": "missing_repository_token"}
    base = "http://localhost:8000"
    headers = {"Authorization": f"Token {token}", "Accept": "application/json"}
    result = {"target": "documented local Paperless port 8000"}
    inventory = []
    url = base + "/api/documents/?page_size=100&full_perms=true"
    for _ in range(20):
        result["lookup"], raw = request(url, headers)
        if raw is None:
            return result
        page = json.loads(raw)
        if "reported_document_count" not in result:
            result["reported_document_count"] = page.get("count")
        inventory.extend({
            key: doc.get(key) for key in
            ("id", "checksum", "original_checksum", "document_type", "correspondent",
             "tags", "custom_fields", "owner", "permissions", "page_count")
        } for doc in page["results"])
        following = page.get("next")
        if not following:
            break
        target = urllib.parse.urlparse(following)
        if (target.scheme, target.netloc) != ("http", "localhost:8000"):
            result["error"] = "unexpected_pagination_origin"
            return result
        url = following
    else:
        result["error"] = "inventory_page_limit"
        return result
    result["documents"] = inventory
    result["document_count"] = len(inventory)
    result["metadata"] = {}
    for endpoint in METADATA_ENDPOINTS:
        status, raw = request(f"{base}/api/{endpoint}/?page_size=100", headers)
        entry = {"request": status}
        if raw is not None:
            value = json.loads(raw)
            rows = value.get("results", []) if isinstance(value, dict) else value
            entry["count"] = value.get("count", len(rows)) if isinstance(value, dict) else len(rows)
            entry["truncated"] = bool(value.get("next")) if isinstance(value, dict) else False
            if endpoint == "tasks":
                entry["status_counts"] = dict(Counter(row.get("status", "unknown") for row in rows))
                entry["task_ids"] = [row.get("task_id") for row in rows]
                if rows:
                    task_status, task_raw = request(f"{base}/api/tasks/{rows[0]['id']}/", headers)
                    entry["detail"] = {
                        "request": task_status,
                        "matches_list_id": bool(task_raw and json.loads(task_raw).get("id") == rows[0]["id"]),
                    }
            else:
                entry["records"] = [
                    {key: row.get(key) for key in ("id", "name", "data_type", "owner", "permissions")}
                    for row in rows
                ]
            if endpoint == "tags":
                entry["control_queue_counts"] = {}
                for row in rows:
                    if row.get("name") in CONTROL_TAGS:
                        status, queued = request(
                            f"{base}/api/documents/?tags__id__all={row['id']}&page_size=1", headers)
                        entry["control_queue_counts"][row["name"]] = {
                            "tag_present": True, "request": status,
                            "count": json.loads(queued)["count"] if queued else None,
                        }
                if not entry["truncated"]:
                    for name in CONTROL_TAGS - entry["control_queue_counts"].keys():
                        entry["control_queue_counts"][name] = {"tag_present": False, "count": 0}
        result["metadata"][endpoint] = entry
    result["anonymous_list"], _ = request(base + "/api/documents/")
    result["missing_document"], _ = request(base + "/api/documents/2147483647/", headers)
    if inventory:
        doc_id = inventory[0]["id"]
        status, detail = request(f"{base}/api/documents/{doc_id}/?full_perms=true", headers)
        result["detail"] = {
            "id": doc_id, "request": status,
            "matches_list_id": bool(detail and json.loads(detail).get("id") == doc_id),
        }
        status, original = request(f"{base}/api/documents/{doc_id}/download/?original=true", headers)
        result["download"] = {"id": doc_id, "request": status}
        if original is not None:
            digest = hashlib.sha256(original).hexdigest()
            result["download"].update(sha256=digest, size=len(original))
            result["download"]["pdf_pages"] = len(PdfReader(io.BytesIO(original)).pages)
            original_path = EVIDENCE / f"original-{doc_id}.pdf"
            original_path.write_bytes(original)
            result["download"]["evidence_path"] = str(original_path.relative_to(ROOT))
            matches = []
            for path in (ROOT / "paperless" / "media" / "documents" / "originals").rglob("*.pdf"):
                if path.stat().st_size == len(original) and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
                    matches.append(str(path.relative_to(ROOT)))
            result["download"]["local_original_matches"] = matches
        result["anonymous_download"], _ = request(
            f"{base}/api/documents/{doc_id}/download/?original=true")
    status, raw = request(base + "/api/schema/?format=json", headers)
    result["schema"] = {"request": status}
    if raw:
        schema = json.loads(raw)
        result["schema"]["version"] = schema.get("info", {}).get("version")
        result["schema"]["paths"] = {
            path: sorted(method for method in methods if method in {"get", "post", "patch", "delete"})
            for path, methods in schema.get("paths", {}).items()
            if path.startswith(("/api/tasks/", "/api/documents/", "/api/profile/"))
        }
    return result


def repository_failures(repo):
    failures = []
    if repo.get("error") or repo.get("lookup", {}).get("http") != 200:
        failures.append("repository lookup")
    documents = repo.get("documents", [])
    ids = [document.get("id") for document in documents]
    count = repo.get("document_count")
    if (
        not documents or count != len(documents) or count != repo.get("reported_document_count")
        or len(set(ids)) != len(ids) or any(not isinstance(value, int) for value in ids)
    ):
        failures.append("complete document inventory")
    if not documents or any(
        not isinstance(document.get("permissions"), dict)
        or not {"view", "change"}.issubset(document["permissions"])
        for document in documents
    ):
        failures.append("document permission inventory")
    download = repo.get("download", {})
    if (
        download.get("request", {}).get("http") != 200
        or download.get("request", {}).get("content_type") != "application/pdf"
        or not download.get("local_original_matches")
        or not isinstance(download.get("size"), int) or download["size"] <= 0
        or not isinstance(download.get("pdf_pages"), int) or download["pdf_pages"] <= 0
        or len(download.get("sha256", "")) != 64 or download.get("id") not in ids
    ):
        failures.append("download/local original match")
    for name in ("anonymous_list", "anonymous_download"):
        if repo.get(name, {}).get("http") not in (401, 403):
            failures.append(name)
    if repo.get("missing_document", {}).get("http") != 404:
        failures.append("not-found handling")
    detail = repo.get("detail", {})
    if (
        detail.get("request", {}).get("http") != 200 or not detail.get("matches_list_id")
        or detail.get("id") not in ids or detail.get("id") != download.get("id")
    ):
        failures.append("document detail ID")
    schema = repo.get("schema", {})
    if (
        schema.get("request", {}).get("http") != 200 or not schema.get("version")
        or any(method not in schema.get("paths", {}).get(path, []) for path, method in REQUIRED_PATHS.items())
    ):
        failures.append("repository schema operations")
    for name in METADATA_ENDPOINTS:
        record = repo.get("metadata", {}).get(name, {})
        if (
            record.get("request", {}).get("http") != 200
            or not isinstance(record.get("count"), int) or record["count"] < 0
        ):
            failures.append(f"repository {name}")
        if name == "tasks":
            if (
                not record.get("count")
                or record.get("detail", {}).get("request", {}).get("http") != 200
                or not record.get("detail", {}).get("matches_list_id")
            ):
                failures.append("repository task detail ID")
        elif (
            record.get("truncated") is not False
            or record.get("count") != len(record.get("records", []))
        ):
            failures.append(f"complete {name} inventory")
    queues = repo.get("metadata", {}).get("tags", {}).get("control_queue_counts", {})
    for name in CONTROL_TAGS:
        queue = queues.get(name, {})
        if (
            not isinstance(queue.get("count"), int) or queue["count"] < 0
            or (
                queue.get("tag_present") is not False
                and queue.get("request", {}).get("http") != 200
            )
            or (queue.get("tag_present") is False and queue.get("count") != 0)
        ):
            failures.append(f"control queue {name}")
    return failures


def completion_result(status, raw, deployment, expected):
    entry = {"request": status, "deployment": deployment, "expected_response_matches": False}
    if raw:
        try:
            response = json.loads(raw)
            choices = response.get("choices", [])
            choice = choices[0] if len(choices) == 1 else {}
            answer = choice.get("message", {}).get("content")
            entry.update(
                response_model=response.get("model"),
                finish_reason=choice.get("finish_reason"),
                synthetic_response=answer,
                expected_response_matches=(
                    status.get("http") == 200 and isinstance(answer, str)
                    and isinstance(response.get("model"), str) and bool(response["model"])
                    and answer.strip().strip(".").lower() == expected.lower()
                    and choice.get("finish_reason") == "stop"
                ),
                usage=response.get("usage"),
            )
        except (ValueError, TypeError, AttributeError) as exc:
            entry["error"] = type(exc).__name__
    return entry


def models():
    env = dotenv_values(ROOT / "paperless-gpt" / ".env")
    endpoint = env.get("OPENAI_BASE_URL")
    key = env.get("OPENAI_API_KEY")
    if not endpoint or not key:
        return {"error": "missing_model_configuration"}
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query:
        return {"error": "unsafe_endpoint"}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    result = {
        "authorization": "Current task permits non-sensitive synthetic initial connectivity only.",
        "document_data_flow": "NOT approved by this probe",
        "endpoint_host": parsed.hostname,
    }
    image = io.BytesIO()
    stimulus = Image.new("RGB", (512, 512), "white")
    ImageDraw.Draw(stimulus).rectangle((48, 48, 463, 463), fill=(255, 0, 0))
    stimulus.save(image, format="PNG")
    result["vision_stimulus"] = {
        "version": "2", "dimensions": [512, 512], "format": "PNG",
        "description": "red central square with white border",
        "sha256": hashlib.sha256(image.getvalue()).hexdigest(),
    }
    for name, model, content, expected in (
        ("text", env.get("LLM_MODEL"), "Reply with exactly POC_OK.", "POC_OK"),
        ("vision", env.get("VISION_LLM_MODEL"), [
            {"type": "text", "text": "What color is the large central square? Reply with one color word."},
            {"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(image.getvalue()).decode(),
                "detail": "high",
            }},
        ], "red"),
    ):
        payload = {
            "model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": 24, "temperature": 0,
        }
        status, raw = request(endpoint.rstrip("/") + "/chat/completions", headers, payload)
        result[name] = completion_result(status, raw, model, expected)
    return result


def runtime():
    command = ["docker", "compose", "ps", "--format", "json"]
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True)
    services = [json.loads(line) for line in proc.stdout.splitlines() if line]
    safe = []
    for service in services:
        labels = dict(item.split("=", 1) for item in service.get("Labels", "").split(",") if "=" in item)
        safe.append({
            "service": service["Service"], "state": service["State"],
            "health": service["Health"], "image": service["Image"],
            "image_id": labels.get("com.docker.compose.image"),
            "version": labels.get("org.opencontainers.image.version"),
        })
    return safe


def writer_ownership():
    ownership = {}
    for name, allowed in (
        ("paperless-ai", {"DISABLE_AUTOMATIC_PROCESSING"}),
        ("paperless-gpt", {"AUTO_TAG", "AUTO_OCR_TAG", "MANUAL_TAG", "AUTO_GENERATE_CREATED_DATE", "PDF_UPLOAD"}),
    ):
        data = json.loads(subprocess.check_output(["docker", "inspect", name], text=True))[0]
        values = dict(v.split("=", 1) for v in data["Config"]["Env"] if "=" in v)
        ownership[name] = {key: values.get(key) for key in sorted(allowed)}
    settings = json.loads((ROOT / "paperless-gpt" / "config" / "settings.json").read_text())
    ownership["gpt_settings"] = {
        key: settings.get(key) for key in
        ("custom_fields_enable", "custom_fields_selected_ids", "custom_fields_write_mode")
    }
    ownership["gpt_settings"]["ocr"] = {
        key: settings.get("ocr", {}).get(key) for key in
        ("limit_pages", "process_mode", "upload_pdf", "replace_original", "copy_metadata")
    }
    return ownership


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", action="store_true")
    parser.add_argument("--allow-synthetic-model", action="store_true")
    args = parser.parse_args()
    if not args.repository and not args.allow_synthetic_model:
        parser.error("Select --repository and/or --allow-synthetic-model.")
    if not EVIDENCE.is_dir():
        parser.error("Create and restrict phase1\\.local first; see Documentation.md.")
    report = {"observed_at": datetime.now(timezone.utc).isoformat(), "runtime": runtime()}
    report["writer_ownership"] = writer_ownership()
    if args.repository:
        try:
            report["repository"] = repository()
        except Exception as exc:
            report["repository"] = {"error": type(exc).__name__}
    if args.allow_synthetic_model:
        try:
            report["models"] = models()
        except Exception as exc:
            report["models"] = {"error": type(exc).__name__}
    output = EVIDENCE / ("repository.json" if args.repository and not args.allow_synthetic_model else "connectivity.json")
    failures = []
    if args.repository:
        failures.extend(repository_failures(report["repository"]))
    if args.allow_synthetic_model:
        for name in ("text", "vision"):
            if not report["models"].get(name, {}).get("expected_response_matches"):
                failures.append(f"model {name}")
    report["verification"] = {"passed": not failures, "failures": failures}
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Protected evidence: phase1\\.local\\{output.name}")
    print("FAIL: " + ", ".join(failures) if failures else "PASS: requested connectivity checks")
    print("No library mutations or document-to-model requests were performed.")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
