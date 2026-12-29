"""Query budgets for the key endpoints: counts are exact and must not grow with result size."""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from pytest_django import DjangoAssertNumQueries
from pytest_django.fixtures import Settings

from documents.models import Source
from documents.processing import group
from documents.tests.factories import POReferenceFactory, SourceFactory, UserFactory, grant

# Measured 2026-12-19; identical at 1 and 12 results. Lower them when you remove queries.
# SEARCH includes the exact-PO file's per-type count aggregate.
SEARCH, EXPORT, INTAKE, REVIEW = 10, 8, 6, 17

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("_no_repository")]


@pytest.fixture
def _no_repository(settings: Settings) -> None:
    settings.LAB_REPOSITORY_URL = ""


@pytest.fixture
def reader(client: Client) -> User:
    user = grant(UserFactory.create(), "view_document", "change_document")
    client.force_login(user)
    return user


def populate(owner: User, count: int) -> None:
    for _ in range(count):
        POReferenceFactory.create(document__source=SourceFactory.create(owner=owner), key="0001")


@pytest.mark.parametrize("count", [1, 12])
@pytest.mark.parametrize(
    "case",
    [("search", {"po": "0001"}, SEARCH), ("export", {"po": "0001"}, EXPORT), ("intake", {}, INTAKE)],
    ids=["search", "export", "intake"],
)
def test_list_endpoints_have_constant_query_budget(
    client: Client,
    reader: User,
    django_assert_num_queries: DjangoAssertNumQueries,
    case: tuple[str, dict[str, str], int],
    count: int,
) -> None:
    name, params, budget = case
    populate(reader, count)
    with django_assert_num_queries(budget):
        response = client.get(reverse(name), params)
        if hasattr(response, "streaming_content"):
            b"".join(response.streaming_content)
    assert response.status_code == 200


def test_review_query_budget(client: Client, reader: User, django_assert_num_queries: DjangoAssertNumQueries) -> None:
    page = {"text": "Purchase Order\nPO_NUMBER: 0001\nVENDOR_NAME: Seller\nDOC_DATE: 2026-01-01", "issues": []}
    source = Source.objects.create(owner=reader, analysis=[page], data=b"")
    doc = group(source, [[1]], "worker")[0]
    with django_assert_num_queries(REVIEW):
        response = client.get(reverse("review", args=[doc.pk]))
    assert response.status_code == 200
