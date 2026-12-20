# Test-PDF-Stack — verbindliche Definition

## 1. Gesamtumfang und Pipeline-Basis

Dieser Test-PDF-Stack ist auf den Git-Tag **`v0.2.2-ground-truth`** mit dem Commit **`7b106a265acc14f4b457f6f83b0f5a67a2a260df`** festgepinnt. Grundlage sind die in diesem Stand versionierten Ground-Truth-Dateien; spätere Pipeline- oder Exportänderungen gehören nicht zu dieser Definition.

- **Qualifizierter Korpus:** 80 Scan-Werke mit **5.854 Zielseiten**.
- **Vier-Klassen-Gate:** 35 vollständige Werke mit **941 Quellbogen-Zeilen** und **1.048 belegten Zielseiten**.
- **Vollständigkeitskriterium:** Ein Werk ist nur dann im Gate, wenn alle `M` Quellbogen erfasst sind, kein Verarbeitungsfehler vorliegt und keine Zielseite mehr `needs_review: true` trägt. Unvollständige Werke werden nicht in Dev oder Holdout exportiert.
- **Split:** werkweise und klassen-stratifiziert, Seed **20261218**, klassenweise Offsets 0–3, gerundeter 60/40-Split. Kein Werk liegt in beiden Splits.
- **Automatik-Gate:** numerische Akzeptanz grundsätzlich bei `cv2.TM_CCOEFF_NORMED >= 0.92`; verifizierte Leerseiten sind die ausdrücklich ausgewiesene Ausnahme. Der eine manuelle Override ist separat gekennzeichnet und keine Schwellenwertänderung.
- **Zeilenbedeutung:** Eine JSONL-Zeile in Dev/Holdout repräsentiert einen **Quellbogen** (`source_page`) mit seinen Zielseiten unter `targets`, nicht eine einzelne Zielseite. `M` ist die Zahl der Quellbogen, `N` die Zahl der Zielseiten eines Werks.

Methodik und Ausschlussregeln sind in [`PROTOCOL.md`](../PROTOCOL.md) festgelegt; der ausführliche v2.3-Lauf ist in [`reports/2026-12-20_ground_truth_report_v2_3.md`](../reports/2026-12-20_ground_truth_report_v2_3.md) belegt.

## 2. Vier-Klassen-Taxonomie und Gate-Abdeckung

| Klasse | Qualifizierte Werke | Vollständige Werke im Gate | Dev | Holdout | Gate-Minimum |
|---|---:|---:|---:|---:|---|
| `1->1` | 25 | 21 | 13 | 8 | je Split mindestens 2 |
| `2->1` | 34 | 6 | 4 | 2 | je Split mindestens 2 |
| `2->1 (90°)` | 5 | 3 | 2 | 1 | Dev mindestens 2; Holdout mindestens 1 bei genau 3 vollständigen Werken |
| `4->1` | 16 | 5 | 3 | 2 | je Split mindestens 2 |
| **Summe** | **80** | **35** | **22** | **13** | **PASS in allen vier Klassen** |

Die Klasse wird auf Werksebene aus der geprüften Klassifikation übernommen und nicht aus dem Bild-Matcher abgeleitet.

## 3. Ausschlüsse aus dem 164-Werke-Bestand

Die Ausgangs-Kreuztabelle [`reports/2026-12-18_kreuztabelle-164-layout-vs-vps.md`](../reports/2026-12-18_kreuztabelle-164-layout-vs-vps.md) enthält 164 klassifizierte Werke. Für den Test-PDF-Stack gelten folgende Abgrenzungen:

| Ausschluss | Zählung und Abgrenzung |
|---|---|
| `nativ_text` / born-digital | **13 Werke**: 11 in `1->1`, 1 in `2->1`, 1 in `2->1 (90°)`, 0 in `4->1`. Diese Werke gehören nicht zum Scan-Korpus. |
| DOS-Frame-Exporte | **0 Fälle in der 164er-Kreuztabelle**. Die Ausschlussregel bleibt dennoch verbindlich: Ein etwaig später identifizierter DOS-Export wird nicht qualifiziert. |
| 1-seitiger Platzhalter | **1 Werk**: `Meder_1989_KognitiveEntwicklunginZeitgestalten`, Klasse `1->1`, `M=1`, `N=393`, in der Kreuztabelle als „Sonderfall Platzhalter-Root-PDF“ markiert. Das eine Platzhalterblatt wird nicht als Repräsentation des 393-seitigen Referenzbestands verwendet. |
| Übrige nicht qualifizierte Fälle | **70 Werke** erfüllen mindestens eine weitere Regel aus `PROTOCOL.md` nicht: Symlink-Alias, kein eindeutig lesbares Quell-PDF, unvollständiger Referenzseitenbestand oder noch offene/nicht vorhandene Referenzzuordnung. |

