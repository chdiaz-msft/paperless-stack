"""Raw SQL access. The only module family allowed to use `django.db.connection` (TID251)."""

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connection

# Namespace for advisory locks that serialize claims on a Paperless document id.
_PAPERLESS_LOCK_NAMESPACE = 805


@contextmanager
def migration_lock() -> Iterator[None]:
    """Serialize overlapping container startups across migration transaction boundaries."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(806, 1)")
        yield
    finally:
        # Startup owns this connection. Disconnect even on failure to release the session lock.
        connection.close()


def lock_paperless_document(paperless_id: int) -> None:
    """Take a transaction-scoped advisory lock on a Paperless document id."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [_PAPERLESS_LOCK_NAMESPACE, paperless_id])
