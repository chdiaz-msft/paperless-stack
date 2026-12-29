from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from documents.ap_repeat_models import RepeatDecision
from documents.models import Document
from documents.tests.factories import DocumentFactory, UserFactory, grant

pytestmark = pytest.mark.django_db


@pytest.fixture
def clerk(client: Client) -> User:
    user = grant(UserFactory.create(), "view_document", "change_document")
    client.force_login(user)
    return user


def bill(owner: User, number: str | None = "001-A", vendor: str = "Example Supply", **kwargs: object) -> Document:
    return DocumentFactory.create(
        doc_type="Invoice", source__owner=owner, headers={"DOC_ID": number}, vendor=vendor, **kwargs
    )


def url(doc: Document) -> str:
    return reverse("ap_repeat", kwargs={"pk": doc.pk})


def post_data(invoice: Document, other: Document, outcome: str = "duplicate") -> dict[str, str | int]:
    return {"revision": invoice.revision, "other": str(other.pk), "other_revision": other.revision, "outcome": outcome}


def test_shortlist_and_evidence_use_visible_sources_and_exact_keys(client: Client, clerk: User) -> None:
    a = bill(clerk, state="Indexed", total_amount=Decimal("12.99"), doc_date=date(2026, 1, 2))
    b = bill(clerk, " 001-a ", vendor="Example SUPPLY", total_amount=0, doc_date=date(2026, 1, 8))
    for number in ("1-A", "001A", "001_A", "", None):
        bill(clerk, number)
    bill(clerk, vendor="Elsewhere")
    bill(clerk, active=False)
    hidden = bill(UserFactory.create())
    DocumentFactory.create(doc_type="Purchase Order", source__owner=clerk, headers=a.headers, vendor=a.vendor)
    c = bill(clerk, "same-source")
    DocumentFactory.create(doc_type="Invoice", source=c.source, headers=c.headers, vendor=c.vendor)

    page = client.get(reverse("ap_repeat_list")).context["page"]
    assert [group["source_count"] for group in page] == [2]
    response = client.get(url(a))
    assert list(response.context["matches"]) == [b]
    body = response.content.decode()
    for doc in (a, b):
        assert reverse("original", args=[doc.source_id]) in body
        assert str(doc.doc_date) in body
    assert "12.99" in body
    assert "0.00000000" in body
    assert "Provisional headers" in body
    assert hidden.source.filename not in body
    assert client.get(url(a), {"other": str(hidden.pk)}).status_code == 404
    assert client.get(url(hidden)).status_code == 404
    assert client.post(url(a), post_data(a, c)).status_code == 404


@pytest.mark.parametrize("outcome", RepeatDecision.Outcome.values)
def test_decision_is_symmetric_and_keeps_both_documents(client: Client, clerk: User, outcome: str) -> None:
    a, b = bill(clerk), bill(clerk)
    assert client.post(url(b), post_data(b, a, outcome)).status_code == 302
    assert client.post(url(a), post_data(a, b, outcome)).status_code == 302
    decision = RepeatDecision.objects.get()
    assert decision.first_id < decision.second_id
    assert decision.reviewer == clerk
    assert decision.outcome == outcome
    assert client.get(url(a)).context["decision"] == decision
    assert client.get(url(b)).context["decision"] == decision
    assert set(Document.objects.filter(active=True).values_list("state", "revision")) == {("Needs review", 1)}
    assert Document.objects.count() == 2


def test_revision_change_reopens_pair_and_refuses_stale_submissions(client: Client, clerk: User) -> None:
    a, b = bill(clerk), bill(clerk)
    original = post_data(a, b, "correction")
    assert client.post(url(a), original).status_code == 302
    assert client.post(url(a), post_data(a, b, "not_duplicate")).status_code == 409
    b.revision += 1
    b.save(update_fields=["revision"])
    assert client.post(url(a), original).status_code == 409
    assert client.get(url(a)).context["decision"] is None
    assert client.post(url(a), post_data(a, b, "not_duplicate")).status_code == 302
    assert set(RepeatDecision.objects.values_list("outcome", flat=True)) == {"not_duplicate", "correction"}


def test_shared_view_does_not_allow_a_decision_in_either_direction(client: Client, clerk: User) -> None:
    a = bill(clerk)
    b = bill(UserFactory.create())
    b.source.viewers.add(clerk)
    response = client.get(url(b))
    assert response.status_code == 200
    assert b"Open AP exception" not in response.content
    assert b"Record decision" not in response.content
    for first, second in ((a, b), (b, a)):
        assert client.post(url(first), post_data(first, second)).status_code == 403
    assert not RepeatDecision.objects.exists()


def test_denied_sibling_repository_grant_hides_whole_source(client: Client, clerk: User) -> None:
    a, b = bill(clerk), bill(clerk)
    DocumentFactory.create(source=b.source, paperless_id=918)
    assert not client.get(reverse("ap_repeat_list")).context["page"].object_list
    assert client.get(url(a)).context["other"] is None
    assert client.post(url(a), post_data(a, b)).status_code == 404
