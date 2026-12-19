# Protocol — PDF imposition ground truth

## Research design

The benchmark reconstructs the page cut, rotation and scale between a scanned source sheet and its previously produced single-page reference PDFs. The authoritative corpus classification contains 164 works in four classes: **1->1**, **2->1**, **2->1 (90°)** and **4->1**. A class is assigned at work level and is never inferred from the image matcher.

The fixed acceptance threshold is **`cv2.TM_CCOEFF_NORMED >= 0.92`**. Lower scores remain `needs_review`; they are not silently promoted. Verified blank pages are the sole explicit exception to numeric NCC and carry `match_method: "blank_page_verified"`. Dev/holdout assignment is stratified by class at work level with seed **20261218** (per-class offsets 0–3), rounded 60/40 split, and no work appears on both sides.

## Inputs and exclusion rules

Inputs are source PDFs, reference single-page PDFs and the reviewed 164-work class table. Exclude works that are born-digital/native text, DOS-frame exports, placeholder one-page root PDFs, symlink aliases, works without an unambiguous readable source PDF, and works without a complete reference-page set. The resulting v1 baseline contains 80 scan works and 5,854 target pages. All source inputs are read-only. Runtime locations are supplied only through `BENCHMARK_CORPUS_DIR`, `BENCHMARK_REF_DIR`, `BENCHMARK_OUT_DIR` and `BENCHMARK_INVENTORY`.

## Measurements

For every target page record MediaBox, CropBox, PDF page rotation, embedded image dimensions and effective image DPI. Estimate rotation in `{0,90,180,270}`, anisotropic scale `(s_x,s_y)`, and a normalized source box `[x0,y0,x1,y1]`. `rotation` rotates the target into source-sheet orientation; `cut_rotation` is its inverse. Version 1 used fixed 100-DPI template matching and accepted only 999/5,854 target pages. Version 2 adds blank-page verification, page geometry, AKAZE/SIFT feature matching with RANSAC affine estimation, deterministic coarse-to-fine multi-scale NCC, and direct-BBox validation at fixed 75/100/150/300 DPI to control raster-phase bias.

# Method taxonomy v2 (research audit, 2026-12-18)

The primary output is a lossless PDF CropBox operation. OCR text quality alone is not a success criterion. Every candidate must emit or permit a reproducible sub-page box, rotation and scale; text-only output cannot substitute for geometry. Versions below are experiment pins, not claims that the corresponding package is installed on the preflight host.

## F0 — naive geometry control

- **50/50 halving cut** is the deliberately naive control, independent of content recognition.
- The earlier production cut is retained as an archived comparator with **n = 31 works**; it is not mixed into the 80-work v1 scan baseline or used to tune the acceptance gate.

## F1 — classical image and PDF geometry

