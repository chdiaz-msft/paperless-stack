from io import StringIO
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pymupdf as fitz
import pytest
from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import TestCase, override_settings

from documents.models import Document, Projection, Source
from documents.paperless import PaperlessError
from documents.sync import MAX_ATTEMPTS, _derived, _process

MAPPING = {"types": {"Invoice": 4}, "vendors": {"Sample": 8}, "fields": {"DOC_ID": 12}}


@override_settings(
    LAB_REPOSITORY_URL="http://127.0.0.1:58081",
    LAB_REPOSITORY_TOKEN="synthetic",
    LAB_MAPPING=MAPPING,
)
class SyncTests(TestCase):
    def setUp(self) -> None:
        transport = patch("documents.sync.Client", autospec=True)
        self.factory = transport.start()
        self.addCleanup(transport.stop)
        self.repository = self.factory.return_value
        self.owner = User.objects.create_user("operator")
        self.owner.user_permissions.add(
            Permission.objects.get(content_type__app_label="documents", codename="change_document")
        )
        with fitz.open() as pdf:
            for text in ("first", "unapproved", "third"):
                pdf.new_page().insert_text((30, 40), text)
            source = Source.objects.create(owner=self.owner, data=pdf.tobytes())
        self.doc = Document.objects.create(
            source=source,
            pages=[3, 1],
            state="Indexed",
            sync_state="Pending",
            doc_type="Invoice",
            vendor="Sample",
            headers={"DOC_ID": "001", "PO_NUMBER": ["A", "B"]},
        )
        self.job = Projection.objects.create(document=self.doc, revision=self.doc.revision)
        self.repository.original.return_value = _derived(self.doc)

    def step(self) -> None:
        call_command("sync_lab")
        self.job.refresh_from_db()
        self.doc.refresh_from_db()

    def test_backfill_compares_submitted_pages_not_entire_batch(self) -> None:
        self.owner.username = "laboperator"
        self.owner.save()
        self.doc.paperless_id = 52
        self.doc.save()
        self.job.task_id = "submitted"
        self.job.save()
        self.repository._json.return_value = {"next": None, "count": 1, "results": [{"id": 52}]}
        self.repository.allowed.return_value = True
        self.repository.original.return_value = _derived(self.doc)
        call_command("backfill_lab", apply=True)
        assert Document.objects.count() == 1
        self.repository.original.return_value = bytes(self.doc.source.data)
        with self.assertRaisesMessage(CommandError, "Original changed"):
            call_command("backfill_lab", apply=True)

    def test_disabled_invalid_and_unsafe_configuration(self) -> None:
        overrides: list[dict[str, Any]] = [
            {"LAB_REPOSITORY_URL": ""},
            {"LAB_REPOSITORY_URL": "https://example.invalid:8080"},
            {"LAB_REPOSITORY_URL": "http://127.0.0.1:8000@example.invalid:8000"},
            {"LAB_REPOSITORY_TOKEN": ""},
            {"LAB_MAPPING": {}},
            {"LAB_MAPPING": {**MAPPING, "fields": {"PO_NUMBER": 12}}},
        ]
        for override in overrides:
            with self.subTest(override=override), self.settings(**override), pytest.raises(CommandError):
                self.step()
        self.factory.assert_not_called()

    def test_mixed_preview_requires_exact_acceptance_and_replays_without_duplicates(self) -> None:
        self.owner.username = "laboperator"
        self.owner.save()
        self.repository._json.return_value = {"next": None, "count": 1, "results": [{"id": 52}]}
        self.repository.allowed.return_value = True
        self.repository.original.return_value = bytes(self.doc.source.data)
        out = StringIO()
        call_command("backfill_lab", stdout=out)
        key = out.getvalue().split("--accept-mixed ")[1].splitlines()[0]
        with self.assertRaisesMessage(CommandError, "Review mixed"):
            call_command("backfill_lab", apply=True, accept_mixed=["incorrect"])
        assert Source.objects.count() == 1
        call_command("backfill_lab", apply=True, accept_mixed=[key])
        parent = Document.objects.get(paperless_id=52)
        assert not parent.active
        children = parent.source.documents.filter(active=True)
        assert children.count() == 3
        assert not children.filter(paperless_id__isnull=False).exists()
        call_command("backfill_lab", apply=True)
        assert Source.objects.count() == 2
        self.repository.update.assert_not_called()
        self.repository.upload.assert_not_called()

    def test_reconcile_timeout_requires_matching_task_bytes_and_filename(self) -> None:
        self.repository.upload.side_effect = PaperlessError("timeout")
        self.step()
        task_id = uuid4()
        self.repository.task.return_value = {"status": "success", "document_id": 52}
        self.repository.original.return_value = b"wrong"
        with self.assertRaisesMessage(CommandError, "original_mismatch"):
            call_command("sync_lab", retry=self.job.pk, task_id=task_id)
        self.repository.original.return_value = _derived(self.doc)
        self.repository.detail.return_value = {"original_file_name": "different.pdf"}
        with self.assertRaisesMessage(CommandError, "submission_mismatch"):
            call_command("sync_lab", retry=self.job.pk, task_id=task_id)
        self.job.refresh_from_db()
        assert (self.job.error, self.job.task_id) == ("upload_uncertain", "")
        self.repository.update.assert_not_called()
        self.repository.detail.return_value = {
            "original_file_name": f"lab-{self.doc.pk}.pdf",
            "custom_fields": [],
        }
        self.repository.allowed.return_value = True
        call_command("sync_lab", retry=self.job.pk, task_id=task_id)
        self.doc.refresh_from_db()
        assert (self.doc.paperless_id, self.doc.sync_state) == (52, "Synced")
        assert self.doc.source.events.filter(action="Reconcile").exists()
        self.repository.upload.assert_called_once()

    def test_running_requires_known_task_and_only_retries_selected_projection(self) -> None:
        self.job.state = "Running"
        self.job.save()
        with self.assertRaisesMessage(CommandError, "known_task_required"):
            call_command("sync_lab", retry=self.job.pk)
        self.job.task_id = "known"
        self.job.save()
        with self.assertRaisesMessage(CommandError, "cannot_replace_mapping"):
            call_command("sync_lab", retry=self.job.pk, task_id=uuid4())
        self.repository.task.return_value = {"status": "pending"}
        other = Projection.objects.create(document=self.doc, revision=2)
        call_command("sync_lab", retry=self.job.pk)
        self.repository.task.assert_called_once_with("known")
        self.repository.upload.assert_not_called()
        other.refresh_from_db()
        assert other.attempts == 0

    def test_watch_resumes_after_database_interruption_without_reposting(self) -> None:
        self.repository.upload.return_value = "known"
        self.repository.task.return_value = {"status": "pending"}
        command = "documents.management.commands.sync_lab"
        with (
            patch(f"{command}.close_old_connections", side_effect=[OperationalError(), None, None]),
            patch(f"{command}.time.sleep", side_effect=[None, None, KeyboardInterrupt()]),
            pytest.raises(KeyboardInterrupt),
        ):
            call_command("sync_lab", watch=True, stderr=StringIO())
        self.repository.upload.assert_called_once()
        self.repository.task.assert_called_once_with("known")

    @override_settings(LAB_MAPPING={**MAPPING, "operators": {"operator": 9}})
    def test_recovery_preserves_existing_grants_and_checks_identity(self) -> None:
        self.job.task_id = "known"
        self.job.state = "Running"
        self.job.save()
        self.repository._json.return_value = {"id": 9, "username": "other", "is_active": True}
        with self.assertRaisesMessage(CommandError, "unmapped_operator"):
            call_command("sync_lab", retry=self.job.pk)
        self.repository.task.assert_not_called()
        self.repository._json.return_value["username"] = "operator"
        self.repository.task.return_value = {"status": "success", "document_id": 52}
        self.repository.detail.return_value = {
            "permissions": {"view": {"users": [10]}, "change": {"users": [10]}},
        }
        self.repository.allowed.return_value = False
        with self.assertRaisesMessage(CommandError, "repository_access_denied"):
            call_command("sync_lab", retry=self.job.pk)
        self.repository.update.assert_not_called()
        self.repository.upload.assert_not_called()

    def test_pending_task_stops_at_limit_but_can_be_checked_deliberately(self) -> None:
        self.job.task_id = "known"
        self.job.attempts = MAX_ATTEMPTS - 1
        self.job.save()
        self.repository.task.return_value = {"status": "pending"}
        self.step()
        self.step()
        assert (self.job.state, self.job.error) == ("Failed", "attempt_limit")
        self.repository.task.assert_called_once()
        self.repository.task.return_value = {"status": "success", "document_id": 52}
        self.repository.allowed.return_value = True
        self.repository.detail.return_value = {"custom_fields": []}
        call_command("sync_lab", retry=self.job.pk)
        self.doc.refresh_from_db()
        assert self.doc.sync_state == "Synced"
        self.repository.upload.assert_not_called()

    def test_persist_then_poll_and_patch_only_approved_metadata(self) -> None:
        self.repository.upload.return_value = "task"
        self.repository.task.side_effect = [
            {"status": "pending"},
            {"status": "success", "document_id": 52},
        ]
        self.repository.allowed.return_value = True
        unrelated = {"field": 99, "value": "keep"}
        self.repository.detail.return_value = {"custom_fields": [unrelated, {"field": 12, "value": "old"}]}
        self.step()
        assert self.job.task_id == "task"
        # A concurrent worker saw the same Pending row before the first claim.
        _process(self.job.pk, 0, self.repository, MAPPING)
        self.repository.task.assert_not_called()
        with fitz.open(stream=self.repository.upload.call_args.args[0], filetype="pdf") as pdf:
            assert [page.get_text().strip() for page in pdf] == ["third", "first"]
        self.step()
        assert self.doc.sync_state == "Pending"
        self.repository.update.assert_not_called()
        self.step()
        assert (self.doc.paperless_id, self.doc.sync_state) == (52, "Synced")
        assert self.job.attempts == 3
        self.repository.upload.assert_called_once()
        self.repository.allowed.assert_called_once_with(52, "operator", change=True)
        self.repository.update.assert_called_once_with(
            52,
            {
                "document_type": 4,
                "correspondent": 8,
                "custom_fields": [unrelated, {"field": 12, "value": "001"}],
            },
        )

    def test_uncertain_upload_blocks_resubmission_even_after_revision(self) -> None:
        self.repository.upload.side_effect = PaperlessError("timeout")
        self.step()
        assert (self.job.state, self.job.error) == ("Failed", "upload_uncertain")
        self.doc.revision += 1
        self.doc.save()
        self.job = Projection.objects.create(document=self.doc, revision=self.doc.revision)
        self.step()
        assert self.job.error == "reconcile_prior_upload"
        self.repository.upload.assert_called_once()

    def test_stale_unapproved_and_claimed_jobs_never_publish(self) -> None:
        for change in ({"revision": 2}, {"active": False}, {"state": "Needs review"}):
            with self.subTest(change=change):
                Document.objects.filter(pk=self.doc.pk).update(
                    **{"revision": 1, "active": True, "state": "Indexed", **change}
                )
                Projection.objects.filter(pk=self.job.pk).update(state="Pending")
                self.step()
                assert self.job.state == "Stale"
        Document.objects.filter(pk=self.doc.pk).update(state="Indexed")
        Projection.objects.filter(pk=self.job.pk).update(state="Running")
        self.step()
        assert self.job.state == "Running"
        assert not self.repository.mock_calls

    def test_revoked_local_permission_blocks_submission(self) -> None:
        self.owner.user_permissions.clear()
        self.step()
        assert self.job.error == "owner_access_denied"
        assert not self.repository.mock_calls

    def test_inactive_owner_blocks_existing_document_update(self) -> None:
        self.owner.is_active = False
        self.owner.save()
        self.doc.paperless_id = 52
        self.doc.save()
        self.step()
        assert self.job.error == "owner_access_denied"
        assert not self.repository.mock_calls

    def test_repository_denial_preserves_mapping_without_patch(self) -> None:
        self.job.task_id = "task"
        self.job.save()
        self.repository.task.return_value = {"status": "success", "document_id": 52}
        self.repository.allowed.return_value = False
        self.step()
        assert self.job.error == "repository_access_denied"
        assert (self.doc.state, self.doc.paperless_id) == ("Indexed", 52)
        self.repository.update.assert_not_called()
