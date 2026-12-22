"""Loopback-only evaluation installation. No shared stack configuration is inherited."""
import json
import mimetypes
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL = BASE_DIR / ".local"
config = dict(line.split("=", 1) for line in (LOCAL / "lab.env").read_text().splitlines() if line)
SECRET_KEY = config["LAB_SECRET"]
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
ROOT_URLCONF = "poc.urls"
INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles", "documents",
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
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql", "NAME": "documents",
    "USER": "documents", "PASSWORD": config["LAB_PASSWORD"],
    "HOST": "127.0.0.1", "PORT": 55438,
}}
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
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
LAB_RECEIVER_NAMES = [name.strip() for name in config.get("LAB_RECEIVER_NAMES", "Pacoa").split(";") if name.strip()]
LAB_REPOSITORY_URL = ""
LAB_REPOSITORY_TOKEN = ""
LAB_MAPPING = {}
if os.environ.get("LAB_ENABLE_REPOSITORY") == "1":
    LAB_REPOSITORY_URL = "http://127.0.0.1:58081"
    LAB_REPOSITORY_TOKEN = (LOCAL / "repository.token").read_text().strip()
    LAB_MAPPING = json.loads((LOCAL / "repository-mapping.json").read_text())
