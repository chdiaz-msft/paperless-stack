import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from integration_probe import (
    CONTROL_TAGS, METADATA_ENDPOINTS, REQUIRED_PATHS, completion_result, repository_failures,
)


def complete_report():
    """Sanitized evaluator input, never a substitute for a live probe."""
    metadata = {
        name: {"request": {"http": 200}, "count": 0, "records": [], "truncated": False}
        for name in METADATA_ENDPOINTS
    }
    metadata["tasks"].update(
        count=1, detail={"request": {"http": 200}, "matches_list_id": True})
    metadata["tags"]["control_queue_counts"] = {
        name: {"tag_present": False, "count": 0} for name in CONTROL_TAGS
    }
    return {
        "lookup": {"http": 200}, "document_count": 1, "reported_document_count": 1,
        "documents": [{"id": 1, "permissions": {"view": {}, "change": {}}}],
        "download": {
            "id": 1, "request": {"http": 200, "content_type": "application/pdf"},
            "local_original_matches": ["synthetic.pdf"], "size": 100,
            "pdf_pages": 1, "sha256": "a" * 64,
        },
        "detail": {"id": 1, "request": {"http": 200}, "matches_list_id": True},
        "anonymous_list": {"http": 401}, "anonymous_download": {"http": 401},
        "missing_document": {"http": 404},
        "schema": {
            "request": {"http": 200}, "version": "example",
            "paths": {path: [method] for path, method in REQUIRED_PATHS.items()},
        },
        "metadata": metadata,
    }


class ProbeEvaluationTests(unittest.TestCase):
    def test_missing_required_metadata_cannot_pass(self):
        original = complete_report()
        self.assertEqual([], repository_failures(original))
        for name in METADATA_ENDPOINTS:
            with self.subTest(endpoint=name):
                report = copy.deepcopy(original)
                del report["metadata"][name]
                self.assertTrue(repository_failures(report))

    def test_failed_or_omitted_control_queue_cannot_pass(self):
        for missing in (True, False):
            with self.subTest(missing=missing):
                report = complete_report()
                queues = report["metadata"]["tags"]["control_queue_counts"]
                if missing:
                    del queues["paperless-gpt-auto"]
                else:
                    queues["paperless-gpt-auto"] = {
                        "tag_present": True, "request": {"http": 403}, "count": None,
                    }
                self.assertIn("control queue paperless-gpt-auto", repository_failures(report))

    def test_partial_inventory_missing_permissions_and_schema_rejected(self):
        report = complete_report()
        report["reported_document_count"] = 2
        report["documents"][0]["permissions"] = None
        report["schema"]["paths"] = {}
        failures = repository_failures(report)
        self.assertIn("complete document inventory", failures)
        self.assertIn("document permission inventory", failures)
        self.assertIn("repository schema operations", failures)

    def test_empty_task_list_is_unperformed_detail_check(self):
        report = complete_report()
        report["metadata"]["tasks"] = {"request": {"http": 200}, "count": 0}
        self.assertIn("repository task detail ID", repository_failures(report))

    def test_transport_success_does_not_prove_functional_repository_result(self):
        report = complete_report()
        report["detail"]["matches_list_id"] = False
        report["download"]["local_original_matches"] = []
        report["metadata"]["tasks"]["detail"]["matches_list_id"] = False
        self.assertEqual(
            {"document detail ID", "download/local original match", "repository task detail ID"},
            set(repository_failures(report)),
        )

    def test_completion_requires_expected_content_success_and_complete_finish(self):
        def response(content="red", finish="stop"):
            return json.dumps({
                "model": "example", "choices": [{"message": {"content": content}, "finish_reason": finish}],
            }).encode()

        self.assertTrue(completion_result({"http": 200}, response(), "example", "red")["expected_response_matches"])
        for status, raw in (
            (200, response("blue")), (200, response(None)), (200, response("red", "length")),
            (403, response()), (200, b'{"choices": []}'), (200, b"not JSON"),
            (200, response().replace(b'"model": "example", ', b"")),
        ):
            with self.subTest(status=status, raw=raw):
                self.assertFalse(
                    completion_result({"http": status}, raw, "example", "red")["expected_response_matches"])


if __name__ == "__main__":
    unittest.main()
