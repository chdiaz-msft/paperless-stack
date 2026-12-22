"""Read-only Paperless inventory; import the lab's explicitly granted records only."""

import hashlib
import json
from typing import Any

from django.contrib.auth.models import Permission, User
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from typing_extensions import override

from documents import extraction
from documents.models import Batch, Document, Event, Source, Upload
from documents.paperless import PaperlessError
from documents.processing import group
from documents.sync import _configuration, _derived


class Command(BaseCommand):
    help = "Preview or resume a local-only import of the synthetic Paperless repository."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--apply", action="store_true")
        parser.add_argument(
            "--accept-mixed",
            action="append",
            default=[],
            metavar="FINGERPRINT",
            help="Accept an exact mixed-record page grouping printed by preview.",
        )

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        try:
            self.import_records(options["apply"], options["accept_mixed"])
        except PaperlessError as exc:
            raise CommandError(f"Repository inventory failed: {exc}") from None

    def import_records(  # noqa: C901, PLR0912, PLR0915 -- pre-existing; see GUARDRAILS_TODO.md
        self, apply: bool, accepted: list[str]
    ) -> None:
        client, _ = _configuration()
        operator = "laboperator"
        user = User.objects.filter(username=operator).first()
        if user and (not user.is_active or not user.has_perm("documents.change_document")):
            raise CommandError("Lab operator unavailable.")
        batch = None
        imported = skipped = 0
        inventory = client._json("GET", "documents/", params={"page_size": 100})
        if inventory["next"] or len(inventory["results"]) != inventory["count"]:
            raise CommandError("Only a complete, bounded lab inventory is supported.")
        for entry in inventory["results"]:
            pk = entry["id"]
            if not client.allowed(pk, operator) or not client.allowed(pk, operator, change=True):
                skipped += 1
                continue
            data = client.original(pk)
            digest = hashlib.sha256(data).hexdigest()
            existing = Document.objects.filter(paperless_id=pk).select_related("source")
            if existing:
                if len(existing) != 1 or existing[0].source.owner != user:
                    raise CommandError(f"Ambiguous mapping for repository record {pk}.")
                doc = existing[0]
                # Projected originals contain only the selected pages, unlike imported PDFs.
                projected = doc.projection_set.exclude(task_id="").exists()
                expected = hashlib.sha256(_derived(doc)).hexdigest() if projected else doc.source.sha256
                if expected != digest:
                    raise CommandError(f"Original changed for repository record {pk}.")
                skipped += 1
                continue
            pages = extraction.analyze(data)
            groups = extraction.propose(pages)
            mixed = len(groups) > 1
            if mixed:
                key = json.dumps([pk, digest, groups]).encode()
                fingerprint = hashlib.sha256(key).hexdigest()
                self.stdout.write(f"Record {pk}: pages {groups}; --accept-mixed {fingerprint}")
                if apply and fingerprint not in accepted:
                    raise CommandError(f"Review mixed repository record {pk} before assigning relationships.")
            imported += 1
            if not apply:
                continue
            with transaction.atomic():
                if not user:
                    user = User.objects.create_user(operator)
                    user.user_permissions.set(
                        Permission.objects.filter(
                            content_type__app_label="documents", codename__in=["view_document", "change_document"]
                        )
                    )
                if not batch:
                    batch = Batch.objects.create(owner=user)
                source, created = Source.objects.get_or_create(
                    owner=user,
                    sha256=digest,
                    defaults={
                        "data": data,
                        "filename": entry.get("original_file_name") or f"{pk}.pdf",
                        "analysis": pages,
                    },
                )
                if not created:
                    raise CommandError(f"Resolve duplicate original for repository record {pk}.")
                Upload.objects.create(source=source, batch=batch, filename=source.filename, outcome="Repository import")
                children = group(source, groups, operator)
                if mixed:
                    doc = Document.objects.create(
                        source=source,
                        active=False,
                        pages=list(range(1, len(pages) + 1)),
                        paperless_id=pk,
                        grouping_revision=0,
                        sync_state="Superseded",
                    )
                else:
                    (doc,) = children
                    doc.paperless_id = pk
                    doc.sync_state = "Imported"
                    doc.save(update_fields=["paperless_id", "sync_state"])
                Event.objects.create(
                    source=source,
                    document=doc,
                    actor=operator,
                    action="Imported",
                    after={
                        "repository_id": pk,
                        "sha256": digest,
                        "accepted_groups": groups,
                        "derived": [str(child.pk) for child in children] if mixed else [],
                        "legacy_type": entry.get("document_type"),
                        "legacy_fields": entry.get("custom_fields"),
                    },
                )
        status = "Imported" if apply else "Would import"
        self.stdout.write(f"{status}: {imported}. Already present or restricted: {skipped}.")
