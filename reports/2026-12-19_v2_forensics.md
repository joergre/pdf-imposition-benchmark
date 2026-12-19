# v2 reproducibility, split coverage and rejection forensics

Date: 2026-12-19

## Scope and verification

This report covers the existing v2 artifacts, six selected `needs_review` cases,
F1 tool availability and a fresh local multimodal latency measurement. No v2
JSONL record was promoted or rewritten. All PDF/image measurements ran in the
designated worker environment; the public report contains no infrastructure
names, addresses or local paths.

The full suite ran after the code alignment:

```text
collected 31 items
31 passed in 0.27s
```

## 1. Executed-code alignment

The executed v2 matcher and the previously committed matcher had these hashes:

```text
11aa0baa6a8651bbe435275973202ed741ee52864110ce1ae49206e34fb51fef  executed
c6a392c844c21cad470d40fdafa710cca5a7d4352cdf80ccead31ae0339a7e69  previously committed
```

The complete unified diff has three semantic groups:

1. The later version factors the coarse sweep into `_sweep_rotations()` and
   restricts every fine-grid NCC call to a moving window around the current
   winner. The executed version scans the full source sheet in the fine grid.
2. On a cached-prior miss, the later version tries a cached-rotation-only sweep
   and can return it before the unrestricted rotation sweep. The executed
   version always falls through to the unrestricted sweep.
3. The later version refines only the strongest coarse slot candidate and passes
   the prior into that refinement. The executed version refines the two
   strongest candidates without passing the prior.

These changes can alter selected boxes and scores; this is not a pure refactor.
For reproduction of the **existing v2 JSONL**, the executed hash is the
fachlich authoritative version. The committed matcher has therefore been
aligned byte-for-byte to `11aa0baa…` for the prospective v0.2.1 source snapshot.
A zero-line `diff -u` and identical SHA-256 hashes verify the alignment. The
window/narrow-sweep optimization would require a separately versioned full rerun
before its artifacts could be mixed with v2.

## 2. Exact v2 class coverage

### All 80 reconstructed works

| Class | Eligible works | Complete works | Numeric NCC accepts | Verified blanks | `needs_review` |
|---|---:|---:|---:|---:|---:|
| `1->1` | 25 | 19 | 751 | 1 | 60 |
| `2->1` | 34 | 3 | 392 | 1 | 4,145 |
| `2->1 (90°)` | 5 | 0 | 68 | 2 | 138 |
| `4->1` | 16 | 1 | 167 | 21 | 108 |
| **Total** | **80** | **23** | **1,378** | **25** | **4,451** |

### Dev and holdout artifacts

| Split | Class | Works | Source sheets | Target pages | Numeric accepts | Verified blanks |
|---|---|---:|---:|---:|---:|---:|
| dev | `1->1` | 11 | 350 | 350 | 350 | 0 |
| dev | `2->1` | 2 | 97 | 97 | 97 | 0 |
| dev | `2->1 (90°)` | 0 | 0 | 0 | 0 | 0 |
| dev | `4->1` | 1 | 3 | 12 | 10 | 2 |
| **dev total** | | **14** | **450** | **459** | **457** | **2** |
| holdout | `1->1` | 8 | 384 | 384 | 383 | 1 |
| holdout | `2->1` | 1 | 12 | 24 | 23 | 1 |
| holdout | `2->1 (90°)` | 0 | 0 | 0 | 0 | 0 |
| holdout | `4->1` | 0 | 0 | 0 | 0 | 0 |
| **holdout total** | | **9** | **396** | **408** | **406** | **2** |

**Coverage answer:** `2->1 (90°)` is absent from both sets. `4->1` occurs only
in dev (one work, three sheets, twelve target pages) and is absent from holdout.
Thus the current split is not class-complete and cannot support a four-class
holdout estimate.

The 23 complete works are:

