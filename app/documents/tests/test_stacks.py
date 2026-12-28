import io
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy
import pymupdf
import segno
import zxingcpp
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db.models import Count
from django.http import FileResponse
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from documents import extraction, processing
from documents.management.commands.build_stack import build
from documents.models import Batch, Document, Source
from documents.processing import process_one
from documents.stickers import PER_SHEET, stamp
from documents.tests._types import ClientResponse

StackPage = tuple[str, int | Literal["plain"] | None]


def worn_sticker(page: pymupdf.Page, number: int, *, shear: float = 0, scratch: float = 0, cover: float = 0) -> None:
    """Scan a standard 0.8-inch sticker at 200 dpi. Damage sizes are fractions of its width."""
    size = 0.8 * 72
    with pymupdf.open() as label:
        sticker = label.new_page(width=size, height=size)
        stamp(sticker, number, margin=0)
        if scratch:
            sticker.draw_line((0, size * 0.4), (size, size * 0.6), color=(1,), width=size * scratch)
        if cover:
            low, high = size * (1 - cover) / 2, size * (1 + cover) / 2
            sticker.draw_rect((low, low, high, high), color=None, fill=(0,))
        scale = 200 / 72
        matrix = pymupdf.Matrix(scale, 0, shear * scale, scale, 0, 0)
        pix = sticker.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY)
        right = page.rect.width - 25
        box = pymupdf.Rect(right - pix.width / scale, 25, right, 25 + pix.height / scale)
        page.insert_image(box, stream=pix.tobytes("jpeg", jpg_quality=80))


def stack(*pages: StackPage) -> bytes:
    """pages: (text, sticker) pairs; sticker is None, a number, or "plain"."""
    with pymupdf.open() as pdf:
        for text, sticker in pages:
            page = pdf.new_page()
            page.insert_text((30, 45), text)
            if sticker is not None:
                stamp(page, None if sticker == "plain" else sticker)
        data: bytes = pdf.tobytes()
        return data


PO = "Purchase Order\nPO_NUMBER: 0004\nVENDOR_NAME: A"


class Detection(SimpleTestCase):
    def test_worn_stickers_recover_exact_numbers_from_image_only_pages(self) -> None:
        with pymupdf.open() as pdf:
            for number in range(1, 21):
                page = pdf.new_page(width=180, height=140)
                worn_sticker(page, number, shear=(-1) ** number * 0.25, scratch=0.025, cover=0.15)
            pages = extraction.analyze(pdf.tobytes())
        assert [page["qr"] for page in pages] == [f"DLAB-DOC:{n:04d}" for n in range(1, 21)]
        assert extraction.propose(pages) == [[n] for n in range(1, 21)]
        assert not any("ambiguous_boundary" in page["issues"] for page in pages)

    def test_stickers_found_and_foreign_codes_ignored(self) -> None:
        with pymupdf.open() as pdf:
            stamp(pdf.new_page(), 7)
            stamp(pdf.new_page())
            buffer = io.BytesIO()
            segno.make("https://example.com/DLAB-DOC:1").save(buffer, kind="png", scale=8)
            pdf.new_page().insert_image(pymupdf.Rect(400, 30, 560, 190), stream=buffer.getvalue())
            pdf.new_page()
            pages = extraction.analyze(pdf.tobytes())
        assert [p["qr"] for p in pages] == ["DLAB-DOC:0007", "DLAB-DOC", None, None]

    def test_stacks_without_stickers_keep_content_heuristics(self) -> None:
        pages = extraction.analyze(stack((PO + "\nPage 1 of 2", None), ("Continued\nPage 2/2", None)))
        assert extraction.propose(pages) == [[1, 2]]

    def test_hundred_document_stack_splits_exactly_at_stickers(self) -> None:
        data, groups, _ = build(100, seed=4)
        pages = extraction.analyze(data)
        assert extraction.propose(pages, expected=100) == groups
        assert not any("ambiguous_boundary" in p["issues"] for p in pages)
        assert len(pages) > 100  # multi-page documents are kept together

    def test_scanned_stack_splits_on_image_only_pages(self) -> None:
        data, groups, _ = build(4, seed=1, scan=True)
        pages = extraction.analyze(data)
        assert all("image_only" in p["issues"] for p in pages)
        assert extraction.propose(pages) == groups


