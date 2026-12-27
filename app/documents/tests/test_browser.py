import logging
import os
import secrets
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from django.db.models import Count
from django.test import override_settings

from documents.management.commands.build_stack import build
from documents.models import Source


@skipUnless(os.environ.get("LAB_BROWSER") == "1", "Set LAB_BROWSER=1 to run the Edge test")
@override_settings(LAB_REPOSITORY_URL="")
class BrowserTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def run_browser(self, *stacks: Path) -> None:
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
            ["node", "browser.cjs", self.live_server_url, *stacks],  # noqa: S607 -- node from the developer PATH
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
                if not stacks:
                    Source.objects.get(filename="exceptions.pdf").viewers.add(viewer)
                browser.communicate("processed\n", timeout=120)
                assert browser.returncode == 0
            finally:
                if browser.poll() is None:
                    browser.kill()

    def test_upload_review_and_export(self) -> None:
        self.run_browser()
        corrected = Source.objects.get(filename="exceptions.pdf").documents.get(active=True, pages=[1])
        assert corrected.state == "Indexed"
        assert corrected.links.get(reviewed=True).key == "000345-A"
        approved = corrected.event_set.get(action="approve").before
        assert approved is not None
        assert approved["headers"]["PO_NUMBER"] == []

    def test_large_qr_batch(self) -> None:
        with TemporaryDirectory() as folder:
            keys = {}
            for name, count, scan in (("digital.pdf", 1000, False), ("scan.pdf", 200, True)):
                data, groups, _ = build(count, seed=42, scan=scan)
                path = Path(folder) / name
                path.write_bytes(data)
                keys[path] = groups
            start = perf_counter()
            self.run_browser(*keys)
            logger = logging.getLogger(__name__)
            logger.info("Browser and worker completed in %.1f seconds", perf_counter() - start)
            for path, groups in keys.items():
                source = Source.objects.get(filename=path.name)
                assert (source.state, source.segmented_by, source.attempts) == ("Processed", "qr", 1)
                assert bytes(source.data) == path.read_bytes()
                docs = (
                    source.documents.filter(active=True).order_by("group_position").annotate(runs_count=Count("runs"))
                )
                assert list(docs.values_list("pages", "runs_count")) == [(pages, 1) for pages in groups]
                assert len(source.analysis) == groups[-1][-1]
                logger.info(
                    "%s: %d pages, %d OCR pages, %d bytes",
                    path.name,
                    len(source.analysis),
                    sum(page.get("method") == "offline_ocr" for page in source.analysis),
                    path.stat().st_size,
                )
                if path.name == "scan.pdf":
                    assert all("image_only" in page["issues"] for page in source.analysis)
