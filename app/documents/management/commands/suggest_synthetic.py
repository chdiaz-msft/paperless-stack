"""Opt-in comparison only. No user edits, filenames or arbitrary uploads leave the lab."""

import hashlib
import json
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from dotenv import dotenv_values
from typing_extensions import override

from documents.extraction import REQUIRED, analyze
from documents.models import Document, Event, Run, Source
from documents.processing import ROW_FIELDS, ROW_TYPES, grouping_hash, store_run
from documents.storage import source_bytes

SYNTHETIC = {
    "83210732a35022f5f5b3b05e29a94a89109951b83a3271855ee9b0eda5a4577b",
    "af539fbe5712d7115377330be3c4885c07f7f104a625a3cce3430470b510d5b8",
}
VERSION = "synthetic-comparison-v3"


def schema(fields: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def response_format(pages: list[int]) -> dict[str, Any]:
    scalar = {"type": ["string", "null"]}
    variants = []
    for kind, fields in REQUIRED.items():
        headers: dict[str, Any] = {key: scalar for key in fields}
        headers["PO_NUMBER"] = {"type": "array", "items": {"type": "string"}}
        variants.append(schema({"doc_type": {"type": "string", "enum": [kind]}, "headers": schema(headers)}))
    row = schema({"page": {"type": "integer", "enum": pages}, **{key: scalar for key in ROW_FIELDS}})
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "extraction",
            "strict": True,
            "schema": schema({"document": {"anyOf": variants}, "rows": {"type": "array", "items": row}}),
        },
    }


def model_result(data: bytes, pages: list[int]) -> tuple[dict[str, Any], str]:
    if hashlib.sha256(data).hexdigest() not in SYNTHETIC:
        raise CommandError("Only the two original synthetic supplier packets are permitted.")
    config = dotenv_values(settings.BASE_DIR.parent / "paperless-gpt" / ".env")
    endpoint = config.get("OPENAI_BASE_URL") or ""
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.query
        or parsed.fragment
        or not config.get("LLM_MODEL")
        or not config.get("OPENAI_API_KEY")
    ):
        raise CommandError("Missing or invalid model configuration.")
    analysis = analyze(data)
    content = {n: analysis[n - 1]["text"] for n in pages}
    if not all(content.values()):
        raise CommandError("Missing page text. Review the scan locally.")
    instruction = (
        "Extract one document as JSON with document (doc_type and headers) and rows. "
        "PO_NUMBER is an array of exact strings. Other values are "
        "strings or null; dates ISO, decimals as printed, no guesses. Return every PO or invoice item "
        "in order as a flat object with integer page and applicable fields from "
        f"{json.dumps(ROW_FIELDS)}. A generic Quantity column on an Invoice means INVOICED_QUANTITY; "
        "on a Purchase Order it means ORDERED_QUANTITY. Leave other quantity fields null unless "
        "separately labeled. No subtotals or repeated headings. Other types have empty rows."
    )
    try:
        response = requests.post(
            endpoint.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {config['OPENAI_API_KEY']}"},
            json={
                "model": config["LLM_MODEL"],
                "temperature": 0,
                "max_tokens": 8000,
                "response_format": response_format(pages),
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": json.dumps(content)},
                ],
            },
            timeout=(5, 90),
            allow_redirects=False,
        )
        if response.status_code != HTTPStatus.OK:
            raise CommandError(f"Model HTTP {response.status_code}. No values changed.")
        body = response.json()
        (choice,) = body["choices"]
        if choice["finish_reason"] != "stop" or not body["model"]:
            raise CommandError("Incomplete model response.")
        answer = json.loads(choice["message"]["content"])
        if (
            not isinstance(answer, dict)
            or set(answer) != {"document", "rows"}
            or not isinstance(answer["document"], dict)
            or set(answer["document"]) != {"doc_type", "headers"}
        ):
            raise CommandError("Invalid model response.")
        result = dict(answer["document"], rows=answer["rows"])
        kind = result["doc_type"]
        if (
            kind not in REQUIRED
            or not isinstance(result["headers"], dict)
            or set(result["headers"]) != set(REQUIRED[kind])
            or not isinstance(result["rows"], list)
            or (kind in ROW_TYPES and not result["rows"])
            or any(not isinstance(row, dict) or set(row) != {"page", *ROW_FIELDS} for row in result["rows"])
        ):
            raise CommandError("Incomplete model extraction.")
        return result, f"{VERSION}/{config['LLM_MODEL']}/{body['model']}"
    except requests.RequestException:
        raise CommandError("Model transport failed. Retry explicitly.") from None
    except (ValueError, KeyError, TypeError):
        raise CommandError("Invalid model response.") from None


class Command(BaseCommand):
    help = "Propose model values for one allowlisted synthetic document, without publishing."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("document_id", type=str)

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        doc = Document.objects.get(pk=options["document_id"], active=True)
        if doc.candidate or doc.paperless_id or doc.sync_state != "Local only" or "ambiguous_boundary" in doc.issues:
            raise CommandError("Use an unlinked local document without a pending proposal.")
        revision, grouping = doc.revision, grouping_hash(doc)
        try:
            result, version = model_result(source_bytes(doc.source), doc.pages)
            with transaction.atomic():
                source = Source.objects.select_for_update().get(pk=doc.source_id)
                doc = Document.objects.select_for_update().get(pk=doc.pk)
                if not doc.active or doc.revision != revision or grouping_hash(doc) != grouping:
                    raise CommandError("Document changed during extraction.")
                doc.revision += 1
                result.update(pages=doc.pages, evidence={}, issues=["Verify model values and complete page coverage."])
                doc.candidate = store_run(doc, result, version, "model")
                doc.save(update_fields=["candidate", "revision"])
                source.revision += 1
                source.save(update_fields=["revision"])
                Event.objects.create(
                    document=doc,
                    source=source,
                    actor="lab command",
                    action="Model proposal",
                    after={"run": doc.candidate["run_id"], "version": version},
                )
        except (CommandError, ValueError) as error:
            Run.objects.create(document=doc, version=VERSION, result={"failure": str(error)})
            raise CommandError(str(error)) from None
        self.stdout.write(f"Review proposal for {doc.pk}: {len(result['rows'])} rows.")
