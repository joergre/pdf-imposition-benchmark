# Verifier

Formal verifier for PDF-split predictions, run on the OCR worker
(neutral name: `ocr-worker`; corpus location passed via `--corpus-dir`).
No host-specific paths are stored in this repository.

## Files

- `verify_pdf_split.py` — scoring (geometry, ink, OCR-BCLR).
- `build_gt_ocr_cache.py` — one-time deterministic GT OCR cache.
- `install_root_gate.sh` — prerequisite gate artifact for root installs.
  It is reviewed, **not executed with sudo** during development; it
  changes nothing itself.

## Prediction schema (strict)

One JSON object per source sheet:

```json
{"run_id": "…", "family": "…", "split": "dev", "werk_id": "…",
 "source_page_idx": 0, "abstained": false, "latency_ms": 100.0,
 "cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0,
 "predicted_cuts": [{"order_idx": 0, "bbox_norm": [0, 0, 1, 1], "rotation_deg": 0}]}
```

`source_page_idx` is **0-based** (`source_page_idx == source_page - 1`;
GT `source_page` is 1-based). Missing fields, duplicate `order_idx`,
out-of-range boxes or wrong types abort with exit code 2.
Ground-truth sheets without a prediction are counted as failures
(`missing_prediction_sheet`).

## Metrics

- Matching: bipartite assignment (`scipy.optimize.linear_sum_assignment`)
  on IoU, kept only for IoU >= 0.25. `is_blank_target` entries are
  excluded from `expected_cuts`.
- `em_split` per cut: 1 iff `K_pred == K_gt`, matched IoU >= 0.50 and
  `rotation_deg` matches GT `rotation` (mod 360).
- `kendall_tau` over matched `target_page` order vs. GT order;
  `em_order` (0/1, only for `K_gt >= 2`): predicted order equals GT order.
- Ink geometry (150 DPI grayscale): Otsu dark pixels, 2x2 morphological
  opening, 1.5 % edge margin excluded; fallback to the inner 90 % core
  box when fewer than 50 ink pixels remain. `ink_inclusion_recall` (IIR),
  `overcrop_flag` (IIR < 0.995), `neighbor_bleed_rate` (NBR: ink inside
  the predicted box but outside the GT box, relative to ink inside the
  predicted box), `false_split_flag` (unmatched predicted cut with
  >= 50 ink pixels).
- BCLR (OCR): predicted and GT cuts are cropped losslessly via
  PyMuPDF CropBox + `set_rotation`, rendered at 300 DPI grayscale and
  OCRed with `tesseract -l deu --psm 6`. `bclr_vs_gt_ocr` (primary,
  vs. `build_gt_ocr_cache.py` cache) and `bclr_vs_md` (secondary, vs.
  `md/seite_XXX.md` when present) are deletion rates over the first
  5 and last 5 non-whitespace characters of each reference line, using
  Levenshtein deletions.
- `--ocr-mode off`: OCR metrics are `null`. `auto`: OCR only if cache
  and tesseract are available, else `null` with a warning. `full`:
  aborts if cache or tesseract is missing.
- `sheet_verified_pass`: 1 iff all cuts have `em_split == 1`, no
  `overcrop_flag`, no `false_split_flag`, and every computed
  `bclr_vs_gt_ocr` is 0.
- The summary report contains SHA-256 hashes of `--ground-truth`,
  `--predictions` and `verify_pdf_split.py` itself.

## Usage

```sh
python build_gt_ocr_cache.py --ground-truth GT_JSONL --corpus-dir CORPUS_DIR \
    --cache-dir CACHE_DIR --jobs 2
python verify_pdf_split.py --ground-truth GT_JSONL --predictions PRED_JSONL \
    --corpus-dir CORPUS_DIR --gt-ocr-cache CACHE_DIR \
    --output-report REPORT_JSON --output-per-sheet SHEET_JSONL \
    --ocr-mode auto --jobs 2
```

Use `--jobs 2` for OCR on the worker: parallel tesseract instances
thrashed (120 s timeouts at `--jobs 8`); `--jobs 2` completed the
cache in 8.41 s.

## Statistics

`../results/stats_and_plots.R` reads `per_sheet_*.jsonl` and
`summary_*.json` from `--input-dir` (default `results/raw_runs`),
writes plots (SVG + PNG 300 DPI) and Markdown/booktabs tables to
`--output-dir/tables/` (default `results/tables/`), with
`--lang de|en`. Cluster bootstrap on `werk_id` (B = 10000,
seed 20261222), exact McNemar, cluster permutation (10,000) and
paired Wilcoxon tests with Holm-Bonferroni adjustment.