- **ScanTailor Advanced 1.2.1**, **pdfCropMargins 2.2.1**, **unpaper 7.0.0**.
- **ScanTailor Advanced CLI finding (2026-12-19):** tag `v1.2.1` (peeled commit `5eaac1884cdcabb6514bd632114f688631bd8dbc`) has no CLI target: `src/CMakeLists.txt` adds no `cli` component and `src/app/CMakeLists.txt` defines only the GUI executable. The upstream maintainer states in [issue #1](https://github.com/4lex4/scantailor-advanced/issues/1#issuecomment-340289801) that the old CLI needs rework and does not work correctly. `QT_QPA_PLATFORM=offscreen` does not create a batch interface. ScanTailor Advanced 1.2.1 is therefore excluded from the blind batch leaderboard in this setup; no GUI/offscreen automation workaround is used. Sources: [src/CMakeLists.txt](https://github.com/ScanTailor-Advanced/scantailor-advanced/blob/v1.2.1/src/CMakeLists.txt), [src/app/CMakeLists.txt](https://github.com/ScanTailor-Advanced/scantailor-advanced/blob/v1.2.1/src/app/CMakeLists.txt).
- **Blind end-to-end:** no page-specific rotation oracle. An optional automatic orientation stage is `tesseract --psm 0` (OSD), with failures and low-confidence results recorded rather than manually corrected.
- **Oracle-class ablation:** `--pre-rotate 90` is supplied only in the separately labelled ablation. It is forbidden in blind runs.
- An **OpenCV fold detector** is an additional deterministic candidate. Its thresholds and kernel sizes are fixed before holdout evaluation.
- **Methodological boundaries:** `k2pdfopt` 2.55 is excluded from the lossless-cut leaderboard because its reflow/re-rendering workflow changes page content rather than merely setting a CropBox. `Briss` 0.9 is excluded as an automatic candidate because its interactive/manual crop workflow does not provide blind batch inference; its maintenance hiatus since 2012 is an additional reproducibility risk.

## F2 — dedicated layout detectors

- **DocLayout-YOLO:** the reproducible starting checkpoint is `juliozhao/DocLayout-YOLO-DocStructBench`, file `doclayout_yolo_docstructbench_imgsz1024.pt`, repository revision **`8c3299a30b8ff29a1503c4431b035b93220f7b11`**, file-upload commit **`6ca187770140c08d9541a362670ad64b0f7f817f`**, LFS SHA-256 **`9a2ee0220fe3d9ad31b47e1d9f1282f46959a54e4618fce9cffcc9715b8286e2`**, size **40,709,302 bytes**. Source: Hugging Face model and tree APIs, queried 2026-12-18.
- Release comparison is mandatory: the upstream API returned **no GitHub releases** for `opendatalab/DocLayout-YOLO` on 2026-12-18; the listed model commit is from 2024. A purported October 2026 release is therefore **not pinned or assumed**; if a verifiable successor is supplied, it receives a separate candidate row with its own commit and checkpoint hash.
- **PP-DocLayoutV3** and **PP-DocLayoutV4** are separate candidates. Their exact model repository revisions and file hashes must be recorded at execution; a moving `latest` reference is not acceptable.

## F3a — modular suites exposing geometry boxes

- **MinerU2.5-Pro (1.2B)**.
- **Marker 2.2.1 + Surya 2.5**. The mode is pinned in every run: **650M VLM** and **20M rf-detr** are separate configurations and may not be aggregated under one result.
- **Docling with Granite Docling V2**, with the **500M** and **2.2B** variants evaluated separately.
- Admission requires machine-readable page/sub-page boxes with a documented coordinate system. Text or Markdown without those boxes is not a valid imposition result.

## F3b — compact end-to-end VLM parsers (1B–7B)

| Candidate | Benchmark-valid sub-page bounding boxes? | Protocol consequence |
|---|---|---|
| PaddleOCR-VL 1.8 | **Not established; treat as text/structure output until a box-producing run proves otherwise.** | No lossless CropBox result without independently validated coordinates. |
| GLM-OCR (~1B) | **No; OCR text output only for this protocol.** | Excluded from the geometry leaderboard. |
| olmOCR 2 (7B) | **No; document text/Markdown output only for this protocol.** | Excluded from the geometry leaderboard. |

A future box-capable version can be reconsidered only with exact model revision, schema, coordinate transform and a non-interpolating PDF crop demonstration.

## F4 and F5 — large VLMs and consensus

- **GLM 5.3 is expressly removed:** its configured route is text-only and cannot serve as a vision candidate.
- **F4 single-model candidates:** local **Qwen4-35B-A3B** (requires an active `--mmproj`), **Grok 4.7** through `xai-oauth`, **MiniMax-M4**, **Kimi K3.1-Pro**, and **GLM-5.4** only after a positive vision smoke test.
- **Gemini:** exact IDs are pinned from live discovery/smoke output. The tested configured IDs are `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-carbon`, `gemini-3.5-flash-lite` and `gemini-flash-lite-latest`; the OpenAI-compatible listing also exposes `google/gemini-4-hydrogen`. Aliases are never replaced by an unrecorded “latest” selection.
- **F5 consensus/ablation:** combine at most the independently successful F4 candidates. Agreement must concern geometry, not merely OCR text. Every member remains separately attributable; disagreement is `needs_review`, never majority-promoted without the NCC gate.
- Provider smoke tests prove image transport and a four-label reading response only. They do **not** prove reliable CropBox inference; that requires the benchmark proper.

## Additional exclusions

- **3D dewarping (UVDoc, DocTr++):** excluded because pixel deformation/re-rendering violates the lossless CropBox-cut requirement, even when visual page quality improves.
- **HTR (Kraken 7.3):** excluded because the investigation corpus (1975–2014) contains neither Fraktur nor manuscripts requiring handwritten-text recognition. This is a scope exclusion, not a claim that Kraken is generally unsuitable.

## Reproducibility and publication

Run `python3 scripts/check_repo_hygiene.py` before every commit; the linked pre-commit hook must block private paths, infrastructure aliases, private IPs, credentials, PDFs, binary content and files over 5 MiB. Reports and JSONL contain no local absolute paths. `ground_truth/corpus_manifest.jsonl` records work ID, year, short title, class, M/N, source SHA-256, BibTeX/Zotero key and, when directly evidenced, a URL-encoded source link on **lerndorf.univie.ac.at**. A missing direct link is `null`, never guessed.

The capability preflight is `scripts/preflight_capabilities.py`. It generates the same synthetic 400×400 four-quadrant PNG for every vision request, reads credentials dynamically from Hermes, emits JSON and Markdown, and never serializes endpoints or credentials. Remote discovery is read-only and the GPU machine is labelled `local-workstation` in public outputs.
