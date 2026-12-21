"""Corpus integrity, coverage and determinism tests (python -m unittest discover validation/tests)."""

import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from synth.assemble import write  # noqa: E402
from synth.catalog import all_sources  # noqa: E402
from synth.scan import fonts_used  # noqa: E402
from validate_corpus import validate  # noqa: E402

CORPUS = HERE / "corpus"


class CorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
        cls.docs = [d for s in cls.original["sources"] for d in s["documents"]]

    def setUp(self):
        self.manifest = copy.deepcopy(self.original)

    def errors(self):
        return validate(self.manifest, CORPUS)

    def source(self, sid):
        return next(s for s in self.manifest["sources"] if s["id"] == sid)

    # -- integrity ---------------------------------------------------------

    def test_checked_in_corpus_is_valid(self):
        self.assertEqual(validate(self.original, CORPUS), [])

    def test_hash_tampering_is_detected(self):
        self.source("bl-inv")["sha256"] = "0" * 64
        self.assertTrue(any("SHA-256" in e for e in self.errors()))

    def test_self_organization_cannot_be_vendor(self):
        doc = self.source("bl-inv")["documents"][0]
        doc["headers"]["VENDOR_NAME"]["value"] = "HARBOR POINT COATINGS SUPPLY"
        self.assertTrue(any("deploying organization" in e for e in self.errors()))

    def test_missing_required_header_is_detected(self):
        del self.source("bl-inv")["documents"][0]["headers"]["DOC_ID"]
        self.assertTrue(any("header set" in e for e in self.errors()))

    def test_row_arithmetic_is_checked(self):
        row = self.source("bl-inv")["documents"][0]["rows"][0]
        row["cells"]["line_amount"]["value"] = "999999.99"
        self.assertTrue(any("line amount" in e for e in self.errors()))

    def test_unflagged_nonstandard_po_is_detected(self):
        doc = self.source("ts-dr")["documents"][0]
        doc["issues"].remove("po_format_nonstandard")
        self.assertTrue(any("po_format_nonstandard" in e for e in self.errors()))

    def test_received_quantity_never_inferred_from_handwriting(self):
        for doc in self.docs:
            for row in doc["rows"]:
                self.assertIsNone(row["cells"]["received_quantity"]["value"])

    # -- coverage ----------------------------------------------------------

    def test_every_type_and_nature_is_covered(self):
        types = {(d["collection"], d["doc_type"]) for d in self.docs}
        for kind in ("Purchase Order", "Invoice", "Packing List", "Bill of Lading", "Pick List", "Overstock Sheet"):
            self.assertIn(("po-receiving", kind), types)
        for kind in ("Freight Bill", "Freight Invoice", "Invoice"):
            self.assertIn(("ap", kind), types)
        self.assertIn(("po-receiving", None), types)
        natures = {d["doc_nature"] for d in self.docs if d["collection"] == "ap"}
        self.assertEqual(natures, {"Outbound Freight / LTL", "Software Subscription", "Equipment Maintenance",
                                   "Vehicle Lease / Miscellaneous Charges", "Customs Brokerage"})

    def test_variation_axes_are_covered(self):
        cov = self.original["coverage"]
        for key in ("format:pdf", "format:png", "format:jpeg", "format:tiff", "intake:reject",
                    "render:vector", "render:raster", "render:photo", "text-layer:ocr-clean", "text-layer:ocr-noisy",
                    "content-rotation:90", "content-rotation:180", "content-rotation:270", "pdf-rotation:90",
                    "disposition:blank", "disposition:separator", "disposition:shared", "disposition:duplicate",
                    "disposition:unreadable", "annotation:circle", "annotation:hand", "annotation:stamp",
                    "annotation:strike", "annotation:scribble", "issue:missing_pages", "issue:unknown_type",
                    "issue:placeholder_po", "issue:po_mismatch_with_packet", "issue:arithmetic_discrepancy",
                    "issue:missing_required_po", "issue:missing_required_date", "multi-po", "page-limit"):
            self.assertIn(key, cov, key)

    def test_size_spectrum(self):
        counts = [s["page_count"] for s in self.original["sources"] if s["page_count"]]
        self.assertIn(1, counts)
        self.assertIn(200, counts)
        self.assertTrue(any(5 <= c <= 35 for c in counts))
        rows = [len(d["rows"]) for d in self.docs if d["rows"]]
        self.assertIn(1, rows)
        self.assertGreaterEqual(max(rows), 120)

    def test_po_links_support_exact_search(self):
        near = self.source("ids-near-miss")
        links = [d["po_links"] for d in near["documents"]]
        self.assertEqual(len({tuple(l) for l in links}), len(links))
        self.assertIn(["004417-00"], links)

    # -- determinism -------------------------------------------------------

    def test_generator_reproduces_checked_in_bytes(self):
        if fonts_used() != self.original["generator"]["fonts"]:
            self.skipTest("different handwriting/stamp fonts on this machine; bytes cannot match")
        sources, _ = all_sources()
        wanted = {"bl-inv", "cv-po", "ap-software", "quality-q13-fax", "fmt-tiff-g4", "exc-overstock"}
        by_id = {s["id"]: s for s in self.original["sources"]}
        with tempfile.TemporaryDirectory() as tmp:
            for source in sources:
                if source.id in wanted:
                    data, _, _ = write(source, Path(tmp))
                    self.assertEqual(hashlib.sha256(data).hexdigest(), by_id[source.id]["sha256"], source.id)


if __name__ == "__main__":
    unittest.main()
