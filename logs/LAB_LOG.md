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

## 2026-12-18T22:47:12+01:00 — step 1b forensic geometry on four works
- Commit: code under test descends from `4a1d4a3`; final code hash is recorded with the v2 tag.
- Command: read-only PyMuPDF page-box/image probe plus `build_ground_truth.py --jobs 4 --works` on the four named cases.
- Runtime: first four-work smoke 160.41 s; alignment smoke 230.98 s; optimized two-work smoke 126.04 s.
- Input/output: four works / 295 target pages in the first smoke; 265 numeric NCC accepts, six verified blanks, 24 review cases. The final two-work optimization retained 12 review cases out of 31.
- Finding `2->1`: MediaBox/CropBox source and target both `[0,0,841.44,595.20]`; embedded images at 150/300 DPI; target/source pixel ratio `1.0/1.0`; rotation 0. `N=M=9` proves an uncut reference series, so fixed two-target assignment was invalid.
- Finding `2->1 (90°)`: source MediaBox/CropBox `[0,0,595.2756,841.8614]`; target `[0,0,494.3242,355.4461]`; target PDF rotation 270°; effective embedded DPI 197.2/394.4; pixel ratio `0.59734/0.58718`. An omitted blank source slot required monotone sequence alignment.
- Finding `4->1`: source MediaBox/CropBox `[0,0,595.2756,841.8614]`; first target `[0,0,236.9212,343.4481]`; rotation 0; pixel ratio `0.39903/0.40855`. Representative embedded image DPI values were 214.697/429.354 and 523.543/769.826. Three pages remained just below the fixed NCC gate (0.9015–0.9177).
- Finding `1->1` blank case: source/target MediaBox/CropBox `[0,0,425.28,595.32]`; no embedded images; pixel ratio `1.0/1.0`; rotation 0; source and target variance/std/edge fraction all exactly 0. The page is `blank_page_verified`, with null NCC rather than -1.

## 2026-12-18T22:47:12+01:00 — v2 unit and synthetic verification
- Commit: final code hash is recorded with the v2 tag.
- Command: `python -m unittest tests.test_build_ground_truth tests.test_check_repo_hygiene -v`.
- Runtime: 0.093 s for the focused 11-test suite.
- Input/output: 11 tests passed, including blank/nonblank separation, 1.25× anisotropic-grid-compatible scaling, 90° rotation, SIFT/RANSAC affine scale, deterministic split, uncut `N=M`, early exit and hygiene cases.
- Finding: this OpenCV build has SIFT but no AKAZE constructor; the implementation therefore selects SIFT with L2 ratio matching and RANSAC. No new dependency was installed.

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

## 2026-12-18T23:49:42+01:00 — Qwen4 vision preflight: HTTP 401 fixed
- Commit: `scripts/preflight_capabilities.py` SHA-256 `5ec07b0fc1e9cffdfb78e9eebd172a59a15d0409b3a0fb7802649547aa1c9ce0`.
- Command: `python3 scripts/preflight_capabilities.py --remote-host '<ssh-alias>' --timeout 180`, credential supplied through the non-versioned environment variable `PREFLIGHT_LOCAL_API_KEY` (never argv, never a repository file).
- Runtime: focused single-image run 56.119 s; final full sweep local inference 30.428 s.
- Input/output: the same deterministic 400×400 PNG (SHA-256 `84cf4f3b23e607f69f6592b0c5bf75c3f55f8731c79f99b22c8bff91c55a45c4`); final result `PASS local-workstation Qwen4-35B-A3B: HTTP 200, labels=True`, response `Q1 Q2 Q3 Q4`.
- Root cause 1: the provider block stores the credential as the literal placeholder `${HERMES_PROVIDER_…_API_KEY}`; `run_local()` sent that string verbatim. `resolve_secret()` now expands a bare `${NAME}` against the loaded environment, and the credential pool fallback no longer shadows an explicit override.
- Root cause 2: after the credential fix the endpoint answered **HTTP 200 with empty content**, because this build emits `reasoning_content` before `content` and a 128-token budget was spent on reasoning. `infer_openai()` now takes an explicit `max_tokens`; the local endpoint uses `LOCAL_MAX_TOKENS = 512`, recorded per test.
- Root cause 3: a basename-only model identifier also yields HTTP 200 with empty content. `served_model_id()` performs a read-only `/v1/models` lookup and sends the served identifier verbatim.
- Rendering fix: `markdown_report()` now includes the local model test in the results table, not only provider tests.
- Safety: read-only discovery only. No service restart, no unit edit, no credential-store change, no package installation.

