"""Typed environment configuration (Pydantic v2) for every settings module."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class LabConfig(BaseSettings):
    """Loopback lab configuration, read from `.local/lab.env` and `LAB_*` variables."""

    model_config = SettingsConfigDict(env_prefix="LAB_", extra="ignore")

    secret: SecretStr
    password: SecretStr
    receiver_names: str = "Pacoa"
    enable_repository: bool = False


class DatabaseConfig(BaseSettings):
    """PostgreSQL connection settings, read from variables with the given prefix."""

    model_config = SettingsConfigDict(extra="ignore")

    name: str = "documents"
    user: str = "documents"
    password: SecretStr = SecretStr("")
    host: str = "127.0.0.1"
    port: int = 5432

    def django(self) -> dict[str, object]:
        """Return the Django `DATABASES["default"]` entry."""
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": self.name,
            "USER": self.user,
            "PASSWORD": self.password.get_secret_value(),
            "HOST": self.host,
            "PORT": self.port,
        }


class TestDatabaseConfig(DatabaseConfig):
    """Disposable test database (`just db`), overridable with `TEST_DB_*`."""

    model_config = SettingsConfigDict(env_prefix="TEST_DB_", extra="ignore")

    user: str = "postgres"
    password: SecretStr = SecretStr("postgres")
    port: int = 55439


class ProductionConfig(BaseSettings):
    """Production configuration, read from `DJANGO_*` variables only."""

    model_config = SettingsConfigDict(env_prefix="DJANGO_", extra="ignore")

    secret_key: SecretStr
    allowed_hosts: list[str]
    receiver_names: str = "Pacoa"


class PilotConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LAB_", extra="ignore")

    standalone: bool = False


class ProductionDatabaseConfig(DatabaseConfig):
    """Production database, read from `DJANGO_DB_*` variables."""

    model_config = SettingsConfigDict(env_prefix="DJANGO_DB_", extra="ignore")
