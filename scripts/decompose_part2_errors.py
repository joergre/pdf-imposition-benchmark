#!/usr/bin/env python3
"""Decompose per-sheet differences between two runs on identical source sheets.

For every paired ``(work_id, source_page)`` key the decomposition separates

* **abstention-only switches** — sheets whose real-ink-clip flag flips from 0 to 1
  solely because the candidate abstained and therefore released no prediction,
* **committed clip changes** — sheets released by both runs whose real ink clip
  really improves or worsens, each with the concrete mechanism (wrong stage-1
  topology/rotation with a shifted 1D axis, or a gutter misgrab on a genuine
  ``2->1``/``4->1`` sheet), and
* **sheet-EM discordances** — the exact McNemar cells ``b`` (candidate wins) and
  ``c`` (baseline wins) with the per-target IoU/rotation reason.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Callable, Sequence

from PIL import Image

from analyze_margin_effect import SheetImageLoader, analyze_run
from benchmark_common import box_iou, read_jsonl, sha256_file, utc_timestamp
from evaluate_part2 import exact_mcnemar, sheet_em
from forensics_ink_clip import classify_sheet, topology_issues

RecordKey = tuple[str, int]
ImageLoader = Callable[[RecordKey], Image.Image]
AXIS_TOLERANCE = 0.02
MECHANISM_TOPOLOGY = "topology_or_rotation_mismatch"
MECHANISM_GUTTER = "gutter_misgrab"
MECHANISM_WITHIN = "axis_within_tolerance"
MECHANISM_NO_AXES = "no_split_axes"
MECHANISM_ABSTAINED = "abstained_no_prediction"


def _record_key(row: dict[str, Any]) -> RecordKey:
    return str(row["work_id"]), int(row["source_page"])


def parse_pairs(specifications: Sequence[str]) -> list[tuple[str, Path, Path]]:
    """Parse repeatable ``NAME=BASELINE_JSONL,CANDIDATE_JSONL`` arguments."""
    pairs = []
    for specification in specifications:
        name, separator, paths = specification.partition("=")
        if not separator or not name.strip() or not paths.strip():
            raise ValueError("--pair requires NAME=BASELINE_JSONL,CANDIDATE_JSONL")
        baseline, comma, candidate = paths.partition(",")
        if not comma or not baseline.strip() or not candidate.strip():
            raise ValueError("--pair requires NAME=BASELINE_JSONL,CANDIDATE_JSONL")
        pairs.append((name.strip(), Path(baseline.strip()), Path(candidate.strip())))
    return pairs


def _sheet_clip_flags(ground_truth: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]],
                      image_loader: ImageLoader) -> dict[RecordKey, dict[str, Any]]:
    """Return per-sheet clip, abstention and target details for one run."""
    analysis = analyze_run(ground_truth, rows, image_loader)
    details_by_key: dict[RecordKey, list[dict[str, Any]]] = {}
    for detail in analysis["details"]:
        details_by_key.setdefault((str(detail["work_id"]), int(detail["source_page"])), []).append(detail)
    flags: dict[RecordKey, dict[str, Any]] = {}
    for row in rows:
        key = _record_key(row)
        details = details_by_key.get(key, [])
        flags[key] = {
            "abstained": bool(row.get("abstained")),
            "quarantined": bool(row.get("quarantined")),
            "abstain_reason": str(row.get("abstain_reason") or ""),
            "clip": int(any(int(detail.get("real_ink_clip", 0)) for detail in details)),
            "clipped_targets": sum(int(detail.get("real_ink_clip", 0)) for detail in details),
            "details": details,
        }
    return flags


def _target_geometry(truth: dict[str, Any], row: dict[str, Any]) -> list[dict[str, Any]]:
    """Per predicted target: IoU against the ground truth and rotation agreement."""
    truth_targets = {int(target["target_page"]): target for target in truth.get("targets") or []}
    values = []
    for index, predicted in enumerate(row.get("predictions") or []):
        page = int(predicted.get("target_page", index + 1))
        reference = truth_targets.get(page)
        if reference is None:
            values.append({"target_page": page, "unexpected_prediction": True, "iou": 0.0,
                           "rotation_exact": False, "em": 0})
            continue
        iou = box_iou(predicted["box"], reference["box"])
        rotation_exact = (int(predicted.get("cut_rotation", 0)) % 360 == int(reference["cut_rotation"]) % 360 and
                          int(predicted.get("rotation", 0)) % 360 == int(reference["rotation"]) % 360)
        values.append({"target_page": page, "unexpected_prediction": False, "iou": round(iou, 6),
                       "rotation_exact": rotation_exact, "em": int(iou >= 0.90 and rotation_exact)})
    predicted_pages = {int(target.get("target_page", index + 1))
                       for index, target in enumerate(row.get("predictions") or [])}
    for page in sorted(set(truth_targets) - predicted_pages):
        values.append({"target_page": page, "missing_prediction": True, "iou": 0.0,
                       "rotation_exact": False, "em": 0})
    return values


def _mechanism(truth: dict[str, Any], row: dict[str, Any], issues: Sequence[str],
               axis_deltas: dict[str, float], tolerance: float) -> str:
    if bool(row.get("abstained")):
        return MECHANISM_ABSTAINED
    if issues:
        return MECHANISM_TOPOLOGY
    if not axis_deltas:
        return MECHANISM_NO_AXES
    if any(abs(value) > tolerance for value in axis_deltas.values()):
        return MECHANISM_GUTTER
    return MECHANISM_WITHIN


def decompose_pair(name: str, baseline_path: Path, candidate_path: Path,
                   ground_truth: Sequence[dict[str, Any]], image_loader: ImageLoader,
                   axis_tolerance: float = AXIS_TOLERANCE) -> dict[str, Any]:
    """Compare baseline and candidate sheet by sheet on their common keys."""
    truth_by_key = {_record_key(row): row for row in ground_truth}
    baseline_rows = [row for row in read_jsonl(baseline_path) if _record_key(row) in truth_by_key]
    candidate_rows = [row for row in read_jsonl(candidate_path) if _record_key(row) in truth_by_key]
    baseline_by_key = {_record_key(row): row for row in baseline_rows}
    candidate_by_key = {_record_key(row): row for row in candidate_rows}
    paired = sorted(set(baseline_by_key) & set(candidate_by_key))
    paired_truth = [truth_by_key[key] for key in paired]
    baseline_flags = _sheet_clip_flags(paired_truth, [baseline_by_key[key] for key in paired], image_loader)
    candidate_flags = _sheet_clip_flags(paired_truth, [candidate_by_key[key] for key in paired], image_loader)
    baseline_em = sheet_em(paired_truth, [baseline_by_key[key] for key in paired])
    candidate_em = sheet_em(paired_truth, [candidate_by_key[key] for key in paired])

    abstention_only: list[dict[str, Any]] = []
    worsened: list[dict[str, Any]] = []
    improved: list[dict[str, Any]] = []
    em_lost: list[dict[str, Any]] = []
    em_won: list[dict[str, Any]] = []
    sheets: list[dict[str, Any]] = []
    b = c = 0
    unchanged_clip = unchanged_em = 0

    for key in paired:
        truth = truth_by_key[key]
        baseline_row, candidate_row = baseline_by_key[key], candidate_by_key[key]
        baseline_flag, candidate_flag = baseline_flags[key], candidate_flags[key]
        baseline_issues = topology_issues(truth, baseline_row)
        candidate_issues = topology_issues(truth, candidate_row)
        candidate_sheet = classify_sheet(truth, candidate_row, candidate_flag["details"], image_loader)
        axis_deltas = candidate_sheet["axis_deltas"]
        mechanism = _mechanism(truth, candidate_row, candidate_issues, axis_deltas, axis_tolerance)
        entry = {
            "work_id": key[0], "source_page": key[1], "class": truth.get("class"),
            "baseline": {"abstained": baseline_flag["abstained"], "clip": baseline_flag["clip"],
                         "em_sheet": int(baseline_em.get(key, 0)),
                         "topology_issues": baseline_issues},
            "candidate": {"abstained": candidate_flag["abstained"], "clip": candidate_flag["clip"],
                          "em_sheet": int(candidate_em.get(key, 0)),
                          "quarantined": candidate_flag["quarantined"],
                          "abstain_reason": candidate_flag["abstain_reason"],
                          "topology_issues": candidate_issues,
                          "split_class": candidate_row.get("split_class"),
                          "split_axes": candidate_sheet["split_axes"],
                          "axis_deltas": axis_deltas,
                          "clip_cause": candidate_sheet["cause"],
                          "mechanism": mechanism,
                          "targets": _target_geometry(truth, candidate_row)},
        }
        sheets.append(entry)
        committed_pair = not baseline_flag["abstained"] and not candidate_flag["abstained"]
        if (candidate_flag["abstained"] and not baseline_flag["abstained"] and
                baseline_flag["clip"] == 0 and candidate_flag["clip"] == 1):
            abstention_only.append(entry)
        if committed_pair:
            if baseline_flag["clip"] == 0 and candidate_flag["clip"] == 1:
                worsened.append(entry)
            elif baseline_flag["clip"] == 1 and candidate_flag["clip"] == 0:
                improved.append(entry)
            else:
                unchanged_clip += 1
        baseline_value = int(baseline_em.get(key, 0))
        candidate_value = int(candidate_em.get(key, 0))
        b += int(candidate_value == 1 and baseline_value == 0)
        c += int(candidate_value == 0 and baseline_value == 1)
        if candidate_value == 0 and baseline_value == 1:
            em_lost.append(entry)
        elif candidate_value == 1 and baseline_value == 0:
            em_won.append(entry)
        else:
            unchanged_em += 1

    return {
        "name": name, "baseline": baseline_path.name, "candidate": candidate_path.name,
        "baseline_sha256": sha256_file(baseline_path), "candidate_sha256": sha256_file(candidate_path),
        "paired_sheets": len(paired), "axis_tolerance": axis_tolerance,
        "abstention_only_clip_switches": {"count": len(abstention_only), "sheets": abstention_only},
        "committed_clip_changes": {"worsened": worsened, "improved": improved,
                                   "unchanged": unchanged_clip},
        "em_sheet": {"b": b, "c": c, "p_exact": exact_mcnemar(b, c),
                     "lost_by_candidate": em_lost, "won_by_candidate": em_won,
                     "unchanged": unchanged_em},
        "sheets": sheets,
    }


def _sheet_line(entry: dict[str, Any]) -> str:
    candidate = entry["candidate"]
    deltas = ", ".join(f"{axis}{value:+.4f}" for axis, value in sorted(candidate["axis_deltas"].items()))
    return (f"| {entry['work_id']} | {entry['source_page']} | {entry['class']} | "
            f"{entry['baseline']['clip']} → {candidate['clip']} | {candidate['clip_cause']} | "
            f"{candidate['mechanism']} | {candidate['split_class'] or '—'} | {deltas or '—'} |")


def _em_line(entry: dict[str, Any]) -> str:
    candidate = entry["candidate"]
    targets = ", ".join(
        f"p{target['target_page']}:IoU={target['iou']:.4f}"
        + ("/rot≠" if not target.get("rotation_exact", False) else "")
        + ("/fehlt" if target.get("missing_prediction") else "")
        + ("/unerwartet" if target.get("unexpected_prediction") else "")
        for target in candidate["targets"])
    return (f"| {entry['work_id']} | {entry['source_page']} | {entry['class']} | "
            f"{candidate['abstained']} | {candidate['mechanism']} | {candidate['clip_cause']} | {targets} |")


def markdown_report(report: dict[str, Any]) -> str:
    """Render the decomposition as Markdown."""
    lines = ["# Exakte Fehlerzerlegung", "", f"Erzeugt: `{report['created_utc']}`.", "",
             "Paarweise Auswertung auf identischen `(work_id, source_page)`-Schlüsseln. "
             f"`mechanism` trennt Stufe-1-Fehler (Topologie/Rotation) von einem "
             f"Bundsteg-Fehlgriff (Achsen-Delta > {AXIS_TOLERANCE:.2f}).", ""]
    for pair in report["pairs"]:
        lines.extend([
            f"## {pair['name']}", "",
            f"Baseline: `{Path(pair['baseline']).name}`; Kandidat: `{Path(pair['candidate']).name}`; "
            f"gepaarte Bögen: **{pair['paired_sheets']}**.", "",
            f"- Wechsel auf `clip=1` **nur** wegen `abstained=True`: "
            f"**{pair['abstention_only_clip_switches']['count']}**",
            f"- Committed-Bögen real verschlechtert: **{len(pair['committed_clip_changes']['worsened'])}**; "
            f"verbessert: **{len(pair['committed_clip_changes']['improved'])}**; unverändert: "
            f"**{pair['committed_clip_changes']['unchanged']}**",
            f"- `EM_sheet` diskordant: b={pair['em_sheet']['b']} (Kandidat gewinnt), "
            f"c={pair['em_sheet']['c']} (Baseline gewinnt), p_exact="
            f"{pair['em_sheet']['p_exact']:.6f}", "",
            "### Committed-Bögen mit realer Verschlechterung", "",
            "| Work | Seite | Klasse | Clip (Baseline → Kandidat) | Ursache | Mechanismus | "
            "split_class | Achsen-Delta |", "|---|---:|---|---|---|---|---|---|",
        ])
        rows = pair["committed_clip_changes"]["worsened"]
        lines.extend([_sheet_line(entry) for entry in rows] or ["| — | — | — | — | keine | — | — | — |"])
        lines.extend(["", "### Committed-Bögen mit realer Verbesserung", "",
                      "| Work | Seite | Klasse | Clip (Baseline → Kandidat) | Ursache | Mechanismus | "
                      "split_class | Achsen-Delta |", "|---|---:|---|---|---|---|---|---|"])
        rows = pair["committed_clip_changes"]["improved"]
        lines.extend([_sheet_line(entry) for entry in rows] or ["| — | — | — | — | keine | — | — | — |"])
        lines.extend(["", "### Bögen, die der Kandidat gegen die Baseline verliert (EM_sheet)", "",
                      "| Work | Seite | Klasse | Abstained | Mechanismus | Clip-Ursache | Ziele |",
                      "|---|---:|---|---|---|---|---|"])
        rows = pair["em_sheet"]["lost_by_candidate"]
        lines.extend([_em_line(entry) for entry in rows] or ["| — | — | — | — | keine | — | — |"])
        lines.extend(["", "### Wechsel auf clip=1 nur wegen Abstention", "",
                      "| Work | Seite | Klasse | Clip (Baseline → Kandidat) | Ursache | Mechanismus | "
                      "split_class | Achsen-Delta |", "|---|---:|---|---|---|---|---|---|"])
        rows = pair["abstention_only_clip_switches"]["sheets"]
        lines.extend([_sheet_line(entry) for entry in rows] or ["| — | — | — | — | keine | — | — | — |"])
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--image-dir", type=Path,
                        help="optional ruler-free 150-DPI PNGs named WORK_p0001.png")
    parser.add_argument("--pair", action="append", required=True,
                        metavar="NAME=BASELINE_JSONL,CANDIDATE_JSONL")
    parser.add_argument("--axis-tolerance", type=float, default=AXIS_TOLERANCE)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    args = parser.parse_args(argv)

    ground_truth = read_jsonl(args.ground_truth)
    loader = SheetImageLoader(args.corpus_dir, args.image_dir)
    loader.ground_truth = {_record_key(row): row for row in ground_truth}
    pairs = [decompose_pair(name, baseline, candidate, ground_truth, loader, args.axis_tolerance)
             for name, baseline, candidate in parse_pairs(args.pair)]
    report = {"created_utc": utc_timestamp(), "axis_tolerance": args.axis_tolerance, "pairs": pairs}
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True,
                                           allow_nan=False) + "\n", encoding="utf-8")
    args.output_md.write_text(markdown_report(report), encoding="utf-8")
    print(json.dumps({pair["name"]: {
        "paired_sheets": pair["paired_sheets"],
        "abstention_only": pair["abstention_only_clip_switches"]["count"],
        "worsened": len(pair["committed_clip_changes"]["worsened"]),
        "improved": len(pair["committed_clip_changes"]["improved"]),
        "b": pair["em_sheet"]["b"], "c": pair["em_sheet"]["c"]} for pair in pairs},
        ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
