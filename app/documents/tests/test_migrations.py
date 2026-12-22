"""Every documents migration must unapply and reapply cleanly on Postgres.

`lintmigrations` checks forward SQL for unsafe operations; this checks the other direction, so a rollback during
an incident is a known-good path rather than the first time the reverse code runs.
"""

import pytest
from django.core.management import call_command


@pytest.mark.django_db(transaction=True)
def test_documents_migrations_reverse_to_zero_and_reapply() -> None:
    try:
        call_command("migrate", "documents", "zero", verbosity=0)
    finally:
        # Always restore the schema so a failed reverse cannot cascade into unrelated tests.
        call_command("migrate", "documents", verbosity=0)
    # Exits non-zero if anything is left unapplied after the round trip.
    call_command("migrate", "--check", verbosity=0)
