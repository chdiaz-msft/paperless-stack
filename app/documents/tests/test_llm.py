import json
from datetime import timedelta
from io import StringIO
from typing import cast
from unittest.mock import patch

import pytest
import requests
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db import transaction
from django.http import QueryDict
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.utils import timezone

from documents import llm
from documents.llm_models import ModelAttempt, ModelJob
from documents.llm_views import retry_model
from documents.models import Document, Projection, Run, Source
from documents.processing import apply_values, checked_proposal, group, run
from documents.types import AuthenticatedHttpRequest, JSONObject
from documents.views import edit, review


def response(total: str = "12") -> JSONObject:
    answer = {
        "doc_type": "Invoice",
        "headers": [
            {"key": "TOTAL_AMOUNT", "value": total, "page": 1},
            {"key": "DOC_ID", "value": "123", "page": 1},
        ],
        "rows": [
            {
                "cells": [
                    {"key": "DESCRIPTION", "value": "Widgets", "page": 1},
                    {"key": "LINE_AMOUNT", "value": "12", "page": 1},
                ]
            }
        ],
    }
    return {
        "model": "gpt-5.4-mini-2026-03-17",
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}],
        "usage": {
            "prompt_tokens": 300,
            "completion_tokens": 90,
            "completion_tokens_details": {"reasoning_tokens": 20},
        },
    }


