#!/usr/bin/env python3
"""Build v1 fixed-100-DPI ground truth from a read-only corpus snapshot.

Required environment:
  BENCHMARK_CORPUS_DIR  root containing one directory per work
  BENCHMARK_REF_DIR     isolated reference-page cache
  BENCHMARK_OUT_DIR     writable report/JSONL destination
  BENCHMARK_INVENTORY   sanitized-source inventory JSON from the baseline audit

No input PDF is modified. JSONL contains work IDs and measurements, never local paths.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import datetime as dt
import json
import os
from pathlib import Path
import random
import re
import statistics
import time

import cv2
import numpy as np
import pymupdf

SEED = 20261218
NCC_MIN = 0.92
DPI = 100
CLASSES = ("1->1", "2->1", "2->1 (90°)", "4->1")


def natural(name: str):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name)]


def render_gray(page: pymupdf.Page) -> np.ndarray:
    pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def rotations_for(label: str) -> tuple[int, ...]:
    return (90, 270, 0, 180) if label in ("2->1 (90°)", "4->1") else (0, 90, 180, 270)


def rotate_image(image: np.ndarray, rotation: int) -> np.ndarray:
    if rotation == 0:
        return image
    if rotation == 90:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if rotation == 180:
        return cv2.rotate(image, cv2.ROTATE_180)
    return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)


def match_one(source: np.ndarray, target: np.ndarray, rotation: int) -> dict:
    templ = rotate_image(target, rotation)
    sh, sw = source.shape
    th, tw = templ.shape
    if th > sh or tw > sw:
        scale = min(sw / tw, sh / th)
        if scale < 0.80:
            return {"ncc_score": -1.0}
        templ = cv2.resize(templ, (max(1, int(tw * scale)), max(1, int(th * scale))), interpolation=cv2.INTER_AREA)
        th, tw = templ.shape
    if min(templ.shape) < 2 or np.std(templ) < 1e-6:
        return {"ncc_score": -1.0}
    result = cv2.matchTemplate(source, templ, cv2.TM_CCOEFF_NORMED)
    _, score, _, location = cv2.minMaxLoc(result)
    x, y = location
    return {"ncc_score": float(score), "rotation": int(rotation),
            "cut_rotation": int((-rotation) % 360),
            "box": [x / sw, y / sh, (x + tw) / sw, (y + th) / sh],
            "matched_pixels": [tw, th], "source_pixels": [sw, sh]}


def split_works(complete: list[dict]) -> tuple[set[str], set[str], dict]:
    dev, holdout = set(), set()
    detail = {}
    for class_index, label in enumerate(CLASSES):
        ids = sorted(r["id"] for r in complete if r["class"] == label)
        rng = random.Random(SEED + class_index)
        rng.shuffle(ids)
        n_dev = int(len(ids) * 0.60 + 0.5) if ids else 0
        dev.update(ids[:n_dev])
        holdout.update(ids[n_dev:])
        detail[label] = {"total": len(ids), "dev": n_dev, "holdout": len(ids) - n_dev,
                         "dev_ids": ids[:n_dev], "holdout_ids": ids[n_dev:]}
    return dev, holdout, detail


def choose_source(directory: Path) -> Path:
    pdfs = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.casefold() == ".pdf")
    exact = [p for p in pdfs if p.stem in (directory.name, directory.name.removesuffix("_OCR"))]
    if len(exact) == 1:
        return exact[0]
    if len(pdfs) == 1:
        return pdfs[0]
    raise ValueError(f"No unambiguous source PDF for {directory.name}")


def reference_dir(corpus: Path, cache: Path, work_id: str, expected: int) -> Path:
    for candidate in (cache / work_id / "tmp", corpus / work_id / "tmp"):
        if len(list(candidate.glob("seite_*.pdf"))) == expected:
            return candidate
    raise ValueError(f"Reference pages missing for {work_id}: expected {expected}")


def reconstruct_work(row: dict, source: str, reference: str) -> dict:
    started = time.monotonic()
    targets = sorted(Path(reference).glob("seite_*.pdf"), key=lambda p: natural(p.name))
    records = []
    errors = []
    with pymupdf.open(source) as source_doc:
        target_pos = 0
        per_sheet = {"1->1": 1, "2->1": 2, "2->1 (90°)": 2, "4->1": 4}[row["class"]]
        for source_index in range(len(source_doc)):
            source_gray = render_gray(source_doc[source_index])
            sheets = []
            expected = min(per_sheet, len(targets) - target_pos)
            for offset in range(expected):
                target_number = target_pos + offset
                try:
                    with pymupdf.open(targets[target_number]) as target_doc:
                        target_gray = render_gray(target_doc[0])
                    candidates = [match_one(source_gray, target_gray, rot) for rot in rotations_for(row["class"])]
                    best = max(candidates, key=lambda x: x["ncc_score"])
                    best.update({"target_page": target_number + 1, "target_file": targets[target_number].name,
                                 "match_method": "template_100dpi", "needs_review": best["ncc_score"] < NCC_MIN})
                    sheets.append(best)
                except Exception as exc:
                    errors.append(f"source {source_index + 1}/target {target_number + 1}: {type(exc).__name__}: {exc}")
                    sheets.append({"target_page": target_number + 1, "ncc_score": -1.0, "needs_review": True})
            records.append({"work_id": row["id"], "class": row["class"], "source_page": source_index + 1,
                            "targets": sheets})
            target_pos += expected
        if target_pos != len(targets):
            errors.append(f"Assigned {target_pos}/{len(targets)} target pages")
    scores = [t["ncc_score"] for record in records for t in record["targets"]]
    review = [{"source_page": r["source_page"], "target_page": t["target_page"], "ncc_score": t["ncc_score"]}
              for r in records for t in r["targets"] if t.get("needs_review")]
    return {**row, "records": records, "scores": scores, "needs_review": review, "errors": errors,
            "complete": not review and not errors and len(records) == row["M"],
            "seconds": round(time.monotonic() - started, 2)}


def write_jsonl(path: Path, results: list[dict], ids: set[str]) -> int:
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for result in sorted(results, key=lambda x: x["id"]):
            if result["id"] in ids:
                for record in result["records"]:
                    handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
                    count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--works", nargs="*")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()
    corpus = Path(os.environ["BENCHMARK_CORPUS_DIR"])
    cache = Path(os.environ["BENCHMARK_REF_DIR"])
    out = Path(os.environ["BENCHMARK_OUT_DIR"])
    inventory = json.loads(Path(os.environ["BENCHMARK_INVENTORY"]).read_text(encoding="utf-8"))
    rows = inventory["eligible"]
    if args.works:
        selected = set(args.works)
        rows = [r for r in rows if r["id"] in selected]
        if {r["id"] for r in rows} != selected:
            raise ValueError("Requested work is not eligible")
    out.mkdir(parents=True, exist_ok=True)
    results = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = {}
        for row in rows:
            source = choose_source(corpus / row["id"])
            reference = reference_dir(corpus, cache, row["id"], row["N"])
            futures[pool.submit(reconstruct_work, row, str(source), str(reference))] = row["id"]
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            results.append(result)
            print("MATCH " + json.dumps({"id": result["id"], "complete": result["complete"],
                  "pages": len(result["scores"]), "review": len(result["needs_review"]),
                  "seconds": result["seconds"]}, ensure_ascii=False), flush=True)
    complete = [r for r in results if r["complete"]]
    dev, holdout, split = split_works(complete)
    n_dev = write_jsonl(out / "ground_truth_dev.jsonl", results, dev)
    n_holdout = write_jsonl(out / "ground_truth_holdout.jsonl", results, holdout)
    scores = [s for r in results for s in r["scores"]]
    lines = ["STATUS: fertig" if all(split[c]["total"] for c in CLASSES) else "STATUS: fehler", "",
             "# Ground truth v1 — fixed 100 DPI", "",
             f"Generated: {dt.datetime.now().astimezone().isoformat(timespec='seconds')}", "",
             f"Works: {len(results)}; complete: {len(complete)}; target pages: {len(scores)}; "
             f"needs_review: {sum(len(r['needs_review']) for r in results)}; seed: {SEED}; NCC >= {NCC_MIN}.", "",
             f"JSONL source-sheet rows: dev={n_dev}, holdout={n_holdout}.", "",
             "All inputs are read-only; local paths are intentionally omitted."]
    (out / "ground_truth_report_v1_fixed100dpi.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"V1_SUMMARY works={len(results)} complete={len(complete)} pages={len(scores)} dev={n_dev} holdout={n_holdout}")


if __name__ == "__main__":
    main()
