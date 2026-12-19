"""Loopback-only evaluation installation. No shared stack configuration is inherited."""

import json

from poc.settings.base import *  # noqa: F403 -- settings modules extend the shared base by design
from poc.settings.base import LOCAL, receiver_names
from poc.settings.config import DatabaseConfig, LabConfig

_lab = LabConfig(_env_file=LOCAL / "lab.env")  # type: ignore[call-arg]  # pydantic-settings init kwarg not in stubs

SECRET_KEY = _lab.secret.get_secret_value()
DATABASES = {
    "default": DatabaseConfig(password=_lab.password, port=55438).django(),
}
LAB_RECEIVER_NAMES = receiver_names(_lab.receiver_names)
if _lab.enable_repository:
    LAB_REPOSITORY_URL = "http://127.0.0.1:58081"
    LAB_REPOSITORY_TOKEN = (LOCAL / "repository.token").read_text().strip()
    LAB_MAPPING = json.loads((LOCAL / "repository-mapping.json").read_text())