class Segmentation(SimpleTestCase):
    def propose(self, *pages: StackPage, expected: int | None = None) -> tuple[list[list[int]], list[extraction.Page]]:
        analysis = extraction.analyze(stack(*pages))
        return extraction.propose(analysis, expected=expected), analysis

    def flagged(self, analysis: list[extraction.Page]) -> dict[int, str | None]:
        return {n: p.get("boundary_note") for n, p in enumerate(analysis, 1) if "ambiguous_boundary" in p["issues"]}

    def test_stickers_override_content_heuristics_and_are_confirmed(self) -> None:
        # Without stickers these would split three ways and flag the repeated PO.
        groups, analysis = self.propose((PO, 1), (PO, None), ("Ambiguous boundary", None), (PO, 2))
        assert groups == [[1, 2, 3], [4]]
        assert self.flagged(analysis) == {}

    def test_missing_first_sticker_flags_only_the_leading_pages(self) -> None:
        groups, analysis = self.propose((PO, None), (PO, None), (PO, 1), (PO, 2))
        assert groups == [[1, 2], [3], [4]]
        assert self.flagged(analysis) == {1: "No QR sticker on the first page of the stack."}

    def test_number_gap_flags_the_segment_that_may_hold_two_documents(self) -> None:
        groups, analysis = self.propose((PO, 1), (PO, 2), (PO, None), (PO, 4), (PO, 5))
        assert groups == [[1], [2, 3], [4], [5]]
        assert self.flagged(analysis) == {2: "QR stickers jump from 2 to 4: a sticker may be missing or unreadable."}

    def test_duplicate_or_out_of_order_numbers_flag_both_segments(self) -> None:
        groups, analysis = self.propose((PO, 1), (PO, 2), (PO, 2))
        assert groups == [[1], [2], [3]]
        assert set(self.flagged(analysis)) == {2, 3}

    def test_plain_stickers_skip_numbering_checks(self) -> None:
        groups, analysis = self.propose((PO, "plain"), (PO, "plain"), (PO, None))
        assert groups == [[1], [2, 3]]
        assert self.flagged(analysis) == {}

    def test_expected_count_mismatch_flags_every_segment(self) -> None:
        groups, analysis = self.propose((PO, "plain"), (PO, None), (PO, "plain"), expected=3)
        assert groups == [[1, 2], [3]]
        assert self.flagged(analysis) == {
            1: "Expected 3 documents but found 2 QR-marked segments.",
            3: "Expected 3 documents but found 2 QR-marked segments.",
        }

    def test_repeat_proposal_does_not_accumulate_notes(self) -> None:
        analysis = extraction.analyze(stack((PO, None), (PO, 1)))
        extraction.propose(analysis)
        extraction.propose(analysis)
        assert analysis[0]["issues"].count("ambiguous_boundary") == 1


