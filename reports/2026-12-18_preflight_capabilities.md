# Preflight capabilities — 2026-12-18

## Scope and execution

- Final run: **2026-12-18T21:35:18.673816+00:00**.
- Public host label: **local-workstation**. The SSH alias and endpoint addresses are deliberately not serialized.
- Remote work was limited to `command -v`, `--version`/`--help`, `systemctl status`, `pgrep` and the llama-server version query. No package was installed, no unit or process was changed, and no service was restarted.
- Command: `python3 scripts/preflight_capabilities.py --remote-host '<ssh-alias>' --timeout 90`.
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

## Local Qwen4-35B-A3B

Read-only process/service inspection found:

- Service state: **active (running)**.
- llama-server: **1.1.1-dev, build 13022, commit `986cb96a8`**.
- Model GGUF: `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf`.
- Multimodal projector: **`--mmproj mmproj-F16.gguf` is active**.
- Sanitized non-secret service arguments: `--metrics -np 1 -ngl 999 -fa on -ctk q8_0 -ctv q8_0 -c 65536 -lzm off --spec-type draft-mtp`; the service listens on port 8082. The API credential is redacted.

The actual four-quadrant inference request nevertheless failed:

```text
FAIL local-workstation Qwen4-35B-A3B: HTTP 401, labels=False
error: Invalid API Key (authentication_error, code 401)
```

**Verdict:** `--mmproj` is present, but the dynamically resolved Hermes credential did not authenticate. Qwen4 is **not preflight-passed**; no service or credential configuration was changed to force a pass.

## Provider image-input results

| Provider | Exact requested model ID | HTTP | Response labels | Verdict |
|---|---|---:|---|---|
| `xai-oauth` | `grok-4.7` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `minimax-oauth` | `MiniMax-M4` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `kimi-coding` | `kimi-k3.1-pro` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `nous` | `z-ai/glm-5.4` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `nous` | `google/gemini-4-hydrogen` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-4-hydrogen` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-4-neon` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-4-carbon` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-3.5-flash-lite` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |
| `google-ai-ultra` | `gemini-flash-lite-latest` | 200 | `Q1 Q2 Q3 Q4` | **PASS** |

### Model discovery details

- `xai-oauth` live listing returned HTTP 200 and included `grok-4.5`, `grok-4.6`, `grok-4.7`, `grok-4.7-build-fast`. An initial expired-credential HTTP 401 was resolved through the normal OAuth refresh command; the final result above is after refresh.
- `kimi-coding` live listing returned HTTP 200: `k3`, `k3-256k`, `k3.1-pro`, `k3.1-pro-highspeed`, `kimi-for-coding`, `kimi-for-coding-highspeed`. The requested compatibility ID `kimi-k3.1-pro` was accepted even though the listing uses `k3.1-pro`.
- `nous` live listing returned HTTP 200 and contains both `z-ai/glm-5.4` and `google/gemini-4-hydrogen`. An initial unqualified `glm-5.4` request returned HTTP 404; the pinned listed ID `z-ai/glm-5.4` passes. The unqualified ID is not a candidate pin.
- The MiniMax Anthropic-compatible route has no `/models` listing (HTTP 404); the exact configured `MiniMax-M4` inference ID itself passes.
- The `google-ai-ultra` OAuth profile explicitly does not support model listing. Its five configured IDs were therefore tested explicitly; independent live listing confirmation for `google/gemini-4-hydrogen` comes from the `nous` listing. The other four Google IDs have smoke evidence but no live-listing claim.

## Overall gate

- **Passed:** Grok 4.7, MiniMax-M4, Kimi K3.1-Pro, `z-ai/glm-5.4`, `google/gemini-4-hydrogen`, and all five configured Google OAuth Gemini IDs listed above.
- **Failed/not ready:** local Qwen4 inference (HTTP 401); all three F1 tools are absent on local-workstation.
- GLM-5.4 has a positive vision smoke test and may proceed to the geometry benchmark. No provider has yet demonstrated benchmark-valid sub-page CropBox coordinates merely by passing this smoke test.
