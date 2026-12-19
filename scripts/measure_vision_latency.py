#!/usr/bin/env python3
"""Measure local multimodal prompt and generation timing without service changes.

Credentials and endpoint addresses are loaded from the runtime configuration and
are never emitted. The result contains only response status, token accounting,
timings, semantic success and the fixed prompt's public response text.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import preflight_capabilities as preflight


def selected_metrics(status: int, data: Any, elapsed: float, secrets: list[str]) -> dict[str, Any]:
    if status != 200 or not isinstance(data, dict):
        return {"http_status": status, "elapsed_seconds": round(elapsed, 3),
                "error": preflight.safe_excerpt(data, secrets)}
    choices = data.get("choices") or [{}]
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    reasoning = message.get("reasoning_content") or ""
    usage = data.get("usage") or {}
    timings = data.get("timings") or {}
    allowed_timing_keys = ("prompt_n", "prompt_ms", "prompt_per_token_ms", "prompt_per_second",
                           "predicted_n", "predicted_ms", "predicted_per_token_ms",
                           "predicted_per_second", "cache_n")
    return {"http_status": status, "elapsed_seconds": round(elapsed, 3),
            "response": preflight.safe_excerpt(content, secrets),
            "semantic_pass": preflight.semantic_pass(content),
            "reasoning_characters": len(reasoning), "finish_reason": choices[0].get("finish_reason"),
            "usage": usage, "timings": {key: timings[key] for key in allowed_timing_keys if key in timings}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args(argv)
    auth, env, config = preflight.load_hermes()
    candidates = [(name, value) for name, value in config.get("providers", {}).items()
                  if isinstance(value, dict) and "qwen4-35b-a3b" in str(value.get("default_model", "")).lower()]
    if not candidates:
        raise RuntimeError("No configured local multimodal endpoint found")
    _, value = candidates[0]
    base = str(value.get("api", ""))
    token = preflight.resolve_secret(str(value.get("api_key", "")), env)
    local_pools = [(name, entries) for name, entries in auth.get("credential_pool", {}).items()
                   if "qwen4-35b-a3b" in name.lower() and entries]
    local_pools.sort(key=lambda item: "vision" not in item[0].lower())
    for _name, entries in local_pools:
        pooled = str(entries[0].get("access_token") or entries[0].get("api_key") or "")
        if pooled:
            token = pooled
            break
    if not base or not token:
        raise RuntimeError("Endpoint credential could not be loaded")
    secrets = [base, token]
    configured = str(value.get("default_model", "Qwen4-35B-A3B"))
    model = preflight.served_model_id(base, token, args.timeout, secrets, configured)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    image64 = preflight.make_quadrant_png(args.output.parent / "quadrant-400.png")
    messages = [{"role": "user", "content": [{"type": "text", "text": preflight.PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image64}}]}]
    variants = {
        "default_thinking_512": {"model": model, "max_tokens": 512, "messages": messages},
        "thinking_disabled_512": {"model": model, "max_tokens": 512, "messages": messages,
                                  "chat_template_kwargs": {"enable_thinking": False}},
        "image_prompt_only_1": {"model": model, "max_tokens": 1, "messages": messages,
                                "chat_template_kwargs": {"enable_thinking": False}},
        "text_prompt_only_1": {"model": model, "max_tokens": 1,
                               "messages": [{"role": "user", "content": preflight.PROMPT}],
                               "chat_template_kwargs": {"enable_thinking": False}},
    }
    results = {}
    for name, payload in variants.items():
        status, data, elapsed = preflight.http_json("POST", base.rstrip("/") + "/chat/completions",
                                                   {"Authorization": "Bearer " + token}, payload,
                                                   args.timeout, secrets)
        results[name] = selected_metrics(status, data, elapsed, secrets)
        print("VISION_TIMING " + json.dumps({"variant": name, **results[name]}, ensure_ascii=False), flush=True)
    args.output.write_text(json.dumps({"model_family": "Qwen4-35B-A3B", "image": "400x400 deterministic quadrant PNG",
                                       "image_sha256": "84cf4f3b23e607f69f6592b0c5bf75c3f55f8731c79f99b22c8bff91c55a45c4",
                                       "results": results}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
