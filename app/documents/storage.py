"""Static URLs carry a content fingerprint, so browsers never run stale review code.

The lab serves static files straight from the app (runserver --insecure) with no
cache headers, so browsers reuse them heuristically: after an update, a reviewer
could keep running the old review.js against the new server. Pages are never
cached, so a changed file now always arrives under a new URL.
"""

import hashlib
import os
from typing import ClassVar

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


class FingerprintedStorage(StaticFilesStorage):
    _hashes: ClassVar[dict[tuple[str, int], str]] = {}

    def url(self, name: str | None) -> str:
        url = super().url(name)
        path = finders.find(name) if name else None
        if not path:
            return url
        key = (path, os.stat(path).st_mtime_ns)
        if key not in self._hashes:
            with open(path, "rb") as file:
                self._hashes[key] = hashlib.sha256(file.read()).hexdigest()[:12]
        return f"{url}?v={self._hashes[key]}"
