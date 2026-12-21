import json
from unittest.mock import patch

import pymupdf
from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from documents.management.commands.suggest_synthetic import model_result
from documents.models import Document, Projection, Source, Upload
from documents.processing import process_one, snapshot

FIXTURES = settings.BASE_DIR.parent / "phase1" / "fixtures"


@override_settings(LAB_REPOSITORY_URL="")
class Workflow(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("operator")
        self.owner.user_permissions.set(Permission.objects.filter(
            content_type__app_label="documents", codename__in=["view_document", "change_document"]))
        self.client.force_login(self.owner)
        self.data = (FIXTURES / "supplier-a.pdf").read_bytes()
        self.upload(self.data)
        self.assertTrue(process_one())
        self.source = Source.objects.get()
        self.order = self.source.documents.get(pages=[1, 2, 3])

    def upload(self, *packets):
        files = [SimpleUploadedFile(f"{i}.pdf", data, "application/pdf") for i, data in enumerate(packets)]
        self.assertRedirects(self.client.post("/intake/", {"pdf": files}), "/intake/")

    def edit(self, doc, action, **kwargs):
        form = {"revision": doc.revision, "source_revision": doc.source.revision, "action": action,
                "doc_type": doc.doc_type, "headers": json.dumps(doc.headers),
                "rows": json.dumps(snapshot(doc)["rows"])}
        return self.client.post(reverse("review", args=[doc.pk]), {**form, **kwargs})

    def test_reupload_failure_retry_and_hash_preservation(self):
        self.upload(self.data, b"not a pdf", (FIXTURES / "pick-original.pdf").read_bytes(),
                    (FIXTURES / "pick-annotated.pdf").read_bytes())
        while process_one():
            pass
        self.assertEqual(Source.objects.count(), 4)
        self.assertEqual(Upload.objects.filter(outcome="Exact duplicate").count(), 1)
        self.assertEqual(Document.objects.count(), 10)
        failed = Source.objects.get(state="Failed")
        self.assertContains(self.client.get("/intake/"), "Unreadable PDF")
        self.client.post(reverse("retry", args=[failed.pk]))
        self.assertTrue(process_one())
        self.assertEqual(Source.objects.get(pk=failed.pk).state, "Failed")
        self.assertEqual(Document.objects.count(), 10)
        response = self.client.get(reverse("original", args=[self.source.pk]))
        self.assertEqual(b"".join(response.streaming_content), self.data)

    def test_static_urls_change_when_their_content_changes(self):
        import hashlib
        script = (settings.BASE_DIR / "documents" / "static" / "review.js").read_bytes()
        fingerprint = hashlib.sha256(script).hexdigest()[:12]
        page = self.client.get(reverse("review", args=[self.order.pk]))
        self.assertContains(page, f'src="/static/review.js?v={fingerprint}"')
        self.assertContains(page, 'href="/static/base.css?v=')

    def test_review_regions_locate_values_on_source_pages(self):
        review = self.client.get(reverse("review", args=[self.order.pk]), HTTP_ACCEPT="application/json").json()
        regions = self.client.get(review["regions_url"]).json()
        self.assertEqual(regions["headers"]["PO_NUMBER"]["000123-A"]["page"], 1)
        self.assertEqual(set(regions["rows"]), {row["id"] for row in review["rows"]})
        self.assertEqual(regions["orientation"], {})
        self.assertEqual(review["orientation"], {})
        self.client.force_login(User.objects.create_user("stranger"))
        self.assertEqual(self.client.get(review["regions_url"]).status_code, 404)

    def test_review_opens_a_sideways_scan_upright(self):
        self.upload((FIXTURES / "supplier-b.pdf").read_bytes())
        self.assertTrue(process_one())
        source = Source.objects.exclude(pk=self.source.pk).get()
        if source.analysis[2]["method"] != "offline_ocr":
            self.skipTest("Optional English Windows OCR not installed")
        invoice = source.documents.get(pages=[2, 3])
        review = self.client.get(reverse("review", args=[invoice.pk]), HTTP_ACCEPT="application/json").json()
        # Recorded at intake, so the viewer turns the page before any OCR at review time.
        self.assertEqual(review["orientation"], {"3": 270})

    def test_review_rerun_stale_edits_and_link_replacement(self):
        doc = self.order
        rows = snapshot(doc)["rows"]
        rows[0]["UNIT_PRICE"] = "2.0000"
        self.edit(doc, "save", rows=json.dumps(rows),
                  headers=json.dumps(dict(doc.headers, PO_NUMBER=["00001-X"])))
        self.assertEqual(self.edit(doc, "approve").status_code, 409)
        doc.refresh_from_db()
        self.assertEqual(snapshot(doc)["rows"], rows)
        self.assertEqual(list(doc.links.values_list("key", flat=True)), ["00001-X"])
        self.assertIn("verify amount", doc.issues[0])
        self.edit(doc, "rerun", doc_type="Invoice")
        doc.refresh_from_db()
        self.assertEqual(doc.candidate["doc_type"], "Invoice")
        self.assertEqual(doc.doc_type, "Purchase Order")
        self.assertEqual(snapshot(doc)["rows"], rows)
        self.edit(doc, "discard")
        doc.refresh_from_db()
        self.edit(doc, "approve", note="Checked against original")
        doc.refresh_from_db()
        self.assertEqual(doc.state, "Needs review")
        rows[0]["UNIT_PRICE"] = "1.234500"
        self.edit(doc, "approve", rows=json.dumps(rows), note="Corrected against original")
        doc.refresh_from_db()
        self.assertEqual(doc.state, "Indexed")
        self.assertEqual(doc.event_set.get(action="save").before["rows"][0]["UNIT_PRICE"], "1.2345")
        self.assertEqual(doc.runs.count(), 2)

    def test_no_waiver_for_empty_rows_or_missing_fields(self):
        self.edit(self.order, "approve", rows="[]", note="No detail")
        self.edit(self.order, "approve", headers="{}", note="Unable to read")
        self.order.refresh_from_db()
        self.assertEqual(self.order.revision, 1)
        self.assertEqual(self.order.state, "Needs review")
        self.assertEqual(self.order.lines.count(), 2)

    def test_rerun_requires_explicit_row_correspondence(self):
        doc = self.order
        first = str(doc.lines.first().pk)
        self.edit(doc, "rerun")
        doc.refresh_from_db()
        self.edit(doc, "accept", correspondence=json.dumps([first, first]))
        doc.refresh_from_db()
        self.assertIsNotNone(doc.candidate)
        self.edit(doc, "accept", correspondence=json.dumps([first, None]))
        doc.refresh_from_db()
        self.assertIsNotNone(doc.candidate)
        self.edit(doc, "accept", correspondence=json.dumps([first, None]),
                  deleted=json.dumps([str(doc.lines.last().pk)]))
        doc.refresh_from_db()
        self.assertIsNone(doc.candidate)
        self.assertEqual(str(doc.lines.first().pk), first)
        self.assertNotIn("id", doc.runs.latest("created_at").result["rows"][0])

    def test_regroup_requires_complete_coverage_and_retires_superseded_links(self):
        rest = [[i] for i in range(4, 11)]
        self.edit(self.order, "regroup", groups=json.dumps([[1, 1, 3]] + rest), note="Bad")
        self.assertEqual(self.source.documents.count(), 8)
        self.edit(self.order, "regroup", groups=json.dumps([[2, 1], [3]] + rest), note="Split")
        self.order.refresh_from_db()
        self.assertFalse(self.order.active)
        self.assertEqual(self.source.documents.filter(active=True).count(), 9)
        self.assertEqual(self.client.get(reverse("review", args=[self.order.pk])).status_code, 404)
        self.assertNotContains(self.client.get("/"), str(self.order.pk))
        self.assertEqual(self.source.documents.get(pages=[2, 1]).lines.first().page, 2)
        conflict = self.client.post(reverse("review", args=[self.order.pk]), {"action": "save"},
                                    HTTP_ACCEPT="application/json")
        self.assertEqual(conflict.status_code, 409)
        latest = self.client.get(conflict.json()["url"], HTTP_ACCEPT="application/json").json()
        self.assertEqual(latest["pages"], [2, 1])
        self.assertEqual(latest["retired"][0]["id"], str(self.order.pk))
        self.assertEqual(latest["history"][0]["note"], "Split")
        response = self.client.get(conflict.json()["url"], {"pdf": "group"})
        with pymupdf.open(stream=b"".join(response.streaming_content), filetype="pdf") as pdf:
            self.assertEqual(pdf.page_count, 2)
            self.assertIn("source page 2", pdf[0].get_text())
            self.assertIn("source page 1", pdf[1].get_text())

    def test_projection_retry_preserves_approval_and_never_repeats_uncertain_upload(self):
        doc = self.order
        with self.settings(LAB_REPOSITORY_URL="http://127.0.0.1:58081",
                           LAB_MAPPING={"operators": {"operator": 1}}):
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
        self.assertEqual(self.client.post(url, form, HTTP_ACCEPT="application/json").status_code, 400)
        job.error, job.task_id = "timeout", "existing-task"
        job.save()
        self.assertContains(self.client.get(url), "Retry repository sync")
        approved = snapshot(doc)
        response = self.client.post(url, form, HTTP_ACCEPT="application/json").json()
        self.assertEqual(response["history"][0]["before"]["error"], "timeout")
        self.assertEqual(response["sync_state"], "Pending")
        self.assertEqual(self.client.post(url, form, HTTP_ACCEPT="application/json").status_code, 409)
        doc.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(snapshot(doc), approved)
        self.assertEqual((job.revision, job.state, job.task_id), (doc.revision, "Pending", "existing-task"))
        self.assertEqual(Projection.objects.count(), 1)

    def test_source_permissions_apply_to_pdf_history_and_edits(self):
        viewer = User.objects.create_user("viewer")
        viewer.user_permissions.add(Permission.objects.get(
            content_type__app_label="documents", codename="view_document"))
        self.client.force_login(viewer)
        for name, obj in [("original", self.source), ("review", self.order)]:
            self.assertEqual(self.client.get(reverse(name, args=[obj.pk])).status_code, 404)
        self.source.viewers.add(viewer)
        self.assertContains(self.client.get(reverse("review", args=[self.order.pk])), "Read only")
        self.assertEqual(self.edit(self.order, "approve").status_code, 403)
        self.assertEqual(self.client.post("/intake/").status_code, 403)

    @patch("documents.management.commands.suggest_synthetic.requests.post")
    def test_model_does_not_accept_modified_or_unknown_pdf(self, post):
        with self.assertRaises(CommandError):
            model_result(self.data + b"changes", [1])
        post.assert_not_called()