@override_settings(LAB_STANDALONE=True)
class StandaloneModel(TransactionTestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_superuser("operator")
        self.source = Source.objects.create(
            owner=self.user,
            filename="private.pdf",
            data=b"",
            analysis=[
                {"text": "Invoice 123\nWidgets 12\nTotal 12", "issues": []},
                {"text": "Separate packet", "issues": ["ambiguous_boundary"]},
            ],
        )
        self.doc, self.pending = group(self.source, [[1], [2]], "worker")

    def test_confirm_and_regroup_enqueue_only_new_groups(self) -> None:
        run(self.doc)
        assert ModelJob.objects.count() == 1
        group(self.source, [[1], [2]], "operator", "Confirmed")
        assert ModelJob.objects.count() == 2
        (merged,) = group(self.source, [[1, 2]], "operator", "Merge")
        with patch("documents.llm._request") as request:
            assert llm.process_model()
            assert llm.process_model()
            request.assert_not_called()
        assert ModelJob.objects.get(state="Pending").document == merged

    def test_single_delivery_unlocked_call_and_human_proposal(self) -> None:
        def service(text: str) -> JSONObject:
            assert transaction.get_autocommit()
            assert json.loads(text)["pages"] == {"1": self.source.analysis[0]["text"]}
            assert self.source.filename not in text
            assert not llm.process_model()
            return response()

        with patch("documents.llm._request", side_effect=service):
            assert llm.process_model()
            assert not llm.process_model()
        self.doc.refresh_from_db()
        assert self.doc.state == "Needs review"
        assert not self.doc.headers
        assert checked_proposal(self.doc)["headers"]["TOTAL_AMOUNT"] == "12"
        assert Run.objects.count() == 1
        usage = ModelAttempt.objects.get()
        assert usage.reasoning_tokens == 20
        assert usage.estimated_usd is not None
        assert usage.estimated_usd > 0
        output = StringIO()
        call_command("model_usage", stdout=output)
        report = json.loads(output.getvalue())
        assert report["metered"] == 1
        assert report["output_tokens"] == 90
        assert report["reasoning_tokens"] == 20
        assert self.source.filename not in output.getvalue()

    def test_second_worker_cannot_start_another_document_during_inference(self) -> None:
        group(self.source, [[1], [2]], "operator", "Confirmed")
        with patch("documents.llm._request", return_value=response()) as service:
            claim = llm._claim()
            assert claim is not None
            assert not llm.process_model()
            service.assert_not_called()
        assert ModelJob.objects.filter(state="Pending").count() == 1

    def test_invalid_evidence_schema_amount_and_model_preserve_usage(self) -> None:
        wrong_model = response()
        wrong_model["model"] = "another-model"
        malformed = response()
        malformed["choices"][0]["message"]["content"] = "{}"
        for body in (response("99"), response("Widgets"), wrong_model, malformed):
            ModelJob.objects.update(state="Pending", available=timezone.now(), attempts=0)
            with patch("documents.llm._request", return_value=body):
                assert llm.process_model()
            assert llm.review_state(self.doc) == "Failed"
            assert not Run.objects.exists()
        assert ModelAttempt.objects.filter(input_tokens=300).count() == 4

    def test_timeout_backoff_and_exhaustion(self) -> None:
        with patch("documents.llm._request", side_effect=requests.Timeout("sensitive")):
            for _ in range(3):
                ModelJob.objects.update(available=timezone.now())
                assert llm.process_model()
                assert not llm.process_model()
        job = ModelJob.objects.get()
        assert job.state == "Failed"
        assert job.error == "unavailable"
        assert job.usage.count() == 3

    def test_only_editor_can_retry_failed_revision_once(self) -> None:
        ModelJob.objects.update(state="Failed", attempts=3)
        viewer = User.objects.create_superuser("viewer")
        self.source.viewers.add(viewer)
        request = cast(AuthenticatedHttpRequest, RequestFactory().post("/", {"revision": self.doc.revision}))
        request.user = viewer
        with pytest.raises(PermissionDenied):
            retry_model(request, self.doc.pk)
        request.user = self.user
        assert retry_model(request, self.doc.pk).status_code == 302
        assert retry_model(request, self.doc.pk).status_code == 409
        assert ModelJob.objects.get().attempts == 0

    def test_review_shows_model_failure_and_manual_fallback_not_repository(self) -> None:
        ModelJob.objects.update(state="Failed")
        request = cast(AuthenticatedHttpRequest, RequestFactory().get("/"))
        request.user = self.user
        page = review(request, self.doc.pk)
        self.assertContains(page, "Retry extraction")
        self.assertContains(page, "enter the details manually")
        self.assertNotContains(page, "Repository sync")

    def test_manual_type_after_failure_does_not_trigger_another_call(self) -> None:
        ModelJob.objects.update(state="Failed")
        form = QueryDict(mutable=True)
        form["action"] = "save"
        form["doc_type"] = "Pick List"
        form["headers"] = json.dumps({"PO_NUMBER": ["42"], "VENDOR_NAME": "Seller", "DOC_DATE": "2026-04-01"})
        form["rows"] = "[]"
        edit(self.doc, self.user, form)
        self.doc.refresh_from_db()
        assert self.doc.doc_type == "Pick List"
        assert llm.review_state(self.doc) == "Manual"
        assert not llm.process_model()

    def test_manual_approval_during_call_is_never_overwritten(self) -> None:
        def approve(_text: str) -> JSONObject:
            self.doc.revision += 1
            apply_values(
                self.doc,
                {
                    "doc_type": "Pick List",
                    "headers": {"PO_NUMBER": ["111"], "VENDOR_NAME": "Seller", "DOC_DATE": "2026-04-01"},
                    "rows": [],
                    "evidence": {},
                    "issues": [],
                },
                approve=True,
            )
            return response()

        with patch("documents.llm._request", side_effect=approve):
            assert llm.process_model()
        doc = Document.objects.get(pk=self.doc.pk)
        assert doc.state == "Indexed"
        assert doc.vendor == "Seller"
        assert llm.review_state(doc) == "Manual"
        assert not Run.objects.exists()
        assert not Projection.objects.exists()
        assert ModelJob.objects.get().state == "Stale"

    def test_expired_lease_cannot_publish(self) -> None:
        def expire(_text: str) -> JSONObject:
            ModelJob.objects.update(lease=timezone.now() - timedelta(seconds=1))
            return response()

        with patch("documents.llm._request", side_effect=expire):
            assert llm.process_model()
            assert not llm.process_model()
        assert llm.review_state(self.doc) == "Retrying"
        assert not Run.objects.exists()