@override_settings(LAB_REPOSITORY_URL="")
class StackIntake(TransactionTestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user("stacker")
        self.owner.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="documents", codename__in=["view_document", "change_document"]
            )
        )
        self.client.force_login(self.owner)

    def upload(self, *datas: bytes, expected: str = "") -> ClientResponse:
        files = [SimpleUploadedFile(f"stack-{n}.pdf", data) for n, data in enumerate(datas)]
        return self.client.post(reverse("intake"), {"pdf": files, "expected_documents": expected})

    def test_stack_is_split_auto_confirmed_and_extracted(self) -> None:
        data, groups, _ = build(12, seed=2)
        self.check_groups(data, groups)

    def test_count_mismatch_blocks_extraction_when_every_sticker_is_unreadable(self) -> None:
        with pymupdf.open() as pdf:
            worn_sticker(pdf.new_page(), 1, cover=0.55)
            pdf.new_page().insert_text((30, 45), "Additional details")
            worn_sticker(pdf.new_page(), 2, cover=0.55)
            self.assertRedirects(self.upload(pdf.tobytes(), expected="2"), reverse("intake"))
        assert process_one()
        source = Source.objects.get()
        assert (source.state, source.segmented_by) == ("Processed", "content")
        assert source.documents.count() == 3
        assert not source.documents.filter(runs__isnull=False).exists()
        self.assertContains(
            self.client.get(reverse("intake")), "Expected 2 documents but found 3 content-based groups.", count=3
        )

    def test_obscured_sticker_holds_only_the_merged_group_for_review(self) -> None:
        data, groups, _ = build(5, seed=2, unstickered=range(5))
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            for number, group in enumerate(groups, 1):
                worn_sticker(pdf[group[0] - 1], number, shear=0.2, scratch=0.01, cover=0.55 if number == 3 else 0.1)
            self.assertRedirects(self.upload(pdf.tobytes()), reverse("intake"))
        assert process_one()
        source = Source.objects.get()
        docs = source.documents.filter(active=True).order_by("group_position").annotate(run_count=Count("runs"))
        assert list(docs.values_list("pages", "run_count")) == [
            (groups[0], 1),
            (groups[1] + groups[2], 0),
            (groups[3], 1),
            (groups[4], 1),
        ]
        self.assertContains(self.client.get(reverse("intake")), "QR stickers jump from 2 to 4", count=1)

    def test_full_batch_preserves_every_group_and_reupload_does_not_repeat_work(self) -> None:
        stacks = [build(10, seed=seed) for seed in range(25)]
        files = [data for data, _, _ in stacks]
        self.assertRedirects(self.upload(*files), reverse("intake"))
        assert Batch.objects.get().uploads.count() == 25
        call_command("worker", once=True)
        sources = Source.objects.filter(state="Processed", segmented_by="qr", attempts=1)
        assert sources.count() == 25
        docs = Document.objects.filter(active=True).annotate(run_count=Count("runs"))
        actual = docs.values_list("source__filename", "group_position", "pages", "run_count")
        expected = [
            (f"stack-{index}.pdf", position, pages, 1)
            for index, (_, groups, _) in enumerate(stacks)
            for position, pages in enumerate(groups)
        ]
        assert sorted(actual) == sorted(expected)
        self.assertContains(self.client.get(reverse("intake")), "250 logical documents")

        self.assertRedirects(self.upload(*files), reverse("intake"))
        assert not process_one()
        self.assertContains(self.client.get(reverse("intake")), "Exact duplicate", count=25)

    def test_too_many_files_rejects_entire_batch(self) -> None:
        data = stack((PO, 1))
        response = self.upload(*([data] * 26))
        self.assertContains(response, "Choose 1 to 25 PDFs.", status_code=400)
        assert not Batch.objects.exists()
        assert not Source.objects.exists()

    def test_missing_final_sticker_blocks_extraction_even_without_number_gap(self) -> None:
        data, groups, _ = build(50, seed=7, unstickered={49})
        self.assertRedirects(self.upload(data, expected="50"), reverse("intake"))
        assert process_one()
        docs = Source.objects.get().documents.filter(active=True).order_by("group_position")
        assert list(docs.values_list("pages", flat=True)) == [*groups[:-2], groups[-2] + groups[-1]]
        assert not docs.filter(runs__isnull=False).exists()
        self.assertContains(self.client.get(reverse("intake")), "Expected 50 documents but found 49", count=49)

    def test_scanned_upload_matches_generated_answer_key(self) -> None:
        with TemporaryDirectory() as folder:
            pdf = Path(folder) / "stack.pdf"
            call_command("build_stack", str(pdf), "--documents", "12", "--seed", "2", "--scan")
            key = json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))
            groups = [entry["pages"] for entry in key["documents"]]
            self.check_groups(pdf.read_bytes(), groups)

    def check_groups(self, data: bytes, groups: list[list[int]]) -> None:
        self.assertRedirects(self.upload(data, expected="12"), reverse("intake"))
        assert process_one()
        source = Source.objects.get()
        assert (source.state, source.segmented_by, source.expected_documents) == ("Processed", "qr", 12)
        docs = list(source.documents.filter(active=True).order_by("group_position"))
        assert [d.pages for d in docs] == groups
        assert not any("ambiguous_boundary" in d.issues for d in docs)
        assert all(d.runs.exists() for d in docs)
        self.assertContains(self.client.get(reverse("intake")), "12 documents split by QR stickers (expected 12)")

    def test_count_mismatch_blocks_extraction_with_the_reason(self) -> None:
        data, _, _ = build(5, seed=3, unstickered={2})
        self.upload(data, expected="5")
        assert process_one()
        docs = Source.objects.get().documents.filter(active=True)
        assert docs.count() == 4
        assert all("ambiguous_boundary" in d.issues and not d.runs.exists() for d in docs)
        response = self.client.get(reverse("intake"))
        self.assertContains(response, "Ambiguous boundary: Expected 5 documents but found 4 QR-marked segments.")
        self.assertContains(response, "QR stickers jump from 2 to 4")

    def test_content_segmented_sources_are_labelled(self) -> None:
        self.upload(stack((PO, None)))
        assert process_one()
        assert Source.objects.get().segmented_by == "content"
        self.assertNotContains(self.client.get(reverse("intake")), "split by QR stickers")

    def test_expected_count_validation(self) -> None:
        data = stack((PO, 1))
        assert self.upload(data, data, expected="2").status_code == 400
        assert self.upload(data, expected="two").status_code == 400
        assert self.upload(data, expected="0").status_code == 400
        assert not Source.objects.exists()

    @override_settings(LAB_MAX_UPLOAD_MIB=1)
    def test_upload_cap_is_configurable(self) -> None:
        self.upload(b"%PDF" + b"0" * (1024 * 1024))
        self.assertContains(self.client.get(reverse("intake")), "Rejected: empty file or over 1 MiB")

    def test_progress_reports_renew_the_lease_for_remaining_work(self) -> None:
        self.upload(stack((PO, 1)))
        source = Source.objects.get()
        source.state, source.lease = "Processing", timezone.now() + timedelta(seconds=5)
        source.save()
        processing._report(source, "Reading pages", 0, 1000)
        stored = Source.objects.get().lease
        assert source.lease == stored
        assert stored > timezone.now() + processing.LEASE + timedelta(minutes=49)

    def test_sticker_sheet_prints_decodable_numbered_labels(self) -> None:
        response = self.client.get(reverse("sticker_sheet"), {"start": 41, "count": PER_SHEET + 2})
        assert response["Content-Type"] == "application/pdf"
        assert isinstance(response, FileResponse)
        with pymupdf.open(stream=b"".join(response.streaming_content), filetype="pdf") as pdf:
            assert pdf.page_count == 2
            pixmap = pdf[0].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
            image = numpy.frombuffer(pixmap.samples, dtype=numpy.uint8).reshape(pixmap.height, pixmap.stride)
            codes = {c.text for c in zxingcpp.read_barcodes(image[:, : pixmap.width])}
        assert codes == {f"DLAB-DOC:{n:04d}" for n in range(41, 41 + PER_SHEET)}
        for bad in ({"start": 0}, {"count": "x"}, {"count": 10**6}):
            assert self.client.get(reverse("sticker_sheet"), bad).status_code == 400
