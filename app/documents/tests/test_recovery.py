import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase

import recovery
from ..models import Document, Source


class RecoveryTests(TestCase):
    def test_inventory_detects_in_place_edits_and_corrupted_original(self):
        def query(*args, **kwargs):
            with connection.cursor() as cursor:
                cursor.execute(args[-1])
                return SimpleNamespace(stdout=json.dumps(cursor.fetchone()[0]))

        data = b"synthetic"
        source = Source.objects.create(owner=User.objects.create_user("operator"), data=data,
                                       sha256=hashlib.sha256(data).hexdigest())
        doc = Document.objects.create(source=source, headers={"DOC_ID": "001"})
        with patch("recovery.db", side_effect=query):
            before = recovery.inventory("test")
            self.assertTrue(before["integrity"])
            self.assertNotIn("fingerprints", recovery.inventory("test", legacy=True))
            doc.headers = {"DOC_ID": "002"}
            doc.save()
            after = recovery.inventory("test")
            self.assertNotEqual(before["fingerprints"]["documents_document"],
                                after["fingerprints"]["documents_document"])
            source.data = b"corrupted"
            source.save()
            self.assertFalse(recovery.inventory("test")["integrity"])

    def test_refuse_live_or_preexisting_volume_targets_before_writing(self):
        target = "restore_" + "a" * 32
        with patch("recovery.subprocess.check_output", return_value=target + "_media\n"), \
                patch("recovery.subprocess.run") as run:
            for name in (recovery.REPOSITORY, target):
                with self.assertRaises(SystemExit):
                    recovery.volume_archive(name, restore=True, stream=None)
            run.assert_not_called()
