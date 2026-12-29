from pathlib import Path
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser
from typing_extensions import override

from documents.storage import CONTAINERS, ArchiveError, recover


class Command(BaseCommand):
    help = "Restore one original and its manifest from one archive, without the application database."
    requires_system_checks = ()

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("scope", choices=CONTAINERS)
        parser.add_argument("id", type=UUID)
        parser.add_argument("directory", type=Path)

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        pk = options["id"]
        try:
            metadata, data = recover(options["scope"], pk)
        except ArchiveError:
            raise CommandError("Could not verify the manifest and original.") from None
        target: Path = options["directory"] / str(pk)
        target.mkdir(mode=0o700)
        (target / "original.pdf").write_bytes(data)
        (target / "manifest.json").write_bytes(metadata)
        self.stdout.write(f"Verified {pk}")
