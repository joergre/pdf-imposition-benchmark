#!/usr/bin/env python3
"""F4 vision-language runner with local, Hermes-cloud and DeepInfra support."""
from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
import io
import json
import hashlib
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.request

import fitz
from PIL import Image, ImageDraw, ImageFont

from benchmark_common import (SEED, append_jsonl, base_record, canonical_json, find_source_pdf,
                              load_resume_keys, normalized_box, percentile, read_jsonl,
                              sha256_file, stratified_subset, utc_timestamp)

DEFAULT_MODELS = {
    "qwen4-local": ("local", "Qwen4-35B-A3B"),
    "grok-4.7": ("xai-oauth", "grok-4.7"),
    "MiniMax-M4": ("minimax-oauth", "MiniMax-M4"),
    "z-ai/glm-5.4": ("z-ai", "z-ai/glm-5.4"),
    "google/gemini-4-hydrogen": ("google", "google/gemini-4-hydrogen"),
}
PROMPT = """Inspect this scanned source sheet. The gray rulers on all four edges are percentages of the original sheet.
Return ONLY one JSON object with schema:
{{"targets":[{{"target_page":integer,"box":[x0,y0,x1,y1],"cut_rotation":0|90|180|270,"rotation":0|90|180|270}}],"abstain":boolean,"reason":string}}
Coordinates are normalized 0..1, include the complete readable page with minimal surrounding gutter, and preserve target_page order.
Class: {class_name}. Expected target pages: {target_pages}. For 2->1 (90°), cut_rotation is normally 270 and rotation 90.
Do not transcribe the work. If geometry cannot be estimated reliably, set abstain=true and targets=[]."""
PARTITION_PROMPT = """Inspect this scanned source sheet. The gray rulers on all four edges are percentages of the original sheet.
Return ONLY one JSON object with schema:
{{"targets":[{{"target_page":integer,"box":[x0,y0,x1,y1],"cut_rotation":0|90|180|270,"rotation":0|90|180|270}}],"abstain":boolean,"reason":string}}
Return physical sheet partitions, not margin-trimmed text blocks. Do NOT trim white margins to the narrow text block.
Every box is normalized 0..1 on the physical source sheet and extends to the applicable sheet edges and fold lines:
- 1->1: exactly [0.0,0.0,1.0,1.0].
- 2->1: split at the fold; each box spans the full sheet height or width and extends from 0 to 1 on the uncut axis.
- 4->1: use the four physical sheet quadrants, including all white page margins up to the outer sheet edges and fold lines.
Preserve target_page order. Class: {class_name}. Expected target pages: {target_pages}.
For 2->1 (90°), cut_rotation is normally 270 and rotation 90.
Do not transcribe the work. If geometry cannot be estimated reliably, set abstain=true and targets=[]."""
DEFAULT_INPUT_COST = 0.0
DEFAULT_OUTPUT_COST = 0.0


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str
    endpoint: str
    api_key: str


@dataclass(frozen=True)
class ModelRequest:
    spec: ModelSpec
    thinking: bool
    timeout: float = 300.0
    max_tokens: int = 2048
    input_cost_per_million: float = DEFAULT_INPUT_COST
    output_cost_per_million: float = DEFAULT_OUTPUT_COST


