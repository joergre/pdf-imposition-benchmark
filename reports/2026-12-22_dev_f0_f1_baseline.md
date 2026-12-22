# Dev-Baseline F0/F1 — Fehlerforensik (2026-12-22)

STATUS: fertig

Alle Läufe auf dem ocr-worker, ausschließlich Dev (22 Werke, 392 Bögen,
461 GT-Zielseiten). `ground_truth_holdout.jsonl` wurde nicht angefasst.
Verifikation: `verifier/verify_pdf_split.py --ocr-mode full`
(`OMP_THREAD_LIMIT=1`) gegen `data/gt_ocr_cache_dev` (461 Einträge).
Alle Methoden: `cost_usd: 0.0`, `tokens_in: 0`, `tokens_out: 0`,
`source_page_idx` 0-basiert.

Hinweis zur Lesbarkeit: Die Klassen-Zusammenfassung `by_class` im
Verifier-Report gibt bei `sheet_verified_pass_rate` versehentlich den
Gesamtwert aus; die nachfolgenden Klassen-Werte sind daher aus den
`per_sheet_*.jsonl` neu aggregiert (Gesamtwerte identisch).

## Gesamtergebnisse (392 Bögen, außer Legacy: 49 Vorhersagen / 343 fehlend)

| Run | pass | em_split | em_order | BCLR GT-OCR | BCLR MD | overcrop | false_split |
|---|---:|---:|---:|---:|---:|---:|---:|
| f0_identity_1up | 0.8571 | 0.8571 | 0.0000 | 0.00000 | 0.02174 | 0.1378 | 0.0357 |
| f0_naive_5050 | 0.0561 | 0.0587 | 0.8302 | 0.00657 | 0.01449 | 0.8827 | 0.8648 |
| f0_historical_legacy | 0.1173 | 0.1173 | 0.1887 | 0.00018 | 0.00000 | 0.8750 | 0.0051 |
| f1_pdfcropmargins | 0.6760 | 0.8546 | 0.0000 | 0.00000 | 0.00505 | 0.3163 | 0.0153 |
| f1_unpaper_blind | 0.6582 | 0.6582 | 0.3962 | 0.00001 | 0.01481 | 0.3112 | 0.2500 |
| f1_unpaper_osd | 0.6582 | 0.6582 | 0.3962 | 0.00001 | 0.01481 | 0.3138 | 0.2781 |
| f1_unpaper_oracle_ablation | 0.6582 | 0.6582 | 0.4151 | 0.00001 | 0.01481 | 0.3138 | 0.2781 |
| f1_opencv_proj | 0.0357 | 0.0778 | 0.4151 | 0.00275 | 0.02899 | 0.9592 | 0.9082 |

`f1_unpaper_oracle_ablation` trägt `is_oracle_ablation: true` in jeder
Vorhersage und im `summary_*.json`; `stats.json` listet es unter
`oracle_ablations`. R-Statistik: `STATS_OK sheets=3136` (8 × 392),
Cluster-Bootstrap B=10000, fig1–fig4 (SVG im Repo, PNG auf dem ocr-worker), Tabellen in
`results/tables/`.

## Fehlerforensik pro Klasse (pass / em_split, aus per_sheet)

| Run | 1->1 (236) | 2->1 (122) | 2->1 (90°) (26) | 4->1 (8) |
|---|---|---|---|---|
| f0_identity_1up | 1.000 / 1.000 | 0.820 / 0.820 | 0.000 / 0.000 | 0.000 / 0.000 |
| f0_naive_5050 | 0.000 / 0.000 | 0.180 / 0.180 | 0.000 / 0.038 | 0.000 / 0.000 |
| f1_pdfcropmargins | 0.699 / 0.996 | 0.820 / 0.820 | 0.000 / 0.000 | 0.000 / 0.000 |
| f1_unpaper_blind | 0.962 / 0.962 | 0.254 / 0.254 | 0.000 / 0.000 | 0.000 / 0.000 |
| f1_unpaper_osd | 0.962 / 0.962 | 0.254 / 0.254 | 0.000 / 0.000 | 0.000 / 0.000 |
| f1_unpaper_oracle_ablation | 0.962 / 0.962 | 0.254 / 0.254 | 0.000 / 0.000 | 0.000 / 0.000 |
| f1_opencv_proj | 0.038 / 0.038 | 0.041 / 0.172 | 0.000 / 0.019 | 0.000 / 0.000 |

- **1->1:** Identity ist perfekt. pdfcropmargins erreicht em_split 0.996,
  fällt aber durch Overcrop (0.301 der Bögen) auf pass 0.699. Unpaper
  (Ink-Bounding-Box) ist am besten (0.962). naive_5050 und opencv_proj
  erzeugen systematisch falsche Splits (false_split ≈ 0.96–0.98).
- **2->1:** Identity (ein Schnitt) deckt die 100 Ein-Ziel-Bögen ab
  (0.820) und scheitert an den 22 Zwei-Ziel-Bögen (k_eq). naive_5050 hat
  die richtige K und Ordnung (em_order 1.0), aber die blinde 0.5-Linie
  verfehlt die echten Schnitte (em_split 0.180, overcrop 0.795).
  Unpaper findet den Falz-Gutter oft, aber die Ink-Boxen sind zu eng /
  falsch zugeordnet (em_split 0.254, false_split 0.73). opencv_proj
  erkennt den Falz selten (k_eq 0.172).
- **2->1 (90°):** Alle Baselines versagen (pass 0.0). naive_5050 hat
  K/Ordnung (k_eq 0.885), scheitert an Rotation und Schnittlage.
  OSD und Oracle-Ablation ändern am Gesamtergebnis nichts
  (pass/em_split identisch); die Ablation verbessert nur k_eq
  (0.115 → 0.308) und em_order (0.0 → 0.043), nicht aber IoU ≥ 0.50
  bzw. Rotation exakt — Orientierung allein ist nicht der Engpass,
  die Schnittlage nach Pre-Rotation ist es. opencv_proj erkennt die
  Klasse fast nie (k_eq 0.846, aber em_split 0.019).
- **4->1:** Keine Baseline erreicht einen Treffer (n=8, kleinste Klasse).
  Alle K=1- oder K=2-Methoden scheitern an k_eq; naive_5050/opencv_proj
  splitten falsch (false_split 0.63–0.75).

## Legacy-Teilmenge

`tmp-alter-schnitt-*` existiert nur für 3 Werke (49 Bögen: 29 + 7 + 13),
nicht für alle 22. `f0_historical_legacy` ist daher eine separate
Auswertung über diese 49 Bögen (im 392er-Verifier: 343 fehlende
Vorhersagen). Auf den vorhandenen Bögen: 1->1 pass 0.153 (36/236 GT-Bögen
mit Vorhersage, Rest fehlend), 2->1 pass 0.082. Die historischen
Schnitte sind eng an die echten GT-Boxen angelegt (BCLR GT-OCR 0.00018),
fallen aber an Overcrop (0.875) und fehlender Abdeckung durch.

## Artefakte

- `harnesses/f0_naive/run_f0.py`, `harnesses/f1_classical/run_f1.py`,
  `harnesses/common.py`
- `results/dev_runs/f0_f1/` (predictions, per_sheet, Reports, summaries)
- `results/plots/` (fig1–fig4 SVG, stats.json; PNGs nur auf dem ocr-worker), `results/tables/`
- Tests: `tests/test_harnesses_f0_f1.py` — 6 passed auf dem ocr-worker.