- `1->1`, dev (11): `Meder_1982_Interaktionsanalyse`,
  `Meder_1982_Operationsanalyse`, `Meder_1984_WittgensteinoderdiePoetikderPostmodernen`,
  `Meder_1998_Wissensorganisation_StudienbriefzumwissenschaftlichenStudiengangCongress_undTagungsmanagement`,
  `Meder_2001_Computerspiele_Theorie`, `Meder_2009_Assurance`,
  `Meder_2009_Prüfungsverfahren`, `Meder_2009_Qualitätssicherung`,
  `Meder_2013_Habitus`, `Meder_2014_DasMediumalsFaktizitätderWechselwirkungvonIchundWelt`,
  `Meder_2014_EinleitungPerspektivenderMedienbildung`.
- `1->1`, holdout (8): `Meder_1982_DieResultatederUntersuchung`,
  `Meder_1993_InformationTechnologyinEducationinGermanyasaWhole`,
  `Meder_2001_Computerspiele_Vorwort`, `Meder_2007_Kontingenz`, `Meder_2009_RQCC`,
  `Meder_2015_ComputerspieleinderKinderkultur`, `Meder_2015_Technologien`,
  `Meder_2020_Chapter_BildungUndDaten-Kapitalismus`.
- `2->1`, dev (2): `Meder_1975_Prinzip_OCR`,
  `Meder_1982_Familyresemblanceandempiricalclassification`.
- `2->1`, holdout (1): `Meder_2014_EmpirievonProzessen`.
- `4->1`, dev (1): `Meder_1978_Metrisierung`.

## 3. Six rejection forensics

For each requested non-`1->1` class, the two highest-scoring rejected pages were
selected deterministically. Reconstruction with the executed hash reproduced
all six original NCC values exactly. SIFT used L2 ratio matching at 0.75;
RANSAC used a 1.5-pixel threshold. The v2.1 candidate gate is **at least 40
inliers and RMS reprojection error below 1.5 pixels**, evaluated independently
of the v2 NCC gate.

| Class | Work / source sheet / target | v2 NCC | Inliers | RMS px | Affine angle | Raw crop NCC | Otsu NCC | Stretch NCC | Best ±3° deskew | Warped NCC |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `2->1` | `Meder_1977_AnsaetzeZurProzessanalyseDesUnterrichts` / 11 / 22 | 0.919400 | 2,915 | 0.132 | +0.00046° | 0.919398 | 0.844888 | 0.923628 | 0.0° / 0.919398 | 0.948214 |
| `2->1` | `Meder_1988_MicrosoftRBaseSystemRelationaleDatenbank` / 51 / 100 | 0.919341 | 1,938 | 0.191 | −0.00130° | 0.916844 | 0.815661 | 0.919230 | 0.0° / 0.916844 | 0.926716 |
| `2->1 (90°)` | `Meder_1996_SimulationderGewichtungheterogenerArgumente` / 8 / 15 | 0.917104 | 1,707 | 0.432 | +0.01889° | 0.917107 | 0.831029 | 0.917699 | 0.0° / 0.917107 | 0.928256 |
| `2->1 (90°)` | `Meder_1988_SprachspieleundFamilienähnlichkeit` / 14 / 26 | 0.916272 | 2,776 | 0.082 | +0.00066° | 0.916272 | 0.862432 | 0.916660 | 0.0° / 0.916272 | 0.948688 |
| `4->1` | `Meder_1978_Operationalisierung` / 3 / 9 | 0.919889 | 2,062 | 0.219 | −0.00082° | 0.919436 | 0.856834 | 0.921454 | 0.0° / 0.919436 | 0.966172 |
| `4->1` | `Meder_1978_Physikalismus` / 3 / 9 | 0.919421 | 3,195 | 0.254 | +0.00110° | 0.918760 | 0.848103 | 0.920487 | 0.0° / 0.918760 | 0.962010 |

Measured conclusion for these six cases:

- The box geometry is strongly corroborated; all six pass the proposed feature
  gate with large margins. Their low raw NCC is not evidence of a geometry miss.
- A ±1–3° deskew error is ruled out for this sample: the best tested angle is
  0° throughout, and the fitted affine angles are below 0.02° in magnitude.
