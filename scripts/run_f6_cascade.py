#!/usr/bin/env python3
"""F6 hybrid cascade: topology, shadow-aware gutter geometry and text-collision veto.

Stage 1 obtains only topology, page rotations and reading order. Stage 2 derives
physical sheet partitions from a ruler-free 150-DPI grayscale image, using
high-frequency transition density so homogeneous fold shadows remain valid
gutters. Stage 3 quarantines cuts that cross genuine text-line transitions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Mapping, Sequence

import fitz
import numpy as np
from PIL import Image

import run_f4_vlm as f4
from benchmark_common import (append_jsonl, base_record, canonical_json, find_source_pdf,
                              load_resume_keys, normalized_box, percentile, prediction_key,
                              read_jsonl, sha256_file, stratified_subset)
from run_f4_vlm import (ModelRequest, ModelSpec, extract_json_object, png_data_url, render_ruler,
                        request_chat, resolve_provider, resolve_served_local_model, usage_cost)

DEFAULT_SEED = 20261218
SEARCH_WINDOW = (0.35, 0.65)
INNER_REGION = (0.05, 0.95)
TRANSITION_DELTA = 24
MAX_CLEAN_ACTIVITY = 0.01
SHADOW_DARK_THRESHOLD = 200
SHADOW_FLANK_THRESHOLD = 235
GATE_HALF_WIDTH = 0.008
TOPOLOGY_TARGETS = {"1->1": 1, "2->1": 2, "2->1_rot90": 2, "4->1": 4}
LIVE_VARIANT = "vlm_topology_bundsteg_ink_gate"
OFFLINE_VARIANT = "offline_topology_bundsteg_ink_gate"

TOPOLOGY_PROMPT = """Inspect this scanned source sheet and determine its imposition topology.
Return ONLY one compact JSON object with exactly these keys:
{"split_class":"1->1"|"2->1"|"2->1_rot90"|"4->1","page_rotations":[0|90|180|270],"reading_order":[integer]}
Do not return boxes, crops, coordinates, outer margins or any other key.
split_class 1->1 has one target, 2->1 and 2->1_rot90 have two slots, and 4->1 has four slots.
page_rotations and reading_order list only nonblank targets in reading order; trailing blank slots may be omitted.
For 2->1_rot90 use page_rotations [90,90]. If no target-page labels are visible, use 1..N.
Do not transcribe the work."""


class TopologySchemaError(ValueError):
    """The VLM response violates the compact topology-only schema."""


def _gray_array(image: Image.Image | np.ndarray) -> np.ndarray:
    if isinstance(image, np.ndarray):
        if image.ndim != 2:
            raise ValueError("F6 geometry requires a two-dimensional grayscale image")
        return image.astype(np.uint8, copy=False)
    return np.asarray(image.convert("L"), dtype=np.uint8)


def render_source_image(page: fitz.Page, dpi: int = 150) -> Image.Image:
    """Render one ruler-free grayscale source sheet."""
    pixmap = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)


def _transition_maps(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Boolean vertical and horizontal high-frequency transition maps."""
    values = gray.astype(np.int16)
    vertical = np.zeros(gray.shape, dtype=bool)
    horizontal = np.zeros(gray.shape, dtype=bool)
    vertical[1:, :] = np.abs(values[1:, :] - values[:-1, :]) >= TRANSITION_DELTA
    horizontal[:, 1:] = np.abs(values[:, 1:] - values[:, :-1]) >= TRANSITION_DELTA
    return vertical, horizontal


