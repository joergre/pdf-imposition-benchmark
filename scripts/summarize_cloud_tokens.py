#!/usr/bin/env python3
"""Sum prompt/completion tokens and cost of cloud VLM runs, honestly.

A run that reports no usage or a zero cost is reported as such instead of being
silently treated as free: every aggregate carries the row counts that produced
it, and missing usage is counted separately from reported zeros.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Sequence

from benchmark_common import read_jsonl, sha256_file, utc_timestamp

TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens")


def parse_runs(specifications: Sequence[str]) -> list[tuple[str, Path]]:
    """Parse repeatable ``NAME=JSONL`` arguments without accepting empty parts."""
    runs = []
    for specification in specifications:
        name, separator, path = specification.partition("=")
        if not separator or not name.strip() or not path.strip():
            raise ValueError("--run requires NAME=JSONL")
        runs.append((name.strip(), Path(path.strip())))
    return runs


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def summarize_run(name: str, path: Path) -> dict[str, Any]:
    """Aggregate one JSONL run without inventing absent usage."""
    rows = read_jsonl(path)
    totals = {field: 0.0 for field in TOKEN_FIELDS}
    reported = {field: 0 for field in TOKEN_FIELDS}
    rows_with_usage = rows_without_usage = rows_with_nonzero_tokens = 0
    cost_total = 0.0
    rows_with_cost = rows_with_nonzero_cost = 0
    provider_estimated_rows = 0
    models: dict[str, int] = {}
    providers: dict[str, int] = {}
    input_rates: dict[str, int] = {}
    output_rates: dict[str, int] = {}
    for row in rows:
        usage = row.get("usage")
        if isinstance(usage, dict) and usage:
            rows_with_usage += 1
        else:
            rows_without_usage += 1
            usage = {}
        row_tokens = 0.0
        for field in TOKEN_FIELDS:
            value = _number(usage.get(field))
            if value is None:
                continue
            totals[field] += value
            reported[field] += 1
            row_tokens += value
        rows_with_nonzero_tokens += int(row_tokens > 0)
        if _number(usage.get("provider_estimated_cost")) is not None:
            provider_estimated_rows += 1
        cost = _number(row.get("cost_usd"))
        if cost is not None:
            rows_with_cost += 1
            cost_total += cost
            rows_with_nonzero_cost += int(cost != 0.0)
        model = str(row.get("model") or "unknown")
        models[model] = models.get(model, 0) + 1
        provider = str(row.get("provider") or "unknown")
        providers[provider] = providers.get(provider, 0) + 1
        input_rate = _number(usage.get("input_cost_per_million"))
        output_rate = _number(usage.get("output_cost_per_million"))
        key_in = "missing" if input_rate is None else f"{input_rate:g}"
        key_out = "missing" if output_rate is None else f"{output_rate:g}"
        input_rates[key_in] = input_rates.get(key_in, 0) + 1
        output_rates[key_out] = output_rates.get(key_out, 0) + 1
    return {
        "name": name, "file": path.name, "sha256": sha256_file(path), "sheets": len(rows),
        "rows_with_usage": rows_with_usage, "rows_without_usage": rows_without_usage,
        "prompt_tokens": totals["prompt_tokens"], "completion_tokens": totals["completion_tokens"],
        "total_tokens": totals["total_tokens"],
        "prompt_tokens_reported_rows": reported["prompt_tokens"],
        "completion_tokens_reported_rows": reported["completion_tokens"],
        "total_tokens_reported_rows": reported["total_tokens"],
        "rows_with_nonzero_tokens": rows_with_nonzero_tokens,
        "rows_with_zero_or_missing_tokens": len(rows) - rows_with_nonzero_tokens,
        "cost_usd": round(cost_total, 10), "rows_with_cost": rows_with_cost,
        "rows_with_nonzero_cost": rows_with_nonzero_cost,
        "cost_usd_all_zero": rows_with_cost > 0 and rows_with_nonzero_cost == 0,
        "provider_estimated_cost_rows": provider_estimated_rows,
        "models": dict(sorted(models.items())), "providers": dict(sorted(providers.items())),
        "input_cost_per_million": dict(sorted(input_rates.items())),
        "output_cost_per_million": dict(sorted(output_rates.items())),
    }


def _token_cell(value: float, reported_rows: int, sheets: int) -> str:
    if reported_rows == 0:
        return "nicht berichtet (0 Zeilen)"
    suffix = "" if reported_rows == sheets else f" (aus {reported_rows}/{sheets} Zeilen)"
    return f"{value:.0f}{suffix}"


def markdown_report(report: dict[str, Any]) -> str:
    """Render the token and cost summary as Markdown."""
    lines = ["# Cloud-Tokens und Kosten", "", f"Erzeugt: `{report['created_utc']}`.", "",
             "Summiert werden ausschließlich die in den JSONL-Zeilen protokollierten Werte. "
             "Fehlende `usage`-Blöcke und `cost_usd = 0` werden ausgewiesen, nicht als "
             "gemessener Verbrauch interpretiert.", "",
             "| Run | Datei | Bögen | Zeilen mit usage | Prompt-Tokens | Completion-Tokens | "
             "Total-Tokens | Zeilen mit Tokens > 0 | cost_usd | Zeilen mit cost_usd ≠ 0 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for run in report["runs"]:
        lines.append(
            f"| {run['name']} | `{run['file']}` | {run['sheets']} | {run['rows_with_usage']} | "
            f"{_token_cell(run['prompt_tokens'], run['prompt_tokens_reported_rows'], run['sheets'])} | "
            f"{_token_cell(run['completion_tokens'], run['completion_tokens_reported_rows'], run['sheets'])} | "
            f"{_token_cell(run['total_tokens'], run['total_tokens_reported_rows'], run['sheets'])} | "
            f"{run['rows_with_nonzero_tokens']} | {run['cost_usd']:.6f} | "
            f"{run['rows_with_nonzero_cost']} |")
    lines.append("")
    for run in report["runs"]:
        lines.extend([
            f"## {run['name']}", "",
            f"- Modelle: `{json.dumps(run['models'], ensure_ascii=False, sort_keys=True)}`; "
            f"Provider: `{json.dumps(run['providers'], ensure_ascii=False, sort_keys=True)}`",
            f"- Zeilen ohne `usage`: **{run['rows_without_usage']}**; Zeilen mit "
            f"`provider_estimated_cost`: **{run['provider_estimated_cost_rows']}**",
            f"- `input_cost_per_million`: `{json.dumps(run['input_cost_per_million'], sort_keys=True)}`; "
            f"`output_cost_per_million`: `{json.dumps(run['output_cost_per_million'], sort_keys=True)}`",
            f"- `cost_usd` komplett 0: **{run['cost_usd_all_zero']}**",
            f"- SHA-256: `{run['sha256']}`", "",
        ])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True, metavar="NAME=JSONL")
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    args = parser.parse_args(argv)

    runs = [summarize_run(name, path) for name, path in parse_runs(args.run)]
    report = {"created_utc": utc_timestamp(), "runs": runs,
              "totals": {"prompt_tokens": sum(run["prompt_tokens"] for run in runs),
                         "completion_tokens": sum(run["completion_tokens"] for run in runs),
                         "total_tokens": sum(run["total_tokens"] for run in runs),
                         "cost_usd": round(sum(run["cost_usd"] for run in runs), 10),
                         "sheets": sum(run["sheets"] for run in runs)}}
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True,
                                           allow_nan=False) + "\n", encoding="utf-8")
    args.output_md.write_text(markdown_report(report), encoding="utf-8")
    print(json.dumps({"runs": [{key: run[key] for key in
                                ("name", "sheets", "prompt_tokens", "completion_tokens",
                                 "total_tokens", "cost_usd", "rows_with_nonzero_tokens")} for run in runs],
                      "totals": report["totals"]}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
