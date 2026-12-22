"""Typing helpers for tests."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # django-stubs' type for test-client responses (adds .context, .json(), ...).
    from django.test.client import _MonkeyPatchedWSGIResponse as ClientResponse
else:
    from django.http import HttpResponse as ClientResponse

__all__ = ["ClientResponse"]
