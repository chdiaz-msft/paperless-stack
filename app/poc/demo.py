"""Separate local database for the synthetic walkthrough, never linked to Paperless."""

from poc.settings.dev import *  # noqa: F403 -- the walkthrough extends the loopback lab settings
from poc.settings.dev import DATABASES

DATABASES = {"default": {**DATABASES["default"], "NAME": "documents_demo"}}
LAB_DEMO = True
LAB_REPOSITORY_URL = LAB_REPOSITORY_TOKEN = ""
LAB_MAPPING = {}
SESSION_COOKIE_NAME = "document_demo_session"
CSRF_COOKIE_NAME = "document_demo_csrf"
