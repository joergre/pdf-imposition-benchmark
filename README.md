# pdf-imposition-benchmark

Reproducible ground truth for four scanned-page imposition classes. See `PROTOCOL.md` for the fixed NCC gate, exclusions and split. The repository intentionally stores no PDFs or machine-specific paths.

## Tests

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_repo_hygiene.py --all
```

The matcher requires PyMuPDF, OpenCV and NumPy. Supply corpus, reference cache, output directory and inventory JSON through the four `BENCHMARK_*` variables documented in `scripts/build_ground_truth.py`.
