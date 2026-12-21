#!/usr/bin/env python3
"""Classify why a run loses real ink on ruler-free source sheets.

``analyze_margin_effect`` answers *whether* a ground-truth target loses dark
pixels. This module answers *why*: the removed ink is attributed to the feature
it sits next to. Sheet fold lines are derived structurally from adjacent boxes
(ground truth and prediction), so no class oracle and no hard-coded sheet
geometry is used.

Cause taxonomy (first match wins at sheet level):

``abstained_no_prediction``
    The run released no prediction for the sheet (``abstained == True``); every
    ground-truth target is therefore missing and counts as clipped.
``wrong_topology``
    The predicted target-page set, its cardinality or its rotations disagree
    with the ground truth.
``text_collision_at_fold``
    The removed dark pixels lie closer to a sheet fold line than to any outer
    ground-truth edge, i.e. the cut crosses text at the fold.
``marginal_note_or_pagina``
    The removed ink sits at an outer edge and the removed area stays below
    ``MARGINAL_AREA_LIMIT`` of the ground-truth box, the signature of a marginal
    note or a page number.
``reference_box_difference``
    The removed ink sits at an outer edge and the removed area is large, i.e.
    the prediction is systematically smaller than the reference box.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
from PIL import Image

from analyze_margin_effect import (DARK_THRESHOLD, MIN_CLIPPED_DARK_FRACTION,
                                   MIN_CLIPPED_DARK_PIXELS, SheetImageLoader, _box_mask,
                                   analyze_run)
from benchmark_common import read_jsonl, utc_timestamp

RecordKey = tuple[str, int]
ImageLoader = Callable[[RecordKey], Image.Image]

CAUSE_ABSTAINED = "abstained_no_prediction"
CAUSE_TOPOLOGY = "wrong_topology"
CAUSE_FOLD = "text_collision_at_fold"
CAUSE_MARGINAL = "marginal_note_or_pagina"
CAUSE_REFERENCE = "reference_box_difference"
CAUSE_PRIORITY = (CAUSE_ABSTAINED, CAUSE_TOPOLOGY, CAUSE_FOLD, CAUSE_MARGINAL, CAUSE_REFERENCE)
ADJACENCY_TOLERANCE = 1e-6
FOLD_SHARE_MIN = 0.5
MARGINAL_AREA_LIMIT = 0.05


def _record_key(row: dict[str, Any]) -> RecordKey:
    return str(row["work_id"]), int(row["source_page"])


def _boxes(targets: Sequence[dict[str, Any]]) -> list[list[float]]:
    return [[float(value) for value in target["box"]] for target in targets]


def adjacent_cut_lines(boxes: Sequence[Sequence[float]],
                       tolerance: float = ADJACENCY_TOLERANCE) -> dict[str, list[float]]:
    """Return the fold lines implied by pairs of side-by-side or stacked boxes."""
    x_lines: list[float] = []
    y_lines: list[float] = []
    for index, first in enumerate(boxes):
        for second in boxes[index + 1:]:
            if min(first[3], second[3]) - max(first[1], second[1]) > tolerance:
                if first[2] <= second[0] + tolerance:
                    x_lines.append((first[2] + second[0]) / 2)
                elif second[2] <= first[0] + tolerance:
                    x_lines.append((second[2] + first[0]) / 2)
            if min(first[2], second[2]) - max(first[0], second[0]) > tolerance:
                if first[3] <= second[1] + tolerance:
                    y_lines.append((first[3] + second[1]) / 2)
                elif second[3] <= first[1] + tolerance:
                    y_lines.append((second[3] + first[1]) / 2)
    return {"x": sorted({round(value, 6) for value in x_lines}),
            "y": sorted({round(value, 6) for value in y_lines})}


def outer_edges(boxes: Sequence[Sequence[float]], index: int,
                tolerance: float = ADJACENCY_TOLERANCE) -> dict[str, float]:
    """Return the edges of ``boxes[index]`` that no other box borders."""
    box = boxes[index]
    edges = {"left": box[0], "right": box[2], "top": box[1], "bottom": box[3]}
    outer: dict[str, float] = {}
    for name, value in edges.items():
        adjacent = False
        for other_index, other in enumerate(boxes):
            if other_index == index:
                continue
            if name in ("left", "right"):
                if min(box[3], other[3]) - max(box[1], other[1]) <= tolerance:
                    continue
                border = other[2] if name == "left" else other[0]
                adjacent = border <= value + tolerance if name == "left" else border >= value - tolerance
            else:
                if min(box[2], other[2]) - max(box[0], other[0]) <= tolerance:
                    continue
                border = other[3] if name == "top" else other[1]
                adjacent = border <= value + tolerance if name == "top" else border >= value - tolerance
            if adjacent:
                break
        if not adjacent:
            outer[name] = value
    return outer


def topology_issues(truth: dict[str, Any], prediction: dict[str, Any]) -> list[str]:
    """Return human-readable topology disagreements between truth and prediction."""
    issues: list[str] = []
    truth_targets = {int(target["target_page"]): target for target in truth.get("targets") or []}
    predicted = prediction.get("predictions") or []
    predicted_pages = [int(target.get("target_page", index + 1))
                       for index, target in enumerate(predicted)]
    if len(predicted_pages) != len(set(predicted_pages)):
        issues.append("duplicate_target_page")
    for page in sorted(set(truth_targets) - set(predicted_pages)):
        issues.append(f"missing_target_page_{page}")
    for page in sorted(set(predicted_pages) - set(truth_targets)):
        issues.append(f"unexpected_target_page_{page}")
    for index, target in enumerate(predicted):
        page = int(target.get("target_page", index + 1))
        reference = truth_targets.get(page)
        if reference is None:
            continue
        if int(target.get("cut_rotation", 0)) % 360 != int(reference["cut_rotation"]) % 360:
            issues.append(f"cut_rotation_mismatch_page_{page}")
        if int(target.get("rotation", 0)) % 360 != int(reference["rotation"]) % 360:
            issues.append(f"rotation_mismatch_page_{page}")
    return issues


def classify_target_clip(image: Image.Image, truth_box: Sequence[float], predicted_box: Sequence[float],
                         cut_lines: dict[str, list[float]], outer: dict[str, float]
                         ) -> dict[str, Any]:
    """Attribute the removed dark pixels of one target to a fold or an outer edge."""
    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    height, width = gray.shape
    truth_mask = _box_mask(truth_box, width, height)
    predicted_mask = _box_mask(predicted_box, width, height)
    removed = truth_mask & ~predicted_mask
    dark = gray < DARK_THRESHOLD
    clipped = dark & removed
    clipped_pixels = int(np.count_nonzero(clipped))
    removed_pixels = int(np.count_nonzero(removed))
    truth_pixels = int(np.count_nonzero(truth_mask))
    removed_fraction = removed_pixels / truth_pixels if truth_pixels else 0.0
    result: dict[str, Any] = {
        "clipped_dark_pixels": clipped_pixels,
        "removed_area_fraction": round(removed_fraction, 6),
        "fold_share": 0.0,
        "outer_share": 0.0,
        "cause": None,
    }
    if not clipped_pixels:
        return result
    rows, columns = np.nonzero(clipped)
    x = (columns + 0.5) / width
    y = (rows + 0.5) / height
    distances: list[np.ndarray] = []
    for line in cut_lines.get("x", []):
        distances.append(np.abs(x - float(line)))
    for line in cut_lines.get("y", []):
        distances.append(np.abs(y - float(line)))
    cut_distance = np.min(np.stack(distances), axis=0) if distances else np.full(x.shape, np.inf)
    outer_distances: list[np.ndarray] = []
    if "left" in outer:
        outer_distances.append(np.abs(x - float(outer["left"])))
    if "right" in outer:
        outer_distances.append(np.abs(x - float(outer["right"])))
    if "top" in outer:
        outer_distances.append(np.abs(y - float(outer["top"])))
    if "bottom" in outer:
        outer_distances.append(np.abs(y - float(outer["bottom"])))
    outer_distance = (np.min(np.stack(outer_distances), axis=0)
                      if outer_distances else np.full(x.shape, np.inf))
    at_fold = cut_distance <= outer_distance
    fold_share = float(np.mean(at_fold))
    result["fold_share"] = round(fold_share, 6)
    result["outer_share"] = round(1.0 - fold_share, 6)
    if fold_share >= FOLD_SHARE_MIN:
        result["cause"] = CAUSE_FOLD
    elif removed_fraction <= MARGINAL_AREA_LIMIT:
        result["cause"] = CAUSE_MARGINAL
    else:
        result["cause"] = CAUSE_REFERENCE
    return result


def _sheet_cause(targets: Sequence[dict[str, Any]]) -> str:
    """Pick the sheet cause weighted by clipped dark pixels, ties by priority."""
    weights: dict[str, int] = {}
    for target in targets:
        cause = target.get("cause")
        if cause is None:
            continue
        weights[cause] = weights.get(cause, 0) + int(target.get("clipped_dark_pixels") or 0)
    if not weights:
        return CAUSE_REFERENCE
    return min(weights, key=lambda cause: (-weights[cause], CAUSE_PRIORITY.index(cause)))


def classify_sheet(truth: dict[str, Any], prediction: dict[str, Any], details: Sequence[dict[str, Any]],
                   image_loader: ImageLoader) -> dict[str, Any]:
    """Classify every clipped target of one source sheet and aggregate the sheet cause."""
    key = _record_key(prediction)
    truth_boxes = _boxes(truth.get("targets") or [])
    predicted_targets = prediction.get("predictions") or []
    predicted_boxes = [[float(value) for value in target["box"]] for target in predicted_targets]
    cut_lines = adjacent_cut_lines(list(truth_boxes) + predicted_boxes)
    truth_cuts = adjacent_cut_lines(truth_boxes)
    predicted_cuts = adjacent_cut_lines(predicted_boxes)
    issues = topology_issues(truth, prediction)
    abstained = bool(prediction.get("abstained"))
    truth_by_page = {int(target["target_page"]): target for target in truth.get("targets") or []}
    truth_index = {int(target["target_page"]): index
                   for index, target in enumerate(truth.get("targets") or [])}

    classified: list[dict[str, Any]] = []
    for detail in details:
        page = int(detail["target_page"])
        entry: dict[str, Any] = {
            "target_page": page,
            "real_ink_clip": int(detail.get("real_ink_clip", 0)),
            "missing_prediction": bool(detail.get("missing_prediction")),
            "unexpected_prediction": bool(detail.get("unexpected_prediction")),
            "duplicate_prediction": bool(detail.get("duplicate_prediction")),
            "clipped_dark_pixels": int(detail.get("clipped_dark_pixels") or 0),
            "clipped_dark_fraction": detail.get("clipped_dark_fraction"),
            "predicted_box": detail.get("predicted_box"),
            "cause": None,
        }
        reference = truth_by_page.get(page)
        if reference is not None and entry["real_ink_clip"]:
            if entry["missing_prediction"] or entry["duplicate_prediction"]:
                entry["cause"] = CAUSE_TOPOLOGY
            else:
                metrics = classify_target_clip(
                    image_loader(key), reference["box"], detail["predicted_box"], cut_lines,
                    outer_edges(truth_boxes, truth_index[page]))
                entry.update({name: metrics[name] for name in
                              ("removed_area_fraction", "fold_share", "outer_share", "cause")})
                entry["clipped_dark_pixels"] = metrics["clipped_dark_pixels"]
        elif entry["real_ink_clip"]:
            entry["cause"] = CAUSE_TOPOLOGY
        classified.append(entry)

    clipped_targets = [entry for entry in classified if entry["real_ink_clip"]]
    if abstained:
        cause = CAUSE_ABSTAINED
    elif issues:
        cause = CAUSE_TOPOLOGY
    elif clipped_targets:
        cause = _sheet_cause(clipped_targets)
    else:
        cause = None
    split_axes = {axis: float(value) for axis, value in (prediction.get("split_axes") or {}).items()}
    axis_deltas = {}
    for axis, position in split_axes.items():
        candidates = truth_cuts.get(axis) or []
        if candidates:
            nearest = min(candidates, key=lambda value: abs(value - position))
            axis_deltas[axis] = round(position - nearest, 6)
    return {
        "work_id": key[0], "source_page": key[1], "class": truth.get("class"),
        "abstained": abstained, "quarantined": bool(prediction.get("quarantined")),
        "abstain_reason": str(prediction.get("abstain_reason") or ""),
        "real_ink_clip": bool(clipped_targets),
        "cause": cause,
        "topology_issues": issues,
        "split_class": prediction.get("split_class"),
        "split_axes": split_axes,
        "ground_truth_cuts": truth_cuts,
        "predicted_cuts": predicted_cuts,
        "axis_deltas": axis_deltas,
        "ink_density_max": prediction.get("ink_density_max"),
        "targets": classified,
    }


def forensics_run(ground_truth: Sequence[dict[str, Any]], predictions: Sequence[dict[str, Any]],
                   image_loader: ImageLoader) -> dict[str, Any]:
    """Classify every clipped source sheet of one run."""
    truth_by_key = {_record_key(row): row for row in ground_truth}
    matched = [row for row in predictions if _record_key(row) in truth_by_key]
    analysis = analyze_run(ground_truth, matched, image_loader)
    details_by_key: dict[RecordKey, list[dict[str, Any]]] = {}
    for detail in analysis["details"]:
        details_by_key.setdefault((str(detail["work_id"]), int(detail["source_page"])), []).append(detail)
    sheets = [classify_sheet(truth_by_key[_record_key(row)], row,
                             details_by_key.get(_record_key(row), []), image_loader)
              for row in matched]
    clipped = [sheet for sheet in sheets if sheet["real_ink_clip"]]
    by_cause: dict[str, int] = {}
    by_cause_committed: dict[str, int] = {}
    by_cause_abstained: dict[str, int] = {}
    for sheet in clipped:
        cause = str(sheet["cause"])
        by_cause[cause] = by_cause.get(cause, 0) + 1
        bucket = by_cause_abstained if sheet["abstained"] else by_cause_committed
        bucket[cause] = bucket.get(cause, 0) + 1
    return {
        "sheets": len(sheets),
        "clipped_sheets": len(clipped),
        "clipped_sheets_committed": sum(1 for sheet in clipped if not sheet["abstained"]),
        "clipped_sheets_abstained": sum(1 for sheet in clipped if sheet["abstained"]),
        "real_ink_clip_sheets": analysis["real_ink_clipped_sheets"],
        "real_ink_clip_sheets_committed": analysis["real_ink_clip_sheets_committed"],
        "by_cause": dict(sorted(by_cause.items())),
        "by_cause_committed": dict(sorted(by_cause_committed.items())),
        "by_cause_abstained": dict(sorted(by_cause_abstained.items())),
        "sheet_details": sheets,
    }


def _target_rows(sheet: dict[str, Any]) -> str:
    parts = []
    for target in sheet["targets"]:
        if not target["real_ink_clip"]:
            continue
        parts.append(f"p{target['target_page']}:{target.get('cause')}"
                     f"({target.get('clipped_dark_pixels')}px)")
    return ", ".join(parts)


def markdown_report(report: dict[str, Any]) -> str:
    """Render the forensics report as Markdown."""
    run = report["run"]
    lines = [
        f"# Forensik Real Ink Clip — {run['name']}", "",
        f"Erzeugt: `{report['created_utc']}`; Quelle: `{Path(str(run['path'])).name}`.", "",
        "Klassifikation der entfernten dunklen Pixel nach dem nächstgelegenen Merkmal: "
        "Falzlinie (aus benachbarten Boxen abgeleitet) oder äußere Ground-Truth-Kante. "
        f"Falzanteil ≥ {FOLD_SHARE_MIN:.2f} ⇒ Textkollision an der Falz; sonst entscheidet "
        f"der entfernte Flächenanteil (≤ {MARGINAL_AREA_LIMIT:.2f} ⇒ Randnotiz/Pagina, "
        "sonst Differenz gegen die größere Referenzbox).", "",
        f"Bögen: **{run['sheets']}**; mit Real Ink Clip: **{run['clipped_sheets']}** "
        f"(committed: **{run['clipped_sheets_committed']}**, abstained: "
        f"**{run['clipped_sheets_abstained']}**).", "",
        "## Ursachen", "",
        "| Ursache | Gesamt | Committed | Abstained |", "|---|---:|---:|---:|",
    ]
    for cause in sorted(set(run["by_cause"]) | set(run["by_cause_committed"]) | set(run["by_cause_abstained"])):
        lines.append(f"| {cause} | {run['by_cause'].get(cause, 0)} | "
                     f"{run['by_cause_committed'].get(cause, 0)} | "
                     f"{run['by_cause_abstained'].get(cause, 0)} |")
    for title, flag in (("## Committed-Bögen mit Real Ink Clip", False),
                        ("## Abstained-Bögen mit Real Ink Clip", True)):
        lines.extend(["", title, "",
                      "| Work | Seite | Klasse | Ursache | Falzanteil | Entfernte Fläche | Achsen-Delta | Ziele |",
                      "|---|---:|---|---|---:|---:|---|---|"])
        rows = [sheet for sheet in run["sheet_details"]
                if sheet["real_ink_clip"] and bool(sheet["abstained"]) is flag]
        if not rows:
            lines.append("| — | — | — | keine | — | — | — | — |")
        for sheet in rows:
            clipped = [target for target in sheet["targets"] if target["real_ink_clip"]]
            fold_share = max((float(target.get("fold_share") or 0.0) for target in clipped), default=0.0)
            removed = max((float(target.get("removed_area_fraction") or 0.0) for target in clipped),
                          default=0.0)
            deltas = ", ".join(f"{axis}{value:+.4f}" for axis, value in sorted(sheet["axis_deltas"].items()))
            lines.append(
                f"| {sheet['work_id']} | {sheet['source_page']} | {sheet['class']} | {sheet['cause']} | "
                f"{fold_share:.4f} | {removed:.4f} | {deltas or '—'} | {_target_rows(sheet)} |")
        if flag:
            for sheet in rows:
                lines.append(f"- `{sheet['work_id']}` Seite {sheet['source_page']}: "
                             f"abstain_reason=`{sheet['abstain_reason']}`, "
                             f"ink_density_max={sheet['ink_density_max']}, "
                             f"split_axes={json.dumps(sheet['split_axes'], sort_keys=True)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--image-dir", type=Path,
                        help="optional ruler-free 150-DPI PNGs named WORK_p0001.png")
    parser.add_argument("--run", required=True, metavar="NAME=JSONL")
    parser.add_argument("--max-per-work", type=int)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    args = parser.parse_args(argv)

    name, separator, path = args.run.partition("=")
    if not separator or not name.strip() or not path.strip():
        raise ValueError("--run requires NAME=JSONL")
    ground_truth = read_jsonl(args.ground_truth)
    if args.max_per_work is not None:
        from benchmark_common import stratified_subset
        ground_truth = stratified_subset(ground_truth, args.max_per_work)
    selected = {_record_key(row) for row in ground_truth}
    loader = SheetImageLoader(args.corpus_dir, args.image_dir)
    loader.ground_truth = {_record_key(row): row for row in ground_truth}
    rows = [row for row in read_jsonl(path) if _record_key(row) in selected]
    run = forensics_run(ground_truth, rows, loader)
    run.update({"name": name.strip(), "path": Path(path.strip()).name})
    report = {
        "created_utc": utc_timestamp(),
        "parameters": {"dark_threshold": DARK_THRESHOLD,
                       "minimum_clipped_dark_pixels": MIN_CLIPPED_DARK_PIXELS,
                       "minimum_clipped_dark_fraction": MIN_CLIPPED_DARK_FRACTION,
                       "fold_share_min": FOLD_SHARE_MIN,
                       "marginal_area_limit": MARGINAL_AREA_LIMIT,
                       "adjacency_tolerance": ADJACENCY_TOLERANCE},
        "run": run,
    }
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True,
                                           allow_nan=False) + "\n", encoding="utf-8")
    args.output_md.write_text(markdown_report(report), encoding="utf-8")
    print(json.dumps({"run": run["name"], "sheets": run["sheets"],
                      "clipped_sheets": run["clipped_sheets"],
                      "clipped_sheets_committed": run["clipped_sheets_committed"],
                      "clipped_sheets_abstained": run["clipped_sheets_abstained"],
                      "by_cause": run["by_cause"]}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
