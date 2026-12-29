"""Provision the separate walkthrough once; never reset edits or credentials."""

from typing import Any

import psycopg
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import BaseCommand, CommandError, call_command
from typing_extensions import override


class Command(BaseCommand):
    help = "Prepare the local synthetic walkthrough. Requires --settings=poc.demo."
    requires_system_checks = ()

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        db = settings.DATABASES["default"]
        if not getattr(settings, "LAB_DEMO", False) or db["NAME"] != "documents_demo" or settings.LAB_REPOSITORY_URL:
            raise CommandError("Use --settings=poc.demo for the separate synthetic database.")
        with psycopg.connect(
            dbname="postgres",
            host=str(db["HOST"]),
            port=str(db["PORT"]),
            user=str(db["USER"]),
            password=str(db["PASSWORD"]),
            autocommit=True,
        ) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db["NAME"],)).fetchone():
                conn.execute("CREATE DATABASE documents_demo")
        call_command("migrate", interactive=False, verbosity=0)
        operator = User.objects.filter(username="lab-operator").first()
        if not operator or not operator.has_usable_password():
            call_command("rehearse", apply=True)
            call_command("lab_accounts")
        self.stdout.write("Synthetic workspace ready. Sign in as lab-operator.")