## 2026-12-18T23:49:42+01:00 — provider sweep after the fix
- Command: same preflight invocation without `--providers` restriction; outputs `reports/preflight_capabilities.json` and `reports/preflight_capabilities.generated.md` regenerated at `2026-12-18T22:46:12Z`.
- Input/output: PASS with `Q1 Q2 Q3 Q4` for `grok-4.7`, `MiniMax-M4`, `z-ai/glm-5.4`, `google/gemini-4-hydrogen`, the five Google OAuth IDs and the local `Qwen4-35B-A3B`.
- Regression: `kimi-coding` / `kimi-k3.1-pro` returned **HTTP 429 (rate limit)** in this run although it passed at 21:35. This is provider-side and transient; no retry was forced and no credential was changed. Recorded as FAIL, not hidden.
- Finding: eleven model/endpoint combinations pass the image-transport smoke test; one is rate-limited. Passing this test still proves nothing about CropBox accuracy.

## 2026-12-18T23:49:42+01:00 — F1 tool inventory on two further candidate hosts
- Command: read-only SSH inventory only — `command -v`, `tesseract --version`, `free -h`, `df -h`, `apt-cache policy`, `apt-cache search`. Nothing installed, nothing removed.
- Input/output host A: 8 CPU cores, 15 GiB RAM, 450 GiB free on `/`; `tesseract` 5.3.4 present; an existing Python 3.12.3 OCR virtual environment present; `unpaper`, ScanTailor CLI and `pdfcropmargins` absent.
- Input/output host B: 8 CPU cores, 15 GiB RAM, 188 GiB free on `/`; `tesseract`, the OCR virtual environment, `unpaper`, ScanTailor CLI and `pdfcropmargins` all absent.
- Package availability: `unpaper` candidate `7.0.0-3build1`; `tesseract-ocr` candidate `5.3.4-1build5`; `scantailor-advanced`, `scantailor-cli` and `pdfcropmargins` have **no** apt candidate on either host.
- Finding: host-level detail and the exact installation commands are deliberately kept outside this public repository in the internal preflight report. ScanTailor Advanced 1.2.1 remains an unexecuted protocol pin and is not obtainable through apt; pdfCropMargins is installable in user space.

## 2026-12-18T23:49:42+01:00 — isolated worker environment and dependency manifest
- Command: user-space `uv` virtual environment on the compute host; `uv pip install pymupdf opencv-python-headless numpy pytest pdfCropMargins PyYAML`; repository synced without `.git`, caches or backups.
- Input/output: Python 3.12.16, `opencv-python-headless` 5.1.0.95, `pymupdf` 2.3, `pdfcropmargins` 2.2.1, `pytest` 9.2.0. No system package was installed and no service was touched.
- Verification: `python -m pytest tests -v` collected 25 items and reported **25 passed in 0.29 s**, including the two new credential/model-id tests.
- New files: `pyproject.toml` pins the runtime/test dependencies and pytest configuration; `env/Dockerfile.cuda` is a **text-only** specification for a later external NVIDIA cloud run. It was never built or executed, and the orchestration host ran no corpus batch and no container build.

