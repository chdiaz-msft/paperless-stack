import json
from datetime import UTC, datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db.models import Count, Sum
from typing_extensions import override

from documents.llm_models import ModelAttempt


class Command(BaseCommand):
    help = "Report metered Mini tokens and estimated USD, excluding hosting. Defaults to the current UTC month."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--month", default=datetime.now(UTC).strftime("%Y-%m"), metavar="YYYY-MM")

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        try:
            start = datetime.strptime(options["month"], "%Y-%m").replace(tzinfo=UTC)
        except ValueError:
            raise CommandError("Use YYYY-MM for the reporting month.") from None
        attempts = ModelAttempt.objects.filter(created_at__year=start.year, created_at__month=start.month)
        totals = attempts.aggregate(
            attempts=Count("pk"),
            jobs=Count("job_id", distinct=True),
            metered=Count("input_tokens"),
            input_tokens=Sum("input_tokens", default=0),
            cached_tokens=Sum("cached_tokens", default=0),
            output_tokens=Sum("output_tokens", default=0),
            reasoning_tokens=Sum("reasoning_tokens", default=0),
            estimated_usd=Sum("estimated_usd", default=0),
        )
        totals["month"] = options["month"]
        totals["unknown_usage"] = totals["attempts"] - totals["metered"]
        self.stdout.write(json.dumps(totals, default=str))
