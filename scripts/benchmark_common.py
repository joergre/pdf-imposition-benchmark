#!/usr/bin/env python3
"""Shared, dependency-light utilities for the part-2 benchmark runners.

Only normalized geometry and public run metadata are serialized. Local PDF paths,
endpoint URLs and credentials are deliberately excluded from prediction records.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess
import time
from typing import Any, Iterable, Iterator, Sequence

SEED = 20261218
SCHEMA_VERSION = "part2-v1"


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    if not source.exists():
        return []
    rows = []
    with source.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if line.strip():
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(f"{source}:{number}: JSONL row is not an object")
                rows.append(value)
    return rows


def append_jsonl(path: str | Path, row: dict[str, Any], key_fields: Sequence[str] | None = None) -> bool:
    """Append once; return False when an identical resume key already exists.

    Existing rows are never rewritten. A failed model request can therefore be
    resumed without duplicating successful requests.
    """
    target = Path(path)
    if key_fields is None:
        key_fields = ("work_id", "source_page", "model", "thinking", "prompt_sha256")
    existing = read_jsonl(target)
    key = tuple(row.get(field) for field in key_fields)
    if any(tuple(old.get(field) for field in key_fields) == key for old in existing):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(canonical_json(row) + "\n")
        handle.flush()
    return True


def prediction_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (row.get("work_id"), row.get("source_page"), row.get("model"),
            row.get("thinking"), row.get("prompt_sha256"))


def load_resume_keys(path: str | Path) -> set[tuple[Any, ...]]:
    return {prediction_key(row) for row in read_jsonl(path)}


def normalized_box(box: Sequence[float]) -> list[float]:
    if len(box) != 4:
        raise ValueError("A box requires four coordinates")
    x0, y0, x1, y1 = (float(value) for value in box)
    if not all(math.isfinite(value) for value in (x0, y0, x1, y1)):
        raise ValueError("Box coordinates must be finite")
    if x1 <= x0 or y1 <= y0:
        raise ValueError("Box coordinates must be ordered x0<x1 and y0<y1")
    x0, x1 = max(0.0, min(1.0, x0)), max(0.0, min(1.0, x1))
    y0, y1 = max(0.0, min(1.0, y0)), max(0.0, min(1.0, y1))
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
        raise ValueError("Box must have positive area")
    return [round(x0, 6), round(y0, 6), round(x1, 6), round(y1, 6)]


def intersection_area(a: Sequence[float], b: Sequence[float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def area(box: Sequence[float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def box_iou(a: Sequence[float], b: Sequence[float]) -> float:
    union = area(a) + area(b) - intersection_area(a, b)
    return intersection_area(a, b) / union if union else 0.0


def inclusion_recall(predicted: Sequence[float], truth: Sequence[float]) -> float:
    truth_area = area(truth)
    return intersection_area(predicted, truth) / truth_area if truth_area else 0.0


def overcrop_rate(predicted: Sequence[float], truth: Sequence[float]) -> float:
    predicted_area = area(predicted)
    return max(0.0, predicted_area - intersection_area(predicted, truth)) / predicted_area if predicted_area else 1.0


def percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * q
    low, high = math.floor(position), math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] * (high - position) + ordered[high] * (position - low)


def stratified_subset(rows: Sequence[dict[str, Any]], max_per_work: int | None,
                      seed: int = SEED) -> list[dict[str, Any]]:
    if max_per_work is None:
        return list(rows)
    if max_per_work < 1:
        raise ValueError("max_per_work must be positive")
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["work_id"]), []).append(row)
    selected = []
    for work_id in sorted(grouped):
        group = sorted(grouped[work_id], key=lambda row: int(row["source_page"]))
        rng = random.Random(seed + int.from_bytes(hashlib.sha256(work_id.encode()).digest()[:4], "big"))
        chosen = rng.sample(group, min(max_per_work, len(group)))
        selected.extend(sorted(chosen, key=lambda row: int(row["source_page"])))
    return selected


def git_commit() -> str:
    injected = os.environ.get("BENCHMARK_COMMIT", "").strip()
    if injected:
        return injected
    try:
        proc = subprocess.run(("git", "rev-parse", "HEAD"), cwd=Path(__file__).parents[1],
                              check=True, capture_output=True, text=True)
        return proc.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def find_source_pdf(corpus_dir: str | Path, work_id: str, expected_sha256: str | None = None) -> Path:
    """Resolve one source PDF and optionally verify its immutable corpus hash."""
    root = Path(corpus_dir)
    direct = root / f"{work_id}.pdf"
    candidates = [direct] if direct.is_file() else sorted(root.rglob(f"{work_id}.pdf"))
    if len(candidates) != 1:
        raise FileNotFoundError(f"Expected exactly one source PDF for {work_id!r}, found {len(candidates)}")
    if expected_sha256 and sha256_file(candidates[0]) != expected_sha256:
        raise ValueError(f"Source PDF SHA-256 mismatch for {work_id!r}")
    return candidates[0]


def base_record(row: dict[str, Any], method: str, variant: str, elapsed: float,
                model: str | None = None, thinking: bool | None = None) -> dict[str, Any]:
    record = {
        "schema_version": SCHEMA_VERSION, "seed": SEED, "commit": git_commit(),
        "method": method, "variant": variant, "class": row["class"],
        "quell_pdf_sha256": row["quell_pdf_sha256"], "work_id": row["work_id"],
        "source_page": int(row["source_page"]), "latency_seconds": round(elapsed, 6),
        "cost_usd": 0.0, "abstained": False, "quarantined": False,
    }
    if model is not None:
        record["model"] = model
    if thinking is not None:
        record["thinking"] = thinking
    return record


def utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def iter_selected(rows: Iterable[dict[str, Any]], max_per_work: int | None = None) -> Iterator[dict[str, Any]]:
    yield from stratified_subset(list(rows), max_per_work)