## 2026-12-19T00:41:57+01:00 — ground truth v2 full corpus run on the compute host
- Command: `build_ground_truth.py --jobs 4` with `BENCHMARK_CORPUS_DIR`, `BENCHMARK_REF_DIR`, `BENCHMARK_OUT_DIR`, `BENCHMARK_REPORT_DIR` and `BENCHMARK_INVENTORY` set to worker-side directories.
- Runtime: **2821.49 s** wall time, four worker processes.
- Executed code: `scripts/build_ground_truth.py` SHA-256 `11aa0baa6a8651bbe435275973202ed741ee52864110ce1ae49206e34fb51fef`. A later fine-window refactor landed during the run, so the committed file hash is `c6a392c844c21cad470d40fdafa710cca5a7d4352cdf80ccead31ae0339a7e69`. The reported numbers belong to the executed hash; both are recorded here for auditability.
- Input/output: 80 works, 5,854 target pages; **23 complete works** (v1: 18), **1,378** numeric NCC accepts (v1: 999), **25** verified blanks, 4,451 `needs_review`. `ground_truth_dev.jsonl` 450 rows, `ground_truth_holdout.jsonl` 396 rows. No work reported an error.
- Per-class complete works v1→v2: `1->1` 17/25→19/25; `2->1` 1/34→3/34; `2->1 (90°)` 0/5→0/5; `4->1` 0/16→1/16.
- Verification: `V2_VERIFY_OK {"ground_truth_dev.jsonl": 450, "ground_truth_holdout.jsonl": 396}`; every record has a 64-hex source hash, a normalized box inside `[0,1]`, rotation in `{0,90,180,270}`, and either `blank_page_verified` or `ncc_score >= 0.92`.
- Finding: class `2->1 (90°)` still yields no complete work and `4->1` only one. `reports/2026-12-18_ground_truth_report_v2.md` therefore carries `STATUS: fehler` from the script's own all-classes-covered condition. This is a coverage statement, **not** a runtime failure, and it was deliberately left unchanged rather than relabelled.
- Data handling: only the three slim artifacts were pulled back into the repository. The run log and run summary contain worker-local absolute paths and were kept outside the repository. All input PDFs stayed read-only.
- Finding: a second full corpus batch was observed running on the orchestration host during this work, launched by another session. It was left untouched; the compute host run reported here is the one behind these numbers.

## 2026-12-19T01:37:22+01:00 — v2 hash alignment, coverage and six-case forensics
- Process check: `ps -C python -C python3 -o pid=,args= | awk '/build_ground_truth[.]py/ {print}'` produced no output on the orchestration host and the compute host. No process was killed in this step.
- Hash finding: executed `11aa0baa…` versus committed `c6a392c8…` differed in fine-search windowing, cached-rotation fallback and one-versus-two refined slot candidates. The existing JSONL belongs only to `11aa0baa…`; `scripts/build_ground_truth.py` is now byte-identical to it, verified by equal full SHA-256 output and empty `diff -u`. Backup: `scripts/build_ground_truth.py.bak-2026-12-19`.
- Split output: dev contains 14 works / 450 sheets / 459 targets; holdout 9 works / 396 sheets / 408 targets. Per class dev is 11/2/0/1 works and 350/97/0/3 sheets; holdout is 8/1/0/0 works and 384/12/0/0 sheets. `2->1 (90°)` is absent from both; `4->1` is dev-only.
- Rejection totals by class are 60 / 4,145 / 138 / 108 for `1->1`, `2->1`, `2->1 (90°)`, `4->1`, respectively (4,451 total).
- Command: `v2_forensics.py --worker-root . --matcher <executed-matcher> --output <results> --jobs 12` in the worker environment. Two highest-scoring rejected pages per requested class were selected; all six reconstructed NCC values exactly matched the report.
- Finding: all six pass the separate v2.1 candidate gate (1,707–3,195 inliers; RMS reprojection error 0.082–0.432 px; thresholds at least 40 and below 1.5 px). Otsu NCC worsens all six; best −3°..+3° deskew remains 0°; affine warp NCC rises to 0.926716–0.966172. The measured dominant cause is subpixel/raster-phase alignment and resampling, not large-angle deskew or a demonstrated wrong box.
- Verification: `31 passed in 0.27s`, including five new focused forensic tests. No full-corpus v2.1 batch was launched.
- Detail: `reports/2026-12-19_v2_forensics.md`.

