#!/usr/bin/env python3
"""Consolidate part-2 evaluation and margin diagnostics into one Markdown pack."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Sequence

from analyze_margin_effect import SheetImageLoader, analyze_run
from benchmark_common import read_jsonl, sha256_file, stratified_subset, utc_timestamp
from evaluate_part2 import exact_mcnemar, evaluate_rows, sheet_em

RecordKey = tuple[str, int]
Run = dict[str, Any]


def record_key(row: dict[str, Any]) -> RecordKey:
    return str(row["work_id"]), int(row["source_page"])


def parse_run_specifications(specifications: Sequence[str]) -> list[tuple[str, Path]]:
    """Parse repeatable NAME=JSONL arguments without accepting empty names or paths."""
    runs = []
    for specification in specifications:
        name, separator, path = specification.partition("=")
        if not separator or not name.strip() or not path.strip():
            raise ValueError("run arguments require NAME=JSONL")
        runs.append((name.strip(), Path(path.strip())))
    return runs


def exact_intersection(ground_truth: Sequence[dict[str, Any]],
                       runs: Sequence[Run]) -> set[RecordKey]:
    """Intersect the deterministic ten-per-work subset with every supplied run."""
    subset_keys = {record_key(row) for row in stratified_subset(ground_truth, 10)}
    for run in runs:
        subset_keys.intersection_update(record_key(row) for row in run["rows"])
    return subset_keys


def add_sheet_mcnemar(ground_truth: Sequence[dict[str, Any]], runs: Sequence[Run]) -> None:
    """Compare each run on sheet EM with the best F0/F1 baseline in this table."""
    baselines = [run for run in runs if run["name"].casefold().startswith(("f0", "f1"))]
    if not baselines:
        return
    best = max(baselines, key=lambda run: (
        run["summary"].get("em_split") if run["summary"].get("em_split") is not None else float("-inf"),
        run["name"],
    ))
    baseline_values = sheet_em(ground_truth, best["rows"])
    for run in runs:
        values = sheet_em(ground_truth, run["rows"])
        keys = set(values) & set(baseline_values)
        b = sum(values[key] == 1 and baseline_values[key] == 0 for key in keys)
        c = sum(values[key] == 0 and baseline_values[key] == 1 for key in keys)
        run["mcnemar_sheet_vs_best_f0_f1"] = {
            "baseline": best["name"], "paired_sheets": len(keys), "b": b, "c": c,
            "p_exact": exact_mcnemar(b, c),
        }


def evaluate_run_set(ground_truth: Sequence[dict[str, Any]], specifications: Sequence[str],
                     loader: SheetImageLoader, selected_keys: set[RecordKey] | None = None) -> list[Run]:
    """Load, optionally filter and fully evaluate a named run set."""
    truth_by_key = {record_key(row): row for row in ground_truth}
    if selected_keys is not None:
        truth_by_key = {key: row for key, row in truth_by_key.items() if key in selected_keys}
    selected_ground_truth = list(truth_by_key.values())
    runs: list[Run] = []
    for name, path in parse_run_specifications(specifications):
        rows = read_jsonl(path)
        rows = [row for row in rows if record_key(row) in truth_by_key]
        run: Run = {"name": name, "path": path, "rows": rows}
        run["summary"] = evaluate_rows(selected_ground_truth, rows)
        run["margin"] = analyze_run(selected_ground_truth, rows, loader)
        runs.append(run)
    add_sheet_mcnemar(selected_ground_truth, runs)
    return runs


def number(value: Any, digits: int = 4) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    return f"{float(value):.{digits}f}"


def interval(value: dict[str, Any] | None) -> str:
    if not value or value.get("low") is None or value.get("high") is None:
        return "—"
    return f"[{number(value['low'])}, {number(value['high'])}]"


def cropbox_markdown(report: dict[str, Any] | None) -> list[str]:
    lines = ["## 1. Stream-Invarianz", ""]
    if report is None:
        return lines + ["Kein CropBox-Audit übergeben.", ""]
    lines.extend([
        "| Work | Class | Page | Content SHA equal | Image SHA equal | CropBox changed | Writer mutation |",
        "|---|---|---:|---|---|---|---|",
    ])
    for row in report.get("results", []):
        lines.append(
            f"| {row.get('work_id', '—')} | {row.get('class', '—')} | {row.get('source_page', '—')} | "
            f"{row.get('content_sha256_equal', '—')} | {row.get('image_sha256_equal', '—')} | "
            f"{row.get('cropbox_changed', '—')} | {row.get('writer_mutation_detected', '—')} |"
        )
    summary = report.get("summary", {})
    lines.extend([
        "",
        f"Auditiert: **{summary.get('audited', 0)}**; Content identisch: "
        f"**{summary.get('content_identical', 0)}**; Bildstreams identisch: "
        f"**{summary.get('images_identical', 0)}**; Mutationen: **{summary.get('mutations', 0)}**.",
        "",
    ])
    return lines


RUN_HEADER = (
    "| Run | Sheets | Targets | EM split | EM sheet | EM sheet work-bootstrap 95% | BCLR | "
    "Topology EM sheet | Real ink clip targets | Real ink clip sheets | Abstention rate | "
    "Committed sheets | EM split committed | EM sheet committed | BCLR committed | p50 s | p95 s | "
    "McNemar baseline | Paired sheets | b | c | McNemar p exact |"
)
RUN_SEPARATOR = "|---|" + "---:|" * 21


def run_table(runs: Sequence[Run]) -> list[str]:
    lines = [RUN_HEADER, RUN_SEPARATOR]
    for run in runs:
        summary = run["summary"]
        margin = run["margin"]
        comparison = run.get("mcnemar_sheet_vs_best_f0_f1", {})
        cells = [
            run["name"], number(summary.get("sheets")), number(summary.get("targets")),
            number(summary.get("em_split")), number(summary.get("em_sheet")),
            interval(summary.get("em_sheet_work_bootstrap_95")), number(summary.get("bclr")),
            number(margin.get("topology_em_sheet")), number(margin.get("real_ink_clip_rate_targets")),
            number(margin.get("real_ink_clip_rate_sheets")), number(summary.get("abstention_rate")),
            number(summary.get("committed_sheets")), number(summary.get("em_split_committed")),
            number(summary.get("em_sheet_committed")), number(summary.get("bclr_committed")),
            number(summary.get("p50_latency_seconds"), 3), number(summary.get("p95_latency_seconds"), 3),
            comparison.get("baseline", "—"), number(comparison.get("paired_sheets")),
            number(comparison.get("b")), number(comparison.get("c")), number(comparison.get("p_exact"), 6),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def checksum_rows(ground_truth: Path, cropbox_json: Path | None, full_runs: Sequence[Run],
                  subset_runs: Sequence[Run], figure_png: Path) -> list[tuple[str, Path]]:
    inputs = [("Ground truth", ground_truth)]
    if cropbox_json is not None:
        inputs.append(("CropBox-Audit", cropbox_json))
    inputs.extend((f"Voll-Holdout: {run['name']}", run["path"]) for run in full_runs)
    inputs.extend((f"Schnittmenge: {run['name']}", run["path"]) for run in subset_runs)
    inputs.append(("Vergleichsgrafik", figure_png))
    return inputs


def markdown_report(full_runs: Sequence[Run], subset_runs: Sequence[Run], intersection_size: int,
                    cropbox_report: dict[str, Any] | None, figure_link: str,
                    checksums: Sequence[tuple[str, Path]]) -> str:
    lines = [
        "# Teil 2: Morning Pack", "",
        f"Erzeugt: `{utc_timestamp()}`.",
        "",
        "EM verlangt IoU ≥ 0,90 sowie exakte Schnitt-/Endrotation. BCLR bezeichnet geometrischen "
        "Content-Verlust bei Inclusion < 0,98. Bootstrap-Intervalle resamplen Werke (B=2000); "
        "McNemar ist exakt und zweiseitig. Real-ink-Clip wird auf linealfreien 150-DPI-Quellseiten gemessen.",
        "",
        f"![Vergleich der Verfahren]({figure_link})", "",
    ]
    lines.extend(cropbox_markdown(cropbox_report))
    lines.extend(["## 2. Voll-Holdout (549 Bögen)", ""])
    lines.extend(run_table(full_runs))
    lines.extend([
        "", "## 3. Exakte Schnittmenge (105-Bögen-Subset)", "",
        "Die Schnittmenge enthält genau die `(work_id, source_page)`-Schlüssel, die in "
        "`stratified_subset(ground_truth, 10)` und **jedem** angegebenen Subset-Run vorkommen. "
        f"N_intersection = **{intersection_size}**.", "",
    ])
    lines.extend(run_table(subset_runs))
    lines.extend([
        "", "## 4. SHA-256-Prüfsummen", "",
        "| Eingabe | Datei | SHA-256 |", "|---|---|---|",
    ])
    for role, path in checksums:
        lines.append(f"| {role} | `{path.name}` | `{sha256_file(path)}` |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--cropbox-json", type=Path)
    parser.add_argument("--full-runs", action="append", required=True, metavar="NAME=JSONL")
    parser.add_argument("--subset-runs", action="append", required=True, metavar="NAME=JSONL")
    parser.add_argument("--figure-png", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, default=Path("reports/2026-12-21_part2_morning_pack.md"))
    args = parser.parse_args(argv)

    ground_truth = read_jsonl(args.ground_truth)
    loader = SheetImageLoader(args.corpus_dir)
    loader.ground_truth = {record_key(row): row for row in ground_truth}
    full_runs = evaluate_run_set(ground_truth, args.full_runs, loader)
    subset_preview = [
        {"name": name, "path": path, "rows": read_jsonl(path)}
        for name, path in parse_run_specifications(args.subset_runs)
    ]
    intersection = exact_intersection(ground_truth, subset_preview)
    subset_runs = evaluate_run_set(ground_truth, args.subset_runs, loader, intersection)
    cropbox_report = (json.loads(args.cropbox_json.read_text(encoding="utf-8"))
                      if args.cropbox_json is not None else None)
    checksums = checksum_rows(args.ground_truth, args.cropbox_json, full_runs, subset_runs, args.figure_png)
    figure_link = os.path.relpath(args.figure_png.resolve(), args.output_md.resolve().parent)
    report = markdown_report(full_runs, subset_runs, len(intersection), cropbox_report,
                             figure_link, checksums)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.write_text(report, encoding="utf-8")
    print(json.dumps({"full_runs": len(full_runs), "subset_runs": len(subset_runs),
                      "N_intersection": len(intersection), "output_md": str(args.output_md)},
                     ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
