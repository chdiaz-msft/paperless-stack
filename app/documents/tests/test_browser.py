import os
import secrets
import subprocess
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from django.test import override_settings

from documents.models import Source


@skipUnless(os.environ.get("LAB_BROWSER") == "1", "Set LAB_BROWSER=1 to run the Edge test")
@override_settings(LAB_REPOSITORY_URL="", LAB_DEMO=True)
class BrowserTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def test_upload_review_and_export(self) -> None:
        password = secrets.token_urlsafe(32)
        user = get_user_model().objects.create_user("reviewer", password=password)
        user.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="documents",
                codename__in=["view_document", "change_document"],
            )
        )
        viewer = get_user_model().objects.create_user("observer", password=password)
        viewer.user_permissions.add(
            Permission.objects.get(content_type__app_label="documents", codename="view_document")
        )
        with subprocess.Popen(  # noqa: S603 -- opt-in (LAB_BROWSER=1) e2e test runs the local driver
            ["node", "browser.cjs", self.live_server_url],  # noqa: S607 -- node from the developer PATH
            cwd=settings.BASE_DIR,
            env={**os.environ, "LAB_BROWSER_PASSWORD": password},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as browser:
            try:
                assert browser.stdout is not None
                assert browser.stdout.readline().strip() == "uploaded"
                call_command("worker", once=True)
                Source.objects.get(filename="exceptions.pdf").viewers.add(viewer)
                browser.communicate("processed\n", timeout=120)
                assert browser.returncode == 0
                corrected = Source.objects.get(filename="exceptions.pdf").documents.get(active=True, pages=[1])
                assert corrected.state == "Indexed"
                assert corrected.links.get(reviewed=True).key == "000345-A"
                approved = corrected.event_set.get(action="approve").before
                assert approved is not None
                assert approved["headers"]["PO_NUMBER"] == []
            finally:
                if browser.poll() is None:
                    browser.kill()
