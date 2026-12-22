from urllib.parse import urlsplit
from uuid import UUID

from django.conf import settings
from django.db.models import Q, QuerySet

from .models import Document, Source
from .paperless import Client, PaperlessError
from .types import AnyUser


def _local_sources(user: AnyUser) -> QuerySet[Source]:
    if not user.is_authenticated or not user.is_active or not user.has_perm("documents.view_document"):
        return Source.objects.none()
    return Source.objects.filter(Q(owner=user) | Q(viewers=user)).distinct()


def repository_grant(doc: Document, user: AnyUser, *, change: bool = False) -> bool:
    if doc.paperless_id is None:
        return True
    if type(doc.paperless_id) is not int or doc.paperless_id <= 0:
        return False
    username = user.get_username()
    try:
        url = settings.LAB_REPOSITORY_URL
        operator = settings.LAB_MAPPING["operators"][username]
        target = urlsplit(url)
        if (
            type(operator) is not int
            or operator <= 0
            or target.scheme not in ("http", "https")
            or not target.port
            or target.netloc not in (f"127.0.0.1:{target.port}", f"[::1]:{target.port}")
            or target.path not in ("", "/")
        ):
            return False
        client = Client(url, settings.LAB_REPOSITORY_TOKEN)
        identity = client._json("GET", f"users/{operator}/")
        if (
            not isinstance(identity, dict)
            or type(identity.get("id")) is not int
            or identity["id"] != operator
            or identity.get("username") != username
            or identity.get("is_active") is not True
        ):
            return False
        return client.allowed(doc.paperless_id, username, change=change) is True
    except (KeyError, TypeError, ValueError, PaperlessError):
        return False


def sources(user: AnyUser) -> QuerySet[Source]:
    return _local_sources(user).exclude(pk__in=restricted_sources(user))


def visible(user: AnyUser) -> QuerySet[Document]:
    return Document.objects.filter(active=True, source__in=sources(user))


def restricted_sources(user: AnyUser) -> set[UUID]:
    # An original can contain several documents. Do not expose its other pages
    # through the PDF viewer if any mapped repository grant is missing.
    linked = Document.objects.filter(source__in=_local_sources(user), paperless_id__isnull=False)
    return {doc.source_id for doc in linked if not repository_grant(doc, user)}


def editable(doc: Document, user: AnyUser) -> bool:
    if (
        not doc.active
        or doc.source.owner_id != user.pk
        or not user.is_active
        or not user.has_perms(("documents.view_document", "documents.change_document"))
    ):
        return False
    linked = doc.source.documents.filter(paperless_id__isnull=False)
    return all(repository_grant(item, user) and repository_grant(item, user, change=True) for item in linked)
