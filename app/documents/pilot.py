"""Access controls for the single-instance client pilot."""

import hashlib
import os
from collections.abc import Callable

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse
from django.views.decorators.http import require_GET
from typing_extensions import override

MAX_USERS = 5
PILOT_GROUP = "Document Lab pilot"
MAX_ATTEMPTS = 8
WINDOW = 300


def pilot_context(_request: HttpRequest) -> dict[str, bool]:
    return {"standalone": settings.LAB_STANDALONE}


@login_not_required
@require_GET
def health(_request: HttpRequest) -> HttpResponse:
    User.objects.exists()
    release = os.environ.get("LAB_RELEASE", "local")
    intake = os.environ.get("LAB_INTAKE_ENABLED", "false").lower()
    return HttpResponse(f"ready {release} {intake}", content_type="text/plain", headers={"Cache-Control": "no-store"})


class PilotBackend(ModelBackend):
    @override
    def user_can_authenticate(self, user: User | AnonymousUser | None) -> bool:
        return (
            isinstance(user, User)
            and user.is_active
            and user.groups.filter(name=PILOT_GROUP).exists()
            and User.objects.filter(is_active=True).count() <= MAX_USERS
        )


def _over_limit(key: str, limit: int) -> bool:
    cache.add(key, 0, WINDOW)
    try:
        return bool(cache.incr(key) > limit)
    except ValueError:
        return True


class PilotMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path_info == settings.LOGIN_URL and request.method == "POST":
            name = request.POST.get("username", "").strip().casefold()
            key = "pilot-login:" + hashlib.sha256(name.encode()).hexdigest()
            if _over_limit("pilot-logins", MAX_USERS * MAX_ATTEMPTS) or _over_limit(key, MAX_ATTEMPTS):
                return HttpResponse("Try again later.", status=429, headers={"Retry-After": str(WINDOW)})
        return self.get_response(request)
