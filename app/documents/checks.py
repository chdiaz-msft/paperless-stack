"""Project system checks: run by `manage.py check` (and so by `just check`)."""

from collections.abc import Callable, Iterator, Sequence
from typing import Any

from django.apps import AppConfig, apps
from django.conf import settings
from django.contrib.auth.mixins import AccessMixin
from django.core.checks import CheckMessage, Error, Tags, register
from django.db import models
from django.urls import URLPattern, URLResolver, get_resolver

# Apps whose code lives in this repository; third-party apps are not ours to police.
FIRST_PARTY = ("documents",)


def _first_party(app_configs: Sequence[AppConfig] | None) -> list[AppConfig]:
    configs = app_configs if app_configs is not None else list(apps.get_app_configs())
    return [config for config in configs if config.name in FIRST_PARTY]


@register(Tags.models)
def models_define_str(app_configs: Sequence[AppConfig] | None = None, **_kwargs: Any) -> list[CheckMessage]:  # noqa: ANN401 -- Django check signature
    errors: list[CheckMessage] = []
    for config in _first_party(app_configs):
        for model in config.get_models():
            defined = next(
                (klass for klass in model.__mro__ if "__str__" in vars(klass)),
                models.Model,
            )
            if defined in (models.Model, object):
                errors.append(
                    Error(
                        f"{model._meta.label} does not define __str__.",
                        hint="Return a short human-readable label; admin, logs and shells rely on it.",
                        obj=model,
                        id="documents.E001",
                    )
                )
    return errors


def _patterns(resolver: URLResolver, prefix: str = "") -> Iterator[tuple[str, URLPattern]]:
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            yield from _patterns(entry, prefix + str(entry.pattern))
        else:
            yield prefix + str(entry.pattern), entry


def declares_access(view: Callable[..., object]) -> bool:
    """True when a view states who may call it.

    Accepted declarations: user_passes_test/login_required/permission_required
    (they stamp ``redirect_field_name``; functools.wraps carries it outward),
    an AccessMixin class-based view, or an explicit ``@login_not_required``.
    """
    if hasattr(view, "redirect_field_name") or getattr(view, "login_required", None) is False:
        return True
    view_class = getattr(view, "view_class", None)
    return isinstance(view_class, type) and issubclass(view_class, AccessMixin)


def _label(view: Callable[..., object]) -> str:
    target = getattr(view, "view_class", view)
    return f"{target.__module__}.{target.__qualname__}"


@register(Tags.urls)
def views_declare_access(app_configs: Sequence[AppConfig] | None = None, **_kwargs: Any) -> list[CheckMessage]:  # noqa: ANN401 -- Django check signature
    if app_configs is not None and not _first_party(app_configs):
        return []
    resolver = get_resolver(getattr(settings, "ROOT_URLCONF", None))
    return [
        Error(
            f"URL '{route}' ({_label(pattern.callback)}) declares no access policy.",
            hint="Decorate it with @login_required/@permission_required, use an AccessMixin, "
            "or mark it public with @login_not_required.",
            obj=pattern.callback,
            id="documents.E002",
        )
        for route, pattern in _patterns(resolver)
        if not declares_access(pattern.callback)
    ]