def _profiles(gray: np.ndarray, axis: str) -> tuple[np.ndarray, np.ndarray]:
    """Return transition-activity and mean-brightness profiles for one cut axis."""
    height, width = gray.shape
    vertical, horizontal = _transition_maps(gray)
    if axis == "x":
        y0, y1 = int(round(height * INNER_REGION[0])), int(round(height * INNER_REGION[1]))
        region = gray[max(0, y0):min(height, y1), :]
        transitions = vertical[max(0, y0):min(height, y1), :] | horizontal[max(0, y0):min(height, y1), :]
        return transitions.mean(axis=0, dtype=np.float64), region.mean(axis=0, dtype=np.float64)
    if axis == "y":
        x0, x1 = int(round(width * INNER_REGION[0])), int(round(width * INNER_REGION[1]))
        region = gray[:, max(0, x0):min(width, x1)]
        transitions = vertical[:, max(0, x0):min(width, x1)] | horizontal[:, max(0, x0):min(width, x1)]
        return transitions.mean(axis=1, dtype=np.float64), region.mean(axis=1, dtype=np.float64)
    raise ValueError(f"Unknown split axis: {axis}")


def _smooth(profile: np.ndarray) -> np.ndarray:
    kernel = max(3, int(round(len(profile) * 0.005)) | 1)
    padded = np.pad(profile, kernel // 2, mode="edge")
    return np.convolve(padded, np.ones(kernel, dtype=np.float64) / kernel, mode="valid")


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Return inclusive runs of True values."""
    indices = np.flatnonzero(mask)
    if indices.size == 0:
        return []
    breaks = np.flatnonzero(np.diff(indices) > 1)
    starts = np.concatenate(([0], breaks + 1))
    ends = np.concatenate((breaks, [indices.size - 1]))
    return [(int(indices[start]), int(indices[end])) for start, end in zip(starts, ends)]


def _window_center(start: int, end: int, low: int, high: int, size: int) -> float:
    """Center a run inside the search window without clipping a gutter end."""
    center = (start + end + 1) / 2
    if low <= center <= high:
        return center / size
    overlap_start, overlap_end = max(start, low), min(end, high - 1)
    return (overlap_start + overlap_end + 1) / 2 / size


def find_bundsteg(image: Image.Image | np.ndarray, axis: str) -> dict[str, float | str | bool]:
    """Find a white gutter or a homogeneous dark fold shadow in the central window.

    Text is penalized by local transition density rather than raw darkness. A
    narrow dark run is accepted as a fold shadow only when it has bright,
    low-activity flanks on both sides.
    """
    gray = _gray_array(image)
    activity, brightness = _profiles(gray, axis)
    smoothed = _smooth(activity)
    size = len(smoothed)
    low = max(0, int(np.floor(SEARCH_WINDOW[0] * size)))
    high = min(size, max(low + 1, int(np.ceil(SEARCH_WINDOW[1] * size))))
    minimum = float(smoothed[low:high].min())
    threshold = max(MAX_CLEAN_ACTIVITY, minimum + max(0.001, minimum * 0.1))
    runs = _runs(smoothed <= threshold)
    run_brightness = [float(brightness[start:end + 1].mean()) for start, end in runs]
    minimum_flank = max(2, int(size * 0.005))

    shadow_candidates = []
    white_candidates = []
    for index, (start, end) in enumerate(runs):
        overlap_start, overlap_end = max(start, low), min(end, high - 1)
        if overlap_start > overlap_end:
            continue
        position = _window_center(start, end, low, high, size)
        width = (end - start + 1) / size
        candidate = (width, -abs(position - 0.5), position, start, end)
        if 0 < index < len(runs) - 1 and run_brightness[index] <= SHADOW_DARK_THRESHOLD:
            previous, following = runs[index - 1], runs[index + 1]
            if (run_brightness[index - 1] >= SHADOW_FLANK_THRESHOLD and
                    run_brightness[index + 1] >= SHADOW_FLANK_THRESHOLD and
                    previous[1] - previous[0] + 1 >= minimum_flank and
                    following[1] - following[0] + 1 >= minimum_flank):
                shadow_candidates.append(candidate)
                continue
        if run_brightness[index] >= SHADOW_DARK_THRESHOLD:
            white_candidates.append(candidate)

    candidates = shadow_candidates or white_candidates
    if candidates:
        width, _distance, position, start, end = max(candidates)
        return {"position": round(position, 6), "run_width": round(width, 6),
                "run_start": round(start / size, 6), "run_end": round((end + 1) / size, 6),
                "activity_minimum": round(minimum, 6), "fallback": False,
                "kind": "fold_shadow" if shadow_candidates else "white_gutter"}

    fallback_runs = _runs(smoothed[low:high] <= minimum)
    start, end = max(fallback_runs, key=lambda run: run[1] - run[0])
    position = (low + start + low + end + 1) / 2 / size
    return {"position": round(position, 6), "run_width": round((end - start + 1) / size, 6),
            "run_start": round((low + start) / size, 6),
            "run_end": round((low + end + 1) / size, 6),
            "activity_minimum": round(minimum, 6), "fallback": True, "kind": "activity_minimum"}


def _blank_slot_split(image: Image.Image | np.ndarray, axis: str) -> float | None:
    """Estimate a fold for a one-target two-up sheet with one blank slot.

    With no visible gutter, assume equal page widths and that the visible text
    block is centered on its page. The fold is half a page width from the text
    center, toward the blank slot, and remains inside the central search window.
    """
    activity, _brightness = _profiles(_gray_array(image), axis)
    size = len(activity)
    inner_start, inner_end = int(size * INNER_REGION[0]), int(size * INNER_REGION[1])
    active = np.flatnonzero(activity[inner_start:inner_end] > MAX_CLEAN_ACTIVITY)
    if active.size == 0:
        return None
    center = (inner_start + active[0] + inner_start + active[-1] + 1) / 2 / size
    position = center + 0.25 if center <= 0.5 else center - 0.25
    return round(min(SEARCH_WINDOW[1], max(SEARCH_WINDOW[0], position)), 6)


def canonical_topology_class(value: str) -> str:
    class_name = {"2->1 (90°)": "2->1", "2->1_rot90": "2->1"}.get(value, value)
    if class_name not in ("1->1", "2->1", "4->1"):
        raise ValueError(f"Unsupported topology class: {value}")
    return class_name


def _rotation(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer rotation")
    rotation = int(value or 0) % 360
    if rotation not in (0, 90, 180, 270):
        raise ValueError(f"{field} must be a multiple of 90 degrees")
    return rotation


def _target_metadata(targets: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    metadata = []
    seen = set()
    for target in targets:
        page = int(target["target_page"])
        if page in seen:
            raise ValueError(f"Duplicate target_page: {page}")
        seen.add(page)
        metadata.append({"target_page": page,
                         "cut_rotation": _rotation(target.get("cut_rotation"), "cut_rotation"),
                         "rotation": _rotation(target.get("rotation"), "rotation")})
    return metadata


def stage2_geometry(image: Image.Image | np.ndarray, split_class: str,
                   targets: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Derive full-sheet partitions from topology without using input boxes."""
    if split_class not in TOPOLOGY_TARGETS:
        raise ValueError(f"Unsupported split class: {split_class}")
    class_name = canonical_topology_class(split_class)
    metadata = _target_metadata(targets)
    expected = TOPOLOGY_TARGETS[split_class]
    if (not 1 <= len(metadata) <= expected or
            (split_class == "1->1" and len(metadata) != 1)):
        raise ValueError(f"Topology {split_class} requires 1..{expected} nonblank targets")

    split_axes: dict[str, float] = {}
    if class_name == "1->1":
        boxes = [[0.0, 0.0, 1.0, 1.0]]
    elif class_name == "2->1":
        axis = "y" if split_class == "2->1_rot90" else "x"
        gutter = find_bundsteg(image, axis)
        position = float(gutter["position"])
        if len(metadata) == 1 and float(gutter["run_end"]) >= 1.0 - 1e-6:
            blank_slot_position = _blank_slot_split(image, axis)
            if blank_slot_position is not None:
                position = blank_slot_position
        split_axes[axis] = position
        boxes = ([[0.0, 0.0, position, 1.0], [position, 0.0, 1.0, 1.0]] if axis == "x" else
                 [[0.0, 0.0, 1.0, position], [0.0, position, 1.0, 1.0]])
    else:
        sx = float(find_bundsteg(image, "x")["position"])
        sy = float(find_bundsteg(image, "y")["position"])
        split_axes = {"x": sx, "y": sy}
        boxes = [[0.0, 0.0, sx, sy], [sx, 0.0, 1.0, sy],
                 [0.0, sy, sx, 1.0], [sx, sy, 1.0, 1.0]]

    predictions = []
    for target, box in zip(metadata, boxes):
        predictions.append({"target_page": target["target_page"], "box": normalized_box(box),
                            "rotation": target["rotation"], "cut_rotation": target["cut_rotation"],
                            "abstain": False})
    return {"class": class_name, "split_class": split_class, "predictions": predictions,
            "split_axes": split_axes}


def ink_collision_gate(image: Image.Image | np.ndarray, split_axes: Mapping[str, float],
                       threshold: float = 0.02) -> dict[str, Any]:
    """Measure text-line transitions along narrow strips around every cut axis."""
    gray = _gray_array(image)
    values = gray.astype(np.int16)
    height, width = gray.shape
    densities: dict[str, float] = {}
    for axis, position in split_axes.items():
        if axis == "x":
            dimension, cross_dimension = width, height
        elif axis == "y":
            dimension, cross_dimension = height, width
        else:
            raise ValueError(f"Unknown split axis: {axis}")
        half_width = max(1, int(round(dimension * GATE_HALF_WIDTH)))
        center = int(round(float(position) * dimension))
        start, end = max(0, center - half_width), min(dimension, center + half_width + 1)
        inner_start = int(round(cross_dimension * INNER_REGION[0]))
        inner_end = int(round(cross_dimension * INNER_REGION[1]))
        if axis == "x":
            strip = values[max(0, inner_start):min(cross_dimension, inner_end), start:end]
            transitions = np.abs(strip[1:, :] - strip[:-1, :]) >= TRANSITION_DELTA
        else:
            strip = values[start:end, max(0, inner_start):min(cross_dimension, inner_end)]
            transitions = np.abs(strip[:, 1:] - strip[:, :-1]) >= TRANSITION_DELTA
        densities[axis] = float(transitions.mean()) if transitions.size else 0.0
    maximum = max(densities.values(), default=0.0)
    return {"densities": densities, "max": maximum, "veto": maximum > threshold,
            "metric": "axis_transition_fraction"}


def apply_ink_veto(image: Image.Image | np.ndarray, geometry: Mapping[str, Any],
                   threshold: float = 0.02) -> dict[str, Any]:
    """Apply stage 3 and return an evaluator-compatible geometry record."""
    result = dict(geometry)
    gate = ink_collision_gate(image, result.get("split_axes") or {}, threshold)
    result.update({"ink_densities": gate["densities"], "ink_density_max": round(gate["max"], 6),
                   "ink_metric": gate["metric"], "abstained": False, "quarantined": False,
                   "abstain_reason": ""})
    if gate["veto"]:
        result.update({"predictions": [], "abstained": True, "quarantined": True,
                       "abstain_reason": "ink_collision_gate"})
    return result


def cascade_geometry(image: Image.Image | np.ndarray, split_class: str,
                     targets: Sequence[Mapping[str, Any]], ink_veto_threshold: float = 0.02) -> dict[str, Any]:
    """Run deterministic stages 2 and 3 on one ruler-free source image."""
    return apply_ink_veto(image, stage2_geometry(image, split_class, targets), ink_veto_threshold)


def parse_topology_response(text: str) -> dict[str, Any]:
    """Parse the strict compact topology schema; any extra coordinate key is an error."""
    try:
        value = extract_json_object(text)
    except (TypeError, ValueError) as exc:
        raise TopologySchemaError("response contains no valid JSON object") from exc
    expected_keys = {"split_class", "page_rotations", "reading_order"}
    if set(value) != expected_keys:
        raise TopologySchemaError("response keys must be exactly split_class, page_rotations, reading_order")
    split_class = value.get("split_class")
    rotations = value.get("page_rotations")
    reading_order = value.get("reading_order")
    if split_class not in TOPOLOGY_TARGETS:
        raise TopologySchemaError("split_class is invalid")
    if not isinstance(rotations, list) or not isinstance(reading_order, list):
        raise TopologySchemaError("page_rotations and reading_order must be arrays")
    expected = TOPOLOGY_TARGETS[split_class]
    if (not 1 <= len(rotations) <= expected or len(reading_order) != len(rotations) or
            (split_class == "1->1" and len(rotations) != 1)):
        raise TopologySchemaError("topology cardinality does not match split_class")
    try:
        pages = [int(page) for page in reading_order]
        page_rotations = [_rotation(rotation, "page_rotations") for rotation in rotations]
    except (TypeError, ValueError) as exc:
        raise TopologySchemaError(str(exc)) from exc
    if len(pages) != len(set(pages)):
        raise TopologySchemaError("reading_order contains duplicate target pages")
    cut_rotation = 270 if split_class == "2->1_rot90" else 0
    targets = [{"target_page": page, "cut_rotation": cut_rotation, "rotation": rotation}
               for page, rotation in zip(pages, page_rotations)]
    return {"class": canonical_topology_class(split_class), "split_class": split_class,
            "targets": targets, "abstain": False, "quarantined": False, "reason": ""}


def _record_split_class(record: Mapping[str, Any], count: int) -> str:
    declared = str(record.get("class") or "")
    if declared not in ("1->1", "2->1", "2->1 (90°)", "4->1"):
        return {1: "1->1", 2: "2->1", 4: "4->1"}.get(count, "")
    if declared == "1->1":
        return "1->1"
    if declared == "4->1":
        return "4->1"
    predictions = record.get("predictions") or []
    rotated = any(int(target.get("cut_rotation", 0)) % 360 in (90, 270)
                  for target in predictions)
    return "2->1_rot90" if rotated or declared == "2->1 (90°)" else "2->1"


def topology_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Derive stage-1 topology from an existing row, preserving order/rotations and ignoring boxes."""
    predictions = record.get("predictions") or []
    split_class = _record_split_class(record, len(predictions))
    if record.get("abstained"):
        return {"class": canonical_topology_class(str(record.get("class") or "1->1"))
                if record.get("class") in ("1->1", "2->1", "2->1 (90°)", "4->1") else "",
                "split_class": split_class, "targets": [], "abstain": True, "quarantined": False,
                "reason": str(record.get("abstain_reason") or "topology_abstained")[:500]}
    if not predictions:
        return {"class": "", "split_class": "", "targets": [], "abstain": True,
                "quarantined": False, "reason": "topology_missing_predictions"}
    if not split_class:
        return {"class": "", "split_class": "", "targets": [], "abstain": True,
                "quarantined": False, "reason": f"topology_target_count_{len(predictions)}"}
    expected = TOPOLOGY_TARGETS[split_class]
    if len(predictions) > expected or (split_class == "1->1" and len(predictions) != 1):
        return {"class": canonical_topology_class(split_class), "split_class": split_class,
                "targets": [], "abstain": True, "quarantined": False,
                "reason": f"topology_target_count_{len(predictions)}"}
    try:
        targets = _target_metadata(predictions)
    except (KeyError, TypeError, ValueError) as exc:
        return {"class": canonical_topology_class(split_class), "split_class": split_class,
                "targets": [], "abstain": True, "quarantined": False,
                "reason": "topology_invalid_targets: " + str(exc)[:300]}
    return {"class": canonical_topology_class(split_class), "split_class": split_class,
            "targets": targets, "abstain": False, "quarantined": False, "reason": ""}


def load_topology_index(path: Path, topology_model: str | None = None) -> dict[tuple[str, int], dict[str, Any]]:
    """Index source rows, rejecting ambiguous duplicate topologies."""
    grouped: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for row in read_jsonl(path):
        grouped.setdefault((str(row["work_id"]), int(row["source_page"])), []).append(row)
    index: dict[tuple[str, int], dict[str, Any]] = {}
    for key, rows in grouped.items():
        candidates = [row for row in rows if topology_model is None or row.get("model") == topology_model]
        if not candidates:
            continue
        signatures = {canonical_json(topology_from_record(row)) for row in candidates}
        if len(signatures) > 1:
            raise ValueError(f"Ambiguous topology rows for {key[0]} page {key[1]}; use --topology-model")
        index[key] = candidates[0]
    return index


def _image_path(image_dir: Path | None, row: Mapping[str, Any]) -> Path | None:
    if image_dir is None:
        return None
    return image_dir / f"{row['work_id']}_p{int(row['source_page']):04d}.png"


def load_source_image(row: Mapping[str, Any], corpus_dir: Path, image_dir: Path | None,
                      documents: dict[str, fitz.Document]) -> Image.Image:
    """Load an existing ruler-free PNG or render and persist it at 150 DPI."""
    path = _image_path(image_dir, row)
    if path is not None and path.is_file():
        with Image.open(path) as source:
            return source.convert("L")
    if row["work_id"] not in documents:
        documents[row["work_id"]] = fitz.open(find_source_pdf(
            corpus_dir, row["work_id"], row.get("quell_pdf_sha256")))
    image = render_source_image(documents[row["work_id"]][int(row["source_page"]) - 1])
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path)
    return image


def live_topology(page: fitz.Page, request: ModelRequest, source_image: Image.Image,
                  use_ruler: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    """Request topology only; a schema violation becomes a quarantined stage-1 result."""
    image = render_ruler(page) if use_ruler else source_image
    messages = [{"role": "user", "content": [
        {"type": "text", "text": TOPOLOGY_PROMPT},
        {"type": "image_url", "image_url": {"url": png_data_url(image)}}]}]
    response = request_chat(request, messages)
    try:
        return parse_topology_response(response["content"]), response
    except TopologySchemaError:
        return {"class": "", "split_class": "", "targets": [], "abstain": True,
                "quarantined": True, "reason": "vlm_schema_error"}, response


def _record(row: Mapping[str, Any], variant: str, elapsed: float, model: str,
            thinking: bool | None, class_name: str, split_class: str,
            predictions: Sequence[Mapping[str, Any]], abstained: bool, quarantined: bool,
            abstain_reason: str, split_axes: Mapping[str, float], ink_density_max: float,
            usage: Mapping[str, Any] | None = None, cost_usd: float = 0.0,
            prompt_sha256: str = "", seed: int = DEFAULT_SEED) -> dict[str, Any]:
    record = base_record(dict(row), "F6", variant, elapsed, model, thinking)
    record.update({"seed": seed, "class": class_name, "split_class": split_class,
                   "predictions": list(predictions), "abstained": abstained,
                   "quarantined": quarantined, "abstain_reason": abstain_reason,
                   "split_axes": dict(split_axes), "ink_density_max": round(float(ink_density_max), 6),
                   "usage": dict(usage or {}), "cost_usd": round(float(cost_usd), 10),
                   "prompt_sha256": prompt_sha256})
    return record


def _abstained_record(row: Mapping[str, Any], variant: str, model: str, thinking: bool | None,
                      topology: Mapping[str, Any], source: Mapping[str, Any] | None,
                      elapsed: float, prompt_sha256: str, seed: int) -> dict[str, Any]:
    source = source or {}
    return _record(row, variant, elapsed, model, thinking,
                   str(topology.get("class") or source.get("class") or row["class"]),
                   str(topology.get("split_class") or ""), [], True,
                   bool(topology.get("quarantined") or source.get("quarantined", False)),
                   str(topology.get("reason") or ""), {}, 0.0, source.get("usage") or {},
                   float(source.get("cost_usd") or 0.0), prompt_sha256, seed)


def _resolve_live_spec(args: argparse.Namespace) -> ModelSpec:
    model = args.model or "qwen4-local"
    api_key = os.environ.get(args.api_key_env, "") if args.api_key_env else None
    if args.provider:
        spec = resolve_provider(args.provider, model, args.endpoint, api_key, args.config)
    else:
        spec = resolve_provider(model, "", args.endpoint, api_key, args.config)
    return resolve_served_local_model(spec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--topo-source", choices=("jsonl", "vlm"), required=True)
    parser.add_argument("--topology-jsonl", type=Path,
                        help="offline stage 1; existing boxes are ignored")
    parser.add_argument("--topology-model", help="disambiguate duplicate offline topology rows")
    parser.add_argument("--image-dir", type=Path,
                        help="ruler-free 150-DPI PNG directory; missing images are rendered")
    parser.add_argument("--max-per-work", type=int)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--provider")
    parser.add_argument("--endpoint")
    parser.add_argument("--api-key-env")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--model", help="live VLM alias or exact provider model ID")
    parser.add_argument("--thinking", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--input-cost-per-million", type=float, default=0.0)
    parser.add_argument("--output-cost-per-million", type=float, default=0.0)
    parser.add_argument("--vlm-ruler", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--ink-veto-threshold", type=float, default=0.02)
    args = parser.parse_args(argv)
    if args.ink_veto_threshold < 0 or args.ink_veto_threshold > 1:
        parser.error("--ink-veto-threshold must be between 0 and 1")
    if args.topo_source == "jsonl" and args.topology_jsonl is None:
        parser.error("--topology-jsonl is required with --topo-source jsonl")
    if args.topo_source == "vlm" and args.topology_jsonl is not None:
        parser.error("--topology-jsonl is only valid with --topo-source jsonl")

    offline = args.topo_source == "jsonl"
    rows = stratified_subset(read_jsonl(args.ground_truth), args.max_per_work, args.seed)
    if args.limit is not None:
        rows = rows[:args.limit]
    topology_index = load_topology_index(args.topology_jsonl, args.topology_model) if offline else {}
    prompt_hash = sha256_file(args.topology_jsonl) if offline else hashlib.sha256(
        TOPOLOGY_PROMPT.encode()).hexdigest()
    spec = None if offline else _resolve_live_spec(args)
    if spec is not None:
        f4.SEED = args.seed
    variant = OFFLINE_VARIANT if offline else LIVE_VARIANT
    done = load_resume_keys(args.output) if args.resume else set()
    documents: dict[str, fitz.Document] = {}
    written = skipped = failures = 0
    started = time.perf_counter()
    try:
        for row in rows:
            key = (str(row["work_id"]), int(row["source_page"]))
            source = topology_index.get(key)
            if offline:
                model = str((source or {}).get("model") or "offline-topology")
            else:
                assert spec is not None
                model = spec.model
            thinking = (source or {}).get("thinking") if offline else args.thinking
            probe = {"work_id": row["work_id"], "source_page": row["source_page"], "model": model,
                     "thinking": thinking, "prompt_sha256": prompt_hash}
            if prediction_key(probe) in done:
                skipped += 1
                continue
            row_started = time.perf_counter()
            response = None
            request = None
            image = None
            try:
                if offline:
                    topology = ({"class": "", "split_class": "", "targets": [], "abstain": True,
                                 "quarantined": False, "reason": "topology_missing"}
                                if source is None else topology_from_record(source))
                else:
                    assert spec is not None
                    if row["work_id"] not in documents:
                        documents[row["work_id"]] = fitz.open(find_source_pdf(
                            args.corpus_dir, row["work_id"], row.get("quell_pdf_sha256")))
                    image = load_source_image(row, args.corpus_dir, args.image_dir, documents)
                    request = ModelRequest(spec, args.thinking, args.timeout, args.max_tokens,
                                           args.input_cost_per_million, args.output_cost_per_million)
                    topology, response = live_topology(
                        documents[row["work_id"]][int(row["source_page"]) - 1],
                        request, image, args.vlm_ruler)
                if topology["abstain"]:
                    if offline:
                        source_metadata = source
                        elapsed = time.perf_counter() - row_started
                    else:
                        assert response is not None and request is not None
                        cost, usage = usage_cost(response, request)
                        source_metadata = {"usage": usage, "cost_usd": cost,
                                           "quarantined": topology.get("quarantined", False)}
                        elapsed = float(response["latency_seconds"]) + time.perf_counter() - row_started
                    record = _abstained_record(row, variant, model, thinking, topology,
                                               source_metadata, elapsed, prompt_hash, args.seed)
                else:
                    if image is None:
                        image = load_source_image(row, args.corpus_dir, args.image_dir, documents)
                    geometry = cascade_geometry(image, topology["split_class"], topology["targets"],
                                                args.ink_veto_threshold)
                    if offline:
                        upstream_latency = float((source or {}).get("latency_seconds") or 0.0)
                        usage = (source or {}).get("usage") or {}
                        cost = float((source or {}).get("cost_usd") or 0.0)
                    else:
                        assert response is not None and request is not None
                        upstream_latency = float(response["latency_seconds"])
                        cost, usage = usage_cost(response, request)
                    elapsed = upstream_latency + time.perf_counter() - row_started
                    record = _record(row, variant, elapsed, model, thinking, geometry["class"],
                                     geometry["split_class"], geometry["predictions"],
                                     geometry["abstained"], geometry["quarantined"],
                                     geometry["abstain_reason"], geometry["split_axes"],
                                     geometry["ink_density_max"], usage, cost, prompt_hash, args.seed)
                    record["ink_densities"] = geometry["ink_densities"]
                    record["ink_metric"] = geometry["ink_metric"]
                    if not offline:
                        assert spec is not None and response is not None
                        record.update({"provider": spec.provider, "http_status": response["http_status"],
                                       "finish_reason": response["finish_reason"],
                                       "reasoning_characters": len(response["reasoning_content"])})
                written += int(append_jsonl(args.output, record))
                done.add(prediction_key(record))
                print("F6 " + json.dumps({"work_id": row["work_id"], "page": row["source_page"],
                      "split_class": record["split_class"], "targets": len(record["predictions"]),
                      "abstained": record["abstained"], "quarantined": record["quarantined"],
                      "cost_usd": record["cost_usd"]}, sort_keys=True), flush=True)
            except Exception as exc:  # one failed sheet must not discard completed rows
                failures += 1
                record = _record(row, variant, 0.0, model, thinking, str(row["class"]), "", [],
                                 True, False, "request_or_geometry_failure", {}, 0.0, {}, 0.0,
                                 prompt_hash, args.seed)
                record["error"] = str(exc)[:700]
                append_jsonl(args.output, record)
                done.add(prediction_key(record))
                print("F6_ERROR " + json.dumps({"work_id": row["work_id"], "page": row["source_page"],
                      "error": str(exc)[:300]}, sort_keys=True), flush=True)
    finally:
        for document in documents.values():
            document.close()
    records = read_jsonl(args.output)
    latencies = [float(row["latency_seconds"]) for row in records if row.get("latency_seconds")]
    summary = {"seed": args.seed, "topo_source": args.topo_source,
               "provider": spec.provider if spec is not None else None,
               "model": spec.model if spec is not None else None,
               "selected_rows": len(rows), "written": written, "skipped": skipped, "failures": failures,
               "wall_seconds": round(time.perf_counter() - started, 6),
               "p50_latency_seconds": percentile(latencies, 0.5),
               "p95_latency_seconds": percentile(latencies, 0.95),
               "total_cost_usd": sum(float(row.get("cost_usd", 0)) for row in records),
               "ink_veto_threshold": args.ink_veto_threshold}
    args.output.with_suffix(".summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("F6_SUMMARY " + json.dumps(summary, sort_keys=True), flush=True)
    return 1 if failures and not written else 0


if __name__ == "__main__":
    raise SystemExit(main())
