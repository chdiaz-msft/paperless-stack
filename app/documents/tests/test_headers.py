import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from documents import extraction
from documents.models import Document, Event, Projection, Source, VendorAlias
from documents.processing import group, prepare_headers, snapshot, store_run


@override_settings(LAB_REPOSITORY_URL="", LAB_RECEIVER_NAMES=["Synthetic Receiver"])
class HeaderReview(TestCase):
    def setUp(self):
        self.owner = User.objects.create_superuser("reviewer")
        self.client.force_login(self.owner)
        self.page = {"text": (
            "Bill of Lading\nPO_NUMBER: 0002-A, 0003, 0002-A\nVENDOR_NAME: Acme\n"
            "DOC_DATE: 2024-02-29\nBOL_NUMBER: 0001-B"
        ), "issues": []}
        self.source = Source.objects.create(owner=self.owner, analysis=[self.page], data=b"")
        self.doc = group(self.source, [[1]], "worker")[0]
        self.url = reverse("review", args=[self.doc.pk])

    def post(self, action, **values):
        doc = self.doc
        form = {"doc_type": doc.doc_type, "revision": doc.revision, "action": action,
                "source_revision": doc.source.revision, "rows": "[]",
                "headers": json.dumps({**doc.headers, **values}), "note": "Checked source"}
        response = self.client.post(self.url, form)
        doc.refresh_from_db()
        return response

    def test_six_schemas_are_distinct_and_strict(self):
        for kind, extras in {
            "Purchase Order": {"TOTAL_AMOUNT": "2.00001"},
            "Invoice": {"TOTAL_AMOUNT": "2.00001", "DOC_ID": "A-0002"},
            "Packing List": {"SHIPMENT_NO": "S-2"},
            "Bill of Lading": {"BOL_NUMBER": "B-1"},
            "Pick List": {}, "Overstock Sheet": {},
        }.items():
            doc = Document(doc_type=kind)
            values = dict(PO_NUMBER=["0002-A"], VENDOR_NAME="Seller", DOC_DATE="2024-02-29", **extras)
            with self.subTest(kind=kind):
                self.assertFalse(prepare_headers(doc, values))
                for invalid in ({"DOC_TYPE": "Receiver"}, {"PO_NUMBER": [123]},
                                {"DOC_DATE": "20240229"}, {"UNEXPECTED": "extra"}):
                    with self.assertRaises(ValueError):
                        prepare_headers(doc, {**values, **invalid})
                for field in values:
                    missing = [] if field == "PO_NUMBER" else None
                    self.assertIn(f"Missing {field}", prepare_headers(doc, {**values, field: missing}))

    def test_aliases_and_receiver_exclusion_in_proposals(self):
        VendorAlias.objects.create(alias="ACME", canonical="Approved Supplier")
        self.post("rerun")
        result = self.doc.candidate
        self.assertEqual(result["raw_headers"]["VENDOR_NAME"], "Acme")
        self.assertEqual(result["headers"]["VENDOR_NAME"], "Approved Supplier")
        self.assertIsNone(result["confidence"]["VENDOR_NAME"])
        self.assertEqual(self.doc.vendor, "Acme")
        self.post("accept")
        self.assertEqual(self.doc.vendor, "Approved Supplier")
        VendorAlias.objects.create(alias="buyer", canonical="Synthetic-Receiver, LLC")
        VendorAlias.objects.create(alias="synthetic receiver", canonical="Approved Supplier")
        for name in ("BUYER", "Synthetic Receiver", "Synthetic Deploying Organization", "IN   BODY"):
            self.post("approve", VENDOR_NAME=name)
            self.assertEqual(self.doc.vendor, "Approved Supplier")
            self.post("save", VENDOR_NAME=name)
            self.assertIsNone(self.doc.headers["VENDOR_NAME"])
            self.assertNotIn("VENDOR_NAME", self.doc.evidence)
            self.assertFalse(self.doc.vendor)
            self.assertIn("Missing VENDOR_NAME", self.doc.issues)
            self.post("save", VENDOR_NAME="Approved Supplier")

    def test_ambiguous_invalid_values_keep_observations_not_searchable_values(self):
        self.page["text"] += "\nDOC_DATE: 2024-02-30\nBOL_NUMBER: B-2\nPO_NUMBER: IN   BODY"
        result = extraction.extract([self.page], [1])
        for key in ("DOC_DATE", "BOL_NUMBER", "PO_NUMBER"):
            self.assertFalse(result["headers"][key])
            self.assertNotIn(key, result["evidence"])
            self.assertEqual(len(result["observations"][key]), 2)
        self.assertIn("missing_required_date", result["issues"])
        self.assertIn("conflicting_bol_number", result["issues"])
        self.assertIn("placeholder_po", result["issues"])
        for changes in ({"pages": []}, {"evidence": {"DOC_DATE": 2}}):
            with self.assertRaises(ValueError):
                store_run(self.doc, {**result, **changes})
        self.assertEqual(self.doc.runs.count(), 1)

    def test_alias_change_requires_fresh_proposal(self):
        alias = VendorAlias.objects.create(alias="acme", canonical="Supplier One")
        self.post("rerun")
        alias.canonical = "Supplier Two"
        alias.save()
        self.assertEqual(self.post("accept").status_code, 409)
        self.assertEqual(self.doc.vendor, "Acme")
        self.assertEqual(self.doc.candidate["headers"]["VENDOR_NAME"], "Supplier One")

    def test_rerun_preserves_reviewed_links_and_rejects_mutated_proposal(self):
        self.post("approve", PO_NUMBER=["0002-A", "0004", "0004"])
        self.assertNotIn("PO_NUMBER", self.doc.evidence)
        self.assertEqual(snapshot(self.doc)["po_links"], [
            {"key": "0002-A", "page": 1, "origin": "extractor", "reviewed": True},
            {"key": "0004", "page": None, "origin": "reviewer", "reviewed": True},
        ])
        before = snapshot(self.doc)
        self.post("rerun")
        self.assertEqual(snapshot(self.doc), before)
        record = self.doc.runs.latest("created_at")
        self.assertEqual(record.result["headers"]["PO_NUMBER"], ["0002-A", "0003"])
        with self.assertRaises(ValueError):
            record.save()
        with self.assertRaises(ValueError):
            self.doc.runs.update(result={})
        self.doc.candidate["headers"]["PO_NUMBER"] = ["0007"]
        self.doc.save()
        self.assertEqual(self.post("accept").status_code, 409)
        self.assertEqual(snapshot(self.doc), before)
        self.post("discard")
        self.post("rerun")
        self.post("accept")
        self.assertEqual(self.doc.headers["PO_NUMBER"], ["0002-A", "0003"])
        self.assertFalse(self.doc.links.filter(reviewed=True).exists())

    @override_settings(LAB_REPOSITORY_URL="mock", LAB_MAPPING={"operators": {"reviewer": 1}})
    def test_audit_failure_rolls_back_fields_links_revisions_and_outbox(self):
        before = snapshot(self.doc)
        with patch.object(Event.objects, "create", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                self.post("approve", PO_NUMBER=["001-X"], BOL_NUMBER="B-3")
        self.doc.refresh_from_db()
        self.assertEqual(snapshot(self.doc), before)
        self.assertEqual((self.doc.revision, self.doc.source.revision), (1, 1))
        self.assertFalse(Projection.objects.exists())
