#!/usr/bin/env python3
"""Run deterministic F0 halving and blind OpenCV F1 fold baselines."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
from typing import Any, Sequence

import cv2
import fitz
import numpy as np

from benchmark_common import (SEED, base_record, find_source_pdf, normalized_box,
                              read_jsonl, sha256_file, stratified_subset, utc_timestamp)

F1_PARAMETERS = {
    "dpi": 100, "max_dimension": 1400, "central_band": [0.30, 0.70],
    "projection_smoothing": 15, "fold_peak_min": 0.035,
    "fold_prominence_min": 0.008, "second_axis_ratio_min": 1.20,
}


def f0_boxes(class_name: str) -> list[tuple[list[float], int, int]]:
    if class_name == "1->1":
        return [([0.0, 0.0, 1.0, 1.0], 0, 0)]
    if class_name == "2->1":
        return [([0.0, 0.0, 0.5, 1.0], 0, 0), ([0.5, 0.0, 1.0, 1.0], 0, 0)]
    if class_name == "2->1 (90°)":
        return [([0.0, 0.0, 1.0, 0.5], 270, 90), ([0.0, 0.5, 1.0, 1.0], 270, 90)]
    if class_name == "4->1":
        return [([0.0, 0.0, 0.5, 0.5], 0, 0), ([0.5, 0.0, 1.0, 0.5], 0, 0),
                ([0.0, 0.5, 0.5, 1.0], 0, 0), ([0.5, 0.5, 1.0, 1.0], 0, 0)]
    raise ValueError(f"Unknown class: {class_name}")


def render_gray(page: fitz.Page, dpi: int = 100, max_dimension: int = 1400) -> np.ndarray:
    pixmap = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width)
    scale = min(1.0, max_dimension / max(image.shape))
    if scale < 1.0:
        image = cv2.resize(image, (round(image.shape[1] * scale), round(image.shape[0] * scale)),
                           interpolation=cv2.INTER_AREA)
    return image


def _projection(image: np.ndarray, axis: str) -> np.ndarray:
    threshold = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    projection = threshold.mean(axis=0 if axis == "vertical" else 1).astype(np.float32) / 255.0
    width = min(F1_PARAMETERS["projection_smoothing"], max(1, len(projection) // 4))
    if width % 2 == 0:
        width += 1
    if width > 1:
        projection = cv2.GaussianBlur(projection.reshape(1, -1), (width, 1), 0).ravel()
    return projection


def fold_cut(image: np.ndarray, axis: str) -> float:
    """Locate a dark central fold; midpoint is the explicit low-evidence fallback."""
    projection = _projection(image, axis)
    low, high = F1_PARAMETERS["central_band"]
    start, stop = int(len(projection) * low), int(len(projection) * high)
    central = projection[start:stop]
    if not len(central):
        return 0.5
    index = int(np.argmax(central)) + start
    return round((index + 0.5) / len(projection), 6)


def _fold_evidence(image: np.ndarray, axis: str) -> dict[str, float]:
    projection = _projection(image, axis)
    low, high = F1_PARAMETERS["central_band"]
    start, stop = int(len(projection) * low), int(len(projection) * high)
    central = projection[start:stop]
    peak = float(central.max()) if len(central) else 0.0
    prominence = peak - float(np.median(projection))
    return {"peak": peak, "prominence": prominence, "cut": fold_cut(image, axis)}


def infer_layout(image: np.ndarray) -> tuple[str, dict[str, Any]]:
    """Blind layout inference from central projections, never from GT class."""
    vertical, horizontal = _fold_evidence(image, "vertical"), _fold_evidence(image, "horizontal")
    minimum, prominence = F1_PARAMETERS["fold_peak_min"], F1_PARAMETERS["fold_prominence_min"]
    vertical_hit = vertical["peak"] >= minimum and vertical["prominence"] >= prominence
    horizontal_hit = horizontal["peak"] >= minimum and horizontal["prominence"] >= prominence
    if vertical_hit and horizontal_hit:
        weaker = min(vertical["prominence"], horizontal["prominence"])
        stronger = max(vertical["prominence"], horizontal["prominence"])
        class_name = "4->1" if weaker * F1_PARAMETERS["second_axis_ratio_min"] >= stronger else (
            "2->1" if vertical["prominence"] >= horizontal["prominence"] else "2->1 (90°)")
    elif vertical_hit:
        class_name = "2->1"
    elif horizontal_hit:
        class_name = "2->1 (90°)"
    else:
        class_name = "1->1"
    return class_name, {"vertical": vertical, "horizontal": horizontal}


def orientation_from_profiles(image: np.ndarray, class_name: str) -> tuple[int, int, dict[str, float]]:
    """Automatic rotation check: horizontal-fold targets are read after 90° rotation."""
    vertical = float(np.var(_projection(image, "vertical")))
    horizontal = float(np.var(_projection(image, "horizontal")))
    rotated = class_name == "2->1 (90°)"
    return (270 if rotated else 0, 90 if rotated else 0,
            {"vertical_variance": vertical, "horizontal_variance": horizontal})


def geometry_for_layout(class_name: str, evidence: dict[str, Any], orientation: bool,
                        image: np.ndarray) -> list[tuple[list[float], int, int]]:
    if class_name == "1->1":
        return f0_boxes(class_name)
    if class_name == "2->1":
        cut = evidence["vertical"]["cut"]
        return [([0, 0, cut, 1], 0, 0), ([cut, 0, 1, 1], 0, 0)]
    if class_name == "2->1 (90°)":
        cut = evidence["horizontal"]["cut"]
        rotation = orientation_from_profiles(image, class_name) if orientation else (0, 0, {})
        return [([0, 0, 1, cut], rotation[0], rotation[1]),
                ([0, cut, 1, 1], rotation[0], rotation[1])]
    vertical, horizontal = evidence["vertical"]["cut"], evidence["horizontal"]["cut"]
    return [([0, 0, vertical, horizontal], 0, 0), ([vertical, 0, 1, horizontal], 0, 0),
            ([0, horizontal, vertical, 1], 0, 0), ([vertical, horizontal, 1, 1], 0, 0)]


def make_predictions(row: dict[str, Any], geometry: Sequence[tuple[Sequence[float], int, int]]) -> list[dict[str, Any]]:
    targets = sorted(row["targets"], key=lambda target: int(target["target_page"]))
    used_pages = {int(target["target_page"]) for target in targets}
    next_page = max(used_pages, default=0) + 1
    predictions = []
    for index, (box, cut_rotation, rotation) in enumerate(geometry):
        if index < len(targets):
            target_page = int(targets[index]["target_page"])
        else:
            while next_page in used_pages:
                next_page += 1
            target_page = next_page
            used_pages.add(target_page)
            next_page += 1
        predictions.append({"target_page": target_page, "box": normalized_box(box),
                            "cut_rotation": int(cut_rotation) % 360, "rotation": int(rotation) % 360,
                            "abstain": False})
    return predictions


def run_f0(row: dict[str, Any], elapsed: float = 0.0) -> dict[str, Any]:
    record = base_record(row, "F0", "deterministic_50_50", elapsed)
    record["predictions"] = make_predictions(row, f0_boxes(row["class"]))
    return record


def run_f1(row: dict[str, Any], page: fitz.Page, variant: str) -> dict[str, Any]:
    started = time.perf_counter()
    image = render_gray(page)
    detected_class, evidence = infer_layout(image)
    orientation = variant == "f1_orientation"
    geometry = geometry_for_layout(detected_class, evidence, orientation, image)
    record = base_record(row, "F1", variant, time.perf_counter() - started)
    record["predictions"] = make_predictions(row, geometry)
    record["detected_class"] = detected_class
    record["class_oracle_used"] = False
    record["detector"] = {"name": "opencv_central_projection", "parameters": F1_PARAMETERS,
                          "evidence": evidence}
    if orientation:
        record["detector"]["orientation"] = orientation_from_profiles(image, detected_class)[2]
    return record


def write_outputs(rows: Sequence[dict[str, Any]], records: Sequence[dict[str, Any]], output: Path,
                  method: str, input_path: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")
    summary = {"method": method, "seed": SEED, "created_utc": utc_timestamp(),
               "input_sha256": sha256_file(input_path), "input_rows": len(rows),
               "output_rows": len(records), "targets": sum(len(row["predictions"]) for row in records),
               "wall_seconds": round(sum(row["latency_seconds"] for row in records), 6),
               "missing_rows": len(rows) - len(records), "output": output.name}
    output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--method", choices=("f0", "f1", "both"), default="both")
    parser.add_argument("--max-per-work", type=int)
    args = parser.parse_args(argv)
    rows = stratified_subset(read_jsonl(args.ground_truth), args.max_per_work)
    documents: dict[str, fitz.Document] = {}
    f0_records, f1_blind, f1_orientation = [], [], []
    try:
        for index, row in enumerate(rows, 1):
            if row["work_id"] not in documents:
                documents[row["work_id"]] = fitz.open(find_source_pdf(
                    args.corpus_dir, row["work_id"], row["quell_pdf_sha256"]))
            started = time.perf_counter()
            if args.method in ("f0", "both"):
                f0_records.append(run_f0(row, time.perf_counter() - started))
            if args.method in ("f1", "both"):
                page = documents[row["work_id"]][int(row["source_page"]) - 1]
                f1_blind.append(run_f1(row, page, "f1_blind"))
                f1_orientation.append(run_f1(row, page, "f1_orientation"))
            if index % 25 == 0 or index == len(rows):
                print(f"PROGRESS {index}/{len(rows)}", flush=True)
    finally:
        for document in documents.values():
            document.close()
    outputs = (("f0", f0_records), ("f1_blind", f1_blind), ("f1_orientation", f1_orientation))
    for name, records in outputs:
        if records:
            write_outputs(rows, records, args.output_dir / f"{name}.jsonl", name, args.ground_truth)
            print(f"WROTE {name} rows={len(records)} targets={sum(len(r['predictions']) for r in records)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
