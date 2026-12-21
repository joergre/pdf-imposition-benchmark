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
CROPBOX_TABLE_LIMIT = 20

# Exact mapping of the part-1 method taxonomy (PROTOCOL.md, "Method taxonomy v2")
# onto the part-2 runs of this pack. Sources are named per row.
TAXONOMY_MAPPING: tuple[tuple[str, str, str], ...] = (
    ("F0 — naive geometry control (50/50 halving cut)",
     "F0 (`f0.jsonl`) — unveränderte deterministische Halbierung",
     "PROTOCOL.md §F0; scripts/run_f0_f1.py"),
    ("F1 — classical image and PDF geometry",
     "F1 (`f1_blind`, `f1_orientation`) — blind bzw. mit Orientierungsstufe",
     "PROTOCOL.md §F1; scripts/run_f0_f1.py"),
    ("F2 — dedicated layout detectors",
     "F2 über den Pod-Adapter; kein Lauf in diesem Pack",
     "PROTOCOL.md §F2; scripts/run_f2_f3_pod.py"),
    ("F3a — modular suites exposing geometry boxes",
     "F3a über den Pod-Adapter; kein Lauf in diesem Pack",
     "PROTOCOL.md §F3a; scripts/run_f2_f3_pod.py"),
    ("F3b — compact end-to-end VLM parsers (1B–7B)",
     "in Teil 1 vom Geometrie-Leaderboard ausgeschlossen; in Teil 2 keine eigene Familie, "
     "kleine VLM-Kandidaten laufen als F4 (`f4_nemochonk_nano_95b`)",
     "PROTOCOL.md §F3b"),
    ("F4 — large VLMs",
     "F4 (Prompt `default`, Variante `vlm_ruler`) und F4b (Prompt `partition`, "
     "Variante `vlm_ruler_partition`)",
     "PROTOCOL.md §F4/F5; scripts/run_f4_vlm.py"),
    ("F5 — consensus/ablation",
     "F5 agentic (`preview_cut` → `commit_cut`/`abstain`, Quarantäne)",
     "PROTOCOL.md §F5; scripts/run_f5_agentic.py"),
    ("— (neu in Teil 2)",
     "F6 Hybrid-Kaskade: Stufe 1 VLM-Topologie (F4-Familie), Stufe 2 deterministische "
     "Bundsteg-Geometrie (F1-Familie), Stufe 3 Ink-Veto",
     "scripts/run_f6_cascade.py"),
)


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
    results = report.get("results", [])
    lines.extend([
        "| Work | Class | Page | Content SHA equal | Image SHA equal | CropBox changed | Writer mutation |",
        "|---|---|---:|---|---|---|---|",
    ])
    for row in results[:CROPBOX_TABLE_LIMIT]:
        lines.append(
            f"| {row.get('work_id', '—')} | {row.get('class', '—')} | {row.get('source_page', '—')} | "
            f"{row.get('content_sha256_equal', '—')} | {row.get('image_sha256_equal', '—')} | "
            f"{row.get('cropbox_changed', '—')} | {row.get('writer_mutation_detected', '—')} |"
        )
    if len(results) > CROPBOX_TABLE_LIMIT:
        lines.append("| … | … | … | … | … | … | … |")
        lines.extend(["", f"Tabelle zeigt die ersten {CROPBOX_TABLE_LIMIT} von {len(results)} Bögen; "
                          "vollständige Liste im Audit-JSON."])
    summary = report.get("summary", {})
    lines.extend([
        "",
        f"Auditiert: **{summary.get('audited', 0)}**; davon mit echter CropBox-Änderung: "
        f"**{summary.get('cropbox_changed', 0)}**; mit Rotate-Änderung: "
        f"**{summary.get('rotate_changed', 0)}**; Content identisch: "
        f"**{summary.get('content_identical', 0)}**; Bildstreams identisch: "
        f"**{summary.get('images_identical', 0)}**; Mutationen: **{summary.get('mutations', 0)}**.",
        "",
    ])
    return lines


