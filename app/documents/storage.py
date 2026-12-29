"""Original PDF archives and fingerprinted static assets.

The lab serves static files straight from the app (runserver --insecure) with no
cache headers, so browsers reuse them heuristically: after an update, a reviewer
could keep running the old review.js against the new server. Pages are never
cached, so a changed file now always arrives under a new URL.
"""

import hashlib
import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, ClassVar
from uuid import UUID

import pymupdf
from django.conf import settings
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage
from django.db import transaction

from .extraction import MAX_PAGES
from .models import Archive, Batch, Source, Upload
from .spend import LimitReached, charge_archive, locked_budget

if TYPE_CHECKING:
    from azure.storage.blob import ContainerClient

MAX_FILE = 25 * 1024 * 1024
MAX_ATTEMPTS = 3
CONTAINERS = ("primary", "secondary")


class FingerprintedStorage(StaticFilesStorage):
    _hashes: ClassVar[dict[tuple[str, int], str]] = {}

    def url(self, name: str | None) -> str:
        url = super().url(name)
        path = finders.find(name) if name else None
        if not path:
            return url
        key = (path, os.stat(path).st_mtime_ns)
        if key not in self._hashes:
            with open(path, "rb") as file:
                self._hashes[key] = hashlib.sha256(file.read()).hexdigest()[:12]
        return f"{url}?v={self._hashes[key]}"


class ArchiveError(OSError):
    pass


def container_url(scope: str) -> str:
    url = os.environ.get(f"LAB_{scope.upper()}_URL", "").rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9]{3,24}\.blob\.core\.windows\.net/[a-z0-9-]{3,63}", url):
        raise ArchiveError("Invalid private archive configuration.")
    return url


@contextmanager
def container(scope: str) -> Iterator["ContainerClient"]:
    from azure.identity import ManagedIdentityCredential  # noqa: PLC0415 -- optional in local mode
    from azure.storage.blob import ContainerClient  # noqa: PLC0415 -- optional in local mode

    try:
        with (
            ManagedIdentityCredential(client_id=os.environ.get("AZURE_CLIENT_ID")) as credential,
            ContainerClient.from_container_url(
                container_url(scope), credential=credential, retry_total=0, connection_timeout=5, read_timeout=20
            ) as client,
        ):
            yield client
    except Exception:  # noqa: BLE001 -- never propagate transport details or account URLs
        raise ArchiveError("Archive unavailable or integrity check failed.") from None


def read_blob(client: "ContainerClient", name: str, limit: int) -> bytes:
    return client.download_blob(name, offset=0, length=limit + 1, timeout=20).readall()


def preserve(client: "ContainerClient", name: str, data: bytes) -> None:
    from azure.core.exceptions import ResourceExistsError  # noqa: PLC0415 -- optional in local mode

    with suppress(ResourceExistsError):
        client.upload_blob(name, data, overwrite=False, timeout=20)
    actual = read_blob(client, name, len(data))
    if hashlib.sha256(actual).digest() != hashlib.sha256(data).digest():
        raise ArchiveError("Archive verification failed.")


def manifest(record: Archive) -> bytes:
    fields = {
        "version": 1,
        "id": str(record.pk),
        "owner_id": record.owner_id,
        "filename": record.filename,
        "sha256": record.sha256,
        "size": record.size,
        "pages": record.pages,
        "reserved_at": record.created_at.isoformat(),
    }
    return json.dumps(fields, sort_keys=True).encode()


def verified_pdf(client: "ContainerClient", pk: UUID, digest: str, size: int) -> bytes:
    data = read_blob(client, f"{pk}/original.pdf", size)
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ArchiveError("Original integrity check failed.")
    return data


def recover(scope: str, pk: UUID) -> tuple[bytes, bytes]:
    """Read one independent archive, without requiring Django model rows."""
    with container(scope) as client:
        metadata = read_blob(client, f"{pk}/manifest.json", 8192)
        fields = json.loads(metadata)
        if fields["version"] != 1 or fields["id"] != str(pk) or not 0 < fields["size"] <= MAX_FILE:
            raise ArchiveError("Invalid manifest.")
        return metadata, verified_pdf(client, pk, fields["sha256"], fields["size"])


