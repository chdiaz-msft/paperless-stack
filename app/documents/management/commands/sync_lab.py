import time
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import OperationalError, close_old_connections
from typing_extensions import override

from documents.models import Projection
from documents.sync import BlockedError, _configuration, recover, sync_once


class Command(BaseCommand):
    help = "Advance each pending isolated Paperless projection once."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--retry", type=UUID, help="Reconcile only this failed or interrupted projection UUID.")
        mode.add_argument("--watch", action="store_true", help="Poll pending projections every five seconds.")
        parser.add_argument(
            "--task-id", type=UUID, help="Supply a missing, completed Paperless task UUID with --retry."
        )

    @override
    def handle(  # noqa: C901 -- pre-existing; see GUARDRAILS_TODO.md
        self, *args: Any, **options: Any
    ) -> None:
        if settings.LAB_STANDALONE:
            raise CommandError("Repository publishing is disabled.")
        task_id = options["task_id"]
        if task_id and not options["retry"]:
            raise CommandError("--task-id requires --retry.")
        try:
            if options["retry"]:
                job = recover(options["retry"], *_configuration(), str(task_id) if task_id else None)
                if job.state == "Failed":
                    raise CommandError(job.error)
                self.stdout.write(f"{job.pk}: {job.state}")
                return
            reported: set[tuple[UUID, str, str]] = set()
            while True:
                try:
                    if options["watch"]:
                        close_old_connections()
                    sync_once()
                    current = set(
                        Projection.objects.filter(state__in=["Failed", "Running"]).values_list("pk", "state", "error")
                    )
                    for pk, state, error in current - reported:
                        self.stderr.write(f"{pk}: {state} {error}")
                    reported = current
                except OperationalError:
                    if not options["watch"]:
                        raise CommandError("Lab database unavailable.") from None
                    self.stderr.write("Lab database unavailable; retrying.")
                if not options["watch"]:
                    return
                time.sleep(5)
        except (ImproperlyConfigured, BlockedError) as exc:
            raise CommandError(str(exc)) from None
