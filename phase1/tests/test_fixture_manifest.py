import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixture_manifest import ROOT, validate


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = ROOT / "fixtures"
        cls.original = json.loads((cls.base / "manifest.json").read_text(encoding="utf-8"))

    def setUp(self):
        self.manifest = copy.deepcopy(self.original)

    def errors(self):
        return validate(self.manifest, self.base)

    def test_real_pdf_bytes_and_complete_synthetic_manifest(self):
        self.assertEqual([], self.errors())
        self.assertTrue(validate(self.manifest, self.base, require_approved=True))

    def test_missing_duplicate_and_out_of_range_pages_rejected(self):
        source = self.manifest["sources"][0]
        source["page_dispositions"].pop()
        source["documents"][0]["pages"] = [1, 4, 99]
        messages = "\n".join(self.errors())
        self.assertIn("page dispositions", messages)
        self.assertIn("groups omit or duplicate", messages)
        self.assertIn("evidence outside", messages)

    def test_source_hash_mismatch_rejected(self):
        self.manifest["sources"][0]["sha256"] = "0" * 64
        self.assertIn("SHA-256 mismatch", "\n".join(self.errors()))

    def test_missing_row_and_float_decimal_rejected(self):
        doc = self.manifest["sources"][0]["documents"][0]
        doc["rows"].pop()
        doc["rows"][0]["cells"]["unit_price"]["value"] = 1.2345
        self.assertTrue(self.errors())
        doc["rows"][0]["cells"]["unit_price"]["value"] = "NaN"
        self.assertIn("incomplete expected row", "\n".join(self.errors()))
        self.assertIn("finite decimal", "\n".join(self.errors()))

    def test_null_reason_and_invented_received_quantity_rejected(self):
        cells = self.manifest["sources"][0]["documents"][0]["rows"][0]["cells"]
        cells["bin_location"]["unavailable_reason"] = None
        cells["received_quantity"] = {
            "value": "2.5", "pages": [1], "anchor": "circle", "confidence": None,
            "unavailable_reason": None,
        }
        messages = "\n".join(self.errors())
        self.assertIn("null requires", messages)
        self.assertIn("no confirmed receiving", messages)

    def test_owner_approval_requires_named_reviewer_and_evidence(self):
        self.manifest["sources"][0]["approval"] = {
            "status": "owner-reviewed", "reviewer": None, "evidence_ref": None,
        }
        self.assertIn("requires named reviewer", "\n".join(self.errors()))

    def test_multi_po_bol_preserved_as_single_group(self):
        bol = self.manifest["sources"][0]["documents"][4]
        self.assertEqual([7], bol["pages"])
        self.assertEqual(["000123-A", "000124-A"], bol["headers"]["PO_NUMBER"]["value"])
        bol["headers"]["PO_NUMBER"]["value"] = ["000123-A", "000123-A"]
        self.assertIn("duplicate PO", "\n".join(self.errors()))

    def test_escape_from_manifest_directory_rejected(self):
        self.manifest["sources"][0]["path"] = "..\\outside.pdf"
        self.assertIn("must remain inside", "\n".join(self.errors()))

    def test_missing_gate_unknown_source_and_missing_review_issue_rejected(self):
        self.manifest["coverage"].pop()
        self.manifest["coverage"][0]["sources"] = ["not-a-source"]
        self.manifest["sources"][2]["documents"][0]["issues"] = []
        messages = "\n".join(self.errors())
        self.assertIn("every section 9 gate", messages)
        self.assertIn("unknown source", messages)
        self.assertIn("requires review issue", messages)


if __name__ == "__main__":
    unittest.main()
