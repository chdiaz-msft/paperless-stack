import hashlib
import json
from datetime import timedelta
from typing import Any, Never
from unittest.mock import patch

import pymupdf
from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from documents import extraction
from documents.extraction import Page
from documents.models import Projection, Source, Upload
from documents.processing import process_one
from documents.sync import _derived


def packet(*texts: str) -> bytes:
    with pymupdf.open() as pdf:
        for text in texts:
            pdf.new_page().insert_text((30, 45), text)
        data: bytes = pdf.tobytes()
        return data


class Boundaries(SimpleTestCase):
    def test_numbered_terms_and_new_transaction_with_same_identifier(self) -> None:
        heading = "Purchase Order\nPO_NUMBER: 0004\nVENDOR_NAME: A"
        pages = extraction.analyze(
            packet(
                heading + "\nPage 1 of 3",
                "Continued\nPage 2/3",
                "Terms and conditions: continuation of PO 0004.\nPage 3 of 3",
                heading + "\nPage 1 of 1",
                heading,
                heading.replace(": A", ": B"),
                "Continuation of PO 0005",
            )
        )
        assert extraction.propose(pages) == [[1, 2, 3], [4], [5], [6], [7]]
        assert not any(p["issues"] for p in pages[:-1])
        assert "ambiguous_boundary" in pages[-1]["issues"]

    def test_page_restart_missing_page_and_conflicting_invoice_evidence(self) -> None:
        heading = "Invoice\nDOC_ID: X\nPO_NUMBER: A"
        pages = extraction.analyze(
            packet(
                heading + "\nPage 1 of 2",
                heading + "\nPage 1 of 2",
                heading + "\nPage 2 of 2",
                heading,
                heading.replace(": A", ": B"),
                heading + "\nDOC_ID: Y",
            )
        )
        assert extraction.propose(pages) == [[1], [2, 3], [4], [5], [6]]
        assert "ambiguous_boundary" in pages[0]["issues"]
        assert "ambiguous_boundary" in pages[-1]["issues"]

    def test_rotation_and_blank_dispositions(self) -> None:
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((20, 30), "Invoice")
            page.set_rotation(90)
            pdf.new_page()
            rotated, blank = extraction.analyze(pdf.tobytes())
        assert (rotated["rotation"], rotated["method"]) == (90, "embedded")
        assert blank["issues"] == ["blank"]


