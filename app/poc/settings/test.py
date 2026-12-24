"""Test settings: no local secrets, disposable PostgreSQL, N+1 detection raises."""

from poc.settings.base import *  # noqa: F403 -- settings modules extend the shared base by design
from poc.settings.base import INSTALLED_APPS, MIDDLEWARE
from poc.settings.config import TestDatabaseConfig

SECRET_KEY = "test-only-not-secret"  # noqa: S105 -- fixed key for the test suite only
DATABASES = {"default": TestDatabaseConfig().django()}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

INSTALLED_APPS = [*INSTALLED_APPS, "django_migration_linter", "zeal"]
MIDDLEWARE = [*MIDDLEWARE, "zeal.middleware.zeal_middleware"]
ZEAL_RAISE = True
# Debt (GUARDRAILS_TODO.md): views.intake calls Source.get_or_create once per
# uploaded file inside a savepoint. Remove once intake does a bulk hash lookup.
ZEAL_ALLOWLIST = [{"model": "documents.Source", "field": "get()"}]
