from django.apps import AppConfig
from typing_extensions import override


class DocumentsConfig(AppConfig):
    name = "documents"
    default_auto_field = "django.db.models.BigAutoField"

    @override
    def ready(self) -> None:
        from documents import checks, llm_models  # noqa: F401, PLC0415 -- register system checks and model work
