from decimal import Decimal
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.db.models import Sum
from typing_extensions import override

from documents.models import Archive, HostingBudget
from documents.spend import PAUSE, forecast, month

FIXED_USD = Decimal("46.80")
MAX_FORECAST = Decimal("99999999")


class Command(BaseCommand):
    help = "Review full-month hosting forecast including both archives, excluding inference. Required each UTC month."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--projected-usd", type=Decimal, required=True)
        parser.add_argument("--resume", action="store_true", help="Clear sticky controls after operator review.")

    @override
    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        estimate: Decimal = options["projected_usd"]
        if not estimate.is_finite() or not 0 <= estimate <= MAX_FORECAST:
            raise CommandError("Invalid USD estimate.")
        budget = HostingBudget.objects.select_for_update().filter(pk=1).first()
        current = month()
        if budget is None:
            budget = HostingBudget(pk=1, month=current, projected_usd=FIXED_USD)
        charged = Archive.objects.aggregate(total=Sum("size"))["total"] or 0
        if budget.original_bytes != charged or budget.month > current:
            raise CommandError("Reconcile ledger and reservations before continuing.")
        if budget.month != current:
            budget.month = current
            budget.pages = budget.egress = budget.requests = budget.downloads = 0
            budget.paused = True
        if options["resume"]:
            if estimate >= PAUSE:
                raise CommandError("Cannot resume at or above the pause threshold.")
            budget.paused = budget.restricted = False
        floor = FIXED_USD + Decimal(charged) * Decimal("0.0284") / 10**9
        forecast(budget, max(floor, estimate), review=True)
        self.stdout.write(
            f"{current:%Y-%m} hosting ${budget.projected_usd:.2f}; paused={budget.paused} "
            f"restricted={budget.restricted} pages={budget.pages} originals={charged} bytes "
            f"requests={budget.requests} downloads={budget.downloads} egress={budget.egress} bytes"
        )