def _hermes_provider(provider: str, model: str, config_path: Path | None) -> ModelSpec:
    try:
        import preflight_capabilities as preflight
        auth, env, config = preflight.load_hermes()
        if config_path is not None:
            import yaml
            loaded = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            config = loaded if isinstance(loaded, dict) else {}
    except Exception as exc:
        raise RuntimeError(f"Cannot load Hermes provider {provider!r}: {exc}") from exc
    providers = config.get("providers", {})
    configured = providers.get(provider, {}) if isinstance(providers, dict) else {}
    if not isinstance(configured, dict):
        configured = {}
    auth_providers = auth.get("providers", {})
    auth_configured = auth_providers.get(provider, {}) if isinstance(auth_providers, dict) else {}
    if not isinstance(auth_configured, dict):
        auth_configured = {}
    entries = auth.get("credential_pool", {}).get(provider, [])
    entry = entries[0] if entries else {}
    if provider == "nous":
        entry = next((item for item in entries if item.get("agent_key")), auth_configured or entry)
    endpoint = ""
    api_key = ""
    if provider in {"xai-oauth", "minimax-oauth", "nous", "google-ai-ultra"}:
        api_key = str(entry.get("access_token") or entry.get("agent_key") or
                      auth_configured.get("access_token") or auth_configured.get("agent_key") or "")
        if provider == "nous":
            api_key = str(entry.get("agent_key") or api_key)
        endpoint = str(entry.get("base_url") or entry.get("inference_base_url") or
                       auth_configured.get("inference_base_url") or auth_configured.get("base_url") or "")
        if provider == "google-ai-ultra":
            endpoint = "https://generativelanguage.googleapis.com/v1beta/interactions:createPerUserQuota"
    endpoint = endpoint or str(configured.get("api", ""))
    api_key = api_key or preflight.resolve_secret(str(configured.get("api_key", "")), env)
    selected_model = model or str(configured.get("default_model") or
                                  auth_configured.get("default_model") or "")
    if not endpoint and not api_key and not configured and not entry and not auth_configured:
        raise RuntimeError(f"Hermes provider {provider!r} is not configured")
    if not endpoint or not api_key or not selected_model:
        raise RuntimeError(f"Incomplete Hermes provider configuration for {provider!r}")
    return ModelSpec(provider, selected_model, endpoint.rstrip("/"), api_key)


def resolve_provider(provider: str, model: str = "", endpoint: str | None = None,
                     api_key: str | None = None, config_path: Path | None = None) -> ModelSpec:
    """Resolve exact IDs; DeepInfra never silently substitutes another model."""
    if provider in DEFAULT_MODELS and not model:
        provider, model = DEFAULT_MODELS[provider]
    if provider == "deepinfra":
        if not model or "/" not in model:
            raise ValueError("DeepInfra requires an exact owner/model ID")
        return ModelSpec(provider, model, endpoint or "https://api.deepinfra.com/v1/openai",
                         api_key or os.environ.get("DEEPINFRA_API_KEY", ""))
    if provider == "local":
        return ModelSpec(provider, model or "Qwen4-35B-A3B", endpoint or "http://127.0.0.1:8082/v1",
                         api_key if api_key is not None else os.environ.get("LLAMA_API_KEY", ""))
    return _hermes_provider(provider, model, config_path)


def resolve_served_local_model(spec: ModelSpec, timeout: float = 15.0) -> ModelSpec:
    """Resolve llama.cpp's accepted ID while retaining the public CLI alias."""
    if spec.provider != "local" or spec.model != "Qwen4-35B-A3B":
        return spec
    request = urllib.request.Request(spec.endpoint.rstrip("/") + "/models",
                                     headers={"Authorization": "Bearer " + spec.api_key})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        ids = [str(item["id"]) for item in data.get("data", []) if item.get("id")]
        if len(ids) == 1:
            return ModelSpec(spec.provider, ids[0], spec.endpoint, spec.api_key)
    except Exception:
        pass
    return spec


def render_ruler(page: fitz.Page, dpi: int = 150, margin: int = 100) -> Image.Image:
    """Render grayscale with 0–100% rulers and 5%/10% ticks on every edge."""
    pixmap = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    source = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
    image = Image.new("L", (source.width + 2 * margin, source.height + 2 * margin), 255)
    image.paste(source, (margin, margin))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    draw.rectangle((margin - 1, margin - 1, margin + source.width, margin + source.height), outline=0, width=1)
    for percent in range(0, 101, 5):
        major = percent % 10 == 0
        tick = 18 if major else 10
        x = margin + round(source.width * percent / 100)
        y = margin + round(source.height * percent / 100)
        draw.line((x, margin - tick, x, margin), fill=0, width=1)
        draw.line((x, margin + source.height, x, margin + source.height + tick), fill=0, width=1)
        draw.line((margin - tick, y, margin, y), fill=0, width=1)
        draw.line((margin + source.width, y, margin + source.width + tick, y), fill=0, width=1)
        if major:
            label = f"{percent}%"
            draw.text((min(max(1, x - 12), image.width - 35), margin - 35), label, fill=0, font=font)
            draw.text((min(max(1, x - 12), image.width - 35), margin + source.height + 22), label, fill=0, font=font)
            draw.text((margin - 55, min(max(1, y - 6), image.height - 14)), label, fill=0, font=font)
            draw.text((margin + source.width + 22, min(max(1, y - 6), image.height - 14)), label, fill=0, font=font)
    return image