RUN_HEADER = (
    "| Run | Sheets | Targets | EM split | EM sheet | EM sheet work-bootstrap 95% | BCLR | "
    "Topology EM sheet | Real ink clip targets | Real ink clip sheets | "
    "Real ink clip targets committed (Anzahl) | Real ink clip sheets committed (Anzahl) | Abstention rate | "
    "Committed sheets | EM split committed | EM sheet committed | BCLR committed | p50 s | p95 s | "
    "McNemar baseline | Paired sheets | b | c | McNemar p exact |"
)
RUN_SEPARATOR = "|---|" + "---:|" * 23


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
            number(margin.get("real_ink_clip_rate_sheets")),
            number(margin.get("real_ink_clip_targets_committed")),
            number(margin.get("real_ink_clip_sheets_committed")),
            number(summary.get("abstention_rate")),
            number(summary.get("committed_sheets")), number(summary.get("em_split_committed")),
            number(summary.get("em_sheet_committed")), number(summary.get("bclr_committed")),
            number(summary.get("p50_latency_seconds"), 3), number(summary.get("p95_latency_seconds"), 3),
            comparison.get("baseline", "—"), number(comparison.get("paired_sheets")),
            number(comparison.get("b")), number(comparison.get("c")), number(comparison.get("p_exact"), 6),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def checksum_rows(ground_truth: Path, cropbox_json: Path | None, full_runs: Sequence[Run],
                  subset_runs: Sequence[Run], figure_png: Path,
                  extra_inputs: Sequence[tuple[str, Path]] | None = None) -> list[tuple[str, Path]]:
    inputs = [("Ground truth", ground_truth)]
    if cropbox_json is not None:
        inputs.append(("CropBox-Audit", cropbox_json))
    inputs.extend((f"Voll-Holdout: {run['name']}", run["path"]) for run in full_runs)
    inputs.extend((f"Schnittmenge: {run['name']}", run["path"]) for run in subset_runs)
    inputs.append(("Vergleichsgrafik", figure_png))
    inputs.extend(extra_inputs or [])
    return inputs


def taxonomy_markdown() -> list[str]:
    """Render the exact part-1 to part-2 taxonomy mapping with its sources."""
    lines = [
        "## 5. Taxonomie-Mapping Teil 1 → Teil 2", "",
        "Quelle Teil 1: `PROTOCOL.md`, Abschnitt „Method taxonomy v2 (research audit, 2026-12-18)“, "
        "Abschnitte F0–F5. Teil 2 setzt diese Familien in eigene Runner um; F6 ist neu.", "",
        "| Teil 1 | Teil 2 | Quelle |", "|---|---|---|",
    ]
    for part1, part2, source in TAXONOMY_MAPPING:
        lines.append(f"| {part1} | {part2} | {source} |")
    return lines + [""]


