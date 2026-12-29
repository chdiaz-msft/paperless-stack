import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import MagicMock, patch

import pymupdf
import pytest
from azure.core.exceptions import ResourceExistsError
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connections
from django.http import StreamingHttpResponse
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from documents.models import Archive, Batch, HostingBudget, Source, Upload
from documents.spend import MAX_BYTES, LimitReached, SpendMiddleware, month, work_allowed
from documents.storage import ArchiveError, receive, reconcile, recover, reserve, source_bytes

PRIMARY = "https://first.blob.core.windows.net/originals"
SECONDARY = "https://second.blob.core.windows.net/originals"


class FakeContainer:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.offline = False

    def upload_blob(self, name: str, data: bytes, *, overwrite: bool, timeout: int) -> None:
        assert not overwrite
        assert timeout > 0
        if self.offline:
            raise OSError
        if name in self.blobs:
            raise ResourceExistsError
        self.blobs[name] = data

    def download_blob(self, name: str, *, offset: int, length: int, timeout: int) -> io.BytesIO:
        assert not self.offline
        assert timeout > 0
        return MagicMock(readall=lambda: self.blobs[name][offset : offset + length])


@override_settings(LAB_STANDALONE=True)
class ArchiveTests(TestCase):
    def setUp(self) -> None:
        self.batch = Batch.objects.create(owner=User.objects.create_user("sender"))
        with pymupdf.open() as pdf:
            pdf.new_page()
            self.data = pdf.tobytes()
        self.primary, self.secondary = FakeContainer(), FakeContainer()
        self.enterContext(
            patch.dict(
                os.environ,
                {"LAB_PRIMARY_URL": PRIMARY, "LAB_SECONDARY_URL": SECONDARY, "LAB_INTAKE_ENABLED": "true"},
            )
        )
        self.enterContext(patch("azure.identity.ManagedIdentityCredential"))
        factory = self.enterContext(patch("azure.storage.blob.ContainerClient.from_container_url"))
        factory.side_effect = lambda url, **_kwargs: MagicMock(
            __enter__=lambda _self: {PRIMARY: self.primary, SECONDARY: self.secondary}[url]
        )
        self.budget = HostingBudget.objects.create(pk=1, month=month(), projected_usd=Decimal("67.51"), paused=False)

    def test_partial_write_reconciles_once_with_identical_names(self) -> None:
        self.secondary.offline = True
        with pytest.raises(ArchiveError):
            receive(self.batch, "invoice.pdf", self.data)
        record = Archive.objects.get()
        assert not record.receipt_id
        assert not Source.objects.exists()
        self.budget.refresh_from_db()
        assert (self.budget.pages, self.budget.original_bytes) == (1, len(self.data))
        self.secondary.offline = False
        pending = io.StringIO()
        call_command("reconcile_archive", "--pending", stdout=pending)
        assert str(record.pk) in pending.getvalue()
        call_command("reconcile_archive", str(record.pk), stdout=io.StringIO())
        reconcile(record.pk)
        assert self.primary.blobs == self.secondary.blobs
        assert Upload.objects.get().source_id == record.pk
        source = Source.objects.get()
        assert not source.data
        self.primary.blobs[f"{record.pk}/original.pdf"] = b"bad"
        assert source_bytes(source) == self.data
        metadata, original = recover("secondary", record.pk)
        assert json.loads(metadata)["filename"] == "invoice.pdf"
        assert original == self.data
        self.secondary.offline = True
        with pytest.raises(ArchiveError):
            source_bytes(source)

    def test_intake_only_returns_receipt_after_both_copies_are_verified(self) -> None:
        owner = self.batch.owner
        owner.is_superuser = True
        owner.save()
        self.client.force_login(owner)
        self.secondary.offline = True
        self.client.post(reverse("intake"), {"pdf": SimpleUploadedFile("test.pdf", self.data)})
        assert not Upload.objects.get().source_id
        self.secondary.offline = False
        self.client.post(reverse("intake"), {"pdf": SimpleUploadedFile("test.pdf", self.data)})
        upload = Upload.objects.get(source__isnull=False)
        assert str(upload.source_id) in upload.outcome
        url = reverse("original", args=[upload.source_id])
        assert self.client.get(url).getvalue() == self.data
        self.client.force_login(User.objects.create_user("different", is_superuser=True))
        assert self.client.get(url).status_code == 404

    def test_bad_manifest_never_acknowledged_retries_bounded(self) -> None:
        record = reserve(self.batch, "a.pdf", self.data, 1)
        self.secondary.blobs[f"{record.pk}/manifest.json"] = b"wrong"
        for _ in range(2):
            with pytest.raises(ArchiveError):
                receive(self.batch, "b.pdf", self.data)
        with pytest.raises(LimitReached):
            receive(self.batch, "b.pdf", self.data)
        self.budget.refresh_from_db()
        assert self.budget.pages == 1
        assert not Source.objects.exists()

    def test_retry_after_ambiguous_commit_returns_same_receipt(self) -> None:
        receive(self.batch, "a.pdf", self.data)
        receive(self.batch, "repeat.pdf", self.data)
        self.budget.refresh_from_db()
        assert self.budget.pages == 1
        assert Archive.objects.get().attempts == 1
        assert Upload.objects.filter(source=Source.objects.get()).count() == 2

    def test_missing_quota_disabled_or_same_account_blocks_writes(self) -> None:
        with patch.dict(os.environ, {"LAB_INTAKE_ENABLED": "false"}), pytest.raises(LimitReached):
            receive(self.batch, "a.pdf", self.data)
        with patch.dict(os.environ, {"LAB_SECONDARY_URL": PRIMARY + "2"}), pytest.raises(ArchiveError):
            receive(self.batch, "a.pdf", self.data)
        self.budget.delete()
        with pytest.raises(LimitReached):
            receive(self.batch, "a.pdf", self.data)
        assert not self.primary.blobs
        assert not work_allowed()

    def test_calendar_rollover_requires_review_and_keeps_cumulative_bytes(self) -> None:
        receive(self.batch, "a.pdf", self.data)
        self.budget.refresh_from_db()
        self.budget.month = (month() - timedelta(days=1)).replace(day=1)
        self.budget.save()
        assert not work_allowed()
        call_command("lab_budget", "--projected-usd", "65", "--resume", stdout=io.StringIO())
        self.budget.refresh_from_db()
        assert self.budget.pages == 0
        assert self.budget.original_bytes == len(self.data)
        assert work_allowed()

    def test_budget_events_stick_until_operator_review(self) -> None:
        request = RequestFactory().get("/export/")
        request.user = self.batch.owner
        export = SpendMiddleware(lambda _request: StreamingHttpResponse([b"1", b"234"]))
        with self.assertLogs("documents.spend", level="WARNING"):
            call_command("lab_budget", "--projected-usd", "70", stdout=io.StringIO())
        assert work_allowed()
        call_command("lab_budget", "--projected-usd", "80", stdout=io.StringIO())
        assert not work_allowed()
        assert export(request).status_code == 200
        self.budget.refresh_from_db()
        assert self.budget.egress == 4
        call_command("lab_budget", "--projected-usd", "90", stdout=io.StringIO())
        call_command("lab_budget", "--projected-usd", "67", stdout=io.StringIO())
        assert export(request).status_code == 429
        call_command("lab_budget", "--projected-usd", "67", "--resume", stdout=io.StringIO())
        assert export(request).status_code == 200


@override_settings(LAB_STANDALONE=True)
class ParallelReservationTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_last_slot_is_charged_once(self) -> None:
        batch = Batch.objects.create(owner=User.objects.create_user("sender"))
        budget = HostingBudget.objects.create(
            pk=1, month=month(), pages=999, original_bytes=MAX_BYTES - 1, projected_usd=Decimal(65), paused=False
        )
        ready = Barrier(2)

        def attempt(data: bytes) -> bool:
            try:
                ready.wait(timeout=5)
                reserve(batch, "test.pdf", data, 1)
            except LimitReached:
                return False
            finally:
                connections.close_all()
            return True

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(attempt, [b"a", b"b"])) == [False, True]
        budget.refresh_from_db()
        assert (budget.pages, budget.original_bytes) == (1000, MAX_BYTES)