## 2026-12-19T01:37:22+01:00 — F1 tools and ScanTailor Advanced CLI finding
- Command: approved package installation plus `unpaper --version`; dedicated-venv installation plus `pdfcropmargins --version` on the F1 host.
- Output: `7.0.0` (package `7.0.0-3build1`) and `pdfCropMargins 2.2.1`. No service was restarted.
- Source finding: ScanTailor Advanced tag `v1.2.1` peels to `5eaac1884cdcabb6514bd632114f688631bd8dbc`; `src/CMakeLists.txt` has no CLI subdirectory and `src/app/CMakeLists.txt` builds only the GUI target. Upstream issue #1 states that the old CLI needs rework. `QT_QPA_PLATFORM=offscreen` does not supply a missing batch interface.
- Build finding: no CLI build is possible from that target set. A GUI build was not attempted because the F1 host inventory has no cmake/qmake/pkg-config and no further system packages were approved. This is recorded as a methodological exclusion, not hidden by GUI automation.

## 2026-12-19T01:37:22+01:00 — local multimodal latency decomposition
- Command: `measure_vision_latency.py` against the existing local-workstation endpoint with the deterministic 400×400 PNG; no restart or service change.
- Default output: HTTP 200, wall 2.533 s, prompt 186 tokens / 549.069 ms, 123 completion tokens / 1,790.934 ms, 415 reasoning characters, correct `Q1 Q2 Q3 Q4`.
- Disabled-thinking output: `chat_template_kwargs: {"enable_thinking": false}` is supported; HTTP 200, wall 0.718 s, prompt 187 tokens / 528.855 ms, 9 completion tokens / 160.362 ms, zero reasoning characters, correct response.
- Image accounting: image request 187 prompt tokens versus 41 in the text control, a difference of 146. One-token controls were cache-warm and are not claimed as cold encoding timings.
- Limitation: the earlier 30.428 s response retained no `timings`/`usage` and was not reproduced. Its prompt/generation split cannot be reconstructed honestly; only the fresh measurements above are quantitative evidence.

## 2026-12-20T05:17:38+01:00 — ground truth v2.1 SIFT/RANSAC full corpus on the compute host
- Command: `build_ground_truth.py --jobs 12` with corpus, reference cache, output and inventory supplied through worker-side environment variables; Seed `20261218`.
- Executed code: `scripts/build_ground_truth.py` SHA-256 `e2e55762ecd80c981697678110ee8f79f1ed9063b2e62fee57f100dc818ff2c4`; local and worker hashes match and `diff -u` was empty before the final run.
- Verification: `41` tests passed on the compute host, including both SIFT acceptance paths, geometry sanity, strict sibling IoU, split gate, cache/prefilter and best-coarse-slot fallback. Final output: `V21_VERIFY_OK {"ground_truth_dev.jsonl": 366, "ground_truth_holdout.jsonl": 540}`.
- Runtime: **6734.61 s** wall time, 12 worker processes; 80 works / 5,854 target pages.
- Input/output: **32 complete works** (v1: 18; v2: 23), 2,744 numeric accepts, 25 verified blanks, 3,085 `needs_review`; dev 366 and holdout 540 source-sheet rows.
- Per-class complete works v1→v2→v2.1: `1->1` 17→19→21; `2->1` 1→3→6; `2->1 (90°)` 0→0→0; `4->1` 0→1→5. Split dev/holdout works: 13/8, 4/2, 0/0 and 3/2.
- Gate result: **FAIL** only for `2->1 (90°)` (0 complete works; required at least 2 dev and 2 holdout). The report therefore honestly carries `STATUS: fehler`; no incomplete work entered either split. The other three classes pass their minima.
- Method: blank verification; multiscale NCC; full-sheet SIFT (AKAZE fallback), Lowe ratio 0.75, `estimateAffinePartial2D` RANSAC 2.0 px, geometry and sibling gates, subpixel affine warp, plus the stricter sparse-page path. Global fallback is restricted to work start or a best coarse hit ahead of the current slot; all global sheets/orientations are Lowe-prefiltered and the 12 strongest are RANSAC/warp checked.
- Aborted attempts retained for audit: the first run was stopped after >4 h at 78/80 works; a cache/prefilter variant and a second full run were stopped after the global-trigger bottleneck remained (the latter at 79/80, OS/2 reference page 424/948 after about 8 h). A third run confirmed that any-lookahead triggering was wrong. The final regression test requires the **best coarse** hit to be ahead. These aborted outputs are not release artifacts.
- Data handling: `ground_truth/v2_multiscale/` preserves the v2 JSONL pair with SHA-256 `b64acc304e3bfa3500d5a70679f4827bc3fd929605e59714596d429eed980300` (dev) and `03ed071ea64d4bd15135dc42d44d4a1f087942102817b39be6477a026f1f771f` (holdout). v2.1 artifacts are versioned separately and also promoted to the top-level pair. All input PDFs stayed read-only; worker-local paths and full logs were not added to the public repository.

