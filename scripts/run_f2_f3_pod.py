#!/usr/bin/env python3
"""Execute pinned F2/F3 candidate adapters on an ephemeral GPU pod.

The runner deliberately has no GPU dependencies itself. Each installed candidate
adapter is invoked without a shell and must emit one JSON document per source
sheet. This keeps checkpoint, coordinate and cost handling identical across tools.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import time
from typing import Any, Sequence

from benchmark_common import (SEED, append_jsonl, base_record, find_source_pdf, normalized_box,
                              read_jsonl, stratified_subset)

CANDIDATES = {
    "doclayout-yolo": {
        "family": "F2", "package": "doclayout-yolo", "version": "0.0.4",
        "model": "juliozhao/DocLayout-YOLO-DocStructBench",
        "revision": "8c3299a30b8ff29a1503c4431b035b93220f7b11",
        "checkpoint": "doclayout_yolo_docstructbench_imgsz1024.pt",
        "checkpoint_sha256": "9a2ee0220fe3d9ad31b47e1d9f1282f46959a54e4618fce9cffcc9715b8286e2",
    },
    "marker-surya": {"family": "F3a", "package": "marker-pdf", "version": "2.2.1",
                     "model": "surya", "checkpoint": "650M VLM", "revision": None,
                     "additional_pins": {"surya-ocr": "2.5", "layout_detector": "20M rf-detr"}},
    "docling": {"family": "F3a", "package": "docling", "version": None,
                "model": "Granite Docling V2", "checkpoint": "500M or 2.2B selected by adapter", "revision": None},
    "mineru": {"family": "F3a", "package": "mineru", "version": "2.5",
               "model": "MinerU2.5-Pro", "checkpoint": "1.2B", "revision": None},
    "paddleocr-vl": {"family": "F3b", "package": "paddleocr", "version": "1.8",
                     "model": "PaddleOCR-VL", "checkpoint": "box-producing adapter required", "revision": None},
}


def normalize_prediction_document(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize adapter pixel boxes using its explicit source width/height."""
    width, height = float(document["width"]), float(document["height"])
    if width <= 0 or height <= 0:
        raise ValueError("Adapter width/height must be positive")
    normalized = []
    for index, page in enumerate(document.get("pages") or document.get("targets") or []):
        if page.get("normalized") or document.get("coordinate_system") == "normalized":
            box = page.get("box", page.get("bbox"))
        else:
            x0, y0, x1, y1 = page.get("box", page.get("bbox"))
            box = [x0 / width, y0 / height, x1 / width, y1 / height]
        normalized.append({"target_page": int(page.get("target_page", index + 1)), "box": normalized_box(box),
                           "cut_rotation": int(page.get("cut_rotation", 0)) % 360,
                           "rotation": int(page.get("rotation", 0)) % 360, "abstain": False})
    if not normalized:
        raise ValueError("Adapter returned no sub-page boxes")
    return normalized


def parse_revision_overrides(values: Sequence[str]) -> dict[str, str]:
    result = {}
    for value in values:
        name, separator, revision = value.partition("=")
        if not separator or name not in CANDIDATES or len(revision) < 7:
            raise ValueError("Revisions require candidate=immutable-revision")
        result[name] = revision
    return result


def parse_package_versions(values: Sequence[str]) -> dict[str, str]:
    result = {}
    for value in values:
        name, separator, version = value.partition("=")
        if not separator or name not in CANDIDATES or not version or version.lower() == "latest":
            raise ValueError("Package versions require candidate=exact-version; latest is forbidden")
        result[name] = version
    return result


def pod_plan(names: Sequence[str], output_mode: str = "jsonl-output",
             revisions: dict[str, str] | None = None,
             package_versions: dict[str, str] | None = None) -> dict[str, Any]:
    revisions = revisions or {}
    package_versions = package_versions or {}
    candidates = []
    for name in names:
        if name not in CANDIDATES:
            raise ValueError(f"Unknown candidate {name!r}")
        pin = dict(CANDIDATES[name])
        pin["revision"] = revisions.get(name, pin["revision"])
        pin["version"] = package_versions.get(name, pin["version"])
        candidates.append({"name": name, **pin, "immutable_revision_supplied": bool(pin["revision"]),
                           "immutable_version_supplied": bool(pin["version"])})
    return {"mode": "plan", "seed": SEED, "output_mode": output_mode, "candidates": candidates,
            "requirements": ["ephemeral GPU pod", "adapter JSON includes width/height and page boxes",
                             "no moving latest checkpoint", "no CropBox result from text-only output"]}


