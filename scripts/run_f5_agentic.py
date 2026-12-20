#!/usr/bin/env python3
"""F5 two-tool agentic crop runner: preview_cut -> commit_cut/abstain."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Sequence

import fitz
from PIL import Image, ImageDraw

from benchmark_common import (SEED, append_jsonl, base_record, find_source_pdf, load_resume_keys,
                              normalized_box, prediction_key, read_jsonl, stratified_subset)
from run_f4_vlm import (DEFAULT_MODELS, ModelRequest, ModelSpec, extract_json_object, png_data_url,
                        render_ruler, request_chat, resolve_provider, resolve_served_local_model, usage_cost)

AGENT_PROMPT = """You are a conservative PDF crop agent. Class: {class_name}; target pages: {target_pages}.
Use normalized coordinates on the attached percent-ruled source sheet. You have exactly two tools:
1) {{"action":"preview_cut","box":[x0,y0,x1,y1],"rotation":0|90|180|270}} renders a proposed crop with 10% context and a red boundary.
2) {{"action":"commit_cut","targets":[{{"target_page":integer,"box":[x0,y0,x1,y1],"cut_rotation":0|90|180|270,"rotation":0|90|180|270}}]}} accepts final geometry.
You may use preview_cut at most twice. Inspect boundaries, then commit all targets. Instead of guessing, return {{"action":"abstain","reason":"..."}}; repeated invalid/excess previews lead to quarantine. Return ONLY JSON."""


@dataclass
class AgentState:
    corrections: int = 0
    previews: list[dict[str, Any]] = field(default_factory=list)
    terminal: str | None = None


def apply_agent_action(state: AgentState, action: dict[str, Any]) -> tuple[str, AgentState]:
    """Pure state machine, shared by live runner and tests."""
    name = action.get("action")
    if name == "preview_cut":
        if state.corrections >= 2:
            state.terminal = "quarantine"
            return "quarantine", state
        preview = {"box": normalized_box(action["box"]), "rotation": int(action.get("rotation", 0)) % 360}
        state.previews.append(preview)
        state.corrections += 1
        return "preview_cut", state
    if name == "commit_cut":
        if not action.get("targets"):
            raise ValueError("commit_cut requires targets")
        state.terminal = "commit"
        return "commit", state
    if name == "abstain":
        state.terminal = "abstain"
        return "abstain", state
    if name == "quarantine":
        state.terminal = "quarantine"
        return "quarantine", state
    raise ValueError(f"Unknown agent action: {name!r}")


def response_action(response: dict[str, Any]) -> dict[str, Any]:
    calls = response.get("tool_calls") or []
    if calls:
        function = calls[0].get("function", {})
        arguments = function.get("arguments", {})
        value = json.loads(arguments) if isinstance(arguments, str) else arguments
        value.setdefault("action", function.get("name"))
        return value
    return extract_json_object(response.get("content", ""))


def render_preview(page: fitz.Page, box: Sequence[float], rotation: int = 0, dpi: int = 150) -> Image.Image:
    """Render proposed box with exactly 10% context on each side and red boundary."""
    pixmap = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    source = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples).convert("RGB")
    x0, y0, x1, y1 = normalized_box(box)
    width, height = x1 - x0, y1 - y0
    expanded = [max(0, x0 - width * 0.1), max(0, y0 - height * 0.1),
                min(1, x1 + width * 0.1), min(1, y1 + height * 0.1)]
    pixels = [round(expanded[0] * source.width), round(expanded[1] * source.height),
              round(expanded[2] * source.width), round(expanded[3] * source.height)]
    image = source.crop(tuple(pixels))
    draw = ImageDraw.Draw(image)
    boundary = [round((x0 - expanded[0]) * source.width), round((y0 - expanded[1]) * source.height),
                round((x1 - expanded[0]) * source.width), round((y1 - expanded[1]) * source.height)]
    draw.rectangle(boundary, outline=(255, 0, 0), width=max(2, image.width // 300))
    if rotation:
        image = image.rotate(-rotation, expand=True)
    return image


def normalize_commit(action: dict[str, Any]) -> list[dict[str, Any]]:
    targets = []
    for target in action["targets"]:
        rotation, cut_rotation = int(target.get("rotation", 0)) % 360, int(target.get("cut_rotation", 0)) % 360
        if rotation not in (0, 90, 180, 270) or cut_rotation not in (0, 90, 180, 270):
            raise ValueError("Rotation must be a multiple of 90 degrees")
        targets.append({"target_page": int(target["target_page"]), "box": normalized_box(target["box"]),
                        "rotation": rotation, "cut_rotation": cut_rotation, "abstain": False})
    return targets


def run_agent(row: dict[str, Any], page: fitz.Page, request: ModelRequest,
              preview_dir: Path | None = None) -> dict[str, Any]:
    prompt = AGENT_PROMPT.format(class_name=row["class"],
                                 target_pages=[int(t["target_page"]) for t in row["targets"]])
    messages = [{"role": "user", "content": [{"type": "text", "text": prompt},
                 {"type": "image_url", "image_url": {"url": png_data_url(render_ruler(page))}}]}]
    state = AgentState()
    total_latency, total_cost, usage_rows, trace = 0.0, 0.0, [], []
    predictions, abstained, quarantined, reason = [], False, False, ""
    while state.terminal is None:
        response = request_chat(request, messages)
        total_latency += response["latency_seconds"]
        cost, usage = usage_cost(response, request)
        total_cost += cost
        usage_rows.append(usage)
        try:
            action = response_action(response)
            outcome, state = apply_agent_action(state, action)
            trace.append({"action": outcome, "round": state.corrections})
            if outcome == "preview_cut":
                preview = render_preview(page, state.previews[-1]["box"], state.previews[-1]["rotation"])
                if preview_dir:
                    preview_dir.mkdir(parents=True, exist_ok=True)
                    preview.save(preview_dir / f"{row['work_id']}_p{int(row['source_page']):04d}_r{state.corrections}.png")
                messages.append({"role": "assistant", "content": json.dumps(action)})
                messages.append({"role": "user", "content": [
                    {"type": "text", "text": "preview_cut result: red boundary, 10% context. Commit, preview once more, or abstain."},
                    {"type": "image_url", "image_url": {"url": png_data_url(preview)}}]})
            elif outcome == "commit":
                predictions = normalize_commit(action)
            elif outcome == "abstain":
                abstained, reason = True, str(action.get("reason", "agent abstained"))[:500]
            elif outcome == "quarantine":
                quarantined, abstained, reason = True, True, "more than two correction rounds"
        except Exception as exc:
            state.corrections += 1
            trace.append({"action": "invalid_response", "round": state.corrections, "error": str(exc)[:200]})
            if state.corrections > 2:
                state.terminal, quarantined, abstained = "quarantine", True, True
                reason = "invalid responses exceeded correction budget"
            else:
                messages.append({"role": "user", "content": "Invalid action. Return one valid JSON tool action now."})
    record = base_record(row, "F5", "two_tool_agent", total_latency, request.spec.model, request.thinking)
    record.update({"provider": request.spec.provider, "predictions": predictions, "abstained": abstained,
                   "quarantined": quarantined, "abstain_reason": reason,
                   "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "cost_usd": round(total_cost, 10),
                   "usage": {"requests": usage_rows}, "tool_trace": trace, "correction_rounds": state.corrections})
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="qwen4-local")
    parser.add_argument("--provider")
    parser.add_argument("--endpoint")
    parser.add_argument("--api-key-env")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--thinking", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--max-per-work", type=int)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--input-cost-per-million", type=float, default=0.0)
    parser.add_argument("--output-cost-per-million", type=float, default=0.0)
    parser.add_argument("--preview-dir", type=Path)
    args = parser.parse_args(argv)
    provider = args.provider or ("local" if args.model == "qwen4-local" else
                                 (DEFAULT_MODELS.get(args.model, ("", ""))[0]))
    if not provider:
        raise ValueError("Use --provider with an exact model ID")
    api_key = os.environ.get(args.api_key_env, "") if args.api_key_env else None
    spec = (resolve_provider(provider, args.model, args.endpoint, api_key, args.config)
            if args.provider else resolve_provider(args.model, "", args.endpoint, api_key, args.config))
    spec = resolve_served_local_model(spec)
    request = ModelRequest(spec, args.thinking, args.timeout, args.max_tokens,
                           args.input_cost_per_million, args.output_cost_per_million)
    rows = stratified_subset(read_jsonl(args.ground_truth), args.max_per_work)
    if args.limit is not None:
        rows = rows[:args.limit]
    done = load_resume_keys(args.output)
    documents: dict[str, fitz.Document] = {}
    written = skipped = failures = 0
    started = time.perf_counter()
    try:
        for row in rows:
            prompt = AGENT_PROMPT.format(class_name=row["class"],
                                         target_pages=[int(t["target_page"]) for t in row["targets"]])
            probe = {"work_id": row["work_id"], "source_page": row["source_page"], "model": spec.model,
                     "thinking": args.thinking, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
            if prediction_key(probe) in done:
                skipped += 1
                continue
            try:
                if row["work_id"] not in documents:
                    documents[row["work_id"]] = fitz.open(find_source_pdf(
                        args.corpus_dir, row["work_id"], row["quell_pdf_sha256"]))
                record = run_agent(row, documents[row["work_id"]][int(row["source_page"]) - 1],
                                   request, args.preview_dir)
                written += int(append_jsonl(args.output, record))
                done.add(prediction_key(record))
                print("F5 " + json.dumps({"work_id": row["work_id"], "page": row["source_page"],
                      "latency": record["latency_seconds"], "targets": len(record["predictions"]),
                      "abstained": record["abstained"], "quarantined": record["quarantined"],
                      "corrections": record["correction_rounds"]}), flush=True)
            except Exception as exc:
                failures += 1
                record = base_record(row, "F5", "two_tool_agent", 0, spec.model, args.thinking)
                record.update({"provider": spec.provider, "predictions": [], "error": str(exc)[:700],
                               "prompt_sha256": probe["prompt_sha256"], "abstained": True,
                               "quarantined": True, "abstain_reason": "runner_failure"})
                append_jsonl(args.output, record)
                done.add(prediction_key(record))
                print("F5_ERROR " + json.dumps({"work_id": row["work_id"], "page": row["source_page"],
                      "error": str(exc)[:300]}), flush=True)
    finally:
        for document in documents.values():
            document.close()
    summary = {"seed": SEED, "provider": spec.provider, "model": spec.model, "selected_rows": len(rows),
               "written": written, "skipped": skipped, "failures": failures,
               "wall_seconds": round(time.perf_counter() - started, 6)}
    args.output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print("F5_SUMMARY " + json.dumps(summary, sort_keys=True), flush=True)
    return 1 if failures and not written else 0


if __name__ == "__main__":
    raise SystemExit(main())