## 2026-12-20T08:43:17+01:00 — ground truth v2.2 targeted 200-DPI SIFT fallback
- Command: `build_ground_truth.py --jobs 5 --base-results <v2.1-all-results> --works <five 2->1 (90°) work IDs>` on z2; Seed `20261218`. Only existing v2.1 `needs_review` targets were rendered again, at 200 DPI; all acceptance, geometry and strict sibling-IoU gates remained unchanged.
- Executed code: `scripts/build_ground_truth.py` SHA-256 `1da35a639bc4fb5ad75feb0d4b7fb1175d8260c1d344d63f17d379ac05900e3d`. TDD: four new tests failed before implementation (`4 FAILED`), then passed; the final z2 suite reported `45 passed, 7 subtests passed in 0.41s`.
- Diagnosis: the eight requested pages all had plausible 90° assignments and no geometry/collision rejection. Seven were NCC-limited at 100 DPI and passed at 200 DPI; `Meder_1988_SprachspieleundFamilienähnlichkeit` target 30 remains unresolved (v2.1 NCC 0.881708, 17 coarse feature inliers, no accepted 200-DPI candidate).
- Runtime/output: **27.39 s** wall time for the targeted five-work update; 17 fallback pages accepted. `2->1 (90°)` review count fell from 26 to 9; complete works rose from 0 to 2 (`Meder_1996_SimulationderGewichtungheterogenerArgumente`, `Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen`). Overall: 34 complete works, 3,068 review pages, dev 375 and holdout 550 source-sheet rows.
- Split/gate: rotated class split is one dev work (`Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen`, 9 sheets) and one holdout work (`Meder_1996_SimulationderGewichtungheterogenerArgumente`, 10 sheets). Four-class gate remains **FAIL**: `2->1 (90°): dev 1/2, holdout 1/2`; no gate relaxation and no v0.2.2 tag.
- Verification: `V22_VERIFY_OK {"ground_truth_dev.jsonl": 375, "ground_truth_holdout.jsonl": 550}`. Independent comparison returned `V22_IMMUTABILITY_OK`: 75 unselected works and 182 previously accepted targets unchanged; 17 accepted fallbacks and nine preserved unresolved review targets. Historical v2/v2.1 hashes remained unchanged.
- Aborted attempt retained for audit: the first targeted run completed matching but stopped at report generation because the slim z2 working copy lacked the historical v2.1 report. After syncing that existing report, the full targeted command completed; the first partial outputs are not release artifacts.
- Data handling: no PDF/reference store was modified and no batch ran on Diss. Backups: `scripts/build_ground_truth.py.bak-2026-12-20`, `logs/LAB_LOG.md.bak-2026-12-20`, and top-level JSONL `.bak-2026-12-20` files.

