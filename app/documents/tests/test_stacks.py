import io
from datetime import timedelta

import numpy
import pymupdf
import segno
import zxingcpp
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from documents import extraction, processing
from documents.management.commands.build_stack import build
from documents.models import Source
from documents.processing import process_one
from documents.stickers import PER_SHEET, stamp


def stack(*pages):
    """pages: (text, sticker) pairs; sticker is None, a number, or "plain"."""
    with pymupdf.open() as pdf:
        for text, sticker in pages:
            page = pdf.new_page()
            page.insert_text((30, 45), text)
            if sticker is not None:
                stamp(page, None if sticker == "plain" else sticker)
        return pdf.tobytes()


PO = "Purchase Order\nPO_NUMBER: 0004\nVENDOR_NAME: A"


class Detection(SimpleTestCase):
    def test_stickers_found_and_foreign_codes_ignored(self):
        with pymupdf.open() as pdf:
            stamp(pdf.new_page(), 7)
            stamp(pdf.new_page())
            buffer = io.BytesIO()
            segno.make("https://example.com/DLAB-DOC:1").save(buffer, kind="png", scale=8)
            pdf.new_page().insert_image(pymupdf.Rect(400, 30, 560, 190), stream=buffer.getvalue())
            pdf.new_page()
            pages = extraction.analyze(pdf.tobytes())
        self.assertEqual([p["qr"] for p in pages], ["DLAB-DOC:0007", "DLAB-DOC", None, None])

    def test_stacks_without_stickers_keep_content_heuristics(self):
        pages = extraction.analyze(stack((PO + "\nPage 1 of 2", None), ("Continued\nPage 2/2", None)))
        self.assertEqual(extraction.propose(pages), [[1, 2]])

    def test_hundred_document_stack_splits_exactly_at_stickers(self):
        data, groups, _ = build(100, seed=4)
        pages = extraction.analyze(data)
        self.assertEqual(extraction.propose(pages, expected=100), groups)
        self.assertFalse(any("ambiguous_boundary" in p["issues"] for p in pages))
        self.assertGreater(len(pages), 100)  # multi-page documents are kept together

    def test_scanned_stack_splits_on_image_only_pages(self):
        data, groups, _ = build(4, seed=1, scan=True)
        pages = extraction.analyze(data)
        self.assertTrue(all("image_only" in p["issues"] for p in pages))
        self.assertEqual(extraction.propose(pages), groups)


class Segmentation(SimpleTestCase):
    def propose(self, *pages, expected=None):
        analysis = extraction.analyze(stack(*pages))
        return extraction.propose(analysis, expected=expected), analysis

    def flagged(self, analysis):
        return {n: p.get("boundary_note") for n, p in enumerate(analysis, 1) if "ambiguous_boundary" in p["issues"]}

    def test_stickers_override_content_heuristics_and_are_confirmed(self):
        # Without stickers these would split three ways and flag the repeated PO.
        groups, analysis = self.propose((PO, 1), (PO, None), ("Ambiguous boundary", None), (PO, 2))
        self.assertEqual(groups, [[1, 2, 3], [4]])
        self.assertEqual(self.flagged(analysis), {})

    def test_missing_first_sticker_flags_only_the_leading_pages(self):
        groups, analysis = self.propose((PO, None), (PO, None), (PO, 1), (PO, 2))
        self.assertEqual(groups, [[1, 2], [3], [4]])
        self.assertEqual(self.flagged(analysis), {1: "No QR sticker on the first page of the stack."})

    def test_number_gap_flags_the_segment_that_may_hold_two_documents(self):
        groups, analysis = self.propose((PO, 1), (PO, 2), (PO, None), (PO, 4), (PO, 5))
        self.assertEqual(groups, [[1], [2, 3], [4], [5]])
        self.assertEqual(self.flagged(analysis), {
            2: "QR stickers jump from 2 to 4: a sticker may be missing or unreadable."})

    def test_duplicate_or_out_of_order_numbers_flag_both_segments(self):
        groups, analysis = self.propose((PO, 1), (PO, 2), (PO, 2))
        self.assertEqual(groups, [[1], [2], [3]])
        self.assertEqual(set(self.flagged(analysis)), {2, 3})

    def test_plain_stickers_skip_numbering_checks(self):
        groups, analysis = self.propose((PO, "plain"), (PO, "plain"), (PO, None))
        self.assertEqual(groups, [[1], [2, 3]])
        self.assertEqual(self.flagged(analysis), {})

    def test_expected_count_mismatch_flags_every_segment(self):
        groups, analysis = self.propose((PO, "plain"), (PO, None), (PO, "plain"), expected=3)
        self.assertEqual(groups, [[1, 2], [3]])
        self.assertEqual(self.flagged(analysis), {
            1: "Expected 3 documents but found 2 QR-marked segments.",
            3: "Expected 3 documents but found 2 QR-marked segments."})

    def test_repeat_proposal_does_not_accumulate_notes(self):
        analysis = extraction.analyze(stack((PO, None), (PO, 1)))
        extraction.propose(analysis)
        extraction.propose(analysis)
        self.assertEqual(analysis[0]["issues"].count("ambiguous_boundary"), 1)


