import json
from decimal import Decimal
from typing import Any

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from documents import extraction
from documents.models import Source
from documents.processing import group, snapshot, store_run


@override_settings(LAB_REPOSITORY_URL="")
class StructuredRows(TestCase):
    def setUp(self) -> None:
        user = User.objects.create_superuser("operator")
        self.client.force_login(user)
        heading = "Line | Product | Vendor item | Quantity | UOM | Unit price | Discount amount | Amount"
        self.source = Source.objects.create(
            owner=user,
            data=b"",
            analysis=[
                {
                    "text": (
                        "Invoice\nDOC_ID: 0001\nPO_NUMBER: 02\nVENDOR_NAME: Seller\nDOC_DATE: 2026-01-01\n"
                        "TOTAL_AMOUNT: 6.10\nCurrency: EUR\nTax: 0.35\nFreight: 0.24\nRounding: 0.01\n"
                        f"{heading}\n01 | 001 | V9 | 2.5 | EA | 2.00000000 | 0.50 | 4.50\nLarge\nSubtotal: 4.50"
                    ),
                    "issues": [],
                },
                {
                    "text": (
                        "Description continued: carton\nCurrency: EUR\n"
                        f"{heading}\n{heading}\n02 | 022 | X | 1 | EA | 1 | - | 1\nSecond\nSubtotal: 1"
                    ),
                    "issues": [],
                },
            ],
        )
        self.doc = group(self.source, [[1, 2]], "worker")[0]
        self.url = reverse("review", args=[self.doc.pk])
        self.rows = snapshot(self.doc)["rows"]

    def post(
        self, action: str, rows: list[Any] | None = None, status: int = 200, **values: str | int
    ) -> dict[str, Any]:
        form = {
            "action": action,
            "revision": self.doc.revision,
            "source_revision": self.doc.source.revision,
            "doc_type": self.doc.doc_type,
            "headers": json.dumps(self.doc.headers),
            "rows": json.dumps(rows if rows is not None else snapshot(self.doc)["rows"]),
            "note": "Reviewed original",
            **values,
        }
        response = self.client.post(self.url, form, headers={"accept": "application/json"})
        assert response.status_code == status, response.content[:300]
        self.doc.refresh_from_db()
        payload: dict[str, Any] = response.json() if status == 200 else {}
        return payload

    def test_decimal_evidence_charges_and_override(self) -> None:
        line = self.doc.lines.all()[0]
        assert self.doc.issues == []
        assert line.pages == [1, 2]
        assert line.evidence["fields"]["DESCRIPTION"] == [1, 2]
        assert line.cells["DESCRIPTION"] == "Large carton"
        assert line.cells["INTERNAL_PRODUCT_NUMBER"] == "001"
        assert line.invoiced_quantity == Decimal("2.5")
        assert line.discount_amount == Decimal(".50")
        assert line.discount_percent is None
        assert line.line_weight is None
        self.rows[0]["DESCRIPTION"] = "Corrected"
        result = self.post("approve", self.rows)
        detail = result["row_details"][str(line.pk)]
        assert result["eligibility"]["eligible"]
        assert detail["overrides"] == ["DESCRIPTION"]
        assert "DESCRIPTION" not in detail["evidence"]["fields"]
        assert detail["confidence"]["UNIT_PRICE"] is None
        assert line.run is not None
        assert line.run.result["rows"][0]["DESCRIPTION"] == "Large carton"

    def test_invalid_decimal_receipt_and_lineage_roll_back(self) -> None:
        before = snapshot(self.doc)
        for update in (
            {"UNIT_PRICE": 1.25},
            {"UNIT_PRICE": "0.000000001"},
            {"UNIT_PRICE": "NaN"},
            {"RECEIVED_QUANTITY": "0"},
            {"parents": ["unknown"]},
            {"page": 3},
        ):
            self.post("save", [{**self.rows[0], **update}, self.rows[1]], status=400)
        assert snapshot(self.doc) == before
        assert self.doc.revision == 1
        assert not self.doc.event_set.filter(action="save").exists()

    def test_currency_defaults_without_overriding_printed_currency(self) -> None:
        assert all(row["CURRENCY"] == "EUR" for row in self.rows)
        analysis: list[extraction.Page] = [
            {"text": page["text"].replace("Currency: EUR\n", ""), "issues": page["issues"]}
            for page in self.source.analysis
        ]
        source = Source.objects.create(owner=self.source.owner, sha256="no-currency", data=b"", analysis=analysis)
        doc = group(source, [[1, 2]], "worker")[0]
        assert all(line.cells["CURRENCY"] == "USD" for line in doc.lines.all())
        assert all("CURRENCY" not in line.evidence["fields"] for line in doc.lines.all())
        assert extraction.table_context(analysis, [1, 2])["currency"] == "USD"
        self.doc = doc
        self.url = reverse("review", args=[doc.pk])
        rows = snapshot(doc)["rows"]
        rows[0]["CURRENCY"] = None
        result = self.post("save", rows)
        assert result["rows"][0]["CURRENCY"] == "USD"

    def test_currency_selection_persists_and_rejects_invalid_codes(self) -> None:
        rows = [dict(row, CURRENCY="CAD") for row in self.rows]
        result = self.post("save", rows)
        assert result["table"]["currency"] == "CAD"
        assert all(row["CURRENCY"] == "CAD" for row in result["rows"])
        response = self.client.get(self.url)
        assert response.context["payload"]["table"]["currency"] == "CAD"
        self.post("save", [dict(rows[0], CURRENCY="dollars"), rows[1]], status=400)
        assert all(line.cells["CURRENCY"] == "CAD" for line in self.doc.lines.all())

    def test_split_merge_history_and_explicit_rerun(self) -> None:
        first, second = self.rows
        key = first["id"]
        first.update(parents=[key], INVOICED_QUANTITY="2", LINE_AMOUNT="3.50")
        child = dict(first, id=None, LINE_NUMBER="01b", INVOICED_QUANTITY=".5", DISCOUNT_AMOUNT=None, LINE_AMOUNT="1")
        self.post("save", [first, child, second], status=400)
        child["INVOICED_QUANTITY"] = "0.50000000"
        split = self.post("save", [first, child, second])
        child_id = split["rows"][1]["id"]
        assert split["history"][0]["after"]["row_changes"] == [
            {"action": "split", "from": [key], "to": [key, child_id]}
        ]
        assert self.doc.lines.get(pk=child_id).invoiced_quantity == Decimal(".5")
        self.post("approve")
        self.post("rerun")
        assert self.doc.lines.get(pk=child_id).reviewed
        self.post("accept", correspondence=json.dumps([key, second["id"]]), status=400)
        self.post("accept", correspondence=json.dumps([[key, child_id], second["id"]]), revision=1, status=409)
        accepted = self.post("accept", correspondence=json.dumps([[key, child_id], second["id"]]))
        assert accepted["row_details"][key]["parents"] == [key, child_id]
        assert accepted["history"][0]["after"]["row_changes"] == [
            {"action": "merge", "from": [key, child_id], "to": [key]}
        ]
        assert not self.doc.lines.filter(pk=child_id).exists()

    def test_delete_add_and_unwaivable_conflicts(self) -> None:
        first, second = self.rows
        partial = self.post("save", [second])
        assert "Page 1: incomplete line item coverage." in partial["issues"]
        self.post("approve", headers=json.dumps(dict(self.doc.headers, TOTAL_AMOUNT="1.60")), status=400)
        restored = dict(first, id=None, pages=[1, 2])
        added = self.post("save", [restored, second])
        assert added["rows"][0]["id"] != first["id"]
        assert added["eligibility"]["can_approve"]
        for update in ({"LINE_NUMBER": "02"}, {"CURRENCY": "GBP"}, {"LINE_AMOUNT": "4.4999"}):
            self.post("approve", [{**added["rows"][0], **update}, second], status=400)
        assert self.doc.state == "Needs review"

    def test_truncated_proposal_never_replaces_current_rows(self) -> None:
        result = extraction.extract(self.source.analysis, self.doc.pages)
        result["rows"].pop(0)
        result["row_evidence"].pop(0)
        self.doc.candidate = store_run(self.doc, result)
        self.doc.save()
        assert self.doc.candidate is not None
        assert "Page 1: incomplete line item coverage." in self.doc.candidate["issues"]
        self.post(
            "accept",
            correspondence=json.dumps([self.rows[1]["id"]]),
            deleted=json.dumps([self.rows[0]["id"]]),
            status=400,
        )
        assert snapshot(self.doc)["rows"] == self.rows
