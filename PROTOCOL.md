# Protocol — PDF imposition ground truth

## Research design

The benchmark reconstructs the page cut, rotation and scale between a scanned source sheet and its previously produced single-page reference PDFs. The authoritative corpus classification contains 164 works in four classes: **1->1**, **2->1**, **2->1 (90°)** and **4->1**. A class is assigned at work level and is never inferred from the image matcher.

The fixed acceptance threshold is **`cv2.TM_CCOEFF_NORMED >= 0.92`**. Lower scores remain `needs_review`; they are not silently promoted. Verified blank pages are the sole explicit exception to numeric NCC and carry `match_method: "blank_page_verified"`. Dev/holdout assignment is stratified by class at work level with seed **20261218** (per-class offsets 0–3), rounded 60/40 split, and no work appears on both sides.

## Inputs and exclusion rules

Inputs are source PDFs, reference single-page PDFs and the reviewed 164-work class table. Exclude works that are born-digital/native text, DOS-frame exports, placeholder one-page root PDFs, symlink aliases, works without an unambiguous readable source PDF, and works without a complete reference-page set. The resulting v1 baseline contains 80 scan works and 5,854 target pages. All source inputs are read-only. Runtime locations are supplied only through `BENCHMARK_CORPUS_DIR`, `BENCHMARK_REF_DIR`, `BENCHMARK_OUT_DIR` and `BENCHMARK_INVENTORY`.

## Measurements

For every target page record MediaBox, CropBox, PDF page rotation, embedded image dimensions and effective image DPI. Estimate rotation in `{0,90,180,270}`, anisotropic scale `(s_x,s_y)`, and a normalized source box `[x0,y0,x1,y1]`. `rotation` rotates the target into source-sheet orientation; `cut_rotation` is its inverse. Version 1 used fixed 100-DPI template matching and accepted only 999/5,854 target pages. Version 2 adds blank-page verification, page geometry, AKAZE feature matching with RANSAC affine estimation, and deterministic coarse-to-fine multi-scale NCC.

## Reproducibility and publication

Run `scripts/check_repo_hygiene.py` before every commit; the linked pre-commit hook must block private paths, infrastructure aliases, private IPs, credentials, PDFs, binary content and files over 5 MiB. Reports and JSONL contain no local absolute paths. `ground_truth/corpus_manifest.jsonl` records work ID, year, short title, class, M/N, source SHA-256, BibTeX/Zotero key and, when directly evidenced, a URL-encoded source link on **lerndorf.univie.ac.at**. A missing direct link is `null`, never guessed.
