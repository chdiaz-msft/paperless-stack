import hashlib
import json
from unittest.mock import Mock, patch

import pymupdf
import pytest
from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from documents.management.commands.suggest_synthetic import model_result
from documents.models import Document, Projection, Source, Upload
from documents.processing import process_one, snapshot
from documents.tests._types import ClientResponse

FIXTURES = settings.BASE_DIR.parent / "phase1" / "fixtures"


@override_settings(LAB_REPOSITORY_URL="")
class Workflow(TestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user("operator")
        self.owner.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="documents", codename__in=["view_document", "change_document"]
            )
        )
        self.client.force_login(self.owner)
        self.data = (FIXTURES / "supplier-a.pdf").read_bytes()
        self.upload(self.data)
        assert process_one()
        self.source = Source.objects.get()
        self.order = self.source.documents.get(pages=[1, 2, 3])

    def upload(self, *packets: bytes) -> None:
        files = [SimpleUploadedFile(f"{i}.pdf", data, "application/pdf") for i, data in enumerate(packets)]
        self.assertRedirects(self.client.post("/intake/", {"pdf": files}), "/intake/")

    def edit(self, doc: Document, action: str, **kwargs: str) -> ClientResponse:
        form = {
            "revision": doc.revision,
            "source_revision": doc.source.revision,
            "action": action,
            "doc_type": doc.doc_type,
            "headers": json.dumps(doc.headers),
            "rows": json.dumps(snapshot(doc)["rows"]),
        }
        return self.client.post(reverse("review", args=[doc.pk]), {**form, **kwargs})

    def test_reupload_failure_retry_and_hash_preservation(self) -> None:
        self.upload(
            self.data,
            b"not a pdf",
            (FIXTURES / "pick-original.pdf").read_bytes(),
            (FIXTURES / "pick-annotated.pdf").read_bytes(),
        )
        while process_one():
            pass
        assert Source.objects.count() == 4
        assert Upload.objects.filter(outcome="Exact duplicate").count() == 1
        assert Document.objects.count() == 10
        failed = Source.objects.get(state="Failed")
        self.assertContains(self.client.get("/intake/"), "Unreadable PDF")
        self.client.post(reverse("retry", args=[failed.pk]))
        assert process_one()
        assert Source.objects.get(pk=failed.pk).state == "Failed"
        assert Document.objects.count() == 10
        response = self.client.get(reverse("original", args=[self.source.pk]))
        assert response.getvalue() == self.data

    def test_static_urls_change_when_their_content_changes(self) -> None:
        script = (settings.BASE_DIR / "documents" / "static" / "review.js").read_bytes()
        fingerprint = hashlib.sha256(script).hexdigest()[:12]
        page = self.client.get(reverse("review", args=[self.order.pk]))
        self.assertContains(page, f'src="/static/review.js?v={fingerprint}"')
        self.assertContains(page, 'href="/static/base.css?v=')

    def test_review_regions_locate_values_on_source_pages(self) -> None:
        review = self.client.get(reverse("review", args=[self.order.pk]), headers={"accept": "application/json"}).json()
        regions = self.client.get(review["regions_url"]).json()
        assert regions["headers"]["PO_NUMBER"]["000123-A"]["page"] == 1
        assert set(regions["rows"]) == {row["id"] for row in review["rows"]}
        assert regions["orientation"] == {}
        assert review["orientation"] == {}
        self.client.force_login(User.objects.create_user("stranger"))
        assert self.client.get(review["regions_url"]).status_code == 404

    def test_review_opens_a_sideways_scan_upright(self) -> None:
        self.upload((FIXTURES / "supplier-b.pdf").read_bytes())
        assert process_one()
        source = Source.objects.exclude(pk=self.source.pk).get()
        if source.analysis[2]["method"] != "offline_ocr":
            self.skipTest("Optional English Windows OCR not installed")
        invoice = source.documents.get(pages=[2, 3])
        review = self.client.get(reverse("review", args=[invoice.pk]), headers={"accept": "application/json"}).json()
        # Recorded at intake, so the viewer turns the page before any OCR at review time.
        assert review["orientation"] == {"3": 270}

    def test_review_rerun_stale_edits_and_link_replacement(self) -> None:
        doc = self.order
        rows = snapshot(doc)["rows"]
        rows[0]["UNIT_PRICE"] = "2.0000"
        self.edit(doc, "save", rows=json.dumps(rows), headers=json.dumps(dict(doc.headers, PO_NUMBER=["00001-X"])))
        assert self.edit(doc, "approve").status_code == 409
        doc.refresh_from_db()
        assert snapshot(doc)["rows"] == rows
        assert list(doc.links.values_list("key", flat=True)) == ["00001-X"]
        assert "verify amount" in doc.issues[0]
        self.edit(doc, "rerun", doc_type="Invoice")
        doc.refresh_from_db()
        assert doc.candidate is not None
        assert doc.candidate["doc_type"] == "Invoice"
        assert doc.doc_type == "Purchase Order"
        assert snapshot(doc)["rows"] == rows
        self.edit(doc, "discard")
        doc.refresh_from_db()
        self.edit(doc, "approve", note="Checked against original")
        doc.refresh_from_db()
        assert doc.state == "Needs review"
        rows[0]["UNIT_PRICE"] = "1.234500"
        self.edit(doc, "approve", rows=json.dumps(rows), note="Corrected against original")
        doc.refresh_from_db()
        assert doc.state == "Indexed"
        saved = doc.event_set.get(action="save").before
        assert saved is not None
        assert saved["rows"][0]["UNIT_PRICE"] == "1.2345"
        assert doc.runs.count() == 2

    def test_no_waiver_for_empty_rows_or_missing_fields(self) -> None:
        self.edit(self.order, "approve", rows="[]", note="No detail")
        self.edit(self.order, "approve", headers="{}", note="Unable to read")
        self.order.refresh_from_db()
        assert self.order.revision == 1
        assert self.order.state == "Needs review"
        assert self.order.lines.count() == 2

    def test_rerun_requires_explicit_row_correspondence(self) -> None:
        doc = self.order
        first = str(doc.lines.all()[0].pk)
        self.edit(doc, "rerun")
        doc.refresh_from_db()
        self.edit(doc, "accept", correspondence=json.dumps([first, first]))
        doc.refresh_from_db()
        assert doc.candidate is not None
        self.edit(doc, "accept", correspondence=json.dumps([first, None]))
        doc.refresh_from_db()
        assert doc.candidate is not None
        self.edit(
            doc,
            "accept",
            correspondence=json.dumps([first, None]),
            deleted=json.dumps([str(doc.lines.all().reverse()[0].pk)]),
        )
        doc.refresh_from_db()
        assert doc.candidate is None
        assert str(doc.lines.all()[0].pk) == first
        assert "id" not in doc.runs.latest("created_at").result["rows"][0]

    def test_regroup_requires_complete_coverage_and_retires_superseded_links(self) -> None:
        rest = [[i] for i in range(4, 11)]
        self.edit(self.order, "regroup", groups=json.dumps([[1, 1, 3], *rest]), note="Bad")
        assert self.source.documents.count() == 8
        self.edit(self.order, "regroup", groups=json.dumps([[2, 1], [3], *rest]), note="Split")
        self.order.refresh_from_db()
        assert not self.order.active
        assert self.source.documents.filter(active=True).count() == 9
        assert self.client.get(reverse("review", args=[self.order.pk])).status_code == 404
        self.assertNotContains(self.client.get("/"), str(self.order.pk))
        assert self.source.documents.get(pages=[2, 1]).lines.all()[0].page == 2
        conflict = self.client.post(
            reverse("review", args=[self.order.pk]), {"action": "save"}, headers={"accept": "application/json"}
        )
        assert conflict.status_code == 409
        latest = self.client.get(conflict.json()["url"], headers={"accept": "application/json"}).json()
        assert latest["pages"] == [2, 1]
        assert latest["retired"][0]["id"] == str(self.order.pk)
        assert latest["history"][0]["note"] == "Split"
        response = self.client.get(conflict.json()["url"], {"pdf": "group"})
        with pymupdf.open(stream=response.getvalue(), filetype="pdf") as pdf:
            assert pdf.page_count == 2
            assert "source page 2" in pdf[0].get_text()
            assert "source page 1" in pdf[1].get_text()

    def test_projection_retry_preserves_approval_and_never_repeats_uncertain_upload(self) -> None:
        doc = self.order
        with self.settings(LAB_REPOSITORY_URL="http://127.0.0.1:58081", LAB_MAPPING={"operators": {"operator": 1}}):
            self.edit(doc, "approve", note="Reviewed original")
        doc.refresh_from_db()
        job = Projection.objects.get(document=doc)
        job.state, job.error, job.attempts = "Failed", "upload_uncertain", 1
        job.save()
        doc.sync_state = "Failed"
        doc.save()
        url = reverse("review", args=[doc.pk])
        form = {"action": "retry_sync", "revision": doc.revision, "source_revision": doc.source.revision}
        self.assertNotContains(self.client.get(url), "Retry repository sync")
        assert self.client.post(url, form, headers={"accept": "application/json"}).status_code == 400
        job.error, job.task_id = "timeout", "existing-task"
        job.save()
        self.assertContains(self.client.get(url), "Retry repository sync")
        approved = snapshot(doc)
        response = self.client.post(url, form, headers={"accept": "application/json"}).json()
        assert response["history"][0]["before"]["error"] == "timeout"
        assert response["sync_state"] == "Pending"
        assert self.client.post(url, form, headers={"accept": "application/json"}).status_code == 409
        doc.refresh_from_db()
        job.refresh_from_db()
        assert snapshot(doc) == approved
        assert (job.revision, job.state, job.task_id) == (doc.revision, "Pending", "existing-task")
        assert Projection.objects.count() == 1

    def test_source_permissions_apply_to_pdf_history_and_edits(self) -> None:
        viewer = User.objects.create_user("viewer")
        viewer.user_permissions.add(
            Permission.objects.get(content_type__app_label="documents", codename="view_document")
        )
        self.client.force_login(viewer)
        for name, obj in [("original", self.source), ("review", self.order)]:
            assert self.client.get(reverse(name, args=[obj.pk])).status_code == 404
        self.source.viewers.add(viewer)
        self.assertContains(self.client.get(reverse("review", args=[self.order.pk])), "Read only")
        assert self.edit(self.order, "approve").status_code == 403
        assert self.client.post("/intake/").status_code == 403

    @patch("documents.management.commands.suggest_synthetic.requests.post")
    def test_model_does_not_accept_modified_or_unknown_pdf(self, post: Mock) -> None:
        with pytest.raises(CommandError):
            model_result(self.data + b"changes", [1])
        post.assert_not_called()
