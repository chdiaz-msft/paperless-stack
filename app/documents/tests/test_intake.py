import hashlib
import json
from datetime import timedelta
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
from documents.models import Projection, Source, Upload
from documents.processing import process_one
from documents.sync import _derived


def packet(*texts):
    with pymupdf.open() as pdf:
        for text in texts:
            pdf.new_page().insert_text((30, 45), text)
        return pdf.tobytes()


class Boundaries(SimpleTestCase):
    def test_numbered_terms_and_new_transaction_with_same_identifier(self):
        heading = "Purchase Order\nPO_NUMBER: 0004\nVENDOR_NAME: A"
        pages = extraction.analyze(packet(
            heading + "\nPage 1 of 3", "Continued\nPage 2/3",
            "Terms and conditions: continuation of PO 0004.\nPage 3 of 3",
            heading + "\nPage 1 of 1", heading, heading.replace(": A", ": B"),
            "Continuation of PO 0005",
        ))
        self.assertEqual(extraction.propose(pages), [[1, 2, 3], [4], [5], [6], [7]])
        self.assertFalse(any(p["issues"] for p in pages[:-1]))
        self.assertIn("ambiguous_boundary", pages[-1]["issues"])

    def test_page_restart_missing_page_and_conflicting_invoice_evidence(self):
        heading = "Invoice\nDOC_ID: X\nPO_NUMBER: A"
        pages = extraction.analyze(packet(
            heading + "\nPage 1 of 2", heading + "\nPage 1 of 2", heading + "\nPage 2 of 2",
            heading, heading.replace(": A", ": B"), heading + "\nDOC_ID: Y",
        ))
        self.assertEqual(extraction.propose(pages), [[1], [2, 3], [4], [5], [6]])
        self.assertIn("ambiguous_boundary", pages[0]["issues"])
        self.assertIn("ambiguous_boundary", pages[-1]["issues"])

    def test_rotation_and_blank_dispositions(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((20, 30), "Invoice")
            page.set_rotation(90)
            pdf.new_page()
            rotated, blank = extraction.analyze(pdf.tobytes())
        self.assertEqual((rotated["rotation"], rotated["method"]), (90, "embedded"))
        # /Rotate 90 shows the horizontal text sideways; a further 270 shows it upright.
        self.assertEqual(rotated["orientation"], {"angle": 270, "method": "text", "certain": True})
        self.assertEqual(blank["issues"], ["blank"])
        self.assertIsNone(blank["orientation"])


@override_settings(LAB_REPOSITORY_URL="")
class IntakeRecovery(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create_user("intake")
        self.owner.user_permissions.set(Permission.objects.filter(
            content_type__app_label="documents", codename__in=["view_document", "change_document"]))
        self.client.force_login(self.owner)
        self.data = (settings.BASE_DIR.parent / "phase1" / "fixtures" / "supplier-a.pdf").read_bytes()

    def upload(self, *packets):
        files = [SimpleUploadedFile(f"{n}.pdf", data) for n, data in enumerate(packets)]
        self.assertRedirects(self.client.post(reverse("intake"), {"pdf": files}), reverse("intake"))

    def test_preservation_failure_does_not_queue_or_lose_siblings(self):
        original = Source.objects.get_or_create

        def fail_first(**kwargs):
            if kwargs["defaults"]["filename"] == "0.pdf":
                raise DatabaseError("private detail")
            return original(**kwargs)

        with patch.object(Source.objects, "get_or_create", side_effect=fail_first):
            self.upload(b"first", self.data)
        response = self.client.get(reverse("intake"))
        self.assertContains(response, "Failed: original not preserved")
        self.assertNotContains(response, "private detail")
        self.assertIsNone(Upload.objects.get(filename="0.pdf").source_id)
        self.assertEqual(Source.objects.get().filename, "1.pdf")

    def test_worker_drains_mixed_batch_without_reprocessing_duplicates(self):
        with pymupdf.open() as pdf:
            pdf.new_page()
            encrypted = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="test")
        self.upload(b"not a PDF", encrypted, self.data, self.data)
        call_command("worker", once=True)
        response = self.client.get(reverse("intake"))
        for status in ("Unreadable PDF", "Encrypted PDF", "Exact duplicate",
                       "3 unique sources", "8 logical documents"):
            self.assertContains(response, status)
        self.assertEqual(Source.objects.filter(state="Failed").count(), 2)
        self.assertEqual(Source.objects.get(state="Processed").attempts, 1)

    def test_permission_revocation_blocks_work_before_analysis(self):
        self.upload(self.data)
        self.owner.user_permissions.clear()
        with patch.object(extraction, "analyze") as analyze:
            self.assertTrue(process_one())
            analyze.assert_not_called()
        self.assertEqual(Source.objects.get().state, "Failed")

    def test_failed_extraction_rolls_back_then_retry_commits_once(self):
        self.upload(self.data, self.data)
        original = extraction.extract

        def fail_second(pages, numbers, kind):
            if numbers == [4]:
                raise RuntimeError("private detail")
            return original(pages, numbers, kind)

        with patch.object(extraction, "extract", side_effect=fail_second):
            call_command("worker", once=True)
        source = Source.objects.get()
        self.assertEqual(source.state, "Failed")
        self.assertIsNone(source.lease)
        self.assertFalse(source.documents.exists())
        self.assertEqual(source.events.get().action, "Failed")
        response = self.client.get(reverse("intake"))
        self.assertContains(response, "Grouping and extraction failed")
        self.assertNotContains(response, "private detail")
        self.assertNotContains(response, "Received")
        retry = reverse("retry", args=[source.pk])
        self.assertRedirects(self.client.post(retry), reverse("intake"))
        self.assertEqual(self.client.post(retry).status_code, 404)
        with patch.object(extraction, "analyze") as analyze:
            call_command("worker", once=True)
            analyze.assert_not_called()
        source.refresh_from_db()
        self.assertEqual((source.state, source.error, source.attempts), ("Processed", "", 1))
        self.assertEqual(bytes(source.data), self.data)
        self.assertEqual(len(source.analysis), 10)
        self.assertEqual(source.documents.count(), 8)
        self.assertEqual(source.events.get(action="Retry").before["attempts"], 1)
        self.assertEqual(source.events.filter(action="Extracted").count(), 8)
        self.assertContains(self.client.get(reverse("intake")), "8 logical documents")

    def test_late_failure_cannot_overwrite_recovered_attempt(self):
        self.upload(self.data)
        original = extraction.analyze

        def stale(data, on_page=None):
            Source.objects.update(lease=timezone.now() - timedelta(seconds=1))
            with patch.object(extraction, "analyze", original):
                self.assertTrue(process_one())
            raise RuntimeError("stale failure")

        with patch.object(extraction, "analyze", side_effect=stale):
            self.assertTrue(process_one())
        source = Source.objects.get()
        self.assertEqual((source.state, source.attempts), ("Processed", 2))
        self.assertEqual(source.documents.count(), 8)
        self.assertFalse(source.events.filter(action="Failed").exists())

    def test_expired_success_fenced_and_attempts_bounded(self):
        self.upload(self.data)
        start = timezone.now()
        with patch("documents.processing.timezone.now", side_effect=[start, start + timedelta(minutes=11)]):
            self.assertTrue(process_one())
        source = Source.objects.get()
        self.assertFalse(source.documents.exists())
        Source.objects.update(lease=start, attempts=3)
        self.assertTrue(process_one())
        source.refresh_from_db()
        self.assertEqual(source.state, "Failed")
        self.assertIsNone(source.lease)
        self.assertFalse(process_one())

    def test_ambiguous_requires_grouping_confirmation_before_extraction(self):
        heading = "Invoice\nDOC_ID: X\nPO_NUMBER: 001"
        self.upload(packet(heading, heading))
        self.assertTrue(process_one())
        source = Source.objects.get()
        doc = source.documents.get(pages=[2])
        self.assertIn("ambiguous_boundary", doc.issues)
        self.assertFalse(doc.runs.exists())
        self.assertFalse(doc.links.exists())
        self.assertContains(self.client.get(reverse("intake")), "Ambiguous boundary")
        url = reverse("review", args=[doc.pk])
        form = {"revision": doc.revision, "source_revision": source.revision,
                "note": "Checked originals", "groups": json.dumps([[1], [2]])}
        self.client.post(url, {**form, "action": "rerun"})
        self.assertFalse(doc.runs.exists())
        self.assertRedirects(self.client.post(url, {**form, "action": "regroup"}), url)
        doc.refresh_from_db()
        self.assertNotIn("ambiguous_boundary", doc.issues)
        self.assertEqual(doc.links.get().key, "001")
        self.assertEqual(doc.runs.count(), 1)
        self.assertEqual(self.client.post(url, {**form, "action": "regroup"}).status_code, 409)

    def test_regroup_cancels_unsent_work_and_preserves_order_and_hash(self):
        self.upload(self.data)
        self.assertTrue(process_one())
        source = Source.objects.get()
        doc = source.documents.get(pages=[1, 2, 3])
        projection = Projection.objects.create(document=doc, revision=doc.revision)
        groups = [[3, 1], [2]] + [[n] for n in range(4, 11)]
        response = self.client.post(reverse("review", args=[doc.pk]), {
            "action": "regroup", "revision": doc.revision, "source_revision": source.revision,
            "groups": json.dumps(groups), "note": "Correct order"})
        self.assertEqual(response.status_code, 302)
        projection.refresh_from_db()
        self.assertEqual(projection.state, "Stale")
        source.refresh_from_db()
        self.assertEqual(hashlib.sha256(bytes(source.data)).hexdigest(), source.sha256)
        with pymupdf.open(stream=_derived(source.documents.get(pages=[3, 1])), filetype="pdf") as pdf:
            self.assertEqual(pdf.page_count, 2)
            self.assertIn("source page 3", pdf[0].get_text())
            self.assertIn("source page 1", pdf[1].get_text())


@override_settings(LAB_REPOSITORY_URL="")
class LiveProgress(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create_user("progress")
        self.owner.user_permissions.set(Permission.objects.filter(
            content_type__app_label="documents", codename__in=["view_document", "change_document"]))
        self.client.force_login(self.owner)
        self.data = (settings.BASE_DIR.parent / "phase1" / "fixtures" / "supplier-a.pdf").read_bytes()
        files = [SimpleUploadedFile("a.pdf", self.data)]
        self.client.post(reverse("intake"), {"pdf": files})
        self.source = Source.objects.get()

    def status(self, *ids):
        return self.client.get(reverse("intake_status"), {"id": [str(i) for i in ids]})

    def test_worker_reports_page_and_extraction_progress(self):
        from documents import processing
        seen = []
        original = processing._report

        def record(job, stage, done, total):
            original(job, stage, done, total)
            seen.append(Source.objects.get(pk=job.pk).progress)

        with patch.object(processing, "_report", side_effect=record):
            self.assertTrue(process_one())
        pages = [p for p in seen if p["stage"] == "Reading pages"]
        self.assertEqual([p["done"] for p in pages], list(range(1, 11)))
        self.assertTrue(all(p["total"] == 10 for p in pages))
        self.assertEqual(seen[-1], {"stage": "Extracting documents", "done": 0, "total": 8})
        self.assertEqual(self.status(self.source.pk).json()["sources"][str(self.source.pk)]["state"], "Processed")

    def test_lost_lease_cannot_write_progress(self):
        from documents import processing
        self.source.state, self.source.lease = "Processing", timezone.now() + timedelta(minutes=10)
        self.source.save()
        stale = Source.objects.get(pk=self.source.pk)
        stale.lease = timezone.now() - timedelta(minutes=1)
        processing._report(stale, "Reading pages", 1, 10)
        self.assertEqual(Source.objects.get().progress, {})

    def test_status_is_scoped_to_own_batches_and_validates_ids(self):
        body = self.status(self.source.pk).json()["sources"]
        self.assertEqual(body[str(self.source.pk)], {"state": "Received", "progress": {}, "error": ""})
        self.assertEqual(self.status("not-a-uuid").status_code, 400)
        other = User.objects.create_user("other")
        other.user_permissions.set(Permission.objects.filter(
            content_type__app_label="documents", codename="view_document"))
        self.client.force_login(other)
        self.assertEqual(self.status(self.source.pk).json(), {"sources": {}})
        self.client.force_login(User.objects.create_user("nobody"))
        self.assertEqual(self.status(self.source.pk).status_code, 403)

    def test_intake_page_renders_live_progress_markup(self):
        response = self.client.get(reverse("intake"))
        self.assertContains(response, f'data-source="{self.source.pk}" data-state="Received"')
        self.assertContains(response, reverse("intake_status"))
        self.assertContains(response, "intake.js")
        self.assertNotContains(response, "Refresh to see worker progress")
