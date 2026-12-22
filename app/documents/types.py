"""Shared type aliases for the documents app."""

from typing import Any, TypeAlias

from django.contrib.auth.models import AnonymousUser, User
from django.http import HttpRequest

# JSON objects stored in JSONFields or exchanged with Paperless; validated where used.
JSONObject: TypeAlias = dict[str, Any]
AnyUser: TypeAlias = User | AnonymousUser


class AuthenticatedHttpRequest(HttpRequest):
    """A request that `login_required` has already authenticated."""

    user: User
