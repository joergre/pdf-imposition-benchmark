#!/usr/bin/env python3
"""Audit whether CropBox-only writes preserve decoded content and image streams."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile
from typing import Any, Sequence

import fitz

from benchmark_common import SEED, read_jsonl, sha256_bytes, stratified_subset, utc_timestamp


def content_fingerprint(document: fitz.Document, page_number: int) -> dict[str, Any]:
    page = document[page_number]
    content = page.read_contents()
    images = []
    for info in page.get_images(full=True):
        xref = int(info[0])
        stream = document.xref_stream_raw(xref)
        images.append(sha256_bytes(stream if stream is not None else b""))
    return {"content_sha256": sha256_bytes(content), "image_sha256": sorted(images),
            "mediabox": [round(float(v), 6) for v in page.mediabox],
            "cropbox": [round(float(v), 6) for v in page.cropbox],
            "rotate": int(page.rotation)}


def select_audit_rows(rows: Sequence[dict[str, Any]], per_class: int = 1) -> list[dict[str, Any]]:
    selected = []
    for class_name in ("1->1", "2->1", "2->1 (90°)", "4->1"):
        candidates = sorted((row for row in rows if row["class"] == class_name),
                            key=lambda row: (row["work_id"], row["source_page"]))
        works = sorted({row["work_id"] for row in candidates})
        for work_id in works[:per_class]:
            selected.append(next(row for row in candidates if row["work_id"] == work_id))
    return selected


def select_all_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return every ground-truth source sheet once, in deterministic order."""
    unique: dict[tuple[str, int], dict[str, Any]] = {}
    for row in rows:
        unique.setdefault((str(row["work_id"]), int(row["source_page"])), row)
    return [unique[key] for key in sorted(unique)]


def _compare_fingerprints(before: dict[str, Any], after: dict[str, Any], source_page: int,
                          box: Sequence[float]) -> dict[str, Any]:
    return {"source_page": source_page, "box": list(box),
            "content_sha256_before": before["content_sha256"],
            "content_sha256_after": after["content_sha256"],
            "content_sha256_equal": before["content_sha256"] == after["content_sha256"],
            "image_sha256_equal": before["image_sha256"] == after["image_sha256"],
            "image_stream_count": len(before["image_sha256"]),
            "mediabox_unchanged": before["mediabox"] == after["mediabox"],
            "rotate_unchanged": before["rotate"] == after["rotate"],
            "cropbox_changed": before["cropbox"] != after["cropbox"],
            "writer_mutation_detected": before["content_sha256"] != after["content_sha256"] or
                                        before["image_sha256"] != after["image_sha256"]}


def audit_pages(source_pdf: str | Path, pages: Sequence[tuple[int, Sequence[float]]]
                ) -> list[dict[str, Any]]:
    """Write one disposable copy, change only CropBox on every page and compare streams.

    Auditing several pages of one document with a single save keeps a full
    holdout audit affordable; source PDFs themselves remain read-only.
    """
    source_pdf = Path(source_pdf)
    with tempfile.TemporaryDirectory(prefix="cropbox-audit-") as temporary:
        output = Path(temporary) / "cropbox-only.pdf"
        with fitz.open(source_pdf) as document:
            before = {page_number: content_fingerprint(document, page_number - 1)
                      for page_number, _box in pages}
            for page_number, box in pages:
                page = document[page_number - 1]
                media = page.mediabox
                rectangle = fitz.Rect(media.x0 + box[0] * media.width, media.y0 + box[1] * media.height,
                                      media.x0 + box[2] * media.width, media.y0 + box[3] * media.height)
                page.set_cropbox(rectangle)
            document.save(output, garbage=0, clean=False, deflate=False, pretty=False)
        with fitz.open(output) as changed:
            after = {page_number: content_fingerprint(changed, page_number - 1)
                     for page_number, _box in pages}
    return [_compare_fingerprints(before[page_number], after[page_number], page_number, box)
            for page_number, box in pages]


def audit_page(source_pdf: str | Path, source_page: int, box: Sequence[float]) -> dict[str, Any]:
    """Write a disposable copy, change only CropBox, and compare stream bytes."""
    return audit_pages(source_pdf, [(int(source_page), box)])[0]