Damit verbleiben **80 der 164 Werke** im qualifizierten Scan-Korpus. Die Kreuztabelle dokumentiert den Ausgangsbestand; allein die 80 Einträge in `ground_truth/corpus_manifest.jsonl` definieren die Stack-Mitgliedschaft.

## 4. Exakter Export und SHA-256-Manifest

Die folgenden SHA-256-Summen beziehen sich auf die unveränderten Datei-Bytes im Basis-Commit. „Zeilen“ bei Dev/Holdout bedeutet Quellbogen-Datensätze; die Zielseitenzahl ist separat ausgewiesen.

| Datei | Zeilen | Werke | Zielseiten / Overrides | SHA-256 |
|---|---:|---:|---:|---|
| `ground_truth/ground_truth_dev.jsonl` | 392 | 22 | 461 Zielseiten | `a71782af8c997b6af00862f74fa9a83998dc2ffdd6e3a63a38e39e81cfe82187` |
| `ground_truth/ground_truth_holdout.jsonl` | 549 | 13 | 587 Zielseiten | `65ed08c4fe5fde195ac67c0c258a990f1c5331cdaa23df374bf7d7773aaa0218` |
| `ground_truth/manual_reviews.jsonl` | 1 | 1 | 1 Override | `7b88bafd3ca2133991cf8906a471b452cb46d17b025d2d8b69a7d84ecadd5fb8` |
| `ground_truth/corpus_manifest.jsonl` | 80 | 80 | 5.854 Zielseiten im Gesamtkorpus | `476031a3dc8ea0619d9fdf54b8e34ad658f03b0f3c2aa39a9b84bbec1663fa27` |

Reproduktion im Repository-Wurzelverzeichnis:

```bash
git checkout v0.2.2-ground-truth
git rev-parse HEAD
sha256sum ground_truth/ground_truth_dev.jsonl \
  ground_truth/ground_truth_holdout.jsonl \
  ground_truth/manual_reviews.jsonl \
  ground_truth/corpus_manifest.jsonl
wc -l ground_truth/ground_truth_dev.jsonl \
  ground_truth/ground_truth_holdout.jsonl \
  ground_truth/manual_reviews.jsonl \
  ground_truth/corpus_manifest.jsonl
```

Erwarteter Commit: `7b106a265acc14f4b457f6f83b0f5a67a2a260df`. Erwartete Zeilenzahlen: **392 / 549 / 1 / 80**.

## 5. Automatik und expliziter Manual-Review-Override

Die Belegweg-Spalte der Werktabelle zählt **Zielseiten je Pipeline-Stufe**. Die Zuordnung erfolgt aus den versionierten Zielseitenfeldern:

| Belegstufe | Zielseiten im 35-Werke-Gate | Eindeutige Datengrundlage |
|---|---:|---|
| **v2 automatisch** | 957 | `multiscale_ncc`, `direct_pdf_bbox_verified` oder `blank_page_verified` |
| **v2.1 automatisch** | 83 | `sift_ransac_warped_ncc` oder `sift_ransac_sparse_page`, jeweils ohne `fallback_stage: 4` |
| **v2.2 automatisch** | 7 | `fallback_stage: 4` und `fallback_dpi: 200` |
| **v2.3 radiometrisch automatisch** | 0 | Der radiometrische Pfad erzeugte keinen Accept; es wurde keine Radiometrie-Schwelle gelockert. |
| **Explizites manuelles Review** | 1 | `match_method: manual_review_verified` |
| **Summe** | **1.048** | 461 Dev-Zielseiten + 587 Holdout-Zielseiten |

Der einzige Override betrifft **`Meder_1988_SprachspieleundFamilienähnlichkeit`, Bogen 16 / Zielseite 30**. Er ist ausschließlich über den exakten Schlüssel `(work_id, source_page, target_page)` in `ground_truth/manual_reviews.jsonl` freigegeben:

- Box `[0.099083, 0.412143, 0.900701, 0.793476]`, Rotation `90°`, `needs_review: false`.
- Explizite Sichtprüfung am Kontaktbogen; Befund: **Rand-NCC-Artefakt**.
- Evidenz: **4.407 SIFT-Inlier**, **RMS 0,221 px** (gespeichert: `0.221320`).
- Keine Änderung an NCC-, Sobel- oder CLAHE-Schwellen; keine anderen Seiten werden durch diesen Eintrag ersetzt oder automatisch mitfreigegeben.

