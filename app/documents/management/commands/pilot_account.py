"""Operator-only provisioning. Passwords never pass through command arguments."""

from getpass import getpass
from typing import Any

from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from typing_extensions import override

from documents.pilot import MAX_USERS, PILOT_GROUP


class Command(BaseCommand):
    help = "Create, reset or disable a named pilot account."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("username")
        parser.add_argument("--disable", action="store_true")

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.LAB_STANDALONE:
            raise CommandError("Requires standalone mode.")
        username = User.normalize_username(options["username"])
        password = ""
        if not options["disable"]:
            password = getpass("New password: ")
            if not password or password != getpass("Confirm password: "):
                raise CommandError("Enter matching non-empty passwords.")
        with transaction.atomic():
            group, _ = Group.objects.select_for_update().get_or_create(name=PILOT_GROUP)
            user = User.objects.filter(username=username).first()
            if user and not user.groups.filter(pk=group.pk).exists():
                raise CommandError("Not a pilot account.")
            if options["disable"]:
                if not user:
                    raise CommandError("Unknown account.")
                user.is_active = False
                user.set_unusable_password()
                user.save()
                return
            user = user or User(username=username)
            if User.objects.filter(is_active=True).exclude(pk=user.pk).count() >= MAX_USERS:
                raise CommandError("Five active accounts already exist.")
            try:
                validate_password(password, user)
                user.set_password(password)
                user.is_active = True
                user.full_clean()
            except ValidationError as exc:
                raise CommandError("; ".join(exc.messages)) from None
            user.save()
            group.permissions.set(
                Permission.objects.filter(
                    content_type__app_label="documents", codename__in=["view_document", "change_document"]
                )
            )
            user.groups.add(group)