## 2026-12-20T09:26:42+01:00 — ground truth v2.3 radiometric SIFT verification
- Command: `build_ground_truth.py --jobs 5 --base-results <v2.2-all-results> --works <five 2->1 (90°) work IDs>` on z2; only v2.2 `needs_review` targets were rendered again at 200 DPI. New radiometric acceptance requires SIFT, valid geometry, no sibling collision, at least 1,000 inliers, ratio >= 0.80, RMS < 0.30 px, and Sobel-magnitude or CLAHE NCC >= 0.85.
- Executed code: `scripts/build_ground_truth.py` SHA-256 `3b48b0103e74c363a4ac3783c3dafe3cd2941fbebdfc730819d8226e2e1266e7`. TDD red evidence: missing `radiometric_ncc`, missing `sift_ransac_radiometric_method`, then missing retry opt-in each failed for the intended reason. Final pre-run suite: **49 passed**.
- Single case: `Meder_1988_SprachspieleundFamilienähnlichkeit` sheet 16 / target 30 has 4,407 SIFT inliers, ratio 0.924481, RMS 0.221320 px, valid geometry and no collision, but gray NCC 0.475236, Sobel-magnitude NCC 0.527879 and CLAHE NCC 0.530200. It correctly remains `needs_review`; the threshold was not relaxed to fit the case.
- Runtime/output: **11.91 s** wall time. One additional page (`Meder_1998_ComputerspieleinderKinderkultur` sheet 12 / target 24) passed the pre-existing `sift_ransac_warped_ncc` path with NCC 0.986977, 1,846 inliers and RMS 0.135590 px. Radiometric accepts: **0**. Overall: 34 complete works, 3,067 review pages, 18 accepted 200-DPI fallbacks, dev 375 and holdout 550 rows.
- Split/gate: unchanged at one dev and one holdout rotated-class work. Four-class gate remains **FAIL**: `2->1 (90°): dev 1/2, holdout 1/2`. Top-level JSONL files were not promoted and neither `v0.2.2-ground-truth` nor `v0.2.3-ground-truth` was set.
- Verification: `V23_VERIFY_OK {"ground_truth_dev.jsonl": 375, "ground_truth_holdout.jsonl": 550}`. Independent comparison returned `V23_IMMUTABILITY_OK`: 75 unselected works, 199 previously accepted targets, all seven named v2.2 90-degree regression pages and the single-case record unchanged. Historical v2/v2.1/v2.2 artifacts are unchanged.
- Data handling: no PDF/reference store was modified and no batch ran on Diss. Pre-change backups are held in the developer scratch directory: `build_ground_truth.py.bak-2026-12-20`, `LAB_LOG.md.bak-2026-12-20`, and both top-level JSONL `*.bak-2026-12-20-v23` files.

## 2026-12-20T10:00:03+01:00 — v2.3 explicit manual review and four-class release gate
- Command: `build_ground_truth.py --jobs 5 --base-results <v2.3-all-results> --works <five 2->1 (90°) work IDs>` on z2, followed by the explicit reviews in `ground_truth/manual_reviews.jsonl`. No PDF/reference store was modified; no batch ran on Diss.
- Manual decision: `Meder_1988_SprachspieleundFamilienähnlichkeit`, sheet 16 / target 30, was accepted only by explicit visual review of the contact sheet. Stored box `[0.099083, 0.412143, 0.900701, 0.793476]`, rotation 90°, method `manual_review_verified`, `needs_review: false`; evidence records 4,407 SIFT inliers, RMS 0.221320 px and the diagnosed border-NCC artifact. No NCC/Sobel/CLAHE threshold changed.
- Implementation/regression: only exact `(work_id, source_page, target_page)` keys listed in the JSONL can be overridden, only when the previous target is `needs_review: true`, with reason/evidence and valid normalized geometry required. Tests prove an unlisted review page remains unresolved and an already accepted page cannot be replaced. TDD red evidence: `2 FAILED` with missing `apply_manual_reviews`; focused green run: `6 passed`; full local pre-release suite: `51 passed, 14 subtests passed`.
- Runtime/output: **10.36 s** wall time on z2. Overall: 35 complete works, 3,066 review pages, one explicit manual review, 18 accepted 200-DPI fallbacks; dev 392 and holdout 549 source-sheet rows.
- Gate: **PASS** for all four classes. Complete-work dev/holdout counts are `1->1` 13/8, `2->1` 4/2, `2->1 (90°)` **2/1**, `4->1` 3/2. The rotated class now meets its explicit three-work exception; top-level JSONL files were promoted to the v2.3 pair.
- Verification: `V23_VERIFY_OK {"ground_truth_dev.jsonl": 392, "ground_truth_holdout.jsonl": 549}`. Independent comparison returned `V23_MANUAL_IMMUTABILITY_OK`: all 75 unselected works and 200 previously accepted targets in selected works are verbatim unchanged. Historical v2/v2.1/v2.2 SHA-256 values remained unchanged.
- Backups: repository-local ignored `*.bak-2026-12-20-manual` copies were made before changes to the script, test, report, log, top-level pair and versioned v2.3 artifacts.

