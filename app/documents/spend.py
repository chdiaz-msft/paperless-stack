"""One serialized hosting ledger. No inference charges enter this forecast."""

import logging
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from http import HTTPStatus

from django.conf import settings
from django.db import DatabaseError, transaction
from django.http import FileResponse, HttpRequest, HttpResponse, HttpResponseBase, StreamingHttpResponse
from django.urls import reverse
from django.utils import timezone

from .models import HostingBudget

MAX_PAGES = 1000
MAX_BYTES = 25_000_000_000
MAX_REQUESTS = 100_000
MAX_DOWNLOADS = 5000
MAX_EGRESS = 25_000_000_000
MAX_EXPORT = 16 * 1024 * 1024
ALERT, PAUSE, RESTRICT = 70, 80, 90
logger = logging.getLogger(__name__)


class LimitReached(Exception):  # noqa: N818 -- quota decision, not a service error
    pass


def month() -> date:
    return timezone.now().date().replace(day=1)


def work_allowed() -> bool:
    if not settings.LAB_STANDALONE:
        return True
    return HostingBudget.objects.filter(pk=1, month=month(), paused=False, projected_usd__lt=PAUSE).exists()


def locked_budget() -> HostingBudget:
    try:
        return HostingBudget.objects.select_for_update().get(pk=1, month=month())
    except HostingBudget.DoesNotExist:
        raise LimitReached from None


def forecast(budget: HostingBudget, amount: Decimal, *, review: bool = False) -> None:
    previous = budget.projected_usd
    budget.projected_usd = amount.quantize(Decimal("0.000001"))
    budget.paused |= budget.projected_usd >= PAUSE
    budget.restricted |= budget.projected_usd >= RESTRICT
    budget.save()
    for threshold in (ALERT, PAUSE, RESTRICT):
        if (review or previous < threshold) and budget.projected_usd >= threshold:
            logger.warning("Hosting forecast reached $%d; operator review required.", threshold)


def charge_archive(budget: HostingBudget, size: int, pages: int) -> None:
    if budget.paused or budget.pages + pages > MAX_PAGES or budget.original_bytes + size > MAX_BYTES:
        raise LimitReached
    budget.pages += pages
    budget.original_bytes += size
    # Hot + Cool copies; include transaction allowance even on retries.
    forecast(budget, budget.projected_usd + Decimal("0.001") + Decimal(size) * Decimal("0.0284") / 10**9)


@transaction.atomic
def charge_request(*, download: bool) -> None:
    budget = locked_budget()
    if budget.requests >= MAX_REQUESTS:
        raise LimitReached
    budget.requests += 1
    if download:
        if budget.restricted or budget.downloads >= MAX_DOWNLOADS:
            raise LimitReached
        budget.downloads += 1
    forecast(budget, budget.projected_usd + Decimal("0.00001"))


@transaction.atomic
def charge_egress(size: int) -> None:
    budget = locked_budget()
    if budget.egress + size > MAX_EGRESS:
        raise LimitReached
    budget.egress += size
    forecast(budget, budget.projected_usd + Decimal(size) * Decimal("0.10") / 10**9)


def response_size(response: HttpResponseBase) -> int:
    if isinstance(response, FileResponse):
        return int(response["Content-Length"])
    if isinstance(response, StreamingHttpResponse):
        # Bound exports before sending headers: never return a silently truncated CSV.
        body = bytearray()
        for chunk in response:
            if len(body) + len(chunk) > MAX_EXPORT:
                raise LimitReached
            body.extend(chunk)
        response.streaming_content = [bytes(body)]
        return len(body)
    if isinstance(response, HttpResponse):
        return len(response.content)
    raise LimitReached


class SpendMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        if not settings.LAB_STANDALONE or not request.user.is_authenticated or request.path == reverse("logout"):
            return self.get_response(request)
        download = (
            request.path == reverse("export")
            or request.path_info.startswith("/sources/")
            or request.GET.get("pdf") == "group"
        )
        try:
            charge_request(download=download)
            response = self.get_response(request)
            if request.method == "GET" and response.status_code < HTTPStatus.BAD_REQUEST:
                try:
                    charge_egress(response_size(response))
                except (LimitReached, DatabaseError):
                    response.close()
                    raise
        except (LimitReached, DatabaseError):
            return HttpResponse("Hosting limit reached or unavailable. Contact the operator.", status=429)
        return response
