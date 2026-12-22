#!/usr/bin/env python3
"""Build the deterministic GT OCR cache used by verify_pdf_split.py.

Each non-blank GT target is cropped losslessly via PyMuPDF CropBox,
rotated with set_rotation, rendered at 300 DPI grayscale and OCRed
with ``tesseract -l deu --psm 6``. Output is cache.jsonl (sorted by
werk_id, source_page, target_page) plus manifest.json. No timestamps,
so rebuilding from the same inputs is byte-identical.
"""
from __future__ import annotations
import argparse, json, shutil, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_pdf_split import read_jsonl, sha256_file, find_corpus_pdf, render_cut_text, expected_cuts

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ground-truth", required=True); ap.add_argument("--corpus-dir", required=True)
    ap.add_argument("--cache-dir", required=True); ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--tesseract", default="tesseract")
    args = ap.parse_args(argv)
    if shutil.which(args.tesseract) is None:
        print("tesseract not found", file=sys.stderr); return 2
    gt_path, corpus_dir, cache_dir = Path(args.ground_truth), Path(args.corpus_dir), Path(args.cache_dir)
    jobs = []
    for row in read_jsonl(gt_path):
        pdf = find_corpus_pdf(corpus_dir, row["work_id"])
        for cut in expected_cuts(row):
            jobs.append((row, cut, pdf))
    def build(item):
        row, cut, pdf = item
        md = corpus_dir / row["work_id"] / "md" / f"seite_{cut['target_page']:03d}.md"
        entry = {"werk_id": row["work_id"], "class": row["class"], "source_page": int(row["source_page"]),
                 "target_page": cut["target_page"], "bbox_norm": cut["bbox_norm"], "rotation_deg": cut["rotation_deg"],
                 "md_available": md.is_file()}
        entry["text"] = render_cut_text(pdf, int(row["source_page"]), cut["bbox_norm"], cut["rotation_deg"]) if pdf else ""
        entry["corpus_pdf_available"] = pdf is not None
        return entry
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        entries = list(ex.map(build, jobs))
    entries.sort(key=lambda e: (e["werk_id"], e["source_page"], e["target_page"]))
    cache_dir.mkdir(parents=True, exist_ok=True)
    with (cache_dir / "cache.jsonl").open("w", encoding="utf-8") as f:
        for e in entries: f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
    manifest = {"ground_truth_sha256": sha256_file(gt_path), "entries": len(entries),
                "with_corpus_pdf": sum(e["corpus_pdf_available"] for e in entries),
                "with_md": sum(e["md_available"] for e in entries), "tesseract": args.tesseract, "dpi": 300, "lang": "deu", "psm": 6}
    (cache_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