@override_settings(LAB_REPOSITORY_URL="")
class IntakeRecovery(TransactionTestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user("intake")
        self.owner.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="documents", codename__in=["view_document", "change_document"]
            )
        )
        self.client.force_login(self.owner)
        self.data = (settings.BASE_DIR.parent / "phase1" / "fixtures" / "supplier-a.pdf").read_bytes()

    def upload(self, *packets: bytes) -> None:
        files = [SimpleUploadedFile(f"{n}.pdf", data) for n, data in enumerate(packets)]
        self.assertRedirects(self.client.post(reverse("intake"), {"pdf": files}), reverse("intake"))

    def test_preservation_failure_does_not_queue_or_lose_siblings(self) -> None:
        original = Source.objects.get_or_create

        def fail_first(*, defaults: dict[str, object], **lookup: object) -> tuple[Source, bool]:
            if defaults["filename"] == "0.pdf":
                raise DatabaseError("private detail")
            return original(defaults=defaults, **lookup)

        with patch.object(Source.objects, "get_or_create", side_effect=fail_first):
            self.upload(b"first", self.data)
        response = self.client.get(reverse("intake"))
        self.assertContains(response, "Failed: original not preserved")
        self.assertNotContains(response, "private detail")
        assert Upload.objects.get(filename="0.pdf").source_id is None
        assert Source.objects.get().filename == "1.pdf"

    def test_worker_drains_mixed_batch_without_reprocessing_duplicates(self) -> None:
        with pymupdf.open() as pdf:
            pdf.new_page()
            encrypted = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="test")
        self.upload(b"not a PDF", encrypted, self.data, self.data)
        call_command("worker", once=True)
        response = self.client.get(reverse("intake"))
        for status in ("Unreadable PDF", "Encrypted PDF", "Exact duplicate", "3 unique sources", "8 logical documents"):
            self.assertContains(response, status)
        assert Source.objects.filter(state="Failed").count() == 2
        assert Source.objects.get(state="Processed").attempts == 1

    def test_permission_revocation_blocks_work_before_analysis(self) -> None:
        self.upload(self.data)
        self.owner.user_permissions.clear()
        with patch.object(extraction, "analyze") as analyze:
            assert process_one()
            analyze.assert_not_called()
        assert Source.objects.get().state == "Failed"

    def test_failed_extraction_rolls_back_then_retry_commits_once(self) -> None:
        self.upload(self.data, self.data)
        original = extraction.extract

        def fail_second(pages: list[Page], numbers: list[int], kind: str | None) -> dict[str, Any]:
            if numbers == [4]:
                raise RuntimeError("private detail")
            return original(pages, numbers, kind)

        with patch.object(extraction, "extract", side_effect=fail_second):
            call_command("worker", once=True)
        source = Source.objects.get()
        assert source.state == "Failed"
        assert source.lease is None
        assert not source.documents.exists()
        assert source.events.get().action == "Failed"
        response = self.client.get(reverse("intake"))
        self.assertContains(response, "Grouping and extraction failed")
        self.assertNotContains(response, "private detail")
        self.assertNotContains(response, "Received")
        retry = reverse("retry", args=[source.pk])
        self.assertRedirects(self.client.post(retry), reverse("intake"))
        assert self.client.post(retry).status_code == 404
        with patch.object(extraction, "analyze") as analyze:
            call_command("worker", once=True)
            analyze.assert_not_called()
        source.refresh_from_db()
        assert (source.state, source.error, source.attempts) == ("Processed", "", 1)
        assert bytes(source.data) == self.data
        assert len(source.analysis) == 10
        assert source.documents.count() == 8
        retried = source.events.get(action="Retry").before
        assert retried is not None
        assert retried["attempts"] == 1
        assert source.events.filter(action="Extracted").count() == 8
        self.assertContains(self.client.get(reverse("intake")), "8 logical documents")

    def test_late_failure_cannot_overwrite_recovered_attempt(self) -> None:
        self.upload(self.data)
        original = extraction.analyze

        def stale(_data: bytes) -> Never:
            Source.objects.update(lease=timezone.now() - timedelta(seconds=1))
            with patch.object(extraction, "analyze", original):
                assert process_one()
            raise RuntimeError("stale failure")

        with patch.object(extraction, "analyze", side_effect=stale):
            assert process_one()
        source = Source.objects.get()
        assert (source.state, source.attempts) == ("Processed", 2)
        assert source.documents.count() == 8
        assert not source.events.filter(action="Failed").exists()

    def test_expired_success_fenced_and_attempts_bounded(self) -> None:
        self.upload(self.data)
        start = timezone.now()
        with patch("documents.processing.timezone.now", side_effect=[start, start + timedelta(minutes=11)]):
            assert process_one()
        source = Source.objects.get()
        assert not source.documents.exists()
        Source.objects.update(lease=start, attempts=3)
        assert process_one()
        source.refresh_from_db()
        assert source.state == "Failed"
        assert source.lease is None
        assert not process_one()

    def test_ambiguous_requires_grouping_confirmation_before_extraction(self) -> None:
        heading = "Invoice\nDOC_ID: X\nPO_NUMBER: 001"
        self.upload(packet(heading, heading))
        assert process_one()
        source = Source.objects.get()
        doc = source.documents.get(pages=[2])
        assert "ambiguous_boundary" in doc.issues
        assert not doc.runs.exists()
        assert not doc.links.exists()
        self.assertContains(self.client.get(reverse("intake")), "Ambiguous boundary")
        url = reverse("review", args=[doc.pk])
        form = {
            "revision": doc.revision,
            "source_revision": source.revision,
            "note": "Checked originals",
            "groups": json.dumps([[1], [2]]),
        }
        self.client.post(url, {**form, "action": "rerun"})
        assert not doc.runs.exists()
        self.assertRedirects(self.client.post(url, {**form, "action": "regroup"}), url)
        doc.refresh_from_db()
        assert "ambiguous_boundary" not in doc.issues
        assert doc.links.get().key == "001"
        assert doc.runs.count() == 1
        assert self.client.post(url, {**form, "action": "regroup"}).status_code == 409

    def test_regroup_cancels_unsent_work_and_preserves_order_and_hash(self) -> None:
        self.upload(self.data)
        assert process_one()
        source = Source.objects.get()
        doc = source.documents.get(pages=[1, 2, 3])
        projection = Projection.objects.create(document=doc, revision=doc.revision)
        groups = [[3, 1], [2]] + [[n] for n in range(4, 11)]
        response = self.client.post(
            reverse("review", args=[doc.pk]),
            {
                "action": "regroup",
                "revision": doc.revision,
                "source_revision": source.revision,
                "groups": json.dumps(groups),
                "note": "Correct order",
            },
        )
        assert response.status_code == 302
        projection.refresh_from_db()
        assert projection.state == "Stale"
        source.refresh_from_db()
        assert hashlib.sha256(bytes(source.data)).hexdigest() == source.sha256
        with pymupdf.open(stream=_derived(source.documents.get(pages=[3, 1])), filetype="pdf") as pdf:
            assert pdf.page_count == 2
            assert "source page 3" in pdf[0].get_text()
            assert "source page 1" in pdf[1].get_text()
