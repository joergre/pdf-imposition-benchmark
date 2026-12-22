#!/usr/bin/env python3
"""F0 naive baselines (dev split only).

Methods
-------
``f0_identity_1up``    one cut ``[0.0, 0.0, 1.0, 1.0]``, ``rotation_deg: 0``.
``f0_naive_5050``      blind halving along the longer sheet axis:
                       ``width >= height`` -> left/right at 0.5, otherwise
                       top/bottom at 0.5; ``rotation_deg: 0``.
``f0_historical_legacy`` separate subset run: only works that contain a
                       ``tmp-alter-schnitt-*`` directory in the corpus.
                       ``seite_NN.pdf`` -> identity; ``seite_NNN_a.pdf`` /
                       ``seite_NNN_b.pdf`` -> cut at the ``_a`` width
                       relative to the source sheet width, second cut to
                       the right edge. Never mixed into the 392-sheet runs.
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harnesses.common import cut, find_source_pdf, make_record, read_jsonl, select_rows, write_jsonl

METHODS = ("f0_identity_1up", "f0_naive_5050", "f0_historical_legacy")


def identity_cuts() -> list[dict[str, Any]]:
    return [cut(0, [0.0, 0.0, 1.0, 1.0], 0)]


def naive_5050_cuts(page_width: float, page_height: float) -> list[dict[str, Any]]:
    if page_width >= page_height:
        return [cut(0, [0.0, 0.0, 0.5, 1.0], 0), cut(1, [0.5, 0.0, 1.0, 1.0], 0)]
    return [cut(0, [0.0, 0.0, 1.0, 0.5], 0), cut(1, [0.0, 0.5, 1.0, 1.0], 0)]


def legacy_dir(corpus_dir: Path, work_id: str) -> Path | None:
    candidates = sorted((Path(corpus_dir) / work_id).glob("tmp-alter-schnitt-*"))
    return candidates[0] if candidates else None


def legacy_cuts(corpus_dir: Path, row: dict[str, Any], source_width: float) -> list[dict[str, Any]]:
    """Derive cuts from pre-split legacy PDFs; identity when no pair exists."""
    import fitz

    directory = legacy_dir(corpus_dir, row["work_id"])
    if directory is None:
        return identity_cuts()
    page = int(row["source_page"])
    single = directory / f"seite_{page:02d}.pdf"
    if single.is_file():
        return identity_cuts()
    first = directory / f"seite_{page:03d}_a.pdf"
    second = directory / f"seite_{page:03d}_b.pdf"
    if first.is_file() and second.is_file():
        with fitz.open(first) as doc:
            cut_x = float(doc[0].rect.width) / float(source_width)
        cut_x = min(max(cut_x, 0.05), 0.95)
        return [cut(0, [0.0, 0.0, round(cut_x, 6), 1.0], 0),
                cut(1, [round(cut_x, 6), 0.0, 1.0, 1.0], 0)]
    return identity_cuts()


def run_one(row: dict[str, Any], method: str, corpus_dir: Path, run_id: str) -> dict[str, Any]:
    started = time.perf_counter()
    import fitz

    with fitz.open(find_source_pdf(corpus_dir, row["work_id"])) as doc:
        rect = doc[int(row["source_page"]) - 1].rect
        if method == "f0_identity_1up":
            cuts = identity_cuts()
        elif method == "f0_naive_5050":
            cuts = naive_5050_cuts(float(rect.width), float(rect.height))
        elif method == "f0_historical_legacy":
            cuts = legacy_cuts(corpus_dir, row, float(rect.width))
        else:  # pragma: no cover - argparse restricts choices
            raise ValueError(method)
    return make_record(row, run_id, "F0", cuts, started, method=method)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", required=True, choices=["dev"])
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--method", required=True, choices=METHODS)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--max-per-work", type=int, default=None)
    args = parser.parse_args(argv)
    rows = select_rows(read_jsonl(args.ground_truth), args.max_per_work)
    if args.method == "f0_historical_legacy":
        rows = [r for r in rows if legacy_dir(args.corpus_dir, r["work_id"]) is not None]
    run_id = args.run_id or args.method
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as executor:
        records = list(executor.map(lambda r: run_one(r, args.method, args.corpus_dir, run_id), rows))
    records.sort(key=lambda r: (r["werk_id"], r["source_page_idx"]))
    write_jsonl(records, args.output)
    print(f"WROTE {args.method} rows={len(records)} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