def summarize(results: Sequence[dict[str, Any]]) -> dict[str, int]:
    """Aggregate the audit rows, including real CropBox and rotation changes."""
    return {"audited": len(results),
            "content_identical": sum(bool(row["content_sha256_equal"]) for row in results),
            "images_identical": sum(bool(row["image_sha256_equal"]) for row in results),
            "mutations": sum(bool(row["writer_mutation_detected"]) for row in results),
            "cropbox_changed": sum(bool(row["cropbox_changed"]) for row in results),
            "rotate_changed": sum(not bool(row["rotate_unchanged"]) for row in results),
            "mediabox_unchanged": sum(bool(row["mediabox_unchanged"]) for row in results)}


MAX_MARKDOWN_ROWS = 20


def markdown_report(report: dict[str, Any]) -> str:
    lines = ["# CropBox stream-invariance audit", "",
             f"Seed: `{report['seed']}`. Generated: `{report['created_utc']}`.", "",
             "Only a disposable copy is written; source PDFs remain read-only.", "",
             "| Work | Class | Page | Content SHA equal | Image SHA equal | CropBox changed | Writer mutation |",
             "|---|---|---:|---|---|---|---|"]
    results = report["results"]
    for row in results[:MAX_MARKDOWN_ROWS]:
        lines.append(f"| {row['work_id']} | {row['class']} | {row['source_page']} | "
                     f"{row['content_sha256_equal']} | {row['image_sha256_equal']} | "
                     f"{row['cropbox_changed']} | {row['writer_mutation_detected']} |")
    if len(results) > MAX_MARKDOWN_ROWS:
        lines.append("| … | … | … | … | … | … | … |")
        lines.extend(["", f"Tabelle zeigt die ersten {MAX_MARKDOWN_ROWS} von {len(results)} Zeilen; "
                          "vollständige Liste im JSON."])
    summary = report["summary"]
    lines.extend(["", f"Audited: **{summary['audited']}**; content identical: "
                 f"**{summary['content_identical']}**; image streams identical: "
                 f"**{summary['images_identical']}**; mutations: "
                 f"**{summary['mutations']}**; CropBox changed: **{summary.get('cropbox_changed', 0)}**; "
                 f"Rotate changed: **{summary.get('rotate_changed', 0)}**; MediaBox unchanged: "
                 f"**{summary.get('mediabox_unchanged', 0)}**.", ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--per-class", type=int, default=1)
    parser.add_argument("--full", action="store_true",
                        help="audit every ground-truth source sheet instead of a per-class sample")
    args = parser.parse_args(argv)
    from benchmark_common import find_source_pdf
    all_rows = read_jsonl(args.ground_truth)
    rows = select_all_rows(all_rows) if args.full else select_audit_rows(all_rows, args.per_class)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["work_id"]), []).append(row)
    results: list[dict[str, Any]] = []
    for work_id in sorted(grouped):
        members = sorted(grouped[work_id], key=lambda row: int(row["source_page"]))
        pdf = find_source_pdf(args.corpus_dir, work_id, members[0].get("quell_pdf_sha256"))
        pages = [(int(row["source_page"]), row["targets"][0]["box"]) for row in members]
        for row, result in zip(members, audit_pages(pdf, pages)):
            result.update({"work_id": work_id, "class": row["class"]})
            results.append(result)
            print("AUDIT " + json.dumps({key: result[key] for key in
                  ("work_id", "class", "source_page", "content_sha256_equal", "image_sha256_equal",
                   "cropbox_changed", "writer_mutation_detected")}, ensure_ascii=False), flush=True)
    results.sort(key=lambda row: (row["work_id"], int(row["source_page"])))
    report = {"seed": SEED, "created_utc": utc_timestamp(), "scope": "full" if args.full else "per-class",
              "results": results, "summary": summarize(results)}
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(markdown_report(report), encoding="utf-8")
    print("AUDIT_SUMMARY " + json.dumps(report["summary"], ensure_ascii=False, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
