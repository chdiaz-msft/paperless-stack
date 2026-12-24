"""factory_boy factories for integration tests (real DB rows, no mocks)."""

import hashlib

from django.contrib.auth.models import Permission, User
from factory.declarations import LazyFunction, Sequence, SubFactory
from factory.django import DjangoModelFactory

from documents.models import Document, POReference, Source


class UserFactory(DjangoModelFactory[User]):
    class Meta:
        model = User

    username = Sequence(lambda n: f"user{n}")


def grant(user: User, *codenames: str) -> User:
    """Give `user` the named documents.* permissions."""
    user.user_permissions.add(*Permission.objects.filter(content_type__app_label="documents", codename__in=codenames))
    return user


class SourceFactory(DjangoModelFactory[Source]):
    class Meta:
        model = Source

    owner = SubFactory(UserFactory)
    filename = Sequence(lambda n: f"source-{n}.pdf")
    data = b""
    sha256 = Sequence(lambda n: hashlib.sha256(str(n).encode()).hexdigest())


class DocumentFactory(DjangoModelFactory[Document]):
    class Meta:
        model = Document

    source = SubFactory(SourceFactory)
    pages = LazyFunction(lambda: [1])
    doc_type = "Purchase Order"
    headers = LazyFunction(lambda: {"PO_NUMBER": ["0001"]})


class POReferenceFactory(DjangoModelFactory[POReference]):
    class Meta:
        model = POReference

    document = SubFactory(DocumentFactory)
    key = "0001"
