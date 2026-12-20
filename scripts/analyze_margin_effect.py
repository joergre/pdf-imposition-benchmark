#!/usr/bin/env python3
"""Measure topology accuracy and real ink loss on ruler-free source sheets."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Callable, Sequence

import fitz
import numpy as np
from PIL import Image

from benchmark_common import find_source_pdf, read_jsonl, stratified_subset, utc_timestamp

RecordKey = tuple[str, int]
ImageLoader = Callable[[RecordKey], Image.Image]
DARK_THRESHOLD = 180
MIN_CLIPPED_DARK_PIXELS = 15
MIN_CLIPPED_DARK_FRACTION = 0.002


def _record_key(row: dict[str, Any]) -> RecordKey:
    return str(row["work_id"]), int(row["source_page"])


def topology_em_sheet(ground_truth: Sequence[dict[str, Any]],
                      predictions: Sequence[dict[str, Any]]) -> dict[RecordKey, int]:
    """Exact unique target-page set and exact rotations, independent of box IoU."""
    truth_by_key = {_record_key(row): row for row in ground_truth}
    values: dict[RecordKey, int] = {}
    for prediction in predictions:
        key = _record_key(prediction)
        truth = truth_by_key.get(key)
        if truth is None:
            continue
        predicted_targets = prediction.get("predictions") or []
        predicted_pages = [int(target.get("target_page", index + 1))
                           for index, target in enumerate(predicted_targets)]
        truth_targets = {int(target["target_page"]): target for target in truth["targets"]}
        pages_exact = (len(predicted_pages) == len(set(predicted_pages)) and
                       set(predicted_pages) == set(truth_targets))
        rotations_exact = pages_exact
        for index, predicted in enumerate(predicted_targets):
            target = truth_targets.get(int(predicted.get("target_page", index + 1)))
            if target is None:
                rotations_exact = False
                continue
            rotations_exact = rotations_exact and (
                int(predicted.get("cut_rotation", 0)) % 360 == int(target["cut_rotation"]) % 360 and
                int(predicted.get("rotation", 0)) % 360 == int(target["rotation"]) % 360)
        values[key] = int(pages_exact and rotations_exact)
    return values


def _box_mask(box: Sequence[float], width: int, height: int) -> np.ndarray:
    """Select pixels whose centers lie in a normalized box."""
    x = (np.arange(width, dtype=np.float64) + 0.5) / width
    y = (np.arange(height, dtype=np.float64) + 0.5) / height
    x_selected = (x >= float(box[0])) & (x < float(box[2]))
    y_selected = (y >= float(box[1])) & (y < float(box[3]))
    return y_selected[:, None] & x_selected[None, :]


def real_ink_clip(image: Image.Image, truth_box: Sequence[float],
                  predicted_box: Sequence[float]) -> tuple[bool, dict[str, int | float]]:
    """Return whether GT-minus-prediction removes significant dark source pixels."""
    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    truth_mask = _box_mask(truth_box, image.width, image.height)
    predicted_mask = _box_mask(predicted_box, image.width, image.height)
    dark = gray < DARK_THRESHOLD
    dark_in_truth = int(np.count_nonzero(dark & truth_mask))
    clipped_dark = int(np.count_nonzero(dark & truth_mask & ~predicted_mask))
    fraction = clipped_dark / dark_in_truth if dark_in_truth else 0.0
    clipped = (clipped_dark >= MIN_CLIPPED_DARK_PIXELS and
               fraction >= MIN_CLIPPED_DARK_FRACTION)
    return clipped, {"dark_pixels_in_ground_truth": dark_in_truth,
                     "clipped_dark_pixels": clipped_dark,
                     "clipped_dark_fraction": fraction}


def analyze_run(ground_truth: Sequence[dict[str, Any]], predictions: Sequence[dict[str, Any]],
                image_loader: ImageLoader) -> dict[str, Any]:
    """Analyze matched sheets; missing, duplicate and unexpected targets count as ink loss."""
    truth_by_key = {_record_key(row): row for row in ground_truth}
    matched_predictions = [row for row in predictions if _record_key(row) in truth_by_key]
    topology = topology_em_sheet(ground_truth, matched_predictions)
    target_clips: list[int] = []
    sheet_clips: list[int] = []
    details: list[dict[str, Any]] = []

    for prediction in matched_predictions:
        key = _record_key(prediction)
        truth = truth_by_key[key]
        predicted_targets = prediction.get("predictions") or []
        by_page: dict[int, list[dict[str, Any]]] = {}
        for index, target in enumerate(predicted_targets):
            page = int(target.get("target_page", index + 1))
            by_page.setdefault(page, []).append(target)
        sheet_values: list[int] = []
        for target in truth["targets"]:
            page = int(target["target_page"])
            candidates = by_page.get(page, [])
            detail: dict[str, Any] = {"work_id": key[0], "source_page": key[1], "target_page": page}
            if not candidates:
                clipped = True
                detail.update({"missing_prediction": True, "unexpected_prediction": False,
                               "real_ink_clip": 1})
            else:
                predicted = candidates[0]
                clipped, diagnostics = real_ink_clip(image_loader(key), target["box"], predicted["box"])
                detail.update({"missing_prediction": False, "unexpected_prediction": False,
                               "real_ink_clip": int(clipped), **diagnostics})
            target_clips.append(int(clipped))
            sheet_values.append(int(clipped))
            details.append(detail)
            # Every duplicate after the first is an unexpected target.
            for duplicate in candidates[1:]:
                target_clips.append(1)
                sheet_values.append(1)
                details.append({"work_id": key[0], "source_page": key[1], "target_page": page,
                                "missing_prediction": False, "unexpected_prediction": True,
                                "duplicate_prediction": True, "real_ink_clip": 1})
        truth_pages = {int(target["target_page"]) for target in truth["targets"]}
        for page, candidates in by_page.items():
            if page in truth_pages:
                continue
            for _unexpected in candidates:
                target_clips.append(1)
                sheet_values.append(1)
                details.append({"work_id": key[0], "source_page": key[1], "target_page": page,
                                "missing_prediction": False, "unexpected_prediction": True,
                                "real_ink_clip": 1})
        sheet_clips.append(int(any(sheet_values)))

    return {
        "sheets": len(matched_predictions),
        "targets": len(target_clips),
        "topology_em_sheet": float(np.mean(list(topology.values()))) if topology else None,
        "real_ink_clip_rate_targets": float(np.mean(target_clips)) if target_clips else None,
        "real_ink_clip_rate_sheets": float(np.mean(sheet_clips)) if sheet_clips else None,
        "real_ink_clipped_targets": sum(target_clips),
        "real_ink_clipped_sheets": sum(sheet_clips),
        "details": details,
    }


class SheetImageLoader:
    """Load existing ruler-free PNGs or render ruler-free PDF pages at 150 DPI."""

    def __init__(self, corpus_dir: Path, image_dir: Path | None = None):
        self.corpus_dir = corpus_dir
        self.image_dir = image_dir
        self.ground_truth: dict[RecordKey, dict[str, Any]] = {}
        self.cache: dict[RecordKey, Image.Image] = {}

    def __call__(self, key: RecordKey) -> Image.Image:
        if key in self.cache:
            return self.cache[key]
        work_id, source_page = key
        png = (self.image_dir / f"{work_id}_p{source_page:04d}.png") if self.image_dir else None
        if png is not None and png.is_file():
            with Image.open(png) as source:
                image = source.convert("L")
        else:
            truth = self.ground_truth[key]
            pdf = find_source_pdf(self.corpus_dir, work_id, truth.get("quell_pdf_sha256"))
            with fitz.open(pdf) as document:
                pixmap = document[source_page - 1].get_pixmap(dpi=150, colorspace=fitz.csGRAY, alpha=False)
            image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
        self.cache[key] = image
        return image


def markdown_report(report: dict[str, Any]) -> str:
    lines = [
        "# Margin-effect diagnostics", "",
        "Topology EM ignores box IoU but requires the exact unique target-page set and exact rotations modulo 360.",
        "Real ink clip inspects GT minus prediction on ruler-free 150-DPI grayscale source sheets. "
        "A matched target is clipped when at least 15 dark pixels and at least 0.2% of the GT box's dark pixels are removed. "
        "Missing, duplicate and unexpected targets count as clipped.", "",
        "| Run | Sheets | Targets | Topology EM sheet | Real ink clip targets | Real ink clip sheets |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for run in report["runs"]:
        lines.append(f"| {run['name']} | {run['sheets']} | {run['targets']} | {run['topology_em_sheet']} | "
                     f"{run['real_ink_clip_rate_targets']} | {run['real_ink_clip_rate_sheets']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--image-dir", type=Path, help="optional ruler-free PNGs named WORK_p0001.png")
    parser.add_argument("--max-per-work", type=int)
    parser.add_argument("--predictions", action="append", required=True, metavar="NAME=JSONL")
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    args = parser.parse_args(argv)

    ground_truth = stratified_subset(read_jsonl(args.ground_truth), args.max_per_work)
    selected_keys = {_record_key(row) for row in ground_truth}
    loader = SheetImageLoader(args.corpus_dir, args.image_dir)
    loader.ground_truth = {_record_key(row): row for row in ground_truth}
    runs = []
    for specification in args.predictions:
        name, separator, path = specification.partition("=")
        if not separator or not name or not path:
            raise ValueError("--predictions requires NAME=JSONL")
        rows = [row for row in read_jsonl(path) if _record_key(row) in selected_keys]
        runs.append({"name": name, **analyze_run(ground_truth, rows, loader)})
    report = {
        "created_utc": utc_timestamp(),
        "source_render": {"dpi": 150, "colorspace": "grayscale", "ruler_margin": False},
        "thresholds": {"gray_below": DARK_THRESHOLD, "minimum_clipped_dark_pixels": MIN_CLIPPED_DARK_PIXELS,
                       "minimum_clipped_dark_fraction": MIN_CLIPPED_DARK_FRACTION},
        "runs": runs,
    }
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True,
                                           allow_nan=False) + "\n", encoding="utf-8")
    args.output_md.write_text(markdown_report(report), encoding="utf-8")
    print(json.dumps({"runs": len(runs), "sheets": len(ground_truth),
                      "output_json": args.output_json.name, "output_md": args.output_md.name}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
