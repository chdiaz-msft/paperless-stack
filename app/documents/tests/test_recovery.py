import hashlib
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.db import connection  # noqa: TID251 -- test double runs the SQL recovery.py sends to psql
from django.test import TestCase

import recovery
from documents.models import Document, Source


class RecoveryTests(TestCase):
    def test_local_dump_cannot_be_mistaken_for_archive_backup(self) -> None:
        with (
            patch("sys.argv", ["recovery.py", "backup"]),
            patch("recovery.BACKUPS"),
            patch("recovery.configuration"),
            patch("recovery.inventory", return_value={"integrity": False}),
            patch("recovery.db") as dump,
            pytest.raises(SystemExit, match="recover_archive"),
        ):
            recovery.main()
        dump.assert_not_called()

    def test_inventory_detects_in_place_edits_and_corrupted_original(self) -> None:
        def query(*args: str, **_kwargs: object) -> SimpleNamespace:
            with connection.cursor() as cursor:
                cursor.execute(args[-1])
                return SimpleNamespace(stdout=json.dumps(cursor.fetchone()[0]))

        data = b"synthetic"
        source = Source.objects.create(
            owner=User.objects.create_user("operator"), data=data, sha256=hashlib.sha256(data).hexdigest()
        )
        doc = Document.objects.create(source=source, headers={"DOC_ID": "001"})
        with patch("recovery.db", side_effect=query):
            before = recovery.inventory("test")
            assert before["integrity"]
            assert "fingerprints" not in recovery.inventory("test", legacy=True)
            doc.headers = {"DOC_ID": "002"}
            doc.save()
            after = recovery.inventory("test")
            assert before["fingerprints"]["documents_document"] != after["fingerprints"]["documents_document"]
            source.data = b"corrupted"
            source.save()
            assert not recovery.inventory("test")["integrity"]

    def test_refuse_live_or_preexisting_volume_targets_before_writing(self) -> None:
        target = "restore_" + "a" * 32
        with (
            patch("recovery.subprocess.check_output", return_value=target + "_media\n"),
            patch("recovery.subprocess.run") as run,
        ):
            for name in (recovery.REPOSITORY, target):
                with pytest.raises(SystemExit):
                    recovery.volume_archive(name, restore=True, stream=io.BytesIO())
            run.assert_not_called()
