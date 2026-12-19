"""Production settings: everything from `DJANGO_*` variables, hardened for `check --deploy`."""

from poc.settings.base import *  # noqa: F403 -- settings modules extend the shared base by design
from poc.settings.base import receiver_names
from poc.settings.config import ProductionConfig, ProductionDatabaseConfig

_config = ProductionConfig()  # type: ignore[call-arg]  # values come from the environment

DEBUG = False
SECRET_KEY = _config.secret_key.get_secret_value()
ALLOWED_HOSTS = _config.allowed_hosts
DATABASES = {"default": ProductionDatabaseConfig().django()}
LAB_RECEIVER_NAMES = receiver_names(_config.receiver_names)

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
X_FRAME_OPTIONS = "DENY"
