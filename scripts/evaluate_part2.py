#!/usr/bin/env python3
"""Evaluate part-2 predictions with work-cluster uncertainty and exact tests.

BCLR means Box Content Loss Rate, geometric inclusion < 0.98.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from benchmark_common import (SEED, box_iou, inclusion_recall, overcrop_rate, percentile,
                              read_jsonl, utc_timestamp)


def kendall_tau(predicted_order: Sequence[int], truth_order: Sequence[int]) -> float | None:
    """Kendall tau-b over the shared target-page labels; None for <2 labels."""
    shared = [value for value in predicted_order if value in set(truth_order)]
    if len(shared) < 2:
        return None
    truth_rank = {value: index for index, value in enumerate(truth_order)}
    concordant = discordant = ties_p = ties_t = 0
    for left, right in itertools.combinations(shared, 2):
        p = (predicted_order.index(left) - predicted_order.index(right))
        t = truth_rank[left] - truth_rank[right]
        product = p * t
        concordant += product > 0
        discordant += product < 0
        ties_p += p == 0
        ties_t += t == 0
    denominator = math.sqrt((concordant + discordant + ties_p) * (concordant + discordant + ties_t))
    return (concordant - discordant) / denominator if denominator else None


def exact_mcnemar(b: int, c: int) -> float:
    """Two-sided exact binomial McNemar p-value, p=0.5, no continuity correction."""
    discordant = b + c
    if discordant == 0:
        return 1.0
    tail = min(b, c)
    probability = sum(math.comb(discordant, k) for k in range(tail + 1)) / 2**discordant
    return min(1.0, 2.0 * probability)


def work_bootstrap(values_by_work: Mapping[str, Sequence[float]], iterations: int = 2000,
                   confidence: float = 0.95, rng: np.random.Generator | None = None) -> dict[str, Any]:
    """Resample works, not sheets, to preserve within-work clustering."""
    rng = rng or np.random.default_rng(SEED)
    works = sorted(values_by_work)
    if not works:
        return {"iterations": iterations, "low": None, "high": None, "works": 0}
    work_means = np.array([float(np.mean(values_by_work[work])) for work in works])
    samples = np.empty(iterations, dtype=float)
    for index in range(iterations):
        chosen = rng.integers(0, len(works), len(works))
        samples[index] = float(work_means[chosen].mean())
    alpha = (1.0 - confidence) / 2
    return {"iterations": iterations, "confidence": confidence, "works": len(works),
            "low": float(np.quantile(samples, alpha)), "high": float(np.quantile(samples, 1 - alpha)),
            "cluster_mean": float(work_means.mean())}


def _record_key(row: dict[str, Any]) -> tuple[str, int]:
    return str(row["work_id"]), int(row["source_page"])


def sheet_em(ground_truth: Sequence[dict[str, Any]],
             predictions: Sequence[dict[str, Any]]) -> dict[tuple[str, int], int]:
    """Return all-or-nothing exact match for each evaluated source sheet."""
    gt_by_key = {_record_key(row): row for row in ground_truth}
    values: dict[tuple[str, int], int] = {}
    for prediction in predictions:
        key = _record_key(prediction)
        truth = gt_by_key.get(key)
        if truth is None:
            continue
        predicted_targets = prediction.get("predictions") or []
        predicted_pages = [int(p.get("target_page", index + 1))
                           for index, p in enumerate(predicted_targets)]
        truth_targets = {int(target["target_page"]): target for target in truth["targets"]}
        pages_exact = (len(predicted_pages) == len(set(predicted_pages)) and
                       set(predicted_pages) == set(truth_targets))
        targets_em = []
        for index, predicted in enumerate(predicted_targets):
            target_page = int(predicted.get("target_page", index + 1))
            target = truth_targets.get(target_page)
            if target is None:
                continue
            rotation_exact = (int(predicted.get("cut_rotation", 0)) % 360 == int(target["cut_rotation"]) % 360 and
                              int(predicted.get("rotation", 0)) % 360 == int(target["rotation"]) % 360)
            targets_em.append(box_iou(predicted["box"], target["box"]) >= 0.90 and rotation_exact)
        values[key] = int(pages_exact and len(targets_em) == len(truth_targets) and all(targets_em))
    return values


def _evaluate_rows(ground_truth: Sequence[dict[str, Any]], predictions: Sequence[dict[str, Any]]) -> dict[str, Any]:
    gt_by_key = {_record_key(row): row for row in ground_truth}
    details = []
    sheet_latencies, sheet_costs, taus = [], [], []
    for prediction in predictions:
        truth = gt_by_key.get(_record_key(prediction))
        if truth is None:
            continue
        truth_targets = {int(target["target_page"]): target for target in truth["targets"]}
        predicted_targets = prediction.get("predictions") or []
        for index, predicted in enumerate(predicted_targets):
            target_page = int(predicted.get("target_page", index + 1))
            target = truth_targets.get(target_page)
            if target is None:
                details.append({"work_id": truth["work_id"], "class": truth["class"], "source_page": truth["source_page"],
                                "target_page": target_page, "missing_prediction": False, "unexpected_prediction": True,
                                "iou": 0.0, "em": 0, "inclusion": 0.0, "overcrop": 1.0, "content_loss": 1})
                continue
            iou = box_iou(predicted["box"], target["box"])
            inclusion = inclusion_recall(predicted["box"], target["box"])
            overcrop = overcrop_rate(predicted["box"], target["box"])
            rotation_exact = (int(predicted.get("cut_rotation", 0)) % 360 == int(target["cut_rotation"]) % 360 and
                              int(predicted.get("rotation", 0)) % 360 == int(target["rotation"]) % 360)
            details.append({"work_id": truth["work_id"], "class": truth["class"],
                            "source_page": truth["source_page"], "target_page": target_page,
                            "iou": iou, "em": int(iou >= 0.90 and rotation_exact), "rotation_exact": rotation_exact,
                            "inclusion": inclusion, "overcrop": overcrop,
                            "content_loss": int(inclusion < 0.98), "missing_prediction": False,
                            "unexpected_prediction": False})
        predicted_pages = {int(p.get("target_page", i + 1)) for i, p in enumerate(predicted_targets)}
        for target_page, target in truth_targets.items():
            if target_page not in predicted_pages:
                details.append({"work_id": truth["work_id"], "class": truth["class"],
                                "source_page": truth["source_page"], "target_page": target_page,
                                "iou": 0.0, "em": 0, "rotation_exact": False, "inclusion": 0.0,
                                "overcrop": 0.0, "content_loss": 1, "missing_prediction": True,
                                "unexpected_prediction": False})
        predicted_order = [int(p.get("target_page", i + 1)) for i, p in enumerate(predicted_targets)]
        tau = kendall_tau(predicted_order, sorted(truth_targets))
        if tau is not None:
            taus.append(tau)
        if prediction.get("latency_seconds") is not None:
            sheet_latencies.append(float(prediction["latency_seconds"]))
        sheet_costs.append(float(prediction.get("cost_usd", 0.0)))
    sheet_values = sheet_em(ground_truth, predictions)
    sheet_values_by_work: dict[str, list[float]] = {}
    for (work_id, _source_page), value in sheet_values.items():
        sheet_values_by_work.setdefault(work_id, []).append(float(value))
    em_sheet = float(np.mean(list(sheet_values.values()))) if sheet_values else None
    if not details:
        return {"targets": 0, "sheets": len(predictions), "em_split": None, "em_sheet": em_sheet,
                "em_sheet_work_bootstrap_95": work_bootstrap(sheet_values_by_work)}
    ious = [float(row["iou"]) for row in details]
    by_work: dict[str, list[float]] = {}
    for row in details:
        by_work.setdefault(str(row["work_id"]), []).append(float(row["em"]))
    result = {
        "targets": len(details), "sheets": len(predictions),
        "em_split": float(np.mean([row["em"] for row in details])),
        "em_sheet": em_sheet,
        "iou_mean": float(np.mean(ious)), "iou_p50": percentile(ious, 0.5), "iou_p95": percentile(ious, 0.95),
        "content_inclusion_recall": float(np.mean([row["inclusion"] for row in details])),
        "overcrop_rate": float(np.mean([row["overcrop"] for row in details])),
        "bclr": float(np.mean([row["content_loss"] for row in details])),
        "reading_order_kendall_tau": float(np.mean(taus)) if taus else None,
        "p50_latency_seconds": percentile(sheet_latencies, 0.5),
        "p95_latency_seconds": percentile(sheet_latencies, 0.95),
        "cost_per_sheet_usd": float(np.mean(sheet_costs)) if sheet_costs else 0.0,
        "cost_per_target_usd": sum(sheet_costs) / len(details),
        "abstention_rate": float(np.mean([bool(row.get("abstained")) for row in predictions])) if predictions else 0.0,
        "quarantine_rate": float(np.mean([bool(row.get("quarantined")) for row in predictions])) if predictions else 0.0,
        "missing_targets": sum(bool(row["missing_prediction"]) for row in details),
        "unexpected_targets": sum(bool(row["unexpected_prediction"]) for row in details),
    }
    result["em_split_work_bootstrap_95"] = work_bootstrap(by_work)
    result["em_sheet_work_bootstrap_95"] = work_bootstrap(sheet_values_by_work)
    return result


def evaluate_rows(ground_truth: Sequence[dict[str, Any]], predictions: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate all sheets and, separately, only non-abstained/non-quarantined sheets."""
    result = _evaluate_rows(ground_truth, predictions)
    gt_by_key = {_record_key(row): row for row in ground_truth}
    committed = [row for row in predictions
                 if _record_key(row) in gt_by_key and not row.get("abstained") and not row.get("quarantined")]
    result["committed_sheets"] = len(committed)
    committed_keys = {_record_key(row) for row in committed}
    if committed:
        committed_ground_truth = [row for row in ground_truth if _record_key(row) in committed_keys]
        committed_result = _evaluate_rows(committed_ground_truth, committed)
        for metric in ("em_split", "em_sheet", "bclr"):
            result[f"{metric}_committed"] = committed_result.get(metric)
    else:
        for metric in ("em_split", "em_sheet", "bclr"):
            result[f"{metric}_committed"] = None
    return result


