"""Run with Paperless manage.py shell and STAGING_CREDENTIALS set to JSON."""

import json
import os

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.sessions.models import Session
from guardian.shortcuts import assign_perm
from rest_framework.authtoken.models import Token


credentials = json.loads(os.environ["STAGING_CREDENTIALS"])
User = get_user_model()
Session.objects.all().delete()
Token.objects.all().delete()
apps.get_model("documents", "ShareLink").objects.all().delete()
apps.get_model("documents", "ShareLinkBundle").objects.all().delete()
for user in User.objects.all():
    user.set_unusable_password()
    user.save(update_fields=["password"])

demo, _ = User.objects.get_or_create(username="demo")
demo.set_password(credentials["library_password"])
demo.is_active = True
demo.is_staff = False
demo.is_superuser = False
demo.save()
assistant, _ = User.objects.get_or_create(username="staging-assistant")
assistant.is_active = True
assistant.is_staff = False
assistant.is_superuser = False
assistant.set_unusable_password()
assistant.save()
admin, _ = User.objects.get_or_create(username="staging-admin")
admin.set_password(credentials["admin_password"])
admin.is_active = True
admin.is_staff = True
admin.is_superuser = True
admin.save()

permissions = Permission.objects.filter(
    content_type__app_label="documents",
    codename__regex=r"^(view|add|change)_",
)
for user in [demo, assistant]:
    user.user_permissions.set(permissions)
    for model in apps.get_app_config("documents").get_models():
        model_permissions = permissions.filter(content_type__model=model._meta.model_name)
        if not hasattr(model, "owner"):
            continue
        for obj in model.objects.all():
            for permission in model_permissions:
                assign_perm(f"documents.{permission.codename}", user, obj)

Token.objects.create(user=assistant, key=credentials["assistant_token"])
print("Staging accounts configured; imported passwords, sessions and API tokens invalidated.")
