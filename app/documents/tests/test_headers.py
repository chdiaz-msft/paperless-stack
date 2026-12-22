import json
from typing import Any
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from documents import extraction
from documents.extraction import Page
from documents.models import Document, Event, Projection, Source, VendorAlias
from documents.processing import group, prepare_headers, snapshot, store_run
from documents.tests._types import ClientResponse


@override_settings(LAB_REPOSITORY_URL="", LAB_RECEIVER_NAMES=["Synthetic Receiver"])
class HeaderReview(TestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("reviewer")
        self.client.force_login(self.owner)
        self.page: Page = {
            "text": (
                "Bill of Lading\nPO_NUMBER: 0002-A, 0003, 0002-A\nVENDOR_NAME: Acme\n"
                "DOC_DATE: 2024-02-29\nBOL_NUMBER: 0001-B"
            ),
            "issues": [],
        }
        self.source = Source.objects.create(owner=self.owner, analysis=[self.page], data=b"")
        self.doc = group(self.source, [[1]], "worker")[0]
        self.url = reverse("review", args=[self.doc.pk])

    def post(self, action: str, **values: object) -> ClientResponse:
        doc = self.doc
        form = {
            "doc_type": doc.doc_type,
            "revision": doc.revision,
            "action": action,
            "source_revision": doc.source.revision,
            "rows": "[]",
            "headers": json.dumps({**doc.headers, **values}),
            "note": "Checked source",
        }
        response = self.client.post(self.url, form)
        doc.refresh_from_db()
        return response

    def test_six_schemas_are_distinct_and_strict(self) -> None:
        for kind, extras in {
            "Purchase Order": {"TOTAL_AMOUNT": "2.00001"},
            "Invoice": {"TOTAL_AMOUNT": "2.00001", "DOC_ID": "A-0002"},
            "Packing List": {"SHIPMENT_NO": "S-2"},
            "Bill of Lading": {"BOL_NUMBER": "B-1"},
            "Pick List": {},
            "Overstock Sheet": {},
        }.items():
            doc = Document(doc_type=kind)
            values = dict(PO_NUMBER=["0002-A"], VENDOR_NAME="Seller", DOC_DATE="2024-02-29", **extras)
            with self.subTest(kind=kind):
                assert not prepare_headers(doc, values)
                for invalid in (
                    {"DOC_TYPE": "Receiver"},
                    {"PO_NUMBER": [123]},
                    {"DOC_DATE": "20240229"},
                    {"UNEXPECTED": "extra"},
                ):
                    with pytest.raises(ValueError, match=r"Unexpected fields|Enter each PO|Invalid document date"):
                        prepare_headers(doc, {**values, **invalid})
                for field in values:
                    missing: list[str] | None = [] if field == "PO_NUMBER" else None
                    assert f"Missing {field}" in prepare_headers(doc, {**values, field: missing})

    def test_aliases_and_receiver_exclusion_in_proposals(self) -> None:
        VendorAlias.objects.create(alias="ACME", canonical="Approved Supplier")
        self.post("rerun")
        result = self.doc.candidate
        assert result is not None
        assert result["raw_headers"]["VENDOR_NAME"] == "Acme"
        assert result["headers"]["VENDOR_NAME"] == "Approved Supplier"
        assert result["confidence"]["VENDOR_NAME"] is None
        assert self.doc.vendor == "Acme"
        self.post("accept")
        assert self.doc.vendor == "Approved Supplier"
        VendorAlias.objects.create(alias="buyer", canonical="Synthetic-Receiver, LLC")
        VendorAlias.objects.create(alias="synthetic receiver", canonical="Approved Supplier")
        for name in ("BUYER", "Synthetic Receiver", "Synthetic Deploying Organization", "IN   BODY"):
            self.post("approve", VENDOR_NAME=name)
            assert self.doc.vendor == "Approved Supplier"
            self.post("save", VENDOR_NAME=name)
            assert self.doc.headers["VENDOR_NAME"] is None
            assert "VENDOR_NAME" not in self.doc.evidence
            assert not self.doc.vendor
            assert "Missing VENDOR_NAME" in self.doc.issues
            self.post("save", VENDOR_NAME="Approved Supplier")

    def test_ambiguous_invalid_values_keep_observations_not_searchable_values(self) -> None:
        self.page["text"] += "\nDOC_DATE: 2024-02-30\nBOL_NUMBER: B-2\nPO_NUMBER: IN   BODY"
        result = extraction.extract([self.page], [1])
        for key in ("DOC_DATE", "BOL_NUMBER", "PO_NUMBER"):
            assert not result["headers"][key]
            assert key not in result["evidence"]
            assert len(result["observations"][key]) == 2
        assert "missing_required_date" in result["issues"]
        assert "conflicting_bol_number" in result["issues"]
        assert "placeholder_po" in result["issues"]
        cases: tuple[dict[str, Any], ...] = ({"pages": []}, {"evidence": {"DOC_DATE": 2}})
        for changes in cases:
            with pytest.raises(ValueError, match="Invalid or incomplete page coverage"):
                store_run(self.doc, {**result, **changes})
        assert self.doc.runs.count() == 1

    def test_alias_change_requires_fresh_proposal(self) -> None:
        alias = VendorAlias.objects.create(alias="acme", canonical="Supplier One")
        self.post("rerun")
        alias.canonical = "Supplier Two"
        alias.save()
        assert self.post("accept").status_code == 409
        assert self.doc.vendor == "Acme"
        assert self.doc.candidate is not None
        assert self.doc.candidate["headers"]["VENDOR_NAME"] == "Supplier One"

    def test_rerun_preserves_reviewed_links_and_rejects_mutated_proposal(self) -> None:
        self.post("approve", PO_NUMBER=["0002-A", "0004", "0004"])
        assert "PO_NUMBER" not in self.doc.evidence
        assert snapshot(self.doc)["po_links"] == [
            {"key": "0002-A", "page": 1, "origin": "extractor", "reviewed": True},
            {"key": "0004", "page": None, "origin": "reviewer", "reviewed": True},
        ]
        before = snapshot(self.doc)
        self.post("rerun")
        assert snapshot(self.doc) == before
        record = self.doc.runs.latest("created_at")
        assert record.result["headers"]["PO_NUMBER"] == ["0002-A", "0003"]
        with pytest.raises(ValueError, match="immutable"):
            record.save()
        with pytest.raises(ValueError, match="immutable"):
            self.doc.runs.update(result={})
        assert self.doc.candidate is not None
        self.doc.candidate["headers"]["PO_NUMBER"] = ["0007"]
        self.doc.save()
        assert self.post("accept").status_code == 409
        assert snapshot(self.doc) == before
        self.post("discard")
        self.post("rerun")
        self.post("accept")
        assert self.doc.headers["PO_NUMBER"] == ["0002-A", "0003"]
        assert not self.doc.links.filter(reviewed=True).exists()

    @override_settings(LAB_REPOSITORY_URL="mock", LAB_MAPPING={"operators": {"reviewer": 1}})
    def test_audit_failure_rolls_back_fields_links_revisions_and_outbox(self) -> None:
        before = snapshot(self.doc)
        with (
            patch.object(Event.objects, "create", side_effect=RuntimeError("audit failed")),
            pytest.raises(RuntimeError, match="audit failed"),
        ):
            self.post("approve", PO_NUMBER=["001-X"], BOL_NUMBER="B-3")
        self.doc.refresh_from_db()
        assert snapshot(self.doc) == before
        assert (self.doc.revision, self.doc.source.revision) == (1, 1)
        assert not Projection.objects.exists()