def read_original(record: Archive) -> bytes:
    for scope in CONTAINERS:
        try:
            with container(scope) as client:
                return verified_pdf(client, record.pk, record.sha256, record.size)
        except ArchiveError:
            continue
    raise ArchiveError("Neither archive supplied a verified original.")


def source_bytes(source: Source) -> bytes:
    if not settings.LAB_STANDALONE:
        return bytes(source.data)
    try:
        record = Archive.objects.get(receipt=source, owner_id=source.owner_id, sha256=source.sha256)
    except Archive.DoesNotExist:
        raise ArchiveError("Missing archive receipt.") from None
    return read_original(record)


def count_pages(data: bytes) -> int:
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.is_pdf and not pdf.needs_pass and 0 < pdf.page_count <= MAX_PAGES:
                return int(pdf.page_count)
    except (RuntimeError, ValueError, pymupdf.FileDataError):
        pass
    raise ArchiveError("Expected an unencrypted PDF of 1 to 200 pages.")


@transaction.atomic(durable=True)
def reserve(batch: Batch, filename: str, data: bytes, pages: int) -> Archive:
    budget = locked_budget()
    digest = hashlib.sha256(data).hexdigest()
    record = Archive.objects.filter(owner_id=batch.owner_id, sha256=digest).first()
    if record and record.receipt_id:
        return record
    if record is None:
        charge_archive(budget, len(data), pages)
        record = Archive.objects.create(
            owner_id=batch.owner_id, sha256=digest, filename=filename, size=len(data), pages=pages
        )
    else:
        if record.attempts >= MAX_ATTEMPTS:
            raise LimitReached
        charge_archive(budget, 0, 0)
    record.attempts += 1
    record.save(update_fields=["attempts"])
    return record


@transaction.atomic(durable=True)
def acknowledge(pk: UUID, batch: Batch | None, filename: str) -> None:
    record = Archive.objects.select_for_update().get(pk=pk)
    if record.receipt_id is None:
        record.receipt = Source.objects.create(
            pk=pk, owner_id=record.owner_id, filename=record.filename, sha256=record.sha256, data=b""
        )
        record.save(update_fields=["receipt"])
        if batch is None:
            batch = Batch.objects.create(owner_id=record.owner_id)
    if batch is not None:
        Upload.objects.create(batch=batch, filename=filename, source_id=pk, outcome=f"Receipt {pk}")


def finish(record: Archive, data: bytes, batch: Batch | None, filename: str) -> None:
    if not record.receipt_id:
        for scope in CONTAINERS:
            with container(scope) as client:
                preserve(client, f"{record.pk}/original.pdf", data)
                preserve(client, f"{record.pk}/manifest.json", manifest(record))
    acknowledge(record.pk, batch, filename)


def check_intake() -> None:
    if not settings.LAB_STANDALONE or os.environ.get("LAB_INTAKE_ENABLED", "false").lower() not in {"true", "1"}:
        raise LimitReached
    if container_url("primary").split("/")[2] == container_url("secondary").split("/")[2]:
        raise ArchiveError("Separate storage accounts are required.")


def receive(batch: Batch, filename: str, data: bytes) -> None:
    check_intake()
    if not 0 < len(data) <= MAX_FILE:
        raise ArchiveError("Invalid upload size.")
    record = reserve(batch, filename, data, count_pages(data))
    finish(record, data, batch, filename)


def reconcile(pk: UUID) -> None:
    check_intake()
    with transaction.atomic(durable=True):
        budget = locked_budget()
        record = Archive.objects.select_for_update().get(pk=pk)
        if record.receipt_id:
            return
        if record.attempts >= MAX_ATTEMPTS:
            raise LimitReached
        charge_archive(budget, 0, 0)
        record.attempts += 1
        record.save(update_fields=["attempts"])
    finish(record, read_original(record), None, record.filename)
