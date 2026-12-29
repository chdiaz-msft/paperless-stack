from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser
from typing_extensions import override

from documents.models import Archive
from documents.spend import LimitReached
from documents.storage import ArchiveError, reconcile


class Command(BaseCommand):
    help = "Finish a pending reservation from either verified copy, within the three-attempt limit."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        action = parser.add_mutually_exclusive_group(required=True)
        action.add_argument("id", type=UUID, nargs="?")
        action.add_argument("--pending", action="store_true", help="List unconfirmed IDs and attempt counts only.")

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        if options["pending"]:
            for pk, attempts in Archive.objects.filter(receipt=None).values_list("pk", "attempts").iterator():
                self.stdout.write(f"{pk} attempts={attempts}")
            return
        try:
            reconcile(options["id"])
        except (Archive.DoesNotExist, ArchiveError, LimitReached):
            raise CommandError("No receipt confirmed. Check reservation, quotas and archives.") from None
        self.stdout.write(f"Receipt {options['id']}")
