"""Shared helpers for the F0/F1 harnesses (dev split only).

Prediction rows use the verifier schema: ``source_page_idx`` is 0-based
(``source_page - 1``), cuts carry ``order_idx``, ``bbox_norm`` and
``rotation_deg``. All F0/F1 methods are local and free:
``cost_usd`` is 0.0 and both token counts are 0.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Iterable, Sequence


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def find_source_pdf(corpus_dir: Path, work_id: str) -> Path:
    """Top-level ``<work_id>.pdf`` only; ``tmp*`` legacy subdirs are excluded."""
    root = Path(corpus_dir) / work_id
    candidates = sorted(p for p in root.glob("*.pdf") if not p.name.lower().startswith("tmp"))
    if len(candidates) != 1:
        raise FileNotFoundError(f"expected exactly one source PDF for {work_id!r}, found {len(candidates)}")
    return candidates[0]


def make_record(row: dict[str, Any], run_id: str, family: str, cuts: Sequence[dict[str, Any]],
                started: float, abstained: bool = False, **extra: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "run_id": run_id,
        "family": family,
        "split": "dev",
        "werk_id": row["work_id"],
        "source_page_idx": int(row["source_page"]) - 1,
        "abstained": bool(abstained),
        "latency_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "cost_usd": 0.0,
        "tokens_in": 0,
        "tokens_out": 0,
        "predicted_cuts": [
            {"order_idx": int(c["order_idx"]), "bbox_norm": [float(v) for v in c["bbox_norm"]],
             "rotation_deg": int(c["rotation_deg"]) % 360}
            for c in cuts
        ],
    }
    record.update(extra)
    return record


def cut(order_idx: int, box: Sequence[float], rotation_deg: int = 0) -> dict[str, Any]:
    return {"order_idx": order_idx, "bbox_norm": [float(v) for v in box], "rotation_deg": int(rotation_deg) % 360}


def write_jsonl(records: Sequence[dict[str, Any]], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def select_rows(rows: Iterable[dict[str, Any]], max_per_work: int | None = None) -> list[dict[str, Any]]:
    rows = sorted(rows, key=lambda r: (r["work_id"], int(r["source_page"])))
    if not max_per_work:
        return rows
    out: list[dict[str, Any]] = []
    for row in rows:
        if sum(1 for r in out if r["work_id"] == row["work_id"]) < max_per_work:
            out.append(row)
    return out
