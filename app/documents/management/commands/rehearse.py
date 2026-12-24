"""Load only the public synthetic packets; never look in the Paperless library."""

import hashlib
import json
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from typing_extensions import override

from documents.models import Batch, Source, Upload
from documents.processing import process_one


class Command(BaseCommand):
    help = "Preview or resume the isolated synthetic fixture import."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--apply", action="store_true")

    @override
    def handle(  # noqa: C901, PLR0912 -- pre-existing; see GUARDRAILS_TODO.md
        self, *args: Any, **options: Any
    ) -> None:
        folder = settings.BASE_DIR.parent / "phase1" / "fixtures"
        manifest = json.loads((folder / "manifest.json").read_text())
        user = User.objects.filter(username="lab-operator").first()
        if user and not user.has_perm("documents.change_document"):
            raise CommandError("Existing lab-operator lacks permission.")
        packets = []
        for item in manifest["sources"]:
            name = item["path"]
            if item["provenance"] != "synthetic" or Path(name).name != name:
                raise CommandError("Expected a local synthetic packet.")
            data = (folder / name).read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if digest != item["sha256"]:
                raise CommandError("Fixture hash mismatch.")
            if not user or not Source.objects.filter(owner=user, sha256=digest).exists():
                packets.append((name, data, digest))
        self.stdout.write(f"{len(packets)} new packets.")
        if not options["apply"]:
            return
        with transaction.atomic():
            if not user:
                user = User.objects.create_user("lab-operator")
                user.user_permissions.set(
                    Permission.objects.filter(
                        content_type__app_label="documents", codename__in=["view_document", "change_document"]
                    )
                )
            if packets:
                batch = Batch.objects.create(owner=user)
                for name, data, digest in packets:
                    source, created = Source.objects.get_or_create(
                        owner=user, sha256=digest, defaults={"filename": name, "data": data}
                    )
                    if created:
                        Upload.objects.create(source=source, batch=batch, filename=name, outcome="Synthetic import")
        while process_one(owner=user):
            pass
        for source in Source.objects.filter(owner=user).order_by("filename"):
            if source.state != "Processed":
                raise CommandError(f"{source.pk}: {source.state} {source.error}")
            self.stdout.write(f"{source.filename}: {source.documents.filter(active=True).count()} documents")
