import hashlib
import io
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from documents.access import editable, sources, visible
from documents.models import Batch, Document, Source, Upload
from documents.paperless import PaperlessError


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class LabAccounts(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("lab-operator")
        packet = settings.BASE_DIR.parent / "phase1" / "fixtures" / "supplier-a.pdf"
        data = packet.read_bytes()
        self.source = Source.objects.create(owner=self.owner, filename=packet.name, data=data,
                                            sha256=hashlib.sha256(data).hexdigest())
        Upload.objects.create(source=self.source, batch=Batch.objects.create(owner=self.owner),
                              filename=packet.name, outcome="Synthetic import")
        self.doc = Document.objects.create(source=self.source, pages=[1])
        storage = patch("documents.management.commands.lab_accounts._save_initial", return_value="private")
        self.store = storage.start()
        self.addCleanup(storage.stop)

    def test_repeat_preserves_passwords_and_replaces_stale_viewer_grants(self):
        viewer = User.objects.create_user("lab-viewer", password="existing-test-only")
        private = Source.objects.create(owner=User.objects.create_user("other"), filename="private.pdf",
                                        data=b"other", sha256="a" * 64)
        private.viewers.add(viewer)
        output = io.StringIO()
        call_command("lab_accounts", stdout=output)
        call_command("lab_accounts", stdout=output)
        self.assertEqual(self.store.call_count, 1)
        initial, = self.store.call_args.args
        self.assertEqual(set(initial), {"lab-operator", "lab-restricted"})
        for name, value in initial.items():
            self.assertTrue(User.objects.get(username=name).check_password(value))
            self.assertFalse(value in output.getvalue())
        self.assertFalse(User.objects.filter(username="laboperator").exists())
        viewer.refresh_from_db()
        self.assertTrue(viewer.check_password("existing-test-only"))
        self.assertEqual(list(sources(viewer)), [self.source])
        self.assertTrue(editable(self.doc, self.owner))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(reverse("original", args=[self.source.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("review", args=[self.doc.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("intake")).status_code, 403)
        restricted = User.objects.get(username="lab-restricted")
        self.assertFalse(restricted.get_all_permissions())
        self.client.force_login(restricted)
        self.assertEqual(self.client.get(reverse("original", args=[self.source.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("review", args=[self.doc.pk])).status_code, 404)

    def test_unverified_bytes_abort_provisioning(self):
        Source.objects.update(data=b"not the fixture")
        with self.assertRaises(CommandError):
            call_command("lab_accounts")
        self.store.assert_not_called()
        self.assertFalse(User.objects.filter(username="lab-viewer").exists())

    @override_settings(LAB_REPOSITORY_URL="http://127.0.0.1:58081",
                       LAB_MAPPING={"operators": {"laboperator": 7}})
    @patch("documents.access.Client")
    def test_repository_mapping_and_sibling_grants_are_required(self, adapter):
        mapped = User.objects.create_user("laboperator")
        call_command("lab_accounts", stdout=io.StringIO())
        self.source.owner = mapped
        self.source.save()
        Document.objects.create(source=self.source, paperless_id=12, active=False)
        client = adapter.return_value
        identity = {"username": "laboperator", "is_active": True, "id": 7}
        client._json.return_value = identity
        client.allowed.side_effect = lambda pk, username, change=False: not change
        self.assertEqual(list(visible(mapped)), [self.doc])
        self.assertFalse(editable(self.doc, mapped))
        client.allowed.side_effect = None
        client.allowed.return_value = True
        self.assertTrue(editable(self.doc, mapped))
        self.assertFalse(visible(User.objects.get(username="lab-viewer")).exists())
        client._json.return_value = {**identity, "id": 8}
        self.assertFalse(sources(mapped).exists())
        client._json.side_effect = PaperlessError("timeout")
        self.assertFalse(visible(mapped).exists())
        self.assertFalse(editable(self.doc, mapped))