def _paired_em(details_a: Sequence[dict[str, Any]], details_b: Sequence[dict[str, Any]]) -> tuple[int, int]:
    def mapping(details):
        return {(r["work_id"], r["source_page"], r["target_page"]): int(r["em"]) for r in details}
    a, b = mapping(details_a), mapping(details_b)
    keys = set(a) & set(b)
    return sum(a[key] == 1 and b[key] == 0 for key in keys), sum(a[key] == 0 and b[key] == 1 for key in keys)


def pareto_front(runs: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    feasible = [run for run in runs if float(run.get("bclr", 1)) == 0]
    front = []
    for run in feasible:
        dominated = any(other is not run and float(other["cost"]) <= float(run["cost"]) and
                        float(other["latency"]) <= float(run["latency"]) and
                        (float(other["cost"]) < float(run["cost"]) or float(other["latency"]) < float(run["latency"]))
                        for other in feasible)
        if not dominated:
            front.append(run)
    return sorted(front, key=lambda run: (float(run["cost"]), float(run["latency"]), run["run"]))


def abstention_gate(summary: dict[str, Any]) -> dict[str, Any]:
    """Conservative gate design; thresholds are policy proposals, not fitted results."""
    return {"rule": "accept only non-abstained, non-quarantined results with valid boxes and all target pages",
            "review_when": ["abstained=true", "quarantined=true", "missing_targets>0", "unexpected_targets>0",
                            "content_inclusion_recall<0.98"],
            "observed_missing_targets": summary.get("missing_targets"),
            "observed_unexpected_targets": summary.get("unexpected_targets"),
            "status": "design_only_not_calibrated"}


def evaluate_run(ground_truth: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    evaluation = evaluate_rows(ground_truth, rows)
    # Recompute grouped metrics from matched targets.
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    pred_by_key = {_record_key(row): row for row in rows}
    gt_by_key = {_record_key(row): row for row in ground_truth}
    for key, prediction in pred_by_key.items():
        truth = gt_by_key.get(key)
        if truth:
            grouped.setdefault((truth["work_id"], truth["class"]), []).append(prediction)
    groups = []
    for (work_id, class_name), members in sorted(grouped.items()):
        gt_members = [gt_by_key[_record_key(row)] for row in members]
        groups.append({"work_id": work_id, "class": class_name, **evaluate_rows(gt_members, members)})
    return {"summary": evaluation, "by_work_class": groups}


def markdown_report(report: dict[str, Any]) -> str:
    lines = ["# Part-2 benchmark evaluation", "", f"Generated: `{report['created_utc']}`; seed: `{SEED}`.", "",
             "EM requires IoU >= 0.90 and exact cut/final rotation. BCLR: Box Content Loss Rate, geometric inclusion < 0.98.",
             "Bootstrap intervals resample works (B=2000); McNemar is exact and two-sided.", "",
             "| Run | Targets | Sheets | EM split | EM sheet | IoU mean | Inclusion | Overcrop | BCLR | p50 s | p95 s | Cost/target |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for run in report["runs"]:
        s = run["evaluation"]["summary"]
        lines.append(f"| {run['name']} | {s.get('targets', 0)} | {s.get('sheets', 0)} | {s.get('em_split')} | "
                     f"{s.get('em_sheet')} | {s.get('iou_mean')} | "
                     f"{s.get('content_inclusion_recall')} | {s.get('overcrop_rate')} | {s.get('bclr')} | "
                     f"{s.get('p50_latency_seconds')} | {s.get('p95_latency_seconds')} | {s.get('cost_per_target_usd')} |")
    lines.extend(["", "## All sheets vs committed sheets", "",
                  "| Run | Sheets | Abstention rate | Quarantine rate | EM split all | EM sheet all | BCLR all | "
                  "Committed sheets | EM split committed | EM sheet committed | BCLR committed |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for run in report["runs"]:
        s = run["evaluation"]["summary"]
        lines.append(f"| {run['name']} | {s.get('sheets')} | {s.get('abstention_rate')} | {s.get('quarantine_rate')} | "
                     f"{s.get('em_split')} | {s.get('em_sheet')} | {s.get('bclr')} | {s.get('committed_sheets')} | "
                     f"{s.get('em_split_committed')} | {s.get('em_sheet_committed')} | {s.get('bclr_committed')} |")
    lines.extend(["", "## Sheet-level McNemar vs best f0/f1", "",
                  "| Run | Baseline | Paired sheets | b | c | p exact |", "|---|---|---:|---:|---:|---:|"])
    for run in report["runs"]:
        comparison = run.get("mcnemar_sheet_vs_best_f0_f1")
        if comparison:
            lines.append(f"| {run['name']} | {comparison['baseline']} | {comparison['paired_sheets']} | "
                         f"{comparison['b']} | {comparison['c']} | {comparison['p_exact']} |")
    lines.extend(["", "## Pareto front (BCLR = 0)", "", "```json",
                  json.dumps(report["pareto_front"], indent=2, sort_keys=True), "```", "",
                  "## Abstention gate design", "", "```json",
                  json.dumps(report["abstention_gates"], indent=2, sort_keys=True), "```", ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--predictions", action="append", required=True, help="NAME=JSONL")
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    args = parser.parse_args(argv)
    ground_truth = read_jsonl(args.ground_truth)
    runs, detailed = [], {}
    for specification in args.predictions:
        name, separator, path = specification.partition("=")
        if not separator:
            raise ValueError("--predictions requires NAME=JSONL")
        rows = read_jsonl(path)
        evaluation = evaluate_run(ground_truth, rows)
        runs.append({"name": name, "evaluation": evaluation})
        detailed[name] = rows
    baselines = [run for run in runs if run["name"].startswith(("f0", "f1"))]
    best = max(baselines, key=lambda run: run["evaluation"]["summary"].get("em_split") or -1) if baselines else None
    if best:
        gt_by_key = {_record_key(row): row for row in ground_truth}
        def target_em(rows):
            values = {}
            for row in rows:
                truth = gt_by_key.get(_record_key(row))
                if not truth:
                    continue
                targets = {int(t["target_page"]): t for t in truth["targets"]}
                for i, pred in enumerate(row.get("predictions", [])):
                    page = int(pred.get("target_page", i + 1))
                    target = targets.get(page)
                    if target:
                        values[(row["work_id"], row["source_page"], page)] = int(
                            box_iou(pred["box"], target["box"]) >= .9 and
                            int(pred.get("rotation", 0)) % 360 == int(target["rotation"]) % 360 and
                            int(pred.get("cut_rotation", 0)) % 360 == int(target["cut_rotation"]) % 360)
            return values
        best_values = target_em(detailed[best["name"]])
        best_sheet_values = sheet_em(ground_truth, detailed[best["name"]])
        for run in runs:
            values = target_em(detailed[run["name"]])
            keys = set(values) & set(best_values)
            b = sum(values[k] == 1 and best_values[k] == 0 for k in keys)
            c = sum(values[k] == 0 and best_values[k] == 1 for k in keys)
            run["mcnemar_vs_best_f0_f1"] = {"baseline": best["name"], "b": b, "c": c,
                                               "p_exact": exact_mcnemar(b, c)}
            sheet_values = sheet_em(ground_truth, detailed[run["name"]])
            sheet_keys = set(sheet_values) & set(best_sheet_values)
            sheet_b = sum(sheet_values[k] == 1 and best_sheet_values[k] == 0 for k in sheet_keys)
            sheet_c = sum(sheet_values[k] == 0 and best_sheet_values[k] == 1 for k in sheet_keys)
            run["mcnemar_sheet_vs_best_f0_f1"] = {
                "baseline": best["name"], "paired_sheets": len(sheet_keys), "b": sheet_b, "c": sheet_c,
                "p_exact": exact_mcnemar(sheet_b, sheet_c),
            }
    pareto_input = [{"run": run["name"], "cost": run["evaluation"]["summary"].get("cost_per_target_usd") or 0,
                     "latency": run["evaluation"]["summary"].get("p95_latency_seconds") or 0,
                     "bclr": run["evaluation"]["summary"].get("bclr", 1)} for run in runs]
    report = {"created_utc": utc_timestamp(), "seed": SEED, "runs": runs,
              "pareto_front": pareto_front(pareto_input),
              "abstention_gates": {run["name"]: abstention_gate(run["evaluation"]["summary"]) for run in runs}}
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n")
    args.output_md.write_text(markdown_report(report), encoding="utf-8")
    print(json.dumps({"runs": len(runs), "best_baseline": best["name"] if best else None,
                      "output_json": args.output_json.name, "output_md": args.output_md.name}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
