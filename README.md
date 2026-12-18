# pdf-imposition-benchmark

Reproducible ground truth for four scanned-page imposition classes. See `PROTOCOL.md` for taxonomy v2, the fixed NCC gate, exclusions and split. The repository intentionally stores no PDFs or machine-specific paths.

## Tests and hygiene

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_repo_hygiene.py
```

The matcher tests require PyMuPDF, OpenCV and NumPy. Supply corpus, reference cache, output directory and inventory JSON through the four `BENCHMARK_*` variables documented in `scripts/build_ground_truth.py`.

## Capability preflight

The preflight uses only the Python standard library plus optional PyYAML for Hermes configuration. It creates a synthetic 400×400 PNG, checks configured vision providers and optionally performs read-only SSH discovery. Credentials are resolved at runtime and are never written to reports.

```bash
python3 scripts/preflight_capabilities.py --help
python3 scripts/preflight_capabilities.py --remote-host '<ssh-alias>'
```

Outputs default to `reports/preflight_capabilities.json` and `reports/preflight_capabilities.generated.md`. A smoke-test PASS requires both HTTP 200 and all four labels (`Q1 Q2 Q3 Q4`); it is not a geometry-quality result.
