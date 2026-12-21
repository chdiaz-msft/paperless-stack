import csv
import json
from datetime import date
from decimal import Decimal
from io import StringIO
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from documents.models import Document, Run, Source
from documents.processing import group
from documents.search import related


class SearchTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("reader")
        self.user.user_permissions.add(Permission.objects.get(
            content_type__app_label="documents", codename="view_document"))
        self.other = get_user_model().objects.create_user("other")
        self.client.force_login(self.user)
        self.source = Source.objects.create(owner=self.user, filename="purchase.pdf", data=b"", sha256="a" * 64)
        self.private = Source.objects.create(owner=self.other, filename="private.pdf", data=b"", sha256="b" * 64)

    def document(self, *keys, source=None, **values):
        doc = Document.objects.create(source=source or self.source, pages=[1],
                                      headers={"PO_NUMBER": list(keys)}, **values)
        for key in keys:
            doc.links.create(key=key)
        return doc

    def results(self, **filters):
        response = self.client.get(reverse("search"), filters)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "private.pdf")
        return response.context["page"]

    def download(self, **filters):
        response = self.client.get(reverse("export"), filters)
        self.assertEqual(response.status_code, 200)
        return json.loads(b"".join(response.streaming_content))

    def spreadsheet(self, **filters):
        response = self.client.get(reverse("export"), {"format": "csv", **filters})
        self.assertEqual(response.status_code, 200)
        self.assertIn("documents.csv", response["Content-Disposition"])
        text = b"".join(response.streaming_content).decode("utf-8")
        return list(csv.DictReader(StringIO(text, newline="")))

    def test_exact_partial_and_direct_only(self):
        origin = self.document("001-A", state="Indexed")
        shared = self.document("001-A", "001-B", state="Needs review")
        neighbor = self.document("001-B")
        self.document("1-A")
        lower = self.document("001-a")
        self.document("001-A", active=False)
        hidden = self.document("001-A", source=self.private)
        self.assertCountEqual(self.results(po=" 001-A "), [origin, shared])
        self.assertCountEqual(self.results(po="001", mode="partial"), [origin, shared, neighbor, lower])
        links = related(origin, self.user)
        self.assertEqual([link["url"] for link in links], [reverse("review", args=[shared.pk])])
        self.assertIn("provisional", links[0]["title"])
        self.assertEqual(related(hidden, self.user), [])
        shared.links.filter(key="001-A").delete()
        self.assertEqual(related(origin, self.user), [])
        self.assertEqual(list(self.results(po="001-A")), [origin])

    def test_actual_bol_correction_and_supersession_are_immediate(self):
        self.user.user_permissions.add(Permission.objects.get(
            content_type__app_label="documents", codename="change_document"))
        self.source.analysis = [{"issues": [], "text": (
            "Bill of Lading\nPO_NUMBER: 0002-A, 0003\nVENDOR_NAME: Synthetic\n"
            "DOC_DATE: 2024-02-29\nBOL_NUMBER: 0001-B"
        )}]
        self.source.save()
        bol, = group(self.source, [[1]], "worker")
        self.source.refresh_from_db()
        original = self.download(bol="0001-B")[0]
        for po in ("0002-A", "0003"):
            self.assertEqual(list(self.results(po=po)), [bol])
        self.assertEqual(list(self.results(po="000", mode="partial")), [bol])
        self.assertFalse(self.results(po="0002"))
        self.assertFalse(self.results(po="0002-a", mode="partial"))
        response = self.client.post(reverse("review", args=[bol.pk]), {
            "action": "approve", "revision": bol.revision, "source_revision": self.source.revision,
            "doc_type": bol.doc_type, "rows": "[]", "note": "Corrected synthetic PO",
            "headers": json.dumps({**bol.headers, "PO_NUMBER": ["0002-A", "0004"]}),
        })
        self.assertRedirects(response, reverse("review", args=[bol.pk]), fetch_redirect_response=False)
        self.assertFalse(self.results(po="0003"))
        self.assertEqual(self.spreadsheet(po="0003"), [])
        current, = self.download(po="0004")
        self.assertGreater(current["revision"], original["revision"])
        self.assertEqual(current["links"], ["0002-A", "0004"])
        self.assertEqual(current["po_links"][1]["origin"], "reviewer")
        self.assertFalse(current["po_links"][1]["provisional"])
        peer = self.document("0004")
        self.assertEqual(len(related(peer, self.user)), 1)
        Document.objects.filter(pk=bol.pk).update(active=False)
        self.assertFalse(self.results(bol="0001-B"))
        self.assertEqual(self.download(bol="0001-B"), [])
        self.assertEqual(related(peer, self.user), [])

    def test_exact_issue_filter_and_workspace_targets(self):
        issue = "Row 1: check price & amount / tax?"
        match = self.document("001", issues=[issue, "ambiguous_boundary"], sync_state="Failed",
                              candidate={"doc_type": "Invoice"})
        match.pages = [1, 2]
        match.save()
        match.lines.create(position=1, page=2, cells={})
        self.document("001", issues=[issue + " More"], sync_state="Failed")
        self.document("001", issues=[issue], sync_state="Pending")
        self.document("001", issues=[issue], sync_state="Failed", source=self.private)
        params = {"issue": issue, "sync": "Failed", "po": "001"}
        response = self.client.get(reverse("search"), params)
        self.assertEqual(list(response.context["page"]), [match])
        self.assertContains(response, "Proposal pending")
        for target in ("issue=" + quote(issue, safe=""), "field=PO_NUMBER", "page=2",
                       "row=1", "grouping=1"):
            self.assertContains(response, f'href="{reverse("review", args=[match.pk])}?{target}"')
        self.assertEqual([r["document_id"] for r in self.download(**params)], [str(match.pk)])
        self.assertFalse(self.results(issue="Row 1"))

    def test_structured_product_filters_precede_pagination(self):
        matches = [self.document("001-A", "001-B", doc_type="Invoice") for _ in range(26)]
        for doc in [*matches, self.document("001-A", source=self.private)]:
            for i, field in enumerate(("INTERNAL_PRODUCT_NUMBER", "VENDOR_ITEM_NUMBER"), 1):
                doc.lines.create(position=i, page=1, cells={field: "000X_5"})
        decoy = self.document("001-A")
        decoy.lines.create(position=1, page=1, cells={"UNIT_PRICE": "000X_5",
                          "VENDOR_ITEM_NUMBER": "000XY5"}, search_text="000X_5")
        filters = dict(po="001", mode="partial", product="0x_5")
        first = self.results(**filters)
        second = self.results(page=2, **filters)
        self.assertEqual(first.paginator.count, 26)
        self.assertCountEqual([*first, *second], matches)
        self.assertEqual(len(self.spreadsheet(page=2, **filters)), 52)

    def test_json_provenance_and_csv_literal_cells_including_zero(self):
        self.source.filename = '=HYPERLINK("test")\r\n@fake.pdf'
        self.source.save()
        doc = self.document("0001", vendor="\t+9", total_amount=Decimal("0"),
                            issues=["-9"], evidence={"DOC_ID": 1})
        doc.headers.update(DOC_ID="0000000000000000123", TOTAL_AMOUNT="0")
        doc.save()
        run = Run.objects.create(document=doc, version="synthetic", result={})
        cells = {"DESCRIPTION": ' =SUM(1,2)"\n+3', "VENDOR_ITEM_NUMBER": "@test",
                 "UNIT_PRICE": "9999999999999999.12345678", "DISCOUNT_AMOUNT": "0"}
        line = doc.lines.create(position=1, page=1, cells=cells, pages=[1, 2], run=run,
                                evidence={"DESCRIPTION": [1, 2]}, overrides=["UNIT_PRICE"],
                                parents=["parent"], unit_price=Decimal(cells["UNIT_PRICE"]),
                                discount_amount=Decimal("0"))
        self.document("0001", source=self.private, vendor="Restricted")
        record, = self.download(po="0001")
        self.assertEqual(record["filename"], self.source.filename)
        self.assertEqual(record["evidence"], doc.evidence)
        row, = record["rows"]
        self.assertEqual(row["run_id"], str(run.pk))
        for key in ("pages", "cells", "evidence", "overrides", "parents", "reviewed"):
            self.assertEqual(row[key], getattr(line, key))
        self.assertEqual(row["typed"]["UNIT_PRICE"], cells["UNIT_PRICE"])
        self.assertEqual(row["typed"]["DISCOUNT_AMOUNT"], "0.00000000")
        self.assertEqual(record["total_amount"], "0.00000000")
        item, = self.spreadsheet(po="0001")
        for key, raw in {**cells, "PO_NUMBER": "0001", "DOC_ID": doc.headers["DOC_ID"], "filename": self.source.filename,
                         "vendor": doc.vendor, "total_amount": "0.00000000"}.items():
            self.assertEqual(item[key], "'" + raw)
        self.assertTrue(all(not value or value.startswith("'") for value in item.values()))
        self.assertContains(self.client.get(reverse("search")), "<td class=\"num\">0</td>")
        self.assertEqual(self.client.get(reverse("export"), {"format": "bad"}).status_code, 400)

    def test_combined_filters_and_export_precision(self):
        values = dict(vendor="New Vendor", doc_type="Invoice", doc_date=date(2026, 9, 1),
                      total_amount=Decimal("8.48625"), state="Needs review")
        match = self.document("00001", issues=["uncertain_row"], **values)
        for doc in (match, self.document("00001", source=self.private, **values),
                    self.document("00001", **{**values, "total_amount": Decimal("8.49")})):
            doc.headers.update(DOC_ID="00042", BOL_NUMBER="A", SHIPMENT_NO="B")
            doc.save()
            for i in (1, 2):
                doc.lines.create(position=i, page=1, cells={"VENDOR_ITEM_NUMBER": "001X"},
                                 search_text="001X")
        filters = dict(po="00001", vendor="vendor", type="Invoice", date_from="2026-09-01",
                       date_to="2026-09-01", amount_min="8.48625", amount_max="8.48625",
                       doc_id="00042", bol="A", shipment="B", product="001x")
        self.assertEqual(list(self.results(**filters)), [match])
        self.assertFalse(self.results(**{**filters, "product": "missing"}))
        record, = self.download(**filters)
        self.assertEqual(record["source_id"], str(self.source.pk))
        self.assertEqual(record["headers"]["DOC_ID"], "00042")
        self.assertEqual(record["links"], ["00001"])
        self.assertEqual(Decimal(record["total_amount"]), match.total_amount)
        self.assertTrue(record["provisional"])
        self.assertEqual(record["issues"], ["uncertain_row"])
        self.assertEqual(len(record["rows"]), 2)
        self.assertEqual(record["rows"][0]["cells"]["VENDOR_ITEM_NUMBER"], "001X")

    def test_scoping_precedes_pagination_export_is_not_paged(self):
        docs = [self.document("001") for _ in range(26)]
        self.document("001", source=self.private)
        first = self.results(po="001")
        second = self.results(po="001", page=2)
        self.assertEqual(first.paginator.count, 26)
        self.assertEqual(len(first), 25)
        self.assertCountEqual([*first, *second], docs)
        response = self.client.get(reverse("search"), {"po": "001", "page": 2})
        self.assertContains(response, 'href="?po=001&amp;page=1"')
        self.assertContains(response, f'href="{reverse("export")}?po=001"')
        self.assertCountEqual([r["document_id"] for r in self.download(po="001", page=2)],
                              [str(doc.pk) for doc in docs])

    def test_anonymous_and_unpermitted_users(self):
        shared = self.document("001", source=self.private)
        self.private.viewers.add(self.user)
        self.assertEqual([row["document_id"] for row in self.download()], [str(shared.pk)])
        self.private.viewers.remove(self.user)
        self.assertEqual(self.download(), [])
        self.client.force_login(self.other)
        self.assertFalse(self.results())
        self.assertEqual(self.download(), [])
        self.client.logout()
        for endpoint in ("search", "export"):
            self.assertEqual(self.client.get(reverse(endpoint)).status_code, 302)

    def test_revoked_source_hidden_on_all_retrieval_surfaces(self):
        visible = self.document("001")
        revoked = self.document("001", "002", source=self.private, issues=["private issue"])
        revoked.lines.create(position=1, page=1, cells={"VENDOR_ITEM_NUMBER": "private item"})
        self.private.viewers.add(self.user)
        self.assertEqual(len(related(visible, self.user)), 1)
        self.private.viewers.remove(self.user)
        response = self.client.get(reverse("search"), {"po": "001"})
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertNotContains(response, str(revoked.pk))
        self.assertNotContains(response, "private issue")
        self.assertEqual(related(visible, self.user), [])
        self.assertEqual(self.download(product="private item"), [])
        self.assertEqual(self.spreadsheet(po="002"), [])
        self.assertEqual(self.client.get(reverse("original", args=[self.private.pk])).status_code, 404)
        workspace = reverse("review", args=[revoked.pk])
        for params in ({"page": 1}, {"pdf": "group"}, {"issue": "private issue"}):
            self.assertEqual(self.client.get(workspace, params).status_code, 404)
        self.assertEqual(self.client.get(workspace, HTTP_ACCEPT="application/json").status_code, 404)

    def test_invalid_filters_do_not_return_unfiltered_records(self):
        self.document("001")
        for params in ({"amount_min": "3", "amount_max": "0"}, {"date_from": "bad"},
                       {"mode": "invalid"}, {"amount_min": "NaN"}):
            with self.subTest(params=params):
                self.assertFalse(self.results(**params))
                self.assertEqual(self.client.get(reverse("export"), params).status_code, 400)
