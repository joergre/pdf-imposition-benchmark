# Preflight capabilities — 2026-12-18

## Scope and execution

- Final run: **2026-12-18T22:46:12.402293+00:00**.
- Public host label: **local-workstation**. The SSH alias and endpoint addresses are deliberately not serialized.
- Remote work was limited to `command -v`, `--version`/`--help`, `systemctl status`, `pgrep` and the llama-server version query. No package was installed, no unit or process was changed, and no service was restarted.
- Command: `python3 scripts/preflight_capabilities.py --remote-host '<ssh-alias>' --timeout 180`.
- Every provider received the same generated **400×400 PNG**, SHA-256 `84cf4f3b23e607f69f6592b0c5bf75c3f55f8731c79f99b22c8bff91c55a45c4`.
- A PASS requires HTTP 200 **and** all four labels `Q1 Q2 Q3 Q4`. This is an image-transport/readback smoke test, not a CropBox accuracy benchmark.
- Machine-readable evidence: `reports/preflight_capabilities.json`. Generated summary: `reports/preflight_capabilities.generated.md`.

## F1 tools on local-workstation

| Check | Observed result | Consequence |
|---|---|---|
| `scantailor-advanced-cli` / `scantailor-cli` | Not found; no matching installed package discovered | Headless blind batch could **not** be executed. ScanTailor Advanced 1.2.1 remains an unexecuted protocol pin. |
| `pdfcropmargins --version` | Command not found | pdfCropMargins 2.2.1 not available on the checked host. |
| `unpaper --version` | Command not found | unpaper 7.0.0 not available on the checked host. |

No installation was attempted. Blind end-to-end, optional `tesseract --psm 0`, and the separate `--pre-rotate 90` oracle ablation therefore remain to be run in a prepared benchmark environment.

A separate read-only inventory of two further candidate hosts was performed on the same day. Its host-level detail is intentionally kept outside this public repository.

## Local Qwen4-35B-A3B

Read-only process/service inspection found:

- Service state: **active (running)**.
- llama-server: **1.1.1-dev, build 13022, commit `986cb96a8`**.
- Model GGUF: `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf`.
- Multimodal projector: **`--mmproj mmproj-F16.gguf` is active**.
- Sanitized non-secret service arguments: `--metrics -np 1 -ngl 999 -fa on -ctk q8_0 -ctv q8_0 -c 65536 -lzm off --spec-type draft-mtp`; the service listens on port 8082. The API credential is redacted.

### HTTP 401 root cause and fix

The earlier run failed with:

```text
FAIL local-workstation Qwen4-35B-A3B: HTTP 401, labels=False
error: Invalid API Key (authentication_error, code 401)
```

Two independent defects were found and fixed in `scripts/preflight_capabilities.py`; **no service, unit or credential store was modified**.

1. **Unresolved credential placeholder.** The provider block stores the credential as the literal
   placeholder `${HERMES_PROVIDER_…_API_KEY}`. `run_local()` used that string verbatim as the bearer
   token. The new `resolve_secret()` expands a bare `${NAME}` against the loaded environment.
   The script additionally accepts the non-versioned environment variables
   `PREFLIGHT_LOCAL_API_KEY`, `PREFLIGHT_LOCAL_API_BASE` and `PREFLIGHT_LOCAL_MODEL`, so a
   credential can be handed in without ever touching argv or a repository file.
2. **Truncated answer.** After the credential fix the request returned **HTTP 200 with an empty
   message**. This build emits `reasoning_content` before `content`; a 128-token budget was consumed
   by reasoning and the answer was cut off. `infer_openai()` now takes an explicit `max_tokens`, and
   the local endpoint is queried with `LOCAL_MAX_TOKENS = 512`. `max_tokens` is recorded per test.
3. **Model identifier.** `served_model_id()` performs a read-only `/v1/models` lookup and sends the
   served identifier verbatim. A basename-only identifier is answered with HTTP 200 and an empty
   message; the served identifier is the one that produces content.

### Result

```text
PASS local-workstation Qwen4-35B-A3B: HTTP 200, labels=True
```

Machine-readable detail for this test: `http_status: 200`, `semantic_pass: true`,
`response: "Q1 Q2 Q3 Q4"`, `max_tokens: 512`.

**Verdict:** `--mmproj` is present and the four-quadrant inference request now succeeds. Qwen4 is
**preflight-passed** for image transport. This does not by itself demonstrate benchmark-valid
sub-page CropBox coordinates.

## Provider image-input results

| Provider | Exact requested model ID | HTTP | Response labels | Verdict |
|---|---|---:|---|---|
| `xai-oauth` | `grok-4.7` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `minimax-oauth` | `MiniMax-M4` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `kimi-coding` | `kimi-k3.1-pro` | 429 | — | **FAIL (rate limit)** |
| `nous` | `z-ai/glm-5.4` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `nous` | `google/gemini-4-hydrogen` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-4-hydrogen` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-4-neon` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-4-carbon` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-3.5-flash-lite` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-flash-lite-latest` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `local-workstation` | `Qwen4-35B-A3B` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |

### Model discovery details

- `xai-oauth` live listing returned HTTP 200 and included `grok-4.5`, `grok-4.6`, `grok-4.7`, `grok-4.7-build-fast`. An initial expired-credential HTTP 401 was resolved through the normal OAuth refresh command; the final result above is after refresh.
- `kimi-coding` **returned HTTP 429 (rate limit) in this run**. The same provider and model ID passed with HTTP 200 in the 21:35 run on the same day. This is a transient provider-side limit, not a code change; no retry was forced and no credential was altered.
- `nous` live listing returned HTTP 200 and contains both `z-ai/glm-5.4` and `google/gemini-4-hydrogen`. An initial unqualified `glm-5.4` request returned HTTP 404; the pinned listed ID `z-ai/glm-5.4` passes. The unqualified ID is not a candidate pin.
- The MiniMax Anthropic-compatible route has no `/models` listing (HTTP 404); the exact configured `MiniMax-M4` inference ID itself passes.
- The `google-ai-ultra` OAuth profile explicitly does not support model listing. Its five configured IDs were therefore tested explicitly; independent live listing confirmation for `google/gemini-4-hydrogen` comes from the `nous` listing. The other four Google IDs have smoke evidence but no live-listing claim.

## Overall gate

- **Passed:** Grok 4.7, MiniMax-M4, `z-ai/glm-5.4`, `google/gemini-4-hydrogen`, all five configured Google OAuth Gemini IDs listed above, and the **local Qwen4-35B-A3B vision endpoint**.
- **Failed/not ready:** `kimi-coding` (HTTP 429 rate limit in this run, previously PASS); all three F1 tools are absent on local-workstation.
- Qwen4-35B-A3B and GLM-5.4 both have a positive vision smoke test and may proceed to the geometry benchmark. No provider has yet demonstrated benchmark-valid sub-page CropBox coordinates merely by passing this smoke test.