## 2026-12-20T10:46:34+01:00 — reproducible test PDF stack documentation
- Base: tag `v0.2.2-ground-truth`, commit `7b106a265acc14f4b457f6f83b0f5a67a2a260df`; no ground-truth input changed.
- Added `docs/test_pdf_stack.md`: exact four-class scope, exclusions, export hashes, 35-work gate table, per-page automatic stages and the single explicit manual-review override.
- Programmatic verification: 80 corpus works / 5,854 targets; 35 gate works; dev 392 rows / 461 targets; holdout 549 rows / 587 targets; stages v2=957, v2.1=83, v2.2=7, v2.3 radiometric=0, manual=1; all 35 table rows match manifest and split exports.
- Public-link coverage: 32/35 gate works have a manifest-provided `lerndorf.univie.ac.at` URL; the remaining three are explicitly marked as missing, never guessed.
- Verification: `python3 scripts/check_repo_hygiene.py` returned `REPO HYGIENE: OK (45 files, 0 violations)` before this log entry; the final check is rerun after the append.
- Backup: `logs/LAB_LOG.md.bak-2026-12-20-test-pdf-stack` (ignored local backup, SHA-256 matched the pre-edit log).

## 2026-12-22 — verifier v0.3 and R statistics (ocr-worker smoke test)

- Implemented `verifier/verify_pdf_split.py`, `verifier/build_gt_ocr_cache.py`,
  `verifier/install_root_gate.sh`, `verifier/README.md`, `results/stats_and_plots.R`
  and `tests/test_verify_pdf_split.py` (15 tests) exactly per the v0.3
  specification in the task (0-based `source_page_idx`; ink geometry at
  150 DPI; OCR BCLR at 300 DPI via CropBox + `set_rotation`).
- Tests on the ocr-worker: `15 passed in 0.35s`. The root gate was only
  syntax-checked (`bash -n`) and run without sudo as a prerequisite
  check; it makes no system changes.
- Smoke test on the ocr-worker, stratified dev subset (2 sheets per
  class, 8 sheets, 15 GT cuts), outputs only in worker `/tmp`, not in
  the repository: GT OCR cache built in 8.41 s with `--jobs 2`
  (parallel tesseract at `--jobs 8` timed out after 120 s).
  Oracle-identity: `sheet_verified_pass_rate 1.0`, `em_split 1.0`,
  `bclr_vs_gt_ocr_mean 0.0`. Naive 50/50 dummy:
  `sheet_verified_pass_rate 0.0`, `em_split 0.0`,
  `bclr_vs_gt_ocr_mean 0.0625`, `overcrop_rate_sheets 0.75`.
  R statistics (`--lang de`) generated all 4 figures in SVG and PNG
  (2400x1500) plus Markdown/booktabs tables; pairwise McNemar
  (oracle vs naive) p = 0.0078125, cluster permutation p = 0.129987.
- Backups (ignored): `PROTOCOL.md.bak-2026-12-22`,
  `logs/LAB_LOG.md.bak-2026-12-22`. Untracked `reports/2026-12-21_*`
  files were not touched.

## 2026-12-22 — Teil A: Oracle- und GT-OCR-Cache-Verifikation (ocr-worker, dev)