def tokens_markdown(report: dict[str, Any] | None) -> list[str]:
    """Render the cloud token and cost summary, keeping zeros and gaps visible."""
    lines = ["## 6. Cloud-Tokens und Kosten", ""]
    if report is None:
        return lines + ["Keine Token-Zusammenfassung übergeben.", ""]
    lines.extend([
        "Summiert aus den protokollierten `usage`-Blöcken der Cloud-JSONLs. Fehlende Werte und "
        "`cost_usd = 0` sind als solche ausgewiesen, nicht als gemessener Verbrauch.", "",
        "| Run | Bögen | Zeilen mit usage | Prompt-Tokens | Completion-Tokens | Total-Tokens | "
        "Zeilen mit Tokens > 0 | cost_usd | Zeilen mit cost_usd ≠ 0 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for run in report.get("runs", []):
        lines.append(
            f"| {run.get('name', '—')} | {run.get('sheets', '—')} | {run.get('rows_with_usage', '—')} | "
            f"{number(run.get('prompt_tokens'), 0)} | {number(run.get('completion_tokens'), 0)} | "
            f"{number(run.get('total_tokens'), 0)} | {run.get('rows_with_nonzero_tokens', '—')} | "
            f"{number(run.get('cost_usd'), 6)} | {run.get('rows_with_nonzero_cost', '—')} |")
    totals = report.get("totals", {})
    lines.extend(["",
                  f"Summe: Prompt-Tokens **{number(totals.get('prompt_tokens'), 0)}**, "
                  f"Completion-Tokens **{number(totals.get('completion_tokens'), 0)}**, "
                  f"Total-Tokens **{number(totals.get('total_tokens'), 0)}**, "
                  f"cost_usd **{number(totals.get('cost_usd'), 6)}**.", ""])
    return lines


def forensics_markdown(report: dict[str, Any] | None) -> list[str]:
    """Render the committed and abstained real-ink-clip forensics."""
    lines = ["## 7. Forensik Real Ink Clip", ""]
    if report is None:
        return lines + ["Keine Forensik übergeben.", ""]
    run = report.get("run", {})
    lines.extend([
        f"Run: **{run.get('name', '—')}** (`{run.get('path', '—')}`); Bögen: "
        f"**{run.get('sheets', 0)}**; mit Real Ink Clip: **{run.get('clipped_sheets', 0)}** "
        f"(committed: **{run.get('clipped_sheets_committed', 0)}**, abstained: "
        f"**{run.get('clipped_sheets_abstained', 0)}**).", "",
        "| Ursache | Gesamt | Committed | Abstained |", "|---|---:|---:|---:|",
    ])
    by_cause = run.get("by_cause", {})
    by_committed = run.get("by_cause_committed", {})
    by_abstained = run.get("by_cause_abstained", {})
    for cause in sorted(set(by_cause) | set(by_committed) | set(by_abstained)):
        lines.append(f"| {cause} | {by_cause.get(cause, 0)} | {by_committed.get(cause, 0)} | "
                     f"{by_abstained.get(cause, 0)} |")
    for title, flag in (("### Committed-Bögen mit Real Ink Clip", False),
                        ("### Abstained-Bögen mit Real Ink Clip", True)):
        rows = [sheet for sheet in run.get("sheet_details", [])
                if sheet.get("real_ink_clip") and bool(sheet.get("abstained")) is flag]
        lines.extend(["", title, "",
                      "| Work | Seite | Klasse | Ursache | Achsen-Delta |", "|---|---:|---|---|---|"])
        if not rows:
            lines.append("| — | — | — | keine | — |")
        for sheet in rows:
            deltas = ", ".join(f"{axis}{value:+.4f}"
                               for axis, value in sorted((sheet.get("axis_deltas") or {}).items()))
            lines.append(f"| {sheet.get('work_id', '—')} | {sheet.get('source_page', '—')} | "
                         f"{sheet.get('class', '—')} | {sheet.get('cause', '—')} | {deltas or '—'} |")
    return lines + [""]


def decomposition_markdown(report: dict[str, Any] | None) -> list[str]:
    """Render the paired per-sheet error decomposition."""
    lines = ["## 8. Exakte Fehlerzerlegung", ""]
    if report is None:
        return lines + ["Keine Fehlerzerlegung übergeben.", ""]
    for pair in report.get("pairs", []):
        lines.extend([
            f"### {pair.get('name', '—')}", "",
            f"Baseline: `{pair.get('baseline', '—')}`; Kandidat: `{pair.get('candidate', '—')}`; "
            f"gepaarte Bögen: **{pair.get('paired_sheets', 0)}**.", "",
            f"- Wechsel auf `clip=1` nur wegen `abstained=True`: "
            f"**{pair.get('abstention_only_clip_switches', {}).get('count', 0)}**",
            f"- Committed-Bögen real verschlechtert: "
            f"**{len(pair.get('committed_clip_changes', {}).get('worsened', []))}**; verbessert: "
            f"**{len(pair.get('committed_clip_changes', {}).get('improved', []))}**; unverändert: "
            f"**{pair.get('committed_clip_changes', {}).get('unchanged', 0)}**",
            f"- `EM_sheet` diskordant: b=**{pair.get('em_sheet', {}).get('b', 0)}** (Kandidat gewinnt), "
            f"c=**{pair.get('em_sheet', {}).get('c', 0)}** (Baseline gewinnt), p_exact="
            f"**{number(pair.get('em_sheet', {}).get('p_exact'), 6)}**", "",
        ])
        for title, key, bucket in (
                ("Verschlechterte Committed-Bögen", "worsened", "committed_clip_changes"),
                ("Verbesserte Committed-Bögen", "improved", "committed_clip_changes"),
                ("Bögen, die der Kandidat gegen die Baseline verliert (EM_sheet)", "lost_by_candidate",
                 "em_sheet")):
            rows = pair.get(bucket, {}).get(key, [])
            lines.extend([f"#### {title}", "",
                          "| Work | Seite | Klasse | Mechanismus | Ursache | Achsen-Delta |",
                          "|---|---:|---|---|---|---|"])
            if not rows:
                lines.append("| — | — | — | keine | — | — |")
            for entry in rows:
                candidate = entry.get("candidate", {})
                deltas = ", ".join(f"{axis}{value:+.4f}"
                                   for axis, value in sorted((candidate.get("axis_deltas") or {}).items()))
                lines.append(f"| {entry.get('work_id', '—')} | {entry.get('source_page', '—')} | "
                             f"{entry.get('class', '—')} | {candidate.get('mechanism', '—')} | "
                             f"{candidate.get('clip_cause', '—')} | {deltas or '—'} |")
            lines.append("")
    return lines


def markdown_report(full_runs: Sequence[Run], subset_runs: Sequence[Run], intersection_size: int,
                    cropbox_report: dict[str, Any] | None, figure_link: str,
                    checksums: Sequence[tuple[str, Path]],
                    tokens_report: dict[str, Any] | None = None,
                    forensics_report: dict[str, Any] | None = None,
                    decomposition_report: dict[str, Any] | None = None,
                    failure_figure_link: str | None = None) -> str:
    lines = [
        "# Teil 2: Morning Pack", "",
        f"Erzeugt: `{utc_timestamp()}`.",
        "",
        "EM verlangt IoU ≥ 0,90 sowie exakte Schnitt-/Endrotation. BCLR bezeichnet geometrischen "
        "Content-Verlust bei Inclusion < 0,98. Bootstrap-Intervalle resamplen Werke (B=2000); "
        "McNemar ist exakt und zweiseitig. Real-ink-Clip wird auf linealfreien 150-DPI-Quellseiten gemessen. "
        "Committed-Spalten beschränken die Auswertung auf Bögen mit `abstained == False`.",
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
    lines.append("")
    lines.extend(taxonomy_markdown())
    lines.extend(tokens_markdown(tokens_report))
    lines.extend(forensics_markdown(forensics_report))
    lines.extend(decomposition_markdown(decomposition_report))
    if failure_figure_link is not None:
        lines.extend(["## 9. Failure-Panel", "",
                      f"![F6-Fehlerfälle]({failure_figure_link})", ""])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--cropbox-json", type=Path)
    parser.add_argument("--full-runs", action="append", required=True, metavar="NAME=JSONL")
    parser.add_argument("--subset-runs", action="append", required=True, metavar="NAME=JSONL")
    parser.add_argument("--figure-png", type=Path, required=True)
    parser.add_argument("--failure-figure-png", type=Path)
    parser.add_argument("--tokens-json", type=Path)
    parser.add_argument("--forensics-json", type=Path)
    parser.add_argument("--decomposition-json", type=Path)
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
    tokens_report = (json.loads(args.tokens_json.read_text(encoding="utf-8"))
                     if args.tokens_json is not None else None)
    forensics_report = (json.loads(args.forensics_json.read_text(encoding="utf-8"))
                        if args.forensics_json is not None else None)
    decomposition_report = (json.loads(args.decomposition_json.read_text(encoding="utf-8"))
                            if args.decomposition_json is not None else None)
    extra_inputs = []
    if args.failure_figure_png is not None:
        extra_inputs.append(("Failure-Panel", args.failure_figure_png))
    for role, path in (("Token-Zusammenfassung", args.tokens_json),
                       ("Forensik", args.forensics_json),
                       ("Fehlerzerlegung", args.decomposition_json)):
        if path is not None:
            extra_inputs.append((role, path))
    checksums = checksum_rows(args.ground_truth, args.cropbox_json, full_runs, subset_runs,
                              args.figure_png, extra_inputs)
    figure_link = os.path.relpath(args.figure_png.resolve(), args.output_md.resolve().parent)
    failure_link = (os.path.relpath(args.failure_figure_png.resolve(), args.output_md.resolve().parent)
                    if args.failure_figure_png is not None else None)
    report = markdown_report(full_runs, subset_runs, len(intersection), cropbox_report,
                             figure_link, checksums, tokens_report, forensics_report,
                             decomposition_report, failure_link)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.write_text(report, encoding="utf-8")
    print(json.dumps({"full_runs": len(full_runs), "subset_runs": len(subset_runs),
                      "N_intersection": len(intersection), "output_md": str(args.output_md)},
                     ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
