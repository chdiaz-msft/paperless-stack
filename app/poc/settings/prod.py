"""Production settings: everything from `DJANGO_*` variables, hardened for `check --deploy`."""

from poc.settings.base import *  # noqa: F403 -- settings modules extend the shared base by design
from poc.settings.base import BASE_DIR, INSTALLED_APPS, MIDDLEWARE, receiver_names
from poc.settings.config import PilotConfig, ProductionConfig, ProductionDatabaseConfig

_config = ProductionConfig()

DEBUG = False
SECRET_KEY = _config.secret_key.get_secret_value()
ALLOWED_HOSTS = _config.allowed_hosts
DATABASES = {"default": ProductionDatabaseConfig().django()}
LAB_RECEIVER_NAMES = receiver_names(_config.receiver_names)
LAB_STANDALONE = PilotConfig().standalone
STATIC_ROOT = BASE_DIR / "staticfiles"
INSTALLED_APPS = [app for app in INSTALLED_APPS if app != "django_migration_linter"]
MIDDLEWARE = [MIDDLEWARE[0], "whitenoise.middleware.WhiteNoiseMiddleware", *MIDDLEWARE[1:]]
if LAB_STANDALONE:
    AUTHENTICATION_BACKENDS = ["documents.pilot.PilotBackend"]
    DATABASES["default"]["OPTIONS"] = {"sslmode": "verify-full", "sslrootcert": "/etc/ssl/certs/ca-certificates.crt"}
    MIDDLEWARE = [*MIDDLEWARE, "documents.pilot.PilotMiddleware", "documents.spend.SpendMiddleware"]
    AUTH_PASSWORD_VALIDATORS = [
        {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 14}},
        {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
        {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
        {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    ]
    SESSION_COOKIE_AGE = 28800
    SESSION_EXPIRE_AT_BROWSER_CLOSE = True
    DATA_UPLOAD_MAX_NUMBER_FILES = 5

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
X_FRAME_OPTIONS = "DENY"
