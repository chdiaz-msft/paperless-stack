"""Raw SQL access. The only module family allowed to use `django.db.connection` (TID251)."""

from django.db import connection

# Namespace for advisory locks that serialize claims on a Paperless document id.
_PAPERLESS_LOCK_NAMESPACE = 805


def lock_paperless_document(paperless_id: int) -> None:
    """Take a transaction-scoped advisory lock on a Paperless document id."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [_PAPERLESS_LOCK_NAMESPACE, paperless_id])