def png_data_url(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def extract_json_object(text: str) -> dict[str, Any]:
    """Extract the first balanced JSON object, tolerating Markdown fences."""
    cleaned = re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE).strip()
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", cleaned):
        try:
            value, _end = decoder.raw_decode(cleaned[match.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("Model response contains no valid JSON object")


def parse_f4_response(text: str) -> dict[str, Any]:
    value = extract_json_object(text)
    if value.get("abstain"):
        return {"targets": [], "abstain": True, "reason": str(value.get("reason", "model abstained"))[:500]}
    predictions = []
    for target in value.get("targets", []):
        rotation = int(target.get("rotation", 0)) % 360
        cut_rotation = int(target.get("cut_rotation", 0)) % 360
        if rotation not in (0, 90, 180, 270) or cut_rotation not in (0, 90, 180, 270):
            raise ValueError("Rotation must be a multiple of 90 degrees")
        predictions.append({"target_page": int(target["target_page"]), "box": normalized_box(target["box"]),
                            "rotation": rotation, "cut_rotation": cut_rotation, "abstain": False})
    if not predictions:
        raise ValueError("Model returned neither targets nor abstain")
    return {"targets": predictions, "abstain": False, "reason": ""}


def _image_data(part: dict[str, Any]) -> tuple[str, str]:
    url = str((part.get("image_url") or {}).get("url") or "")
    match = re.fullmatch(r"data:([^;]+);base64,(.+)", url, flags=re.DOTALL)
    if not match:
        raise ValueError("OAuth vision requests require base64 data-image URLs")
    return match.group(1), match.group(2)


def _oauth_messages(messages: list[dict[str, Any]], dialect: str) -> list[dict[str, Any]]:
    converted = []
    for message in messages:
        content = message.get("content") or ""
        parts = [{"type": "text", "text": content}] if isinstance(content, str) else content
        output = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                output.append({"type": "text", "text": str(part.get("text") or "")})
            elif part.get("type") == "image_url":
                media_type, data = _image_data(part)
                if dialect == "anthropic":
                    output.append({"type": "image", "source": {"type": "base64",
                                   "media_type": media_type, "data": data}})
                else:
                    output.append({"type": "image", "mime_type": media_type, "data": data})
        if dialect == "anthropic":
            converted.append({"role": message.get("role", "user"), "content": output})
        else:
            converted.append({"type": "user_input" if message.get("role", "user") == "user" else "model_output",
                              "content": output})
    return converted


def request_chat(request: ModelRequest, messages: list[dict[str, Any]],
                 transport: Callable[..., tuple[int, dict[str, Any], float]] | None = None) -> dict[str, Any]:
    provider = request.spec.provider
    payload: dict[str, Any] = {"model": request.spec.model, "messages": messages, "seed": SEED,
                               "temperature": 0, "max_tokens": request.max_tokens}
    endpoint = request.spec.endpoint.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if request.spec.api_key:
        headers["Authorization"] = "Bearer " + request.spec.api_key
    if provider == "local":
        payload["chat_template_kwargs"] = {"enable_thinking": request.thinking}
    elif provider == "xai-oauth":
        headers.update({"X-XAI-Token-Auth": "xai-grok-cli",
                        "x-authenticateresponse": "authenticate-response",
                        "x-grok-client-mode": "headless", "x-grok-client-version": "1.0.67",
                        "x-grok-client-identifier": "grok-shell"})
    elif provider == "minimax-oauth":
        payload = {"model": request.spec.model, "max_tokens": request.max_tokens,
                   "messages": _oauth_messages(messages, "anthropic")}
        endpoint = request.spec.endpoint.rstrip("/") + "/v1/messages"
        headers.update({"x-api-key": request.spec.api_key, "anthropic-version": "2023-06-01"})
    elif provider == "google-ai-ultra":
        payload = {"model": request.spec.model, "input": _oauth_messages(messages, "google"),
                   "store": False, "stream": False,
                   "generation_config": {"max_output_tokens": request.max_tokens}}
        endpoint = request.spec.endpoint
    body = canonical_json(payload).encode("utf-8")
    started = time.perf_counter()
    if transport is None:
        http_request = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(http_request, timeout=request.timeout) as response:
                status, response_data = response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            status, response_data = exc.code, {"error": exc.read().decode("utf-8", "replace")[:1000]}
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            status, response_data = 0, {"error": type(exc).__name__ + ": " + str(exc)[:500]}
        elapsed = time.perf_counter() - started
    else:
        status, response_data, elapsed = transport(request, messages, payload)
    if status != 200:
        raise RuntimeError(f"Vision request failed with HTTP {status}: {response_data.get('error', '')}"[:700])
    if provider == "minimax-oauth":
        content = " ".join(str(part.get("text", "")) for part in response_data.get("content", [])
                           if isinstance(part, dict) and part.get("type") == "text")
        return {"content": content, "tool_calls": [], "reasoning_content": "",
                "usage": response_data.get("usage") or {}, "latency_seconds": elapsed,
                "http_status": status, "finish_reason": response_data.get("stop_reason")}
    if provider == "google-ai-ultra":
        content = "".join(str(part.get("text", "")) for step in response_data.get("steps", [])
                          if step.get("type") == "model_output" for part in step.get("content", [])
                          if isinstance(part, dict) and part.get("type") == "text")
        return {"content": content, "tool_calls": [], "reasoning_content": "",
                "usage": response_data.get("usage") or {}, "latency_seconds": elapsed,
                "http_status": status, "finish_reason": response_data.get("status")}
    choice = (response_data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return {"content": content, "tool_calls": message.get("tool_calls") or [],
            "reasoning_content": message.get("reasoning_content") or "",
            "usage": response_data.get("usage") or {}, "latency_seconds": elapsed,
            "http_status": status, "finish_reason": choice.get("finish_reason")}


def usage_cost(response: dict[str, Any], request: ModelRequest) -> tuple[float, dict[str, Any]]:
    usage = response.get("usage") or {}
    prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    completion = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    estimated = usage.get("estimated_cost")
    cost = float(estimated) if isinstance(estimated, (int, float)) else (
        prompt * request.input_cost_per_million + completion * request.output_cost_per_million) / 1_000_000
    return cost, {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion,
                  "input_cost_per_million": request.input_cost_per_million,
                  "output_cost_per_million": request.output_cost_per_million,
                  "provider_estimated_cost": estimated if isinstance(estimated, (int, float)) else None}


def prompt_for_mode(row: dict[str, Any], prompt_mode: str) -> str:
    """Format the selected prompt without changing the legacy default template."""
    template = PROMPT if prompt_mode == "default" else PARTITION_PROMPT if prompt_mode == "partition" else None
    if template is None:
        raise ValueError(f"Unknown prompt mode: {prompt_mode}")
    return template.format(class_name=row["class"],
                           target_pages=[int(target["target_page"]) for target in row["targets"]])


def process_row(row: dict[str, Any], page: fitz.Page, request: ModelRequest,
                image_dir: Path | None = None, prompt_mode: str = "default") -> dict[str, Any]:
    image = render_ruler(page)
    if image_dir:
        image_dir.mkdir(parents=True, exist_ok=True)
        image.save(image_dir / f"{row['work_id']}_p{int(row['source_page']):04d}.png")
    prompt = prompt_for_mode(row, prompt_mode)
    messages = [{"role": "user", "content": [{"type": "text", "text": prompt},
                 {"type": "image_url", "image_url": {"url": png_data_url(image)}}]}]
    response = request_chat(request, messages)
    parsed = parse_f4_response(response["content"])
    cost, usage = usage_cost(response, request)
    variant = "vlm_ruler" if prompt_mode == "default" else "vlm_ruler_partition"
    record = base_record(row, "F4", variant, response["latency_seconds"],
                         request.spec.model, request.thinking)
    record.update({"provider": request.spec.provider, "predictions": parsed["targets"],
                   "abstained": parsed["abstain"], "abstain_reason": parsed["reason"],
                   "prompt_mode": prompt_mode,
                   "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                   "usage": usage, "cost_usd": round(cost, 10), "http_status": response["http_status"],
                   "finish_reason": response["finish_reason"],
                   "reasoning_characters": len(response["reasoning_content"])})
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="qwen4-local", help="alias or exact provider model ID")
    parser.add_argument("--provider", help="local, deepinfra, or exact Hermes provider name")
    parser.add_argument("--endpoint", help="runtime-only endpoint override; never serialized")
    parser.add_argument("--api-key-env", help="runtime-only environment variable name")
    parser.add_argument("--config", type=Path, help="runtime-only Hermes configuration")
    parser.add_argument("--thinking", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--both-thinking", action="store_true")
    parser.add_argument("--max-per-work", type=int)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--input-cost-per-million", type=float, default=0.0)
    parser.add_argument("--output-cost-per-million", type=float, default=0.0)
    parser.add_argument("--image-dir", type=Path)
    parser.add_argument("--prompt-mode", choices=("default", "partition"), default="default")
    args = parser.parse_args(argv)
    provider = args.provider or ("local" if args.model == "qwen4-local" else "")
    if not provider:
        if args.model not in DEFAULT_MODELS:
            raise ValueError("Use --provider with an exact model ID")
        provider = DEFAULT_MODELS[args.model][0]
    api_key = os.environ.get(args.api_key_env, "") if args.api_key_env else None
    spec = (resolve_provider(provider, args.model, args.endpoint, api_key, args.config)
            if args.provider else resolve_provider(args.model, "", args.endpoint, api_key, args.config))
    spec = resolve_served_local_model(spec)
    rows = stratified_subset(read_jsonl(args.ground_truth), args.max_per_work)
    if args.limit is not None:
        rows = rows[:args.limit]
    done = load_resume_keys(args.output)
    documents: dict[str, fitz.Document] = {}
    written, skipped, failures = 0, 0, 0
    started = time.perf_counter()
    try:
        for row in rows:
            for thinking in ((False, True) if args.both_thinking else (args.thinking,)):
                prompt = prompt_for_mode(row, args.prompt_mode)
                probe = {"work_id": row["work_id"], "source_page": row["source_page"], "model": spec.model,
                         "thinking": thinking, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
                from benchmark_common import prediction_key
                if prediction_key(probe) in done:
                    skipped += 1
                    continue
                try:
                    if row["work_id"] not in documents:
                        documents[row["work_id"]] = fitz.open(find_source_pdf(
                            args.corpus_dir, row["work_id"], row["quell_pdf_sha256"]))
                    request = ModelRequest(spec, thinking, args.timeout, args.max_tokens,
                                           args.input_cost_per_million, args.output_cost_per_million)
                    record = process_row(row, documents[row["work_id"]][int(row["source_page"]) - 1],
                                         request, args.image_dir, args.prompt_mode)
                    written += int(append_jsonl(args.output, record))
                    done.add(prediction_key(record))
                    print("F4 " + json.dumps({"work_id": row["work_id"], "page": row["source_page"],
                          "thinking": thinking, "status": record["http_status"],
                          "latency": record["latency_seconds"], "targets": len(record["predictions"]),
                          "abstained": record["abstained"], "cost_usd": record["cost_usd"]}), flush=True)
                except Exception as exc:
                    failures += 1
                    variant = "vlm_ruler" if args.prompt_mode == "default" else "vlm_ruler_partition"
                    record = base_record(row, "F4", variant, 0, spec.model, thinking)
                    record.update({"provider": spec.provider, "predictions": [], "error": str(exc)[:700],
                                   "prompt_mode": args.prompt_mode,
                                   "prompt_sha256": probe["prompt_sha256"], "abstained": True,
                                   "abstain_reason": "request_or_parse_failure"})
                    append_jsonl(args.output, record)
                    done.add(prediction_key(record))
                    print("F4_ERROR " + json.dumps({"work_id": row["work_id"], "page": row["source_page"],
                          "thinking": thinking, "error": str(exc)[:300]}), flush=True)
    finally:
        for document in documents.values():
            document.close()
    records = read_jsonl(args.output)
    latencies = [float(row["latency_seconds"]) for row in records if row.get("latency_seconds")]
    summary = {"seed": SEED, "provider": spec.provider, "model": spec.model, "selected_rows": len(rows),
               "prompt_mode": args.prompt_mode,
               "written": written, "skipped": skipped, "failures": failures,
               "wall_seconds": round(time.perf_counter() - started, 6),
               "p50_latency_seconds": percentile(latencies, 0.5), "p95_latency_seconds": percentile(latencies, 0.95),
               "total_cost_usd": sum(float(row.get("cost_usd", 0)) for row in records)}
    args.output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print("F4_SUMMARY " + json.dumps(summary, sort_keys=True), flush=True)
    return 1 if failures and not written else 0


if __name__ == "__main__":
    raise SystemExit(main())
