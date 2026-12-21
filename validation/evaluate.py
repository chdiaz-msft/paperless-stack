"""Score the lab's extraction pipeline against the synthetic validation corpus.

Runs app/documents/extraction.py (analyze -> propose -> extract) on every PDF in
the manifest and compares the result with ground truth:

* intake      - accepted/rejected with the expected reason
* separation  - proposed page groups that exactly equal a true document
* type        - DOC_TYPE of each true document (extracted on its true pages)
* headers     - required header values, normalised (PO sets, decimals, dates)
* rows        - row count and cell values for PO / invoice documents

Use the app's virtualenv so the same PyMuPDF and the optional Windows OCR are used:

    app/.venv/Scripts/python validation/evaluate.py --out validation/reports/baseline
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import importlib.util
import json
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DECIMAL_HEADERS = {"TOTAL_AMOUNT", "AMOUNT_DUE", "DUTIES_ACH_AMOUNT"}


def load_extraction(app_dir: Path):
    spec = importlib.util.spec_from_file_location("lab_extraction", app_dir / "documents" / "extraction.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def norm_text(value):
    return re.sub(r"[^0-9a-z]+", "", str(value).casefold())


def norm_decimal(value):
    try:
        return Decimal(str(value).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, ValueError):
        return None


def same(name, truth, predicted):
    if predicted in (None, "", []):
        return False
    if name == "PO_NUMBER":
        return sorted(map(str.strip, truth)) == sorted(map(str.strip, predicted if isinstance(predicted, list) else [predicted]))
    if name in DECIMAL_HEADERS:
        return norm_decimal(truth) is not None and norm_decimal(truth) == norm_decimal(predicted)
    return norm_text(truth) == norm_text(predicted)


class Tally:
    def __init__(self):
        self.n = defaultdict(int)
        self.ok = defaultdict(int)

    def add(self, key, ok):
        self.n[key] += 1
        self.ok[key] += bool(ok)

    def rate(self, key):
        return self.ok[key] / self.n[key] if self.n[key] else None

    def rows(self):
        return [(k, self.ok[k], self.n[k], self.ok[k] / self.n[k]) for k in sorted(self.n)]


def evaluate(manifest, base, ex, only=None, progress=True):
    overall, by_type, by_layout, by_render, by_tag = Tally(), Tally(), Tally(), Tally(), Tally()
    details = []
    for source in manifest["sources"]:
        if only and not source["id"].startswith(only):
            continue
        if source["format"] != "pdf":
            continue
        t0 = time.time()
        data = (base / source["path"]).read_bytes()
        expected = source["expected_intake"]
        try:
            pages = ex.analyze(data)
            got = ("accept", None)
        except ex.InvalidPDF as error:
            pages, got = None, ("reject", str(error))
        intake_ok = got == (expected["lab"], expected["reason"])
        overall.add("intake", intake_ok)
        record = {"source": source["id"], "intake": {"expected": expected, "got": list(got), "ok": intake_ok},
                  "documents": []}
        if pages is None or not source["documents"]:
            details.append(record)
            continue
        groups = ex.propose([dict(p, issues=list(p["issues"])) for p in pages])
        truth_groups = [sorted(d["pages"]) for d in source["documents"]]
        predicted = {tuple(g) for g in groups}
        for doc in source["documents"]:
            exact = tuple(sorted(doc["pages"])) in predicted
            renders = {p["render"] for p in source["page_dispositions"] if p["page"] in doc["pages"]}
            render = "mixed" if len(renders) > 1 else next(iter(renders))
            keys = [f"type:{doc['doc_type'] or 'unknown'}"]
            overall.add("separation", exact)
            by_render.add(f"{render}:separation", exact)
            result = ex.extract([dict(p, issues=list(p["issues"])) for p in pages], doc["pages"])
            type_ok = (result["doc_type"] or None) == doc["doc_type"]
            overall.add("doc_type", type_ok)
            by_type.add(f"{doc['doc_type'] or 'unknown'}:doc_type", type_ok)
            by_layout.add(f"{doc['layout']}:doc_type", type_ok)
            by_render.add(f"{render}:doc_type", type_ok)
            header_results = {}
            for name, field in doc["headers"].items():
                if name == "DOC_TYPE" or field["value"] in (None, []):
                    continue
                ok = same(name, field["value"], result["headers"].get(name))
                header_results[name] = {"truth": field["value"], "got": result["headers"].get(name), "ok": ok}
                overall.add("headers", ok)
                overall.add(f"header:{name}", ok)
                by_type.add(f"{doc['doc_type'] or 'unknown'}:headers", ok)
                by_layout.add(f"{doc['layout']}:headers", ok)
                by_render.add(f"{render}:headers", ok)
                for tag in doc["tags"] + source["tags"]:
                    by_tag.add(f"{tag}:headers", ok)
            row_report = None
            if doc["rows"]:
                got_rows = result["rows"]
                count_ok = len(got_rows) == len(doc["rows"])
                overall.add("row_count", count_ok)
                by_layout.add(f"{doc['layout']}:row_count", count_ok)
                cells_ok = cells_n = 0
                for truth_row, got_row in zip(doc["rows"], got_rows + [{}] * len(doc["rows"])):
                    for name, field in truth_row["cells"].items():
                        if field["value"] is None:
                            continue
                        value = got_row.get(name.upper())
                        ok = value is not None and (norm_decimal(field["value"]) == norm_decimal(value)
                                                    if norm_decimal(field["value"]) is not None
                                                    else norm_text(field["value"]) == norm_text(value))
                        cells_ok += ok
                        cells_n += 1
                        overall.add("row_cells", ok)
                by_layout.add(f"{doc['layout']}:row_cells", cells_n and cells_ok == cells_n)
                row_report = {"expected": len(doc["rows"]), "got": len(got_rows), "cells_ok": cells_ok, "cells": cells_n}
            record["documents"].append({"id": doc["id"], "separated": exact, "type": [doc["doc_type"], result["doc_type"]],
                                        "headers": header_results, "rows": row_report,
                                        "extractor_issues": result["issues"]})
        record["predicted_groups"] = groups
        record["true_groups"] = truth_groups
        details.append(record)
        if progress:
            print(f"{source['id']:<34} {time.time() - t0:6.1f}s", file=sys.stderr)
    return {"overall": overall, "by_type": by_type, "by_layout": by_layout, "by_render": by_render,
            "by_tag": by_tag, "details": details}


def table(title, tally, keys=None):
    out = [f"### {title}", "", "| Metric | Correct | Total | Rate |", "|---|---:|---:|---:|"]
    for key, ok, n, rate in tally.rows():
        if keys and not any(key.startswith(k) for k in keys):
            continue
        out.append(f"| {key} | {ok} | {n} | {rate:.0%} |")
    return "\n".join(out) + "\n"


def report(result, manifest, elapsed, ocr):
    o = result["overall"]
    lines = [
        "# Validation corpus baseline", "",
        f"Corpus: {manifest['stats']['sources']} sources, {manifest['stats']['documents']} documents "
        f"(generator {manifest['generator']['version']}). Offline OCR available: {ocr}. Runtime {elapsed:.0f}s.", "",
        "Headers and rows are extracted on each document's *true* pages, so they measure extraction "
        "independently of separation. A low baseline is expected: the lab parser targets the two toy "
        "layouts in phase1/fixtures, not the layouts in this corpus.", "",
        table("Overall", o, ["intake", "separation", "doc_type", "headers", "row_count", "row_cells"]),
        table("Headers by field", o, ["header:"]),
        table("By document type", result["by_type"]),
        table("By layout", result["by_layout"]),
        table("By page rendering", result["by_render"]),
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", type=Path, default=HERE / "corpus" / "manifest.json")
    parser.add_argument("--app", type=Path, default=REPO / "app")
    parser.add_argument("--only", help="evaluate sources whose id starts with this prefix")
    parser.add_argument("--out", type=Path, help="write <out>.md and <out>.json")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    ex = load_extraction(args.app)
    try:
        import winrt.windows.media.ocr  # noqa: F401
        ocr = True
    except ImportError:
        ocr = False
    started = time.time()
    result = evaluate(manifest, args.manifest.parent, ex, args.only)
    text = report(result, manifest, time.time() - started, ocr)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.with_suffix(".md").write_text(text, encoding="utf-8")
        payload = {k: {key: {"ok": ok, "n": n} for key, ok, n, _ in v.rows()} for k, v in result.items() if k != "details"}
        payload["details"] = result["details"]
        args.out.with_suffix(".json").write_text(json.dumps(payload, indent=1, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
