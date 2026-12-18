# Append-only laboratory log

## 2026-12-18T20:42:42+01:00 — step 0 inventory and drift audit
- Commit: `04d841b` (baseline work snapshot).
- Command: read-only metadata/reference inventory, class cross-check and source-page hashing.
- Runtime: not separately measured in the original audit log.
- Input/output: 164 classified works; 105 active reference works; 35 reference drift cases; 34 conservative gold candidates.
- Finding: four class totals verified as 58/70/20/16. Native, DOS, placeholder and ambiguous inputs are excluded rather than repaired.

## 2026-12-18T21:37:49+01:00 — step 1a cross table
- Commit: `04d841b`.
- Command: `build_ground_truth.py` baseline inventory/cross-table phase.
- Runtime: included in the v1 run; no separate timing was recorded.
- Input/output: 164 works in, one 262-line cross table out; 80 eligible scan works.
- Finding: 30 drifted reference works were isolated into a read-only-source cache; 80 scan works contain 5,854 target pages.

## 2026-12-18T21:52:00+01:00 — step 1a v1 fixed 100 DPI
- Commit: `04d841b`.
- Command: `build_ground_truth.py --jobs 4` (direct PDF geometry plus fixed-scale template matching).
- Runtime: 3,282.21 s accumulated worker time; wall time not recorded in the original log.
- Input/output: 80 works / 5,854 target pages in; 999 pages accepted, 4,855 `needs_review`; 18 complete works; dev 290 and holdout 172 source-sheet JSONL rows.
- Finding: fixed-scale matching misses strong scale differences. Negative NCC includes blank pages. No score was raised artificially and no review case entered the split.

## 2026-12-18T22:19:58+01:00 — repository baseline checks
- Commit: `9afaae8`.
- Command: `python3 -m unittest tests/test_check_repo_hygiene.py -v`; negative staged-path probe; full unit suite.
- Runtime: 0.127 s for five unit tests.
- Input/output: 5 tests passed; deliberate private-path staging returned `REPO HYGIENE: BLOCKED`, exit 1; clean index returned 0 violations.
- Finding: the pre-commit gate is executable and fails closed on forbidden content.

## 2026-12-18T22:36:43+01:00 — taxonomy v2 and capability preflight
- Command: `python3 scripts/preflight_capabilities.py --remote-host '<ssh-alias>' --timeout 90`.
- Runtime: final inference latencies are recorded per request in `reports/preflight_capabilities.json`; total wall time was not separately measured.
- Input/output: one deterministic 400×400 PNG (SHA-256 `84cf4f3b23e607f69f6592b0c5bf75c3f55f8731c79f99b22c8bff91c55a45c4`) sent to local Qwen4 and ten provider/model combinations; JSON, generated Markdown and a curated report written.
- Remote safety: read-only discovery only; no package installation, unit edit, restart or process change.
- Finding: ScanTailor CLI, pdfCropMargins and unpaper are absent on local-workstation. Qwen4 runs with `--mmproj mmproj-F16.gguf`, but its request failed with HTTP 401 (`Invalid API Key`).
- Finding: PASS with exact response `Q1 Q2 Q3 Q4` for `grok-4.7`, `MiniMax-M4`, `kimi-k3.1-pro`, `z-ai/glm-5.4`, `google/gemini-4-hydrogen`, plus Google OAuth IDs `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-carbon`, `gemini-3.5-flash-lite` and `gemini-flash-lite-latest`.
- Iterations retained in the evidence trail: xAI initially returned 401 before OAuth refresh; unqualified `glm-5.4` returned 404 before the listed `z-ai/glm-5.4` ID was used. Initial Google response-text extraction was corrected to the Interactions `steps/model_output` schema and the final run passes.
- Protocol: `PROTOCOL.md` now fixes families F0–F5, the DocLayout-YOLO checkpoint/revision/LFS hash, blind-vs-oracle F1 separation, output-geometry eligibility and the 3D-dewarping/HTR exclusions.
- Verification: `uv run --with opencv-python-headless --with pymupdf --with numpy python -m unittest discover -s tests -v` ran 16 tests in 0.541 s, `OK`; `python3 scripts/check_repo_hygiene.py --staged` returned `REPO HYGIENE: OK (10 files, 0 violations)`.
