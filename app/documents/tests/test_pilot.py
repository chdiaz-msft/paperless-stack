import os
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from documents import processing
from documents.models import Document, Projection, Source
from documents.pilot import MAX_ATTEMPTS, PilotMiddleware, health
from documents.tests.test_archive import PRIMARY, SECONDARY, FakeContainer
from documents.tests.test_intake import packet
from documents.tests.test_llm import response


@override_settings(LAB_STANDALONE=True, AUTHENTICATION_BACKENDS=["documents.pilot.PilotBackend"])
class PilotAccounts(TransactionTestCase):
    def provision(self, name: str) -> str:
        value = token_urlsafe()
        with patch("documents.management.commands.pilot_account.getpass", return_value=value):
            call_command("pilot_account", name)
        return value

    def test_named_access_reset_disable_and_capacity(self) -> None:
        first = self.provision("operator")
        assert self.client.login(username="operator", password=first)
        self.assertContains(self.client.get("/intake/"), "Upload PDFs")
        for i in range(4):
            self.provision(f"reviewer{i}")
        with self.assertRaisesMessage(CommandError, "Five active"):
            self.provision("sixth")
        new = self.provision("operator")
        assert not self.client.login(username="operator", password=first)
        assert self.client.login(username="operator", password=new)
        call_command("pilot_account", "operator", disable=True)
        assert not self.client.login(username="operator", password=new)
        self.provision("sixth")

    def test_non_pilot_and_sync_are_rejected(self) -> None:
        value = token_urlsafe()
        User.objects.create_user("unassigned", password=value)
        assert not self.client.login(username="unassigned", password=value)
        with self.assertRaisesMessage(CommandError, "Not a pilot"):
            self.provision("unassigned")
        with self.assertRaisesMessage(CommandError, "disabled"):
            call_command("sync_lab")

    def test_dual_receipt_to_review_and_recovery(self) -> None:
        call_command("lab_budget", "--projected-usd", "67.51", "--resume")
        assert self.client.login(username="alice", password=self.provision("alice"))
        blobs = {"primary": FakeContainer(), "secondary": FakeContainer()}
        self.enterContext(patch("documents.storage.container", side_effect=lambda key: nullcontext(blobs[key])))
        self.enterContext(
            patch.dict(
                os.environ,
                LAB_PRIMARY_URL=PRIMARY,
                LAB_SECONDARY_URL=SECONDARY,
                LAB_INTAKE_ENABLED="true",
                AZURE_OPENAI_ENDPOINT="https://test.openai.azure.com/",
                AZURE_OPENAI_DEPLOYMENT="gpt-5-4-mini",
            )
        )
        pdf = packet("Invoice\nDOC_ID: 123\nWidgets 12\nTotal 12\nExample goods and services for test purposes")
        upload = SimpleUploadedFile("invoice.pdf", pdf, content_type="application/pdf")
        self.assertRedirects(self.client.post("/intake/", {"pdf": upload}), "/intake/")
        source = Source.objects.get()
        assert blobs["primary"].blobs == blobs["secondary"].blobs
        self.assertContains(self.client.get("/intake/"), f"Receipt {source.pk}")
        with (
            patch("documents.llm.ManagedIdentityCredential"),
            patch("documents.llm.requests.post", return_value=Mock(status_code=200, json=response)) as request,
        ):
            call_command("worker", once=True)
        request.assert_called_once()
        assert request.call_args.kwargs["json"]["model"] == "gpt-5-4-mini"
        doc = Document.objects.get()
        url = reverse("review", args=[doc.pk])
        review = self.client.get(url)
        self.assertContains(review, "Compare model proposal")
        self.assertNotContains(review, "Repository sync")
        action = {
            "action": "accept",
            "revision": doc.revision,
            "source_revision": doc.source.revision,
            "correspondence": "[null]",
        }
        self.assertRedirects(self.client.post(url, action), url)
        doc.refresh_from_db()
        assert doc.headers["DOC_ID"] == "123"
        assert doc.state != "Indexed"
        assert not Projection.objects.exists()
        blobs["primary"].offline = True
        with TemporaryDirectory() as target:
            call_command("recover_archive", "secondary", str(source.pk), target)
            assert (Path(target) / str(source.pk) / "original.pdf").read_bytes() == pdf
        self.client.logout()
        assert self.client.login(username="bob", password=self.provision("bob"))
        assert self.client.get(url).status_code == 404
        assert self.client.get(reverse("original", args=[source.pk])).status_code == 404

    def test_progress_renews_only_an_owned_live_lease(self) -> None:
        owner = User.objects.create_user("alice")
        initial = timezone.now() + timedelta(seconds=5)
        job = Source.objects.create(owner=owner, state="Processing", lease=initial, data=b"")
        processing._report(job, "Reading", 1, 50)
        assert job.lease
        assert job.lease > initial
        replacement = timezone.now() + timedelta(minutes=2)
        Source.objects.filter(pk=job.pk).update(lease=replacement)
        processing._report(job, "Reading", 2, 50)
        job.refresh_from_db()
        assert job.lease == replacement
        assert job.progress["done"] == 1

    def test_throttle_is_per_account(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)
        factory = RequestFactory()
        middleware = PilotMiddleware(lambda _: health(factory.get("/health/")))
        for _ in range(MAX_ATTEMPTS):
            assert middleware(factory.post("/login/", {"username": "one"})).status_code == 200
        assert middleware(factory.post("/login/", {"username": " ONE "})).status_code == 429
        assert middleware(factory.post("/login/", {"username": "two"})).status_code == 200
