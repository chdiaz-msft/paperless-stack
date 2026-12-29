from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from documents.ap_exception_models import APException
from documents.models import Document
from documents.tests.factories import DocumentFactory, UserFactory, grant


class APExceptionWorkflow(TestCase):
    def setUp(self) -> None:
        self.user = grant(UserFactory.create(), "view_document", "change_document")
        self.invoice = DocumentFactory.create(source__owner=self.user, doc_type="Invoice", headers={"DOC_ID": "A-104"})
        self.create = reverse("ap_exception_create", args=[self.invoice.pk])
        self.queue = reverse("ap_exception_list")
        self.client.force_login(self.user)
        self.fields = {
            "reason": "missing_po",
            "details": "Ask purchasing for the original order.",
            "owner": "Purchasing",
            "follow_up": "2027-01-04",
            "disputed_amount": "44.40",
            "currency": "usd",
            "invoice_revision": str(self.invoice.revision),
            "source_revision": str(self.invoice.source.revision),
        }

    def open_case(self) -> APException:
        page = self.client.get(self.create)
        self.assertContains(page, "Original PDF, page 1")
        self.fields["creation_token"] = page.context["token"]
        response = self.client.post(self.create, self.fields)
        case = APException.objects.get(invoice=self.invoice)
        self.assertRedirects(response, reverse("ap_exception_detail", args=[case.pk]))
        return case

    def test_manual_follow_up_persists_without_po_or_ingestion_changes(self) -> None:
        self.assertContains(self.client.get(self.queue), "No invoices are waiting")
        case = self.open_case()
        self.assertContains(self.client.get(self.queue), "Purchasing")
        assert case.currency == "USD"
        assert case.disputed_amount == Decimal("44.40")
        detail = reverse("ap_exception_detail", args=[case.pk])
        update = {**self.fields, "action": "update", "revision": 1, "owner": "Buyer", "note": "Order located."}
        self.assertRedirects(self.client.post(detail, update), detail)
        case.refresh_from_db()
        assert case.owner == "Buyer"
        assert case.notes.get().actor == self.user.username
        resolve = {**self.fields, "action": "resolve", "revision": 2, "outcome": "expected", "note": "Partial billing."}
        self.assertContains(self.client.post(detail, {**resolve, "note": ""}), "required", status_code=400)
        case.refresh_from_db()
        assert case.resolved_at is None
        APException.objects.filter(pk=case.pk).update(created_at=timezone.now() - timedelta(days=2))
        self.assertRedirects(self.client.post(detail, resolve), detail)
        self.assertContains(self.client.get(self.queue), "No invoices are waiting")
        closed = self.client.get(self.queue, {"status": "resolved"})
        self.assertContains(closed, "1 of 1 resolved as expected differences")
        assert "Resolved in 2 days" in closed.content.decode().replace("\N{NO-BREAK SPACE}", " ")
        self.assertContains(closed, "USD 44.40")
        page = self.client.get(detail)
        self.assertContains(page, "Partial billing.")
        self.assertContains(page, "Order located.")
        self.assertNotContains(page, "Save update")
        self.invoice.refresh_from_db()
        assert (self.invoice.state, self.invoice.revision) == ("Needs review", 1)
        assert not self.invoice.links.exists()
        assert not self.invoice.event_set.exists()

    def test_replay_and_stale_source_invoice_case_or_closed_edits_do_not_write(self) -> None:
        case = self.open_case()
        assert self.client.post(self.create, self.fields).status_code == 409
        assert APException.objects.count() == 1
        detail = reverse("ap_exception_detail", args=[case.pk])
        data = {**self.fields, "action": "resolve", "revision": 1, "note": "Buyer checked.", "outcome": "addressed"}
        for field in ("revision", "invoice_revision", "source_revision"):
            with self.subTest(field=field):
                assert self.client.post(detail, {**data, field: "9999"}).status_code == 409
        assert not case.notes.exists()
        self.assertRedirects(self.client.post(detail, data), detail)
        assert self.client.post(detail, {**data, "revision": 2}).status_code == 409
        assert case.notes.count() == 1

    def test_currency_amount_pair_is_optional_and_checked_at_creation(self) -> None:
        token = self.client.get(self.create).context["token"]
        data = {**self.fields, "creation_token": token}
        for changes in ({"currency": ""}, {"currency": "123"}, {"disputed_amount": ""}, {"disputed_amount": "-1"}):
            with self.subTest(changes=changes):
                assert self.client.post(self.create, {**data, **changes}).status_code == 400
        assert not APException.objects.exists()
        assert self.client.post(self.create, {**data, "invoice_revision": 0}).status_code == 409
        assert self.client.post(self.create, {**data, "currency": "", "disputed_amount": ""}).status_code == 302
        assert APException.objects.get().disputed_amount is None

    def test_read_write_scope_and_non_invoice_guard(self) -> None:
        order = DocumentFactory.create(source=self.invoice.source)
        assert self.client.get(reverse("ap_exception_create", args=[order.pk])).status_code == 404
        case = self.open_case()
        detail = reverse("ap_exception_detail", args=[case.pk])
        viewer = grant(UserFactory.create(), "view_document", "change_document")
        self.client.force_login(viewer)
        assert self.client.get(detail).status_code == 404
        self.assertNotContains(self.client.get(self.queue), "Purchasing")
        self.invoice.source.viewers.add(viewer)
        self.assertContains(self.client.get(detail), "Purchasing")
        self.assertNotContains(self.client.get(detail), "Save update")
        assert self.client.post(self.create, self.fields).status_code == 403
        assert self.client.post(detail, {"action": "resolve"}).status_code == 403
        Document.objects.filter(pk=self.invoice.pk).update(paperless_id=10)
        self.assertNotContains(self.client.get(self.queue), "Purchasing")
        assert self.client.get(detail).status_code == 404
