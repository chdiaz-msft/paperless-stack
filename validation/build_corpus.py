"""Build the synthetic validation corpus and its ground-truth manifest.

    python validation/build_corpus.py            # rebuild everything
    python validation/build_corpus.py --only q0  # rebuild sources whose id starts with q0 (manifest not written)

All content is fictional. Layouts imitate the shape of real purchasing
paperwork; no real vendor, customer, carrier, address or identifier is used.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from synth.assemble import Blank, Source, build, write  # noqa: E402
from synth.catalog import CLEAN, all_sources  # noqa: E402
from synth.model import BUYER  # noqa: E402
from synth.scan import fonts_used  # noqa: E402

CORPUS = HERE / "corpus"
GENERATOR_VERSION = "1.0.0"


def max_sources(parts):
    import fitz
    probe = Source("probe", "probe.pdf", parts, "")
    scratch, _, entries = build(probe, CORPUS, None)
    count = len(entries)
    scratch.close()
    if count > 200:
        raise SystemExit(f"max batch already has {count} pages; trim max_batch_sources()")
    pad = [Blank("near-blank", None, "trailing blank sheet in a full feeder") for _ in range(200 - count)]
    return [
        Source("batch-200-pages", "batches/max-batch-200-pages.pdf", parts + pad,
               f"Exactly 200 pages (lab limit): 24 PO packets, {count} document pages plus {200 - count} trailing "
               "blank sheets; mostly native pages with some scanned ones.", ["batch", "page-limit", "large-batch"]),
        Source("batch-201-pages", "batches/over-limit-201-pages.pdf",
               parts + pad + [Blank("near-blank", None, "one sheet over the limit")],
               "201 pages: one over the lab's 200-page limit.", ["intake-rejection", "page-limit"],
               intake=("reject", "PDF exceeds 200 pages")),
    ]


def source_record(source, data, pages, documents):
    rejected = source.intake[0] == "reject"
    page_count = None if rejected and source.fmt == "pdf" and source.corrupt not in (None, "broken-xref") else len(pages)
    record = {
        "id": source.id, "path": source.path, "format": source.fmt, "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(), "page_count": page_count,
        "provenance": "synthetic",
        "approval": {"status": "unreviewed", "reviewer": None, "evidence_ref": None},
        "scenario": source.scenario, "tags": sorted(set(source.tags)),
        "expected_intake": {"lab": source.intake[0], "reason": source.intake[1]},
        "page_dispositions": [] if page_count is None else pages,
        "documents": [] if rejected else documents,
    }
    if rejected and page_count is None:
        record["notes"] = "Rejected at intake; the content inside is a copy of an accepted source and is not re-described."
    if rejected and source.fmt != "pdf":
        record["notes"] = ("Image file: Paperless-ngx consumes it, but the lab intake accepts PDF only. "
                           "Page dispositions and documents describe the image content for OCR evaluation.")
        record["documents"] = documents
    if source.corrupt == "truncate":
        import fitz
        with fitz.open(stream=data, filetype="pdf") as repaired:
            record["page_count"] = repaired.page_count
        record["page_dispositions"] = [dict(p, disposition="unreadable", render="raster",
                                            reason="image stream cut off; MuPDF repairs the file but the page renders blank",
                                            annotations=[]) for p in pages[:record["page_count"]]]
        record["documents"] = []
        record["notes"] = "Accepted at intake (MuPDF repairs the truncated file) but every page is unreadable."
    if source.id == "batch-201-pages":
        record["documents"] = []
        record["page_dispositions"] = []
        record["notes"] = "Same content as batch-200-pages plus one blank sheet; rejected before any page is read."
    return record


def coverage(records):
    by_tag = defaultdict(set)
    for record in records:
        for tag in record["tags"]:
            by_tag[tag].add(record["id"])
        for doc in record["documents"]:
            for tag in doc["tags"]:
                by_tag[tag].add(record["id"])
            for issue in doc["issues"]:
                by_tag[f"issue:{issue}"].add(record["id"])
            by_tag[f"type:{doc['doc_type'] or 'unknown'}"].add(record["id"])
            by_tag[f"layout:{doc['layout']}"].add(record["id"])
        for page in record["page_dispositions"]:
            by_tag[f"disposition:{page['disposition']}"].add(record["id"])
            by_tag[f"render:{page['render']}"].add(record["id"])
            if page.get("content_rotation"):
                by_tag[f"content-rotation:{page['content_rotation']}"].add(record["id"])
            if page.get("pdf_rotation"):
                by_tag[f"pdf-rotation:{page['pdf_rotation']}"].add(record["id"])
            for effect in page.get("effects", []):
                by_tag[f"effect:{effect}"].add(record["id"])
            if page.get("text_layer"):
                by_tag[f"text-layer:{page['text_layer']}"].add(record["id"])
            for ann in page.get("annotations", []):
                by_tag[f"annotation:{ann['kind']}"].add(record["id"])
        by_tag[f"format:{record['format']}"].add(record["id"])
        by_tag[f"intake:{record['expected_intake']['lab']}"].add(record["id"])
    return {tag: sorted(ids) for tag, ids in sorted(by_tag.items())}


def stats(records):
    docs = [d for r in records for d in r["documents"]]
    return {
        "sources": len(records),
        "pages": sum(r["page_count"] or 0 for r in records),
        "bytes": sum(r["bytes"] for r in records),
        "documents": len(docs),
        "rows": sum(len(d["rows"]) for d in docs),
        "by_doc_type": dict(sorted(Counter(f"{d['collection']}:{d['doc_type'] or 'unknown'}" for d in docs).items())),
        "by_format": dict(sorted(Counter(r["format"] for r in records).items())),
        "by_layout": dict(sorted(Counter(d["layout"] for d in docs).items())),
        "intake_rejections": sum(r["expected_intake"]["lab"] == "reject" for r in records),
    }


def build_oversize(target_dir: Path):
    """A just-over-25 MiB colour scan (lab upload limit). Written to a git-ignored folder, not the manifest."""
    import copy
    import math
    from synth.assemble import Part
    from synth.catalog import packet_brightline
    from synth.scan import Scan
    _, docs = packet_brightline()
    scan = Scan(dpi=300, mode="color", noise=0.01, jpeg=95, skew=0.4)

    def make(count):
        parts = []
        for k in range(count):
            doc = copy.deepcopy(docs["inv"])
            doc.id = f"{doc.id}#{k + 1}"
            parts.append(Part(doc, scan))
        return Source("oversize-color-300dpi", "oversize-color-300dpi.pdf", parts,
                      "300 dpi colour scan sized just over the 25 MiB upload limit.", ["size-limit"],
                      intake=("reject", "file exceeds 25 MiB"))

    data, _, _ = write(make(1), target_dir)
    count = math.ceil(27 * 1048576 / len(data))
    data, pages, _ = write(make(count), target_dir)
    print(f"wrote {target_dir / 'oversize-color-300dpi.pdf'} ({len(data) / 1048576:.1f} MiB, {len(pages)} pages)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="build only sources whose id starts with this prefix (no manifest)")
    parser.add_argument("--oversize", action="store_true",
                        help="also write a >25 MiB PDF to validation/corpus-local/ (git-ignored, not in the manifest)")
    args = parser.parse_args()
    if args.oversize:
        build_oversize(HERE / "corpus-local")
        return
    sources, max_parts = all_sources()
    sources += max_sources(max_parts)
    ids = Counter(s.id for s in sources)
    dupes = [i for i, n in ids.items() if n > 1]
    if dupes:
        raise SystemExit(f"duplicate source ids: {dupes}")
    if args.only:
        sources = [s for s in sources if s.id.startswith(args.only)]
    elif CORPUS.exists():
        for child in CORPUS.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
    records = []
    started = time.time()
    for source in sources:
        t0 = time.time()
        data, pages, documents = write(source, CORPUS)
        records.append(source_record(source, data, pages, documents))
        print(f"{source.id:<34} {len(pages):>4} pages {len(data) / 1024:>8.0f} KiB  {time.time() - t0:5.1f}s")
    if args.only:
        return
    manifest = {
        "schema_version": "2",
        "generator": {"name": "validation/build_corpus.py", "version": GENERATOR_VERSION, "fonts": fonts_used(),
                      "note": "Deterministic layout and noise; byte-identical output needs the same fonts and "
                              "library versions (requirements.txt). Encrypted sources are never byte-stable."},
        "self_organizations": [BUYER.name, BUYER.printed, BUYER.extra["short"], BUYER.extra["long"]],
        "sources": records,
        "coverage": coverage(records),
        "stats": stats(records),
    }
    (CORPUS / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    st = manifest["stats"]
    print(f"\n{st['sources']} sources, {st['pages']} pages, {st['documents']} documents, {st['rows']} rows, "
          f"{st['bytes'] / 1048576:.1f} MiB in {time.time() - started:.0f}s")


if __name__ == "__main__":
    main()
