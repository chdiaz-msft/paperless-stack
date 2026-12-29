import signal
from threading import Event, current_thread, main_thread
from types import FrameType
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DatabaseError, close_old_connections
from typing_extensions import override

from documents.llm import process_model
from documents.processing import process_one
from documents.spend import work_allowed


class Command(BaseCommand):
    help = "Process queued local PDFs; --once drains currently available work."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--once", action="store_true")

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        stop = Event()

        def shutdown(_signum: int, _frame: FrameType | None) -> None:
            stop.set()

        listen = not options["once"] and current_thread() is main_thread()
        if listen:
            previous = signal.signal(signal.SIGTERM, shutdown)
        try:
            self._drain(stop, once=options["once"])
        finally:
            if listen:
                signal.signal(signal.SIGTERM, previous)

    def _drain(self, stop: Event, *, once: bool) -> None:
        while not stop.is_set():
            close_old_connections()
            try:
                processed = work_allowed() and process_one()
                if not stop.is_set() and work_allowed():
                    processed = process_model() or processed
            except DatabaseError:
                if once:
                    raise CommandError("Processing queue unavailable.") from None
                self.stderr.write("Processing queue unavailable. Retrying in five seconds.")
                stop.wait(5)
                continue
            if not processed:
                if once:
                    return
                stop.wait(1)