## 6. Vollständige Gate-Werktabelle (35 Werke)

`M/N` bezeichnet Quellbogen/Zielseiten. Die Angaben zu Quell-PDF-SHA256 und öffentlichem Direktlink sind unverändert aus `ground_truth/corpus_manifest.jsonl` übernommen. **32 der 35 Gate-Werke haben einen Lerndorf-Direktlink; bei 3 Werken ist der Manifestwert `null`.** Fehlende Links werden nicht ergänzt oder geraten.

| Werk-ID | Klasse | Split | M/N | Belegweg (Zielseiten) | Quell-PDF-SHA256 | Öffentlicher Direktlink |
|---|---|---|---:|---|---|---|
| `Meder_1982_Operationsanalyse` | 1->1 | Dev | 67/67 | Automatik: v2 (67) | `7b2b6094f46455cbe3f0b06edb2e12d269de556b7a7a1a5a7863448d3960352c` | https://lerndorf.univie.ac.at/privat/Meder_1982_Operationsanalyse.pdf |
| `Meder_1984_WittgensteinoderdiePoetikderPostmodernen` | 1->1 | Dev | 6/6 | Automatik: v2 (6) | `f9ceb567b8d9b72107edb235c876d59a1dade47d4368d4262691056c78b40a61` | https://lerndorf.univie.ac.at/privat/Meder_1984_WittgensteinoderdiePoetikderPostmodernen.pdf |
| `Meder_1993_InformationTechnologyinEducationinGermanyasaWhole` | 1->1 | Dev | 29/29 | Automatik: v2 (29) | `0c7eae5f1cbe828f38ae3f63459840407b76d4e912df29962a8e1e72dd4a68d7` | — (kein öffentlicher Direktlink im Manifest) |
| `Meder_1995_Multimedia_eineHerausforderungfürdieBildungoderLesenundSchreibeninderInformationsgesellschaft` | 1->1 | Dev | 7/7 | Automatik: v2 (6), v2.1 (1) | `01abf4ab8f245375eb77508909f0fb37a165760378fb996c731443a2eb84b7b6` | https://lerndorf.univie.ac.at/privat/Meder_1995_Multimedia_eineHerausforderungf%C3%BCrdieBildungoderLesenundSchreibeninderInformationsgesellschaft.pdf |
| `Meder_1998_Wissensorganisation_StudienbriefzumwissenschaftlichenStudiengangCongress_undTagungsmanagement` | 1->1 | Dev | 29/29 | Automatik: v2 (29) | `368781a8a8edcfefe90f63876fb385261737a6761775059bc382895c22cf36a6` | https://lerndorf.univie.ac.at/privat/Meder_1998_Wissensorganisation_StudienbriefzumwissenschaftlichenStudiengangCongress_undTagungsmanagement.pdf |
| `Meder_2001_Computerspiele_Vorwort` | 1->1 | Dev | 7/7 | Automatik: v2 (7) | `6f91ea5a419104ef41348f8b97f042b85a716f7e92ef710d1dd9f905f70c44d5` | https://lerndorf.univie.ac.at/privat/Meder_2001_Computerspiele_Vorwort.pdf |
| `Meder_2007_Kontingenz` | 1->1 | Dev | 13/13 | Automatik: v2 (13) | `d997c715910386fe5c1123a00de3d47a108f835f379e20e4aa9bb0479aa944ce` | https://lerndorf.univie.ac.at/privat/Meder_2007_Kontingenz.pdf |
| `Meder_2009_Assurance` | 1->1 | Dev | 9/9 | Automatik: v2 (9) | `4bfd8e8d281c1d13983e519a857a26a261607a6d54b335cb58807622ffc360b4` | https://lerndorf.univie.ac.at/privat/Meder_2009_Assurance.pdf |
| `Meder_2009_Qualitätssicherung` | 1->1 | Dev | 9/9 | Automatik: v2 (9) | `8edfd42d0560a3ba4ab7e0a920b01bf1780d0dca3f7b10ecc6015ac30c0bc6b5` | https://lerndorf.univie.ac.at/public/Meder_2009_Qualit%C3%A4tssicherung.pdf |
| `Meder_2009_RQCC` | 1->1 | Dev | 9/9 | Automatik: v2 (9) | `c5f5852c0616d797155ed41f6426f3c10454c1a6c8d51abbd0376995b1b0f57d` | https://lerndorf.univie.ac.at/privat/Meder_2009_RQCC.pdf |
| `Meder_2013_Habitus` | 1->1 | Dev | 14/14 | Automatik: v2 (14) | `c543718eabca7dde205bb864b500555aa2e68d5aec5bba8165605eefab97d3a7` | https://lerndorf.univie.ac.at/public/Meder_2013_Habitus.pdf |
| `Meder_2014_DasMediumalsFaktizitätderWechselwirkungvonIchundWelt` | 1->1 | Dev | 25/25 | Automatik: v2 (25) | `a30df4ac16303e48e12f5049a8533aa5f4b10251f632f71bc1b9e75574c75f49` | — (kein öffentlicher Direktlink im Manifest) |
| `Meder_2015_Technologien` | 1->1 | Dev | 12/12 | Automatik: v2 (12) | `0dec6a540adcc680caa100db20c122de817d92988c9d9cbf51f1e152a1c0d8bf` | https://lerndorf.univie.ac.at/public/Meder_2015_Technologien.pdf |
| `Meder_1982_DieResultatederUntersuchung` | 1->1 | Holdout | 44/44 | Automatik: v2 (44) | `7f35c0928eef2e2904e45fa11e5cd40558e15900475fc506139dcbf496f72068` | https://lerndorf.univie.ac.at/privat/Meder_1982_DieResultatederUntersuchung.pdf |
| `Meder_1982_Interaktionsanalyse` | 1->1 | Holdout | 130/130 | Automatik: v2 (130) | `f1765a83ab72761580cec129c827ac00bbb0ca8a3238a8bbc49f9ce8f9855c2a` | https://lerndorf.univie.ac.at/privat/Meder_1982_Interaktionsanalyse.pdf |
| `Meder_1989_EinKolloquium` | 1->1 | Holdout | 10/10 | Automatik: v2 (4), v2.1 (6) | `5b61318b775af3f759f2ac7524731d09da6d915f9233fd78075ef33add66452b` | https://lerndorf.univie.ac.at/privat/Meder_1989_EinKolloquium.pdf |
| `Meder_2001_Computerspiele_Theorie` | 1->1 | Holdout | 25/25 | Automatik: v2 (25) | `ce36d65b05d360e3909d0db9139eb5ed01c77b81cf658a98bb2e6cfeda40a00d` | https://lerndorf.univie.ac.at/privat/Meder_2001_Computerspiele_Theorie.pdf |
| `Meder_2009_Prüfungsverfahren` | 1->1 | Holdout | 33/33 | Automatik: v2 (33) | `7ad67135bbef639143216825fe57d49a7cf053e0dba3c12ebeea3ec509af6560` | https://lerndorf.univie.ac.at/privat/Meder_2009_Pr%C3%BCfungsverfahren.pdf |
| `Meder_2014_EinleitungPerspektivenderMedienbildung` | 1->1 | Holdout | 3/3 | Automatik: v2 (3) | `23f2fc34bafa307fddf6840c05db28337fbe97ad8472266f74968c6cc9e9f3e4` | — (kein öffentlicher Direktlink im Manifest) |
| `Meder_2015_ComputerspieleinderKinderkultur` | 1->1 | Holdout | 255/255 | Automatik: v2 (255) | `99ea5bc90f317ee13efd7010cd79483a20f44922e9c0f99bcc17b0a927789f3e` | https://lerndorf.univie.ac.at/privat/Meder_2015_ComputerspieleinderKinderkultur.pdf |
| `Meder_2020_Chapter_BildungUndDaten-Kapitalismus` | 1->1 | Holdout | 15/15 | Automatik: v2 (15) | `2c481fc846f46642fb269e7e9b3ea95257860551a7c1595aa01d29c8460250a8` | https://lerndorf.univie.ac.at/privat/Meder_2020_Chapter_BildungUndDaten-Kapitalismus.pdf |
| `Meder_1975_Prinzip_OCR` | 2->1 | Dev | 88/88 | Automatik: v2 (88) | `dd6bcab33d3c1bf2532d27864f914ceb5154945966ebe17dcfcfce6428b676d2` | https://lerndorf.univie.ac.at/privat/Meder_1975_Prinzip.pdf |
| `Meder_1982_Familyresemblanceandempiricalclassification` | 2->1 | Dev | 9/9 | Automatik: v2 (9) | `5c707499f5d31e2d4337f6928fcfddb3ca578bc90c9ccb67a2ab9bd85e82dd11` | https://lerndorf.univie.ac.at/privat/Meder_1982_Familyresemblanceandempiricalclassification.pdf |
| `Meder_1998_NeueTechnologienundErziehung_Bildung` | 2->1 | Dev | 13/23 | Automatik: v2 (1), v2.1 (22) | `c66f86d91b775848c058270406bfc8828cc75f90ccc8d5d7edc9426ee36705cd` | https://lerndorf.univie.ac.at/privat/Meder_1998_NeueTechnologienundErziehung_Bildung.pdf |
| `Meder_2014_EmpirievonProzessen` | 2->1 | Dev | 12/24 | Automatik: v2 (24) | `f0b445ed71c0ca34dabdb419bf63ca0ce433983afc874324b51a2ca5c63a250b` | https://lerndorf.univie.ac.at/privat/Meder_%202014_EmpirievonProzessen.pdf |
| `Meder_1986_TypologischeKlassifikation` | 2->1 | Holdout | 9/17 | Automatik: v2 (3), v2.1 (14) | `6d2bf6c7649643acbb4b9a86445d38669003e8fe9c541dcd7c40bb259f6d7d1a` | https://lerndorf.univie.ac.at/privat/Meder_1986_TypologischeKlassifikation.pdf |
| `Meder_2009_KlassifikationderMedien` | 2->1 | Holdout | 12/22 | Automatik: v2 (19), v2.1 (3) | `e023851924a2458aad726a5448083efb377d2f91d7b43cb7acfbe996b97874a5` | https://lerndorf.univie.ac.at/privat/Meder_2009_KlassifikationderMedien.pdf |
| `Meder_1988_SprachspieleundFamilienähnlichkeit` | 2->1 (90°) | Dev | 16/30 | Automatik: v2 (13), v2.1 (15), v2.2 (1); inkl. Manual Review (1) | `e5c09c6fc94c86d51e51ae00718e9ae406d82a7a4f44db0624219c715875c94f` | https://lerndorf.univie.ac.at/privat/Meder_1988_SprachspieleundFamilien%C3%A4hnlichkeit.pdf |
| `Meder_1996_SimulationderGewichtungheterogenerArgumente` | 2->1 (90°) | Dev | 10/19 | Automatik: v2 (12), v2.1 (5), v2.2 (2) | `5485431c7337bda867e6f1599d43399485f30ad5147994444bc1e41755b7067e` | https://lerndorf.univie.ac.at/privat/Meder_1996_SimulationderGewichtungheterogenerArgumente.pdf |
| `Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen` | 2->1 (90°) | Holdout | 9/17 | Automatik: v2 (4), v2.1 (9), v2.2 (4) | `e0aba8715eec50f2f08ce4ffd3428a96c918e07112b9c06879fda7e39c747f6b` | https://lerndorf.univie.ac.at/privat/Meder_1998_EdutainmentunddasSich_zu_Tode_Vergn%C3%BCgen.pdf |
| `Meder_1978_Gesetz` | 4->1 | Dev | 3/12 | Automatik: v2 (10), v2.1 (2) | `f91c6d129077ff8774daca91a0fdfb94def9bbe5bd63aa5f77c918d77af7e06f` | https://lerndorf.univie.ac.at/privat/Meder_1978_Gesetz.pdf |
| `Meder_1978_Lernen` | 4->1 | Dev | 2/8 | Automatik: v2 (6), v2.1 (2) | `99963f5e8675574e12e2500d68b6f2d59d5792570e7de6d77e9339dcb4ee90a5` | https://lerndorf.univie.ac.at/privat/Meder_1978_Lernen.pdf |
| `Meder_1978_Metrisierung` | 4->1 | Dev | 3/12 | Automatik: v2 (12) | `b807cbab2a2a1f225997cebba3e2d389eb01863bf3ea1d31d499055a0c8c907f` | https://lerndorf.univie.ac.at/privat/Meder_1978_Metrisierung.pdf |
| `Meder_1978_Gegenstandsbereich` | 4->1 | Holdout | 2/8 | Automatik: v2 (6), v2.1 (2) | `d6ca34356cdc8108df935dbd38d42cfc782c573523372666e366c0dd2e597106` | https://lerndorf.univie.ac.at/privat/Meder_1978_Gegenstandsbereich.pdf |
| `Meder_1978_Parameter` | 4->1 | Holdout | 2/8 | Automatik: v2 (6), v2.1 (2) | `6ec336f574e5c0dda56d8ddf2e5c764f5a90a014f1f26fab5360640328280db4` | https://lerndorf.univie.ac.at/privat/Meder_1978_Parameter.pdf |

## 7. Integritäts- und Hygieneprüfung

Vor einem Commit ist aus dem Repository-Wurzelverzeichnis auszuführen:

```bash
python3 scripts/check_repo_hygiene.py
```

Erwartung: **`REPO HYGIENE: OK`** mit **`0 violations`**. Die vier unter Abschnitt 4 genannten Ground-Truth-Dateien sind Eingaben dieser Definition und dürfen durch Dokumentationsarbeit nicht verändert werden.