- Cache `data/gt_ocr_cache_dev/` auf dem ocr-worker: `cache.jsonl` mit
  **461 Zeilen** (461 Zielseiten), `manifest.json`: `entries: 461`,
  `with_corpus_pdf: 461`, `with_md: 148`, `dpi: 300`, `lang: deu`, `psm: 6`;
  keine fehlenden Einträge. Die Angabe „461 Einträge" beschreibt die Zeilen
  der `cache.jsonl`, nicht 461 Dateien (im Verzeichnis liegen nur
  `cache.jsonl` und `manifest.json`).
- Bereits gelaufener voller Dev-Oracle-Lauf
  (`/tmp/summary_oracle_dev_full.json`, `/tmp/per_sheet_oracle_dev_full.jsonl`
  auf dem ocr-worker): `sheets: 392`, `missing_sheets: 0`,
  `em_split: 1.0`, `em_order_rate: 1.0`, `kendall_tau_mean: 1.0`,
  `bclr_vs_gt_ocr_mean: 0.0`, `sheet_verified_pass_rate: 1.0`,
  `abstention_rate: 0.0`, `overcrop_rate_sheets: 0.0`,
  `false_split_rate_sheets: 0.0`, `ocr_mode: full`, `ocr_status: available`;
  `bclr_vs_md_mean: 0.021739130434782608` (nur für die 148 Zielseiten mit
  Markdown-Referenz; pro Klasse 0.0 bzw. `bclr_vs_md` nicht in den
  Klassen-Zusammenfassungen ausgewiesen).
- Werk-Klassenverteilung im Dev-GT (392 Bögen): `1->1` 236, `2->1` 122,
  `2->1 (90°)` 26, `4->1` 8; 22 Werke. `ground_truth_holdout.jsonl` wurde in
  dieser Phase nicht angefasst.
- `tmp-alter-schnitt-*` liegt nur für **3** der 22 Dev-Werke vor (49 Bögen:
  29 + 7 + 13), nicht für alle 22. `f0_historical_legacy` wird daher als
  separate Teilmengen-Auswertung geführt (49 Bögen), nicht als 392er-Vollrun.

## 2026-12-22 — Teil B/C: F0/F1-Harnesses, Dev-Läufe, Verifikation, R-Statistik

- Harnesses: `harnesses/f0_naive/run_f0.py` (identity, naive_5050,
  historical_legacy als 49-Bogen-Teilmenge), `harnesses/f1_classical/run_f1.py`
  (pdfcropmargins 2.2.1, unpaper 7.0.0 blind/OSD/oracle_ablation,
  opencv_proj), gemeinsames Schema in `harnesses/common.py`
  (0-basiert, cost 0.0, tokens 0). Tests
  `tests/test_harnesses_f0_f1.py`: **6 passed** auf dem ocr-worker.
- Vollruns auf dem ocr-worker: alle F0/F1-Methoden 392 Bögen
  (Legacy 49). Verifikation `--ocr-mode full` (`OMP_THREAD_LIMIT=1`),
  alle 8 ohne Fehler. Pass-Raten: identity 0.8571, naive_5050 0.0561,
  legacy 0.1173 (auf 392 GT-Bögen, 343 fehlend), pdfcropmargins 0.6760,
  unpaper blind/OSD/oracle_ablation je 0.6582, opencv_proj 0.0357.
  Klassen-Details: `reports/2026-12-22_dev_f0_f1_baseline.md`.
- `results/stats_and_plots.R`: fig4-Guard bei konstantem cost_usd==0,
  McNemar-Guard bei b+c==0, `is_oracle_ablation` aus `summary_*.json`
  in `stats.json` übernommen. Lauf: `STATS_OK sheets=3136`, fig1–fig4
  (SVG+PNG) + Tabellen erzeugt. Oracle-Ablation ändert gegenüber
  blind/OSD das Gesamtergebnis nicht (pass 0.6582).
- `ground_truth_holdout.jsonl` nicht angefasst. Ungetrackte
  `reports/2026-12-21_*` nicht berührt. Release: Tag `v0.4-dev-f0-f1`.
