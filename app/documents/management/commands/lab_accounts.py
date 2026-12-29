"""Provision only local Django identities for the isolated synthetic lab."""

import csv
import hashlib
import json
import os
import secrets
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from uuid import UUID

import pymupdf
from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from typing_extensions import override

from documents.extraction import analyze, propose
from documents.models import Source
from documents.storage import source_bytes


def _save_initial(passwords: dict[str, str]) -> Path:
    local = settings.BASE_DIR / ".local"
    if local.resolve() != local or not local.is_dir():
        raise CommandError("Expected the private lab data directory.")
    directory = local / f"lab-accounts-{secrets.token_hex(8)}"
    directory.mkdir(mode=0o700)
    path = directory / "initial.json"
    try:
        if os.name == "nt":
            # Python 3.11 does not apply POSIX mode bits to Windows ACLs.
            identity = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"])
            sid = next(csv.reader(identity.decode("ascii", "replace").splitlines()))[1]
            subprocess.run(
                ["icacls", str(directory), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"],
                check=True,
                capture_output=True,
            )
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            json.dump(passwords, stream, indent=2)
    except (OSError, subprocess.SubprocessError):
        raise CommandError("Could not securely store initial passwords.") from None
    return path


def _repository_digests(folder: Path, packets: Mapping[str, str]) -> Iterator[str]:
    # setup_repository.smoke imports deterministic groups from supplier A.
    data = (folder / "supplier-a.pdf").read_bytes()
    if hashlib.sha256(data).hexdigest() not in packets:
        raise CommandError("Unexpected synthetic supplier packet.")
    with pymupdf.open(stream=data, filetype="pdf") as source:
        for group in propose(analyze(data)):
            with pymupdf.open() as out:
                for page in group:
                    out.insert_pdf(source, from_page=page - 1, to_page=page - 1)
                yield hashlib.sha256(out.tobytes(garbage=4, no_new_id=True)).hexdigest()


def _seeded_sources(users: dict[str, User]) -> list[UUID]:
    folder = settings.BASE_DIR.parent / "phase1" / "fixtures"
    manifest = json.loads((folder / "manifest.json").read_text())
    packets = {item["sha256"]: item["path"] for item in manifest["sources"] if item["provenance"] == "synthetic"}
    allowed = set(packets)
    if "laboperator" in users:
        allowed.update(_repository_digests(folder, packets))
    operators = {user.pk for name, user in users.items() if name in ("lab-operator", "laboperator")}
    seeded: list[UUID] = []
    for source in Source.objects.filter(owner__in=users.values()).iterator():
        if (
            source.owner_id not in operators
            or source.sha256 not in allowed
            or hashlib.sha256(source_bytes(source)).hexdigest() != source.sha256
        ):
            raise CommandError("Unexpected source ownership or bytes. Use a synthetic-only lab.")
        if (
            source.owner_id == users["lab-operator"].pk
            and packets.get(source.sha256) == source.filename
            and source.upload_set.filter(batch__owner=source.owner_id, outcome="Synthetic import").exists()
        ):
            seeded.append(source.pk)
    return seeded


class Command(BaseCommand):
    help = (
        "Provision isolated Django lab accounts. Use manage.py changepassword USERNAME "
        "to set a personal password, then delete the initial password file."
    )

    @transaction.atomic
    @override
    def handle(self, *args: Any, **options: Any) -> None:
        users = {}
        for name in ("lab-operator", "laboperator", "lab-viewer", "lab-restricted"):
            user = User.objects.select_for_update().filter(username=name).first()
            if not user:
                if name == "laboperator":
                    continue
                user = User.objects.create_user(name)
            if not user.is_active or user.is_staff or user.is_superuser:
                raise CommandError(f"Refusing to repurpose disabled or privileged account: {name}.")
            users[name] = user

        seeded = _seeded_sources(users)
        view, change = (
            Permission.objects.get(content_type__app_label="documents", content_type__model="document", codename=code)
            for code in ("view_document", "change_document")
        )
        passwords = {}
        permissions = {"lab-viewer": [view], "lab-restricted": []}
        for name, user in users.items():
            user.groups.clear()
            user.user_permissions.set(permissions.get(name, [view, change]))
            user.shared_sources.set(seeded if name == "lab-viewer" else [])  # type: ignore[arg-type]  # stubs assume int pks; Source pks are UUIDs
            if not user.has_usable_password():
                passwords[name] = secrets.token_urlsafe(32)
                user.set_password(passwords[name])
                user.save(update_fields=["password"])

        if passwords:
            path = _save_initial(passwords)
            self.stdout.write(f"Private initial passwords: {path}")
        self.stdout.write(f"Provisioned {len(users)} accounts; {len(seeded)} synthetic viewer grants.")