def execute_adapter(command_template: str, source_pdf: Path, output_json: Path,
                    timeout: float, source_page: int | None = None) -> dict[str, Any]:
    """Run a pinned external adapter with placeholder expansion and no shell."""
    command = [part.format(pdf=str(source_pdf), output=str(output_json), page=source_page)
               for part in shlex.split(command_template)]
    if not command:
        raise ValueError("Empty adapter command")
    proc = subprocess.run(command, check=False, timeout=timeout, capture_output=True, text=True)
    if proc.returncode:
        raise RuntimeError(f"Adapter exited {proc.returncode}: {proc.stderr[-500:]}")
    if output_json.is_file():
        return json.loads(output_json.read_text(encoding="utf-8"))
    return json.loads(proc.stdout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path)
    parser.add_argument("--corpus-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--candidate", action="append", choices=sorted(CANDIDATES), required=True)
    parser.add_argument("--command", action="append",
                        help="candidate=adapter {pdf} {page} {output}; required with --execute")
    parser.add_argument("--revision", action="append", default=[], help="candidate=immutable-revision")
    parser.add_argument("--package-version", action="append", default=[], help="candidate=exact-package-version")
    parser.add_argument("--execute", action="store_true", help="actually invoke adapters; default is plan only")
    parser.add_argument("--resume", action="store_true",
                        help="skip output entries already present for (work_id, source_page, model)")
    parser.add_argument("--max-per-work", type=int)
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--pod-cost-per-hour", type=float, default=0.0)
    args = parser.parse_args(argv)
    revisions = parse_revision_overrides(args.revision)
    package_versions = parse_package_versions(args.package_version)
    plan = pod_plan(args.candidate, revisions=revisions, package_versions=package_versions)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "pod_plan.json").write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")
    if not args.execute:
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 0
    if not args.ground_truth or not args.corpus_dir:
        parser.error("--execute requires --ground-truth and --corpus-dir")
    commands = {}
    for value in args.command or []:
        name, separator, command = value.partition("=")
        if separator:
            commands[name] = command
    rows = stratified_subset(read_jsonl(args.ground_truth), args.max_per_work)
    for candidate in args.candidate:
        pin = dict(CANDIDATES[candidate])
        pin["revision"] = revisions.get(candidate, pin["revision"])
        pin["version"] = package_versions.get(candidate, pin["version"])
        if not pin["version"]:
            raise ValueError(f"{candidate}: supply --package-version {candidate}=<exact-version>")
        if not pin["revision"]:
            raise ValueError(f"{candidate}: supply --revision {candidate}=<immutable-revision>; latest is forbidden")
        if candidate not in commands:
            raise ValueError(f"{candidate}: supply --command for the installed pinned adapter")
        output = args.output_dir / f"{candidate}.jsonl"
        done = ({(row.get("work_id"), int(row["source_page"]), row.get("model"))
                 for row in read_jsonl(output) if row.get("source_page") is not None}
                if args.resume else set())
        documents = {}
        for row in rows:
            key = (row["work_id"], int(row["source_page"]), pin["model"])
            if key in done:
                print("POD_SKIPPED " + json.dumps({"candidate": candidate, "work_id": row["work_id"],
                      "source_page": row["source_page"], "status": "resumed"}), flush=True)
                continue
            started = time.perf_counter()
            try:
                pdf = find_source_pdf(args.corpus_dir, row["work_id"], row["quell_pdf_sha256"])
                adapter_output = args.output_dir / "adapter" / candidate / f"{row['work_id']}_{row['source_page']}.json"
                adapter_output.parent.mkdir(parents=True, exist_ok=True)
                document = execute_adapter(commands[candidate], pdf, adapter_output, args.timeout,
                                           source_page=int(row["source_page"]))
                predictions = normalize_prediction_document(document)
                elapsed = time.perf_counter() - started
                record = base_record(row, pin["family"], candidate, elapsed, pin["model"])
                record.update({"predictions": predictions, "candidate": candidate, "package": pin["package"],
                               "package_version": pin["version"], "model_revision": pin["revision"],
                               "checkpoint": pin["checkpoint"], "cost_usd": elapsed / 3600 * args.pod_cost_per_hour,
                               "pod_cost_per_hour": args.pod_cost_per_hour})
                append_jsonl(output, record, ("work_id", "source_page", "model"))
                done.add(key)
                print("POD " + json.dumps({"candidate": candidate, "work_id": row["work_id"],
                      "source_page": row["source_page"], "latency_seconds": round(elapsed, 6),
                      "targets": len(predictions)}), flush=True)
            except Exception as exc:
                record = base_record(row, pin["family"], candidate, time.perf_counter() - started, pin["model"])
                record.update({"predictions": [], "candidate": candidate, "error": str(exc)[:700],
                               "abstained": True, "quarantined": True})
                append_jsonl(output, record, ("work_id", "source_page", "model"))
                done.add(key)
                print("POD_ERROR " + json.dumps({"candidate": candidate, "error": str(exc)[:300]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
