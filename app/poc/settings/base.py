"""Settings shared by every environment. Environment modules set secrets and databases."""

import mimetypes
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOCAL = BASE_DIR / ".local"

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
ROOT_URLCONF = "poc.urls"
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_migration_linter",
    "documents",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "documents.pilot.pilot_context",
            ]
        },
    }
]
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = LOGOUT_REDIRECT_URL = "/"
STATIC_URL = "/static/"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Fingerprinted URLs: browsers must never run stale review code after an update.
    "staticfiles": {"BACKEND": "documents.storage.FingerprintedStorage"},
}
STATICFILES_DIRS = [(str(Path("pdfjs") / "build"), BASE_DIR / "node_modules/pdfjs-dist/build")]
mimetypes.add_type("text/javascript", ".mjs")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True

LAB_RECEIVER_NAMES: list[str] = ["Pacoa"]
LAB_REPOSITORY_URL = ""
LAB_REPOSITORY_TOKEN = ""
LAB_MAPPING: dict[str, Any] = {}
LAB_STANDALONE = False

# django-migration-linter: migrations that predate the guardrails are listed in
# GUARDRAILS_TODO.md; new migrations are always linted.
MIGRATION_LINTER_OPTIONS: dict[str, Any] = {
    "sql_analyser": "postgresql",
    # New migrations must be clean: warnings (e.g. non-concurrent indexes) fail too.
    "warnings_as_errors": True,
    # Already-applied history predating the linter; see GUARDRAILS_TODO.md. Never add new names.
    "ignore_name": [
        "0002_document_extraction_issues_document_group_position",
        "0003_po_link_provenance",
        "0004_structured_rows",
        "0005_search_indexes",
    ],
}


def receiver_names(raw: str) -> list[str]:
    """Split the `;`-separated receiver list from configuration."""
    return [name.strip() for name in raw.split(";") if name.strip()]