@override_settings(LAB_REPOSITORY_URL="")
class StackIntake(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create_user("stacker")
        self.owner.user_permissions.set(Permission.objects.filter(
            content_type__app_label="documents", codename__in=["view_document", "change_document"]))
        self.client.force_login(self.owner)

    def upload(self, *datas, expected=""):
        files = [SimpleUploadedFile(f"stack-{n}.pdf", data) for n, data in enumerate(datas)]
        return self.client.post(reverse("intake"), {"pdf": files, "expected_documents": expected})

    def test_stack_is_split_auto_confirmed_and_extracted(self):
        data, groups, _ = build(12, seed=2)
        self.assertRedirects(self.upload(data, expected="12"), reverse("intake"))
        self.assertTrue(process_one())
        source = Source.objects.get()
        self.assertEqual((source.state, source.segmented_by, source.expected_documents), ("Processed", "qr", 12))
        docs = list(source.documents.filter(active=True).order_by("group_position"))
        self.assertEqual([d.pages for d in docs], groups)
        self.assertFalse(any("ambiguous_boundary" in d.issues for d in docs))
        self.assertTrue(all(d.runs.exists() for d in docs))
        self.assertContains(self.client.get(reverse("intake")), "12 documents split by QR stickers (expected 12)")

    def test_count_mismatch_blocks_extraction_with_the_reason(self):
        data, _, _ = build(5, seed=3, unstickered={2})
        self.upload(data, expected="5")
        self.assertTrue(process_one())
        docs = Source.objects.get().documents.filter(active=True)
        self.assertEqual(docs.count(), 4)
        self.assertTrue(all("ambiguous_boundary" in d.issues and not d.runs.exists() for d in docs))
        response = self.client.get(reverse("intake"))
        self.assertContains(response, "Ambiguous boundary: Expected 5 documents but found 4 QR-marked segments.")
        self.assertContains(response, "QR stickers jump from 2 to 4")

    def test_content_segmented_sources_are_labelled(self):
        self.upload(stack((PO, None)))
        self.assertTrue(process_one())
        self.assertEqual(Source.objects.get().segmented_by, "content")
        self.assertNotContains(self.client.get(reverse("intake")), "split by QR stickers")

    def test_expected_count_validation(self):
        data = stack((PO, 1))
        self.assertEqual(self.upload(data, data, expected="2").status_code, 400)
        self.assertEqual(self.upload(data, expected="two").status_code, 400)
        self.assertEqual(self.upload(data, expected="0").status_code, 400)
        self.assertFalse(Source.objects.exists())

    @override_settings(LAB_MAX_UPLOAD_MIB=1)
    def test_upload_cap_is_configurable(self):
        self.upload(b"%PDF" + b"0" * (1024 * 1024))
        self.assertContains(self.client.get(reverse("intake")), "Rejected: empty file or over 1 MiB")

    def test_progress_reports_renew_the_lease_for_remaining_work(self):
        self.upload(stack((PO, 1)))
        source = Source.objects.get()
        source.state, source.lease = "Processing", timezone.now() + timedelta(seconds=5)
        source.save()
        processing._report(source, "Reading pages", 0, 1000)
        stored = Source.objects.get().lease
        self.assertEqual(source.lease, stored)
        self.assertGreater(stored, timezone.now() + processing.LEASE + timedelta(minutes=49))

    def test_sticker_sheet_prints_decodable_numbered_labels(self):
        response = self.client.get(reverse("sticker_sheet"), {"start": 41, "count": PER_SHEET + 2})
        self.assertEqual(response["Content-Type"], "application/pdf")
        with pymupdf.open(stream=b"".join(response.streaming_content), filetype="pdf") as pdf:
            self.assertEqual(pdf.page_count, 2)
            pixmap = pdf[0].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
            image = numpy.frombuffer(pixmap.samples, dtype=numpy.uint8).reshape(pixmap.height, pixmap.stride)
            codes = {c.text for c in zxingcpp.read_barcodes(image[:, :pixmap.width])}
        self.assertEqual(codes, {f"DLAB-DOC:{n:04d}" for n in range(41, 41 + PER_SHEET)})
        for bad in ({"start": 0}, {"count": "x"}, {"count": 10**6}):
            self.assertEqual(self.client.get(reverse("sticker_sheet"), bad).status_code, 400)
