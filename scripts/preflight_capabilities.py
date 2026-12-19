#!/usr/bin/env python3
"""Read-only capability preflight for the PDF imposition benchmark.

The remote checks use SSH only for discovery and never install, restart or edit
anything. Model credentials are loaded at runtime from Hermes configuration;
neither credentials nor machine addresses are included in the result documents.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any
from urllib import error, request
import zlib

PROMPT = "Read the four quadrant labels. Reply with exactly: Q1 Q2 Q3 Q4"
LOCAL_MAX_TOKENS = 512
PRIVATE_IP = re.compile(r"(?<!\d)(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})(?!\d)")
SECRET_KEYS = {"api_key", "access_token", "refresh_token", "agent_key", "authorization", "token"}
PROVIDER_MODELS = {
    "xai-oauth": ["grok-4.7"],
    "minimax-oauth": ["MiniMax-M4"],
    "kimi-coding": ["kimi-k3.1-pro"],
    "nous": ["z-ai/glm-5.4", "google/gemini-4-hydrogen"],
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_quadrant_png(path: Path) -> str:
    """Create a 400x400 RGB PNG with large Q1..Q4 labels, stdlib only."""
    glyphs = {
        "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
        "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
        "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
        "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
        "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    }
    width = height = 400
    pixels = bytearray(width * height * 3)
    colors = [(235, 245, 255), (255, 240, 220), (235, 255, 235), (250, 235, 250)]
    for y in range(height):
        for x in range(width):
            q = (y // 200) * 2 + x // 200
            color = (35, 35, 35) if x in (199, 200) or y in (199, 200) else colors[q]
            i = (y * width + x) * 3
            pixels[i:i + 3] = bytes(color)
    for label, cx, cy in (("Q1", 100, 100), ("Q2", 300, 100), ("Q3", 100, 300), ("Q4", 300, 300)):
        scale = 12
        text_width = len(label) * 6 * scale - scale
        ox, oy = cx - text_width // 2, cy - 7 * scale // 2
        for n, char in enumerate(label):
            for gy, row in enumerate(glyphs[char]):
                for gx, bit in enumerate(row):
                    if bit == "1":
                        for yy in range(oy + gy * scale, oy + (gy + 1) * scale):
                            for xx in range(ox + (n * 6 + gx) * scale, ox + (n * 6 + gx + 1) * scale):
                                i = (yy * width + xx) * 3
                                pixels[i:i + 3] = b"\x00\x00\x00"
    raw = b"".join(b"\x00" + pixels[y * width * 3:(y + 1) * width * 3] for y in range(height))
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)
    return base64.b64encode(png).decode("ascii")


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if match:
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[match.group(1)] = value
    return values


def load_hermes() -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    home = Path.home() / ".hermes"
    auth = json.loads((home / "auth.json").read_text(encoding="utf-8")) if (home / "auth.json").is_file() else {}
    env = dict(os.environ)
    env.update(read_env(home / ".env"))
    config: dict[str, Any] = {}
    config_path = home / "config.yaml"
    if config_path.is_file():
        try:
            import yaml  # type: ignore
            loaded = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            config = loaded if isinstance(loaded, dict) else {}
        except (ImportError, ValueError):
            config = {}
    return auth, env, config


def pool_entry(auth: dict[str, Any], provider: str) -> dict[str, Any]:
    entries = auth.get("credential_pool", {}).get(provider, [])
    return entries[0] if entries else {}


def safe_excerpt(value: Any, secrets: list[str]) -> str:
    text = str(value)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    text = PRIVATE_IP.sub("[private-address]", text)
    text = re.sub(r"https?://[^\s\"']+", "[endpoint]", text)
    return re.sub(r"\s+", " ", text).strip()[:600]


def http_json(method: str, url: str, headers: dict[str, str], payload: dict[str, Any] | None, timeout: float, secrets: list[str]) -> tuple[int, Any, float]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = request.Request(url, data=body, method=method, headers={"Content-Type": "application/json", **headers})
    started = time.monotonic()
    try:
        with request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            return response.status, json.loads(raw), time.monotonic() - started
    except error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            data: Any = json.loads(raw)
        except json.JSONDecodeError:
            data = {"error": safe_excerpt(raw, secrets)}
        return exc.code, data, time.monotonic() - started


def response_text(data: Any, dialect: str) -> str:
    try:
        if dialect == "openai":
            return str(data["choices"][0]["message"]["content"] or "")
        if dialect == "anthropic":
            return " ".join(str(x.get("text", "")) for x in data.get("content", []) if x.get("type") == "text")
        if dialect == "google":
            return "".join(str(part.get("text", "")) for step in data.get("steps", []) if step.get("type") == "model_output" for part in step.get("content", []) if isinstance(part, dict) and part.get("type") == "text")
    except (KeyError, IndexError, TypeError, AttributeError):
        return ""
    return ""


def semantic_pass(text: str) -> bool:
    normalized = re.sub(r"[^A-Za-z0-9]", "", text).upper()
    return all(label in normalized for label in ("Q1", "Q2", "Q3", "Q4"))


def model_listing(provider: str, base: str, token: str, timeout: float, secrets: list[str]) -> dict[str, Any]:
    if provider == "google-ai-ultra":
        return {"status": "unsupported", "detail": "This OAuth provider profile does not expose model listing; cached configured IDs are tested explicitly."}
    url = base.rstrip("/") + "/models"
    if provider == "kimi-coding" and url.endswith("/coding/models"):
        url = url[:-len("/coding/models")] + "/coding/v1/models"
    try:
        headers = {"Authorization": "Bearer " + token}
        if provider == "xai-oauth":
            headers.update({"X-XAI-Token-Auth": "xai-grok-cli", "x-authenticateresponse": "authenticate-response", "x-grok-client-mode": "headless", "x-grok-client-version": "1.0.67", "x-grok-client-identifier": "grok-shell"})
        status, data, _ = http_json("GET", url, headers, None, timeout, secrets)
        models = [str(x.get("id")) for x in data.get("data", [])] if isinstance(data, dict) else []
        return {"status": "ok" if status == 200 else "failed", "http_status": status, "models": sorted(models), "error": None if status == 200 else safe_excerpt(data, secrets)}
    except Exception as exc:
        return {"status": "failed", "error": safe_excerpt(type(exc).__name__ + ": " + str(exc), secrets)}


def infer_openai(base: str, token: str, model: str, image64: str, timeout: float, secrets: list[str], extra_headers: dict[str, str] | None = None, max_tokens: int = 128) -> dict[str, Any]:
    payload = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": [{"type": "text", "text": PROMPT}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image64}}]}]}
    headers = {"Authorization": "Bearer " + token, **(extra_headers or {})}
    try:
        status, data, elapsed = http_json("POST", base.rstrip("/") + "/chat/completions", headers, payload, timeout, secrets)
        text = response_text(data, "openai") if status == 200 else ""
        return {"http_status": status, "elapsed_seconds": round(elapsed, 3), "max_tokens": max_tokens, "response": safe_excerpt(text, secrets), "semantic_pass": semantic_pass(text), "error": None if status == 200 else safe_excerpt(data, secrets)}
    except Exception as exc:
        return {"http_status": None, "max_tokens": max_tokens, "semantic_pass": False, "error": safe_excerpt(type(exc).__name__ + ": " + str(exc), secrets)}


def infer_anthropic(base: str, token: str, model: str, image64: str, timeout: float, secrets: list[str]) -> dict[str, Any]:
    payload = {"model": model, "max_tokens": 128, "messages": [{"role": "user", "content": [{"type": "text", "text": PROMPT}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image64}}]}]}
    url = base.rstrip("/") + "/v1/messages"
    headers = {"x-api-key": token, "Authorization": "Bearer " + token, "anthropic-version": "2023-06-01"}
    try:
        status, data, elapsed = http_json("POST", url, headers, payload, timeout, secrets)
        text = response_text(data, "anthropic") if status == 200 else ""
        return {"http_status": status, "elapsed_seconds": round(elapsed, 3), "response": safe_excerpt(text, secrets), "semantic_pass": semantic_pass(text), "error": None if status == 200 else safe_excerpt(data, secrets)}
    except Exception as exc:
        return {"http_status": None, "semantic_pass": False, "error": safe_excerpt(type(exc).__name__ + ": " + str(exc), secrets)}


def infer_google(token: str, model: str, image64: str, timeout: float, secrets: list[str]) -> dict[str, Any]:
    payload = {"model": model, "input": [{"type": "user_input", "content": [{"type": "text", "text": PROMPT}, {"type": "image", "mime_type": "image/png", "data": image64}]}], "store": False, "stream": False, "generation_config": {"max_output_tokens": 128}}
    url = "https://generativelanguage.googleapis.com/v1beta/interactions:createPerUserQuota"
    try:
        status, data, elapsed = http_json("POST", url, {"Authorization": "Bearer " + token}, payload, timeout, secrets)
        text = response_text(data, "google") if status == 200 else ""
        return {"http_status": status, "elapsed_seconds": round(elapsed, 3), "response": safe_excerpt(text, secrets), "semantic_pass": semantic_pass(text), "error": None if status == 200 else safe_excerpt(data, secrets)}
    except Exception as exc:
        return {"http_status": None, "semantic_pass": False, "error": safe_excerpt(type(exc).__name__ + ": " + str(exc), secrets)}


def remote_discovery(host: str, timeout: float) -> dict[str, Any]:
    # Intentionally read-only: discovery, version, package and process inspection only.
    remote = r'''printf '%s\n' '== commands =='
for x in scantailor-advanced-cli scantailor-cli pdfcropmargins unpaper; do command -v "$x" || printf '%s\n' "$x: NOT_FOUND"; done
printf '%s\n' '== versions =='
scantailor-advanced-cli --help 2>&1 || true
pdfcropmargins --version 2>&1 || true
unpaper --version 2>&1 || true
printf '%s\n' '== service =='
systemctl status llama-qwen4-8082.service --no-pager --lines=0 2>&1 || true
printf '%s\n' '== process =='
pgrep -af '^/opt/models/src/llama.cpp/build/bin/llama-server .*qwen4-35b-a3b' || true
printf '%s\n' '== llama version =='
/opt/models/src/llama.cpp/build/bin/llama-server --version 2>&1 || true'''
    try:
        proc = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, remote], capture_output=True, text=True, timeout=timeout, check=False)
        output = proc.stdout + proc.stderr
        process_line = next((line for line in output.splitlines() if "llama-server" in line and "qwen4-35b-a3b" in line), "")
        args = shlex.split(process_line)
        safe_args: list[str] = []
        skip = False
        for arg in args[1:]:
            if skip:
                skip = False
                continue
            if arg == "--api-key":
                skip = True
                safe_args.extend([arg, "[redacted]"])
            elif arg in ("-m", "--mmproj"):
                safe_args.append(arg)
                skip = False
            elif arg.startswith("/"):
                safe_args.append(Path(arg).name)
            elif arg == "--host":
                skip = True
            else:
                safe_args.append(arg)
        return {"ssh_exit": proc.returncode, "scantailor_cli_available": "scantailor-advanced-cli: NOT_FOUND" not in output and "scantailor-advanced-cli" in output.split("== versions ==")[0], "pdfcropmargins_available": "pdfcropmargins: NOT_FOUND" not in output and "pdfcropmargins" in output.split("== versions ==")[0], "unpaper_available": "unpaper: NOT_FOUND" not in output and "unpaper" in output.split("== versions ==")[0], "service_active": "Active: active (running)" in output, "mmproj_active": "--mmproj" in process_line, "model_gguf": next((Path(args[i + 1]).name for i, x in enumerate(args[:-1]) if x == "-m"), None), "mmproj_gguf": next((Path(args[i + 1]).name for i, x in enumerate(args[:-1]) if x == "--mmproj"), None), "service_args_sanitized": safe_args, "llama_version": next((line for line in output.splitlines() if line.startswith("version:")), None), "raw_output_retained": False}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ssh_exit": None, "error": type(exc).__name__ + ": " + str(exc)}


def run_providers(auth: dict[str, Any], env: dict[str, str], config: dict[str, Any], selected: list[str], image64: str, timeout: float) -> dict[str, Any]:
    results: dict[str, Any] = {}
    secrets: list[str] = []
    for value in env.values():
        if len(value) > 15 and any(k in value for k in ("sk-", "eyJ")):
            secrets.append(value)
    for provider in selected:
        if provider == "google-ai-ultra":
            entry = pool_entry(auth, provider)
            token = str(entry.get("access_token", ""))
            secrets.append(token)
            cached = json.loads((Path.home() / ".hermes/provider_models_cache.json").read_text(encoding="utf-8")).get(provider, {}).get("models", [])
            models = cached or ["gemini-flash-lite-latest"]
            result = {"credential_loaded": bool(token), "model_listing": model_listing(provider, "", token, timeout, secrets), "tests": {}}
            if token:
                for model in models:
                    result["tests"][model] = infer_google(token, model, image64, timeout, secrets)
            results[provider] = result
            continue
        entry = pool_entry(auth, provider)
        token = str(entry.get("access_token") or entry.get("agent_key") or "")
        base = str(entry.get("base_url") or entry.get("inference_base_url") or "")
        if provider == "kimi-coding":
            token = env.get("KIMI_API_KEY", env.get("KIMI_CODING_API_KEY", ""))
            base = base or "https://api.kimi.com/coding"
        if provider == "nous":
            entries = auth.get("credential_pool", {}).get(provider, [])
            oauth = next((x for x in entries if x.get("agent_key")), {})
            token = str(oauth.get("agent_key") or token)
            base = str(oauth.get("inference_base_url") or base)
        secrets.append(token)
        result = {"credential_loaded": bool(token and base), "model_listing": model_listing(provider, base, token, timeout, secrets) if token and base else {"status": "not_attempted"}, "tests": {}}
        if token and base:
            for model in PROVIDER_MODELS[provider]:
                fn = infer_anthropic if provider in ("kimi-coding", "minimax-oauth") else infer_openai
                if provider == "xai-oauth":
                    grok_headers = {"X-XAI-Token-Auth": "xai-grok-cli", "x-authenticateresponse": "authenticate-response", "x-grok-client-mode": "headless", "x-grok-client-version": "1.0.67", "x-grok-client-identifier": "grok-shell"}
                    result["tests"][model] = infer_openai(base, token, model, image64, timeout, secrets, grok_headers)
                else:
                    result["tests"][model] = fn(base, token, model, image64, timeout, secrets)
        results[provider] = result
    return results


ENV_PLACEHOLDER = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def resolve_secret(value: str, env: dict[str, str]) -> str:
    """Expand a bare ``${NAME}`` provider placeholder against the loaded environment.

    Hermes provider blocks store the credential as a placeholder. Sending the
    literal placeholder string as the bearer token produces HTTP 401; resolving
    it here keeps the credential out of the repository and out of argv.
    """
    match = ENV_PLACEHOLDER.match(value.strip())
    if not match:
        return value
    return env.get(match.group(1), "")


def served_model_id(base: str, token: str, timeout: float, secrets: list[str], fallback: str) -> str:
    """Read-only ``/v1/models`` lookup for the identifier the endpoint accepts.

    A basename-only identifier is answered with HTTP 200 and an empty message,
    so the served id is used verbatim.
    """
    try:
        status, data, _ = http_json("GET", base.rstrip("/") + "/models",
                                    {"Authorization": "Bearer " + token}, None, timeout, secrets)
        if status == 200 and isinstance(data, dict):
            ids = [str(x.get("id")) for x in data.get("data", []) if x.get("id")]
            if ids:
                return ids[0]
    except Exception:
        pass
    return fallback


def run_local(auth: dict[str, Any], env: dict[str, str], config: dict[str, Any],
              image64: str, timeout: float) -> dict[str, Any]:
    candidates = []
    for name, value in config.get("providers", {}).items():
        if isinstance(value, dict) and "qwen4-35b-a3b" in str(value.get("default_model", "")).lower():
            candidates.append((name, value))
    if not candidates:
        return {"credential_loaded": False, "tests": {}, "error": "No configured local Qwen4 endpoint found"}
    _, value = candidates[0]
    override_base = os.environ.get("PREFLIGHT_LOCAL_API_BASE", "").strip()
    override_token = os.environ.get("PREFLIGHT_LOCAL_API_KEY", "").strip()
    override_model = os.environ.get("PREFLIGHT_LOCAL_MODEL", "").strip()
    base = override_base or str(value.get("api", ""))
    token = override_token or resolve_secret(str(value.get("api_key", "")), env)
    if not override_token:
        # The pooled vision credential is authoritative when Hermes has rotated the key.
        local_pools = [(name, entries) for name, entries in auth.get("credential_pool", {}).items()
                       if "qwen4-35b-a3b" in name.lower() and entries]
        local_pools.sort(key=lambda item: "vision" not in item[0].lower())
        for _pool_name, entries in local_pools:
            pooled = str(entries[0].get("access_token") or entries[0].get("api_key") or "")
            if pooled:
                token = pooled
                break
    secrets = [token, base]
    configured = override_model or str(value.get("default_model", "Qwen4-35B-A3B"))
    model = served_model_id(base, token, timeout, secrets, configured) if base and token else configured
    result = {"credential_loaded": bool(base and token),
              "configured_model_file": Path(configured).name,
              "requested_model_file": Path(model).name,
              "model_id_source": "served_listing" if model != configured else "configuration",
              "tests": {}}
    if base and token:
        # This build emits reasoning tokens before the answer; a 128-token
        # budget can truncate the answer to an empty string with HTTP 200.
        result["tests"]["Qwen4-35B-A3B"] = infer_openai(base, token, model, image64, timeout, secrets,
                                                        max_tokens=LOCAL_MAX_TOKENS)
    return result


def markdown_report(data: dict[str, Any]) -> str:
    lines = ["# Capability preflight", "", "Generated: " + data["generated_at"], "", "The remote GPU host is reported as **local-workstation**. All remote operations were read-only.", "", "## Remote tools and local multimodal model", ""]
    remote = data.get("remote", {})
    for key in ("scantailor_cli_available", "pdfcropmargins_available", "unpaper_available", "service_active", "mmproj_active"):
        lines.append(f"- {key}: `{remote.get(key)}`")
    lines += ["", "## Provider image-input smoke tests", "", "| Provider | Model | HTTP | Labels Q1..Q4 | Result |", "|---|---|---:|---|---|"]
    rows = [(provider, model, test) for provider, result in data.get("providers", {}).items()
            for model, test in result.get("tests", {}).items()]
    rows += [("local-workstation", model, test)
             for model, test in data.get("local_model", {}).get("tests", {}).items()]
    for provider, model, test in rows:
        passed = test.get("http_status") == 200 and test.get("semantic_pass") is True
        lines.append(f"| {provider} | `{model}` | {test.get('http_status')} | {test.get('semantic_pass')} | {'PASS' if passed else 'FAIL'} |")
    lines += ["", "Machine-readable details, model listings and sanitized errors are in the companion JSON output.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--remote-host", help="SSH alias for read-only tool/service discovery; never written to output")
    parser.add_argument("--providers", default="xai-oauth,minimax-oauth,kimi-coding,nous,google-ai-ultra", help="comma-separated provider IDs")
    parser.add_argument("--skip-local", action="store_true", help="skip the configured local Qwen4 vision request")
    parser.add_argument("--timeout", type=float, default=90.0, help="per-request timeout in seconds")
    parser.add_argument("--json-output", type=Path, default=Path("reports/preflight_capabilities.json"))
    parser.add_argument("--markdown-output", type=Path, default=Path("reports/preflight_capabilities.generated.md"))
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    selected = [x.strip() for x in args.providers.split(",") if x.strip()]
    unknown = set(selected) - set(PROVIDER_MODELS) - {"google-ai-ultra"}
    if unknown:
        parser.error("unknown providers: " + ", ".join(sorted(unknown)))
    scratch = Path(os.environ.get("TMPDIR", str(Path.home() / ".hermes/cache/scratch")))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pdf-preflight-", dir=scratch) as tmp:
        image64 = make_quadrant_png(Path(tmp) / "quadrants.png")
        auth, env, config = load_hermes()
        data: dict[str, Any] = {"schema_version": 1, "generated_at": utc_now(), "host_label": "local-workstation", "image": {"width": 400, "height": 400, "format": "PNG", "sha256": __import__("hashlib").sha256(base64.b64decode(image64)).hexdigest()}, "remote": remote_discovery(args.remote_host, args.timeout) if args.remote_host else {"status": "skipped"}, "local_model": {} if args.skip_local else run_local(auth, env, config, image64, args.timeout), "providers": run_providers(auth, env, config, selected, image64, args.timeout)}
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    args.markdown_output.write_text(markdown_report(data), encoding="utf-8")
    print(f"Wrote {args.json_output} and {args.markdown_output}")
    tests = [(p, m, t) for p, r in data["providers"].items() for m, t in r.get("tests", {}).items()]
    if not args.skip_local:
        tests.extend(("local-workstation", m, t) for m, t in data["local_model"].get("tests", {}).items())
    for provider, model, test in tests:
        verdict = "PASS" if test.get("http_status") == 200 and test.get("semantic_pass") else "FAIL"
        print(f"{verdict} {provider} {model}: HTTP {test.get('http_status')}, labels={test.get('semantic_pass')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
