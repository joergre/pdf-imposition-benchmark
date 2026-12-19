# Capability preflight

Generated: 2026-12-18T22:46:12.402293+00:00

The remote GPU host is reported as **local-workstation**. All remote operations were read-only.

## Remote tools and local multimodal model

- scantailor_cli_available: `False`
- pdfcropmargins_available: `False`
- unpaper_available: `False`
- service_active: `True`
- mmproj_active: `True`

## Provider image-input smoke tests

| Provider | Model | HTTP | Labels Q1..Q4 | Result |
|---|---|---:|---|---|
| xai-oauth | `grok-4.7` | 200 | True | PASS |
| minimax-oauth | `MiniMax-M4` | 200 | True | PASS |
| kimi-coding | `kimi-k3.1-pro` | 429 | False | FAIL |
| nous | `z-ai/glm-5.4` | 200 | True | PASS |
| nous | `google/gemini-4-hydrogen` | 200 | True | PASS |
| google-ai-ultra | `gemini-4-hydrogen` | 200 | True | PASS |
| google-ai-ultra | `gemini-4-neon` | 200 | True | PASS |
| google-ai-ultra | `gemini-4-carbon` | 200 | True | PASS |
| google-ai-ultra | `gemini-3.5-flash-lite` | 200 | True | PASS |
| google-ai-ultra | `gemini-flash-lite-latest` | 200 | True | PASS |
| local-workstation | `Qwen4-35B-A3B` | 200 | True | PASS |

Machine-readable details, model listings and sanitized errors are in the companion JSON output.