- Otsu binarization lowers every score. Percentile stretching crosses 0.92 in
  only four of six cases and is not a general explanation or remedy.
- The PDFs contain mixed 8-bit image layers and 1-bit layers, while matching is
  performed on 8-bit grayscale renders. The controlled improvements after the
  subpixel affine warp, together with zero deskew gain and worse binarization,
  identify **subpixel/raster-phase alignment and resampling** as the measured
  dominant cause in this sample, not binarization or a true large-angle skew.

`scripts/v2_forensics.py` implements the summary, selection and independent
proof. It accepts `--jobs 1..12`; the six-case run used `--jobs 12`. Five focused
tests cover deterministic selection, split counting, a scaled/1.25° synthetic
SIFT proof, fail-closed blank input and the bounded deskew probe. A full v2.1
corpus run remains a separate future batch; no such batch was launched here.

## 4. F1 setup and ScanTailor CLI finding

On the designated F1 host, the verified outputs are:

```text
unpaper --version
7.0.0

pdfcropmargins --version
pdfCropMargins 2.2.1
```

The installed distribution package is `unpaper 7.0.0-3build1`; pdfCropMargins is
isolated in its own virtual environment. No inference service was restarted.

ScanTailor Advanced **1.2.1 does not contain a headless batch CLI target**:
`QT_QPA_PLATFORM=offscreen` would only select a Qt platform plugin and cannot
create the missing batch-processing entry point. Primary-source evidence:

- Tag: <https://github.com/ScanTailor-Advanced/scantailor-advanced/tree/v1.2.1>,
  peeled commit `5eaac1884cdcabb6514bd632114f688631bd8dbc`.
- `src/CMakeLists.txt` adds `foundation`, `math`, `imageproc`, `dewarping`,
  `core` and `app`, but no `cli` directory:
  <https://github.com/ScanTailor-Advanced/scantailor-advanced/blob/v1.2.1/src/CMakeLists.txt>.
- `src/app/CMakeLists.txt` defines only the GUI executable `scantailor-advanced`
  from `gui_only_sources`, including `MainWindow.cpp` and `main.cpp`:
  <https://github.com/ScanTailor-Advanced/scantailor-advanced/blob/v1.2.1/src/app/CMakeLists.txt>.
- The upstream issue records the maintainer's statement that the old CLI needs
  rework and does not work correctly:
  <https://github.com/4lex4/scantailor-advanced/issues/1#issuecomment-340289801>.

A local GUI build was not forced: the host inventory lacks `cmake`, qmake and
pkg-config, and no additional system packages were authorized. Consequently
ScanTailor Advanced 1.2.1 is **not an executable blind F1 batch candidate** in
this setup. No GUI-automation or offscreen workaround is substituted.

## 5. Fresh multimodal latency note

The same deterministic 400×400 PNG and `max_tokens=512` were used. The fresh
baseline returned HTTP 200, the correct four labels and these server metrics:

| Variant | Wall s | Prompt tokens / uncached | Prompt ms | Completion tokens | Predicted ms | Reasoning chars | Response |
|---|---:|---:|---:|---:|---:|---:|---|
| default | 2.533 | 186 / 182 | 549.069 | 123 | 1,790.934 | 415 | `Q1 Q2 Q3 Q4` |
| `chat_template_kwargs.enable_thinking=false` | 0.718 | 187 / 183 | 528.855 | 9 | 160.362 | 0 | `Q1 Q2 Q3 Q4` |

The keyword is supported and materially lowers latency in this measurement by
removing reasoning generation while preserving the response. The image prompt
contains 146 more usage tokens than the text-only control (187 versus 41).

The earlier **30.428 s cannot be decomposed retroactively**: its response did not
retain `timings`/`usage`, and the fresh run is not latency-equivalent (warm cache,
variable reasoning length). The fresh baseline—not a fabricated reconstruction
of the old run—is therefore the valid timing evidence. A one-token image control
and a one-token text control were also executed, but their prompt caches (183 and
13 tokens respectively) make them unsuitable as cold image-encoding estimates.
