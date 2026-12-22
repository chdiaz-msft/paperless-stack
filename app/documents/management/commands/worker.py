import time
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DatabaseError, close_old_connections
from typing_extensions import override

from documents.processing import process_one


class Command(BaseCommand):
    help = "Process queued local PDFs; --once drains currently available work."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--once", action="store_true")

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        while True:
            close_old_connections()
            try:
                processed = process_one()
            except DatabaseError:
                if options["once"]:
                    raise CommandError("Processing queue unavailable.") from None
                self.stderr.write("Processing queue unavailable. Retrying in five seconds.")
                time.sleep(5)
                continue
            if not processed:
                if options["once"]:
                    return
                time.sleep(1)
