STATUS: fehler

# Ground truth v2.2 — targeted 200-DPI SIFT fallback

Generated: 2026-12-20T08:40:32+01:00

Seed `20261218`; base rendering 100 DPI; fallback 200 DPI; 5 worker processes; wall time 27.39 s.

Executed `scripts/build_ground_truth.py` SHA256: `1da35a639bc4fb5ad75feb0d4b7fb1175d8260c1d344d63f17d379ac05900e3d`.

Stage 1 verifies blank pairs; stage 2 accepts multiscale NCC >= 0.92. Stage 3 uses Lowe ratio 0.75, RANSAC reprojection threshold 2.0 px, geometry/sibling checks and subpixel affine warping. The sparse-page path additionally requires NCC >= 0.85, 80 inliers, ratio >= 0.50 and RMS < 0.80 px. Stage 4 retries only v2.1 needs_review pages at 200 DPI with identical gates; accepted and other works remain unchanged.

## Diagnosis of the eight requested v2.1 review pages

All eight records have rotation 90°. No v2.1 record reports a geometry-sanity or sibling-collision reason. “Inliers” below is the best stored v2.1 record: for multiscale results it is the coarse feature estimate; a dash means that no full-sheet SIFT/RANSAC metrics were stored.

| Work | Source / target page | v2.1 NCC | v2.1 inliers / RMS px | Exact v2.1 rejection cause | v2.2 200-DPI result: NCC / inliers / RMS px |
|---|---|---:|---:|---|---|
| Meder_1988_SprachspieleundFamilienähnlichkeit | 14 / 26 | 0.916272 | — / — | NCC only 0.003728 below 0.92 after 90° coarse match; 100-DPI raster detail insufficient | accepted: 0.944968 / 2017 / 0.176505 |
| Meder_1988_SprachspieleundFamilienähnlichkeit | 16 / 30 | 0.881708 | 17 / — | NCC below 0.92 and only 17 coarse feature inliers, below both SIFT acceptance paths | remains `needs_review`; no 200-DPI candidate passed |
| Meder_1996_SimulationderGewichtungheterogenerArgumente | 9 / 16 | 0.897116 | 0 / — | NCC below 0.92; coarse feature/RANSAC scale estimate supplied no inliers | accepted: 0.968506 / 1098 / 0.272512 |
| Meder_1996_SimulationderGewichtungheterogenerArgumente | 10 / 18 | 0.832373 | 1539 / 0.484752 | NCC below even the 0.85 sparse-page minimum despite valid geometry, high inlier count and low RMS | accepted sparse: 0.871574 / 3065 / 0.293977 |
| Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 7 / 12 | 0.823544 | 1224 / — | NCC below 0.85; 100-DPI multiscale match could not reach either acceptance path | accepted sparse: 0.908919 / 1463 / 0.232920 |
| Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 7 / 13 | 0.830173 | 1195 / — | NCC below 0.85; 100-DPI multiscale match could not reach either acceptance path | accepted: 0.943070 / 1380 / 0.170368 |
| Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 8 / 14 | 0.837733 | 2505 / 0.278524 | NCC below 0.85 despite valid geometry, high inlier count and low RMS | accepted sparse: 0.912632 / 944 / 0.132694 |
| Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 9 / 16 | 0.749545 | 1363 / — | NCC well below 0.85; 100-DPI detail/raster agreement insufficient | accepted sparse: 0.869708 / 1378 / 0.405169 |

Seven of these eight pages passed stage 4. For the unresolved page, the original review record was deliberately retained rather than replacing it with an unaccepted 200-DPI candidate.

## Five-work update and immutability

| Work | v2.1 review | v2.2 review | Complete |
|---|---:|---:|---|
| Meder_1985_BildungimZeitalterderneuenTechnologien | 6 | 3 | no |
| Meder_1988_SprachspieleundFamilienähnlichkeit | 2 | 1 | no |
| Meder_1996_SimulationderGewichtungheterogenerArgumente | 2 | 0 | yes |
| Meder_1998_ComputerspieleinderKinderkultur | 12 | 5 | no |
| Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 4 | 0 | yes |

The independent before/after comparison returned `V22_IMMUTABILITY_OK`: all 75 unselected works are structurally identical as parsed JSON objects, all 182 previously accepted targets in the five refreshed works are unchanged, 17 previous review targets were accepted, and nine unresolved review targets were preserved. `ground_truth/v2_multiscale/` and `ground_truth/v2.1_sift_subpixel/` were not modified.

## Four-class acceptance gate

FAIL: 2->1 (90°): dev 1/2, holdout 1/2

## v1 / v2 / v2.1 / v2.2 evolution

| Class | v1 complete | v2 complete | v2.1 complete | v2.2 complete | v2.2 numeric accepted | v2.2 sparse | v2.2 200-DPI fallback | v2.2 blanks | v2.2 needs_review |
|---|---|---|---|---|---|---|---|---|---|
| 1->1 | 17/25 | 19/25 | 21/25 | 21/25 | 796 | 1 | 0 | 1 | 15 |
| 2->1 | 1/34 | 3/34 | 6/34 | 6/34 | 1546 | 502 | 0 | 1 | 2991 |
| 2->1 (90°) | 0/5 | 0/5 | 0/5 | 2/5 | 197 | 29 | 17 | 2 | 9 |
| 4->1 | 0/16 | 1/16 | 5/16 | 5/16 | 222 | 29 | 0 | 21 | 53 |

Total: 80 works, 5854 target pages, 34 complete works, 3068 needs_review, 25 verified blanks.

Numeric NCC min/median/max: -1.000000 / 0.845848 / 1.000000.

## Work-level dev/holdout split

| Class | Works | Dev works | Holdout works | Dev sheets | Holdout sheets |
|---|---|---|---|---|---|
| 1->1 | 21 | 13 | 8 | 236 | 515 |
| 2->1 | 6 | 4 | 2 | 122 | 21 |
| 2->1 (90°) | 2 | 1 | 1 | 9 | 10 |
| 4->1 | 5 | 3 | 2 | 8 | 4 |

## Result by work

| Work ID | Class | M | N | min NCC | median NCC | blank | review | complete | seconds |
|---|---|---|---|---|---|---|---|---|---|
| Meder_1975_Prinzip_OCR | 2->1 | 88 | 88 | 0.99999 | 1.00000 | 0 | 0 | True | 34.29 |
| Meder_1977_AnsaetzeZurProzessanalyseDesUnterrichts | 2->1 | 34 | 68 | 0.77813 | 0.94254 | 0 | 3 | False | 132.85 |
| Meder_1978_Gegenstandsbereich | 4->1 | 2 | 8 | 0.89806 | 0.93021 | 0 | 0 | True | 10.83 |
| Meder_1978_Gesetz | 4->1 | 3 | 12 | 0.92300 | 0.93952 | 4 | 0 | True | 15.28 |
| Meder_1978_Isomorphie | 4->1 | 2 | 8 | 0.45949 | 0.95424 | 0 | 2 | False | 15.63 |
| Meder_1978_Kausalitaet | 4->1 | 3 | 12 | 0.46500 | 0.92735 | 2 | 2 | False | 25.91 |
| Meder_1978_Lernen | 4->1 | 2 | 8 | 0.92987 | 0.95775 | 0 | 0 | True | 9.41 |
| Meder_1978_Metrisierung | 4->1 | 3 | 12 | 0.92300 | 0.94870 | 2 | 0 | True | 8.44 |
| Meder_1978_Operationalisierung | 4->1 | 3 | 12 | -1.00000 | 0.92945 | 0 | 2 | False | 17.36 |
| Meder_1978_Parameter | 4->1 | 2 | 8 | 0.90951 | 0.96785 | 0 | 0 | True | 11.57 |
| Meder_1978_Physikalismus | 4->1 | 3 | 12 | -1.00000 | 0.93438 | 0 | 2 | False | 23.42 |
| Meder_1982_DieResultatederUntersuchung | 1->1 | 44 | 44 | 0.99999 | 1.00000 | 0 | 0 | True | 8.55 |
| Meder_1982_Familyresemblanceandempiricalclassification | 2->1 | 9 | 9 | 0.99999 | 1.00000 | 0 | 0 | True | 1.82 |
| Meder_1982_Interaktionsanalyse | 1->1 | 130 | 130 | 0.99999 | 1.00000 | 0 | 0 | True | 27.41 |
| Meder_1982_Operationsanalyse | 1->1 | 67 | 67 | 0.99999 | 1.00000 | 0 | 0 | True | 13.23 |
| Meder_1984_WittgensteinoderdiePoetikderPostmodernen | 1->1 | 6 | 6 | 0.99999 | 1.00000 | 0 | 0 | True | 1.11 |
| Meder_1985_ArtificialIntelligenceasaToolofClassification | 2->1 | 5 | 10 | 0.79278 | 0.87211 | 0 | 3 | False | 41.36 |
| Meder_1985_BildungimZeitalterderneuenTechnologien | 2->1 (90°) | 11 | 22 | -1.00000 | 0.88920 | 0 | 3 | False | 15.74 |
| Meder_1985_FordertdiecomputergestützteInformationsverarbeitungneueLernziele | 1->1 | 10 | 10 | 0.60672 | 0.97747 | 0 | 1 | False | 75.49 |
| Meder_1985_RezensionzuDeMeyMarc_TheCognitiveParadigm | 2->1 | 3 | 6 | 0.70013 | 0.92518 | 0 | 1 | False | 19.59 |
| Meder_1986_DatenbanksystemMicrosoftRbase | 2->1 | 91 | 181 | 0.21964 | 0.49404 | 0 | 156 | False | 879.82 |
| Meder_1986_KreativitätalsSelbstkonzept | 2->1 | 12 | 24 | 0.38990 | 0.57760 | 0 | 23 | False | 125.78 |
| Meder_1986_Superzeichensemantik | 2->1 | 12 | 24 | 0.48551 | 0.91027 | 0 | 6 | False | 70.86 |
| Meder_1986_TypologischeKlassifikation | 2->1 | 9 | 17 | 0.92557 | 0.95238 | 0 | 0 | True | 34.62 |
| Meder_1987_DasProblemderGrundlegungeinerTheoriedesSubjektesimVergleichvonHönigswaldundCramer | 2->1 | 12 | 23 | 0.33164 | 0.95455 | 0 | 4 | False | 63.04 |
| Meder_1987_DerSprachspielerDerpostmoderneMensch | 2->1 | 111 | 221 | 0.31017 | 0.78346 | 0 | 158 | False | 1793.66 |
| Meder_1987_MS-OS2Einführung | 2->1 | 159 | 311 | 0.36887 | 0.90645 | 0 | 107 | False | 1722.98 |
| Meder_1988_MicrosoftRBaseSystemRelationaleDatenbank | 2->1 | 110 | 219 | 0.21688 | 0.65662 | 0 | 187 | False | 1305.01 |
| Meder_1988_SprachspieleundFamilienähnlichkeit | 2->1 (90°) | 16 | 30 | 0.88171 | 0.95646 | 0 | 1 | False | 7.8 |
| Meder_1989_DestruktionderVerbindlichkeiten | 1->1 | 8 | 8 | 0.51076 | 0.95718 | 0 | 1 | False | 34.3 |
| Meder_1989_EinKolloquium | 1->1 | 10 | 10 | 0.93960 | 0.95831 | 0 | 0 | True | 35.91 |
| Meder_1989_EinKolloquium_Zum100GeburtstagvonLudwigWittgenstein | 2->1 | 12 | 23 | 0.40888 | 0.94270 | 0 | 4 | False | 67.61 |
| Meder_1989_InformationstechnischeBildung | 4->1 | 7 | 28 | 0.35457 | 0.93874 | 0 | 2 | False | 42.32 |
| Meder_1989_MS-Excel | 2->1 | 257 | 512 | 0.25043 | 0.84941 | 0 | 267 | False | 2377.74 |
| Meder_1989_MS-Word5.0 | 2->1 | 308 | 506 | 0.24416 | 0.91118 | 0 | 184 | False | 2900.73 |
| Meder_1989_Multiplan | 2->1 | 92 | 183 | 0.09818 | 0.46869 | 0 | 175 | False | 722.21 |
| Meder_1989_Multiplan4_0 | 2->1 | 252 | 503 | 0.05480 | 0.16268 | 0 | 502 | False | 1645.51 |
| Meder_1990_DiegoldeneRegelderKritik | 4->1 | 7 | 28 | -1.00000 | 0.95538 | 1 | 5 | False | 55.25 |
| Meder_1992_OS22.0DasKompendium | 2->1 | 481 | 948 | 0.02947 | 0.44748 | 0 | 797 | False | 6590.07 |
| Meder_1992_ÜberlegungenzueinerAusbildungaufdemGebietderInformationstechnologieundallgemeinenWissensordnung | 2->1 | 8 | 15 | 0.67944 | 0.88346 | 0 | 4 | False | 47.28 |
| Meder_1993_InformationTechnologyinEducationinGermanyasaWhole | 1->1 | 29 | 29 | 0.92091 | 0.96407 | 0 | 0 | True | 3.87 |
| Meder_1993_ObjektorientierteWissensdarstellung | 4->1 | 9 | 36 | -1.00000 | 0.93042 | 2 | 12 | False | 77.06 |
| Meder_1994_Begriff | 1->1 | 19 | 18 | 0.30047 | 0.74242 | 0 | 12 | False | 52.97 |
| Meder_1994_DieSkepsisunddieUnentscheidbarkeitderAlternativengründetinderunbestimmtenLimitationunseresendlichenWissens | 2->1 | 7 | 14 | 0.50501 | 0.66121 | 0 | 13 | False | 115.75 |
| Meder_1994_DistinktionsbasisfürdenWandelderKommunikationsgemeinschaftistderWandelderMedien | 2->1 | 6 | 12 | -1.00000 | 0.62856 | 0 | 12 | False | 90.24 |
| Meder_1994_SkepsisoderpädagogischeSkepsis | 2->1 | 14 | 27 | 0.25828 | 0.84585 | 0 | 14 | False | 111.94 |
| Meder_1995_DidaktischeÜberlegungenzueinemverändertenUnterrichtdurchdenEinsatzneuerTechnologien | 2->1 | 15 | 29 | -1.00000 | 0.61747 | 0 | 27 | False | 119.63 |
| Meder_1995_KonstruktionundRetrievalvonWissen | 2->1 | 138 | 275 | -1.00000 | 0.78163 | 0 | 183 | False | 1455.44 |
| Meder_1995_Mitarbeiter2000_2010 | 2->1 | 65 | 129 | 0.29862 | 0.55630 | 0 | 107 | False | 596.29 |
| Meder_1995_Multimedia_eineHerausforderungfürdieBildungoderLesenundSchreibeninderInformationsgesellschaft | 1->1 | 7 | 7 | 0.95207 | 0.97820 | 0 | 0 | True | 12.15 |
| Meder_1995_MultimediaoderMcLuhanimneuenLicht | 2->1 | 8 | 15 | 0.56906 | 0.78591 | 0 | 13 | False | 227.23 |
| Meder_1995_TechnikundBildung | 2->1 | 10 | 20 | 0.44553 | 0.92708 | 0 | 7 | False | 83.72 |
| Meder_1996_DerSprachspieler | 4->1 | 7 | 28 | 0.42267 | 0.91459 | 0 | 6 | False | 68.48 |
| Meder_1996_SimulationderGewichtungheterogenerArgumente | 2->1 (90°) | 10 | 19 | 0.87122 | 0.94874 | 2 | 0 | True | 4.42 |
| Meder_1997_InternetOnlineundTelematikoderNeueZeitfensterfürWeiterbildung | 2->1 | 14 | 27 | 0.31784 | 0.80908 | 0 | 21 | False | 100.4 |
| Meder_1997_ÜberlegungenzurBewertungvonEdutainment_Produkten | 2->1 | 6 | 11 | 0.47081 | 0.94106 | 0 | 2 | False | 19.24 |
| Meder_1998_ComputerspieleinderKinderkultur | 2->1 (90°) | 60 | 120 | -1.00000 | 0.95565 | 0 | 5 | False | 27.1 |
| Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 2->1 (90°) | 9 | 17 | 0.86971 | 0.91806 | 0 | 0 | True | 7.4 |
| Meder_1998_MathematikfürdieAllgemeinheit | 1->1 | 25 | 25 | 0.22837 | 0.96760 | 0 | 1 | False | 150.62 |
| Meder_1998_NeueTechnologienundErziehung_Bildung | 2->1 | 13 | 23 | 0.91678 | 0.95180 | 0 | 0 | True | 67.6 |
| Meder_1998_Wissensorganisation_StudienbriefzumwissenschaftlichenStudiengangCongress_undTagungsmanagement | 1->1 | 29 | 29 | 1.00000 | 1.00000 | 0 | 0 | True | 1.49 |
| Meder_2001_Computerspiele_Theorie | 1->1 | 25 | 25 | 0.99997 | 1.00000 | 0 | 0 | True | 3.96 |
| Meder_2001_Computerspiele_Vorwort | 1->1 | 7 | 7 | 0.99997 | 1.00000 | 0 | 0 | True | 0.9 |
| Meder_2004_WissenschaftstheoretischeÜberlegungenzurEvaluationsforschung | 4->1 | 7 | 28 | 0.61657 | 0.93164 | 2 | 2 | False | 59.68 |
| Meder_2007_DieGrenzenderErziehungswissenschaftsindAbsolut | 4->1 | 6 | 24 | 0.55124 | 0.88884 | 2 | 11 | False | 58.63 |
| Meder_2007_Kontingenz | 1->1 | 13 | 13 | 0.99999 | 1.00000 | 0 | 0 | True | 2.69 |
| Meder_2009_Assurance | 1->1 | 9 | 9 | 0.99989 | 1.00000 | 0 | 0 | True | 1.08 |
| Meder_2009_KlassifikationderMedien | 2->1 | 12 | 22 | 0.92257 | 0.98812 | 0 | 0 | True | 37.53 |
| Meder_2009_MedientheoretischeGrundlagenderMedienpädagogik | 2->1 | 10 | 19 | 0.11222 | 0.39874 | 0 | 11 | False | 74.1 |
| Meder_2009_Prüfungsverfahren | 1->1 | 33 | 33 | 0.99999 | 1.00000 | 0 | 0 | True | 1.66 |
| Meder_2009_Qualitätssicherung | 1->1 | 9 | 9 | 1.00000 | 1.00000 | 0 | 0 | True | 0.74 |
| Meder_2009_RQCC | 1->1 | 9 | 9 | 0.99999 | 1.00000 | 0 | 0 | True | 1.04 |
| Meder_2010_SeinalsRelation | 4->1 | 8 | 32 | -1.00000 | 0.93273 | 6 | 7 | False | 50.75 |
| Meder_2013_Habitus | 1->1 | 14 | 14 | 0.99999 | 1.00000 | 0 | 0 | True | 1.14 |
| Meder_2014_DasMediumalsFaktizitätderWechselwirkungvonIchundWelt | 1->1 | 25 | 25 | 1.00000 | 1.00000 | 0 | 0 | True | 5.68 |
| Meder_2014_EinleitungPerspektivenderMedienbildung | 1->1 | 3 | 3 | 1.00000 | 1.00000 | 0 | 0 | True | 0.61 |
| Meder_2014_EmpirievonProzessen | 2->1 | 12 | 24 | 0.92269 | 1.00000 | 1 | 0 | True | 1.27 |
| Meder_2015_ComputerspieleinderKinderkultur | 1->1 | 255 | 255 | 0.99998 | 1.00000 | 1 | 0 | True | 41.26 |
| Meder_2015_Technologien | 1->1 | 12 | 12 | 1.00000 | 1.00000 | 0 | 0 | True | 0.86 |
| Meder_2020_Chapter_BildungUndDaten-Kapitalismus | 1->1 | 15 | 15 | 0.99997 | 1.00000 | 0 | 0 | True | 0.52 |

## Top causes for incomplete works

| Work ID | Review pages | Top methods | Errors |
|---|---|---|---|
| Meder_1977_AnsaetzeZurProzessanalyseDesUnterrichts | 3 | feature_ransac_multiscale_ncc (2), sift_ransac_full_sheet (1) | — |
| Meder_1978_Isomorphie | 2 | feature_ransac_multiscale_ncc (2) | — |
| Meder_1978_Kausalitaet | 2 | sift_ransac_full_sheet (2) | — |
| Meder_1978_Operationalisierung | 2 | page_geometry_multiscale_ncc (2) | — |
| Meder_1978_Physikalismus | 2 | page_geometry_multiscale_ncc (2) | — |
| Meder_1985_ArtificialIntelligenceasaToolofClassification | 3 | sift_ransac_full_sheet (3) | — |
| Meder_1985_BildungimZeitalterderneuenTechnologien | 3 | sift_ransac_full_sheet (2), page_geometry_multiscale_ncc (1) | — |
| Meder_1985_FordertdiecomputergestützteInformationsverarbeitungneueLernziele | 1 | page_geometry_multiscale_ncc (1) | — |
| Meder_1985_RezensionzuDeMeyMarc_TheCognitiveParadigm | 1 | page_geometry_multiscale_ncc (1) | — |
| Meder_1986_DatenbanksystemMicrosoftRbase | 156 | sift_ransac_full_sheet (64), page_geometry_multiscale_ncc (57), feature_ransac_multiscale_ncc (35) | — |
| Meder_1986_KreativitätalsSelbstkonzept | 23 | page_geometry_multiscale_ncc (11), feature_ransac_multiscale_ncc (6), sift_ransac_full_sheet (6) | — |
| Meder_1986_Superzeichensemantik | 6 | sift_ransac_full_sheet (4), feature_ransac_multiscale_ncc (1), page_geometry_multiscale_ncc (1) | — |
| Meder_1987_DasProblemderGrundlegungeinerTheoriedesSubjektesimVergleichvonHönigswaldundCramer | 4 | page_geometry_multiscale_ncc (3), feature_ransac_multiscale_ncc (1) | — |
| Meder_1987_DerSprachspielerDerpostmoderneMensch | 158 | page_geometry_multiscale_ncc (67), sift_ransac_full_sheet (67), feature_ransac_multiscale_ncc (24) | — |
| Meder_1987_MS-OS2Einführung | 107 | sift_ransac_full_sheet (62), page_geometry_multiscale_ncc (26), feature_ransac_multiscale_ncc (19) | — |
| Meder_1988_MicrosoftRBaseSystemRelationaleDatenbank | 187 | page_geometry_multiscale_ncc (94), feature_ransac_multiscale_ncc (75), sift_ransac_full_sheet (18) | — |
| Meder_1988_SprachspieleundFamilienähnlichkeit | 1 | page_geometry_multiscale_ncc (1) | — |
| Meder_1989_DestruktionderVerbindlichkeiten | 1 | page_geometry_multiscale_ncc (1) | — |
| Meder_1989_EinKolloquium_Zum100GeburtstagvonLudwigWittgenstein | 4 | page_geometry_multiscale_ncc (3), feature_ransac_multiscale_ncc (1) | — |
| Meder_1989_InformationstechnischeBildung | 2 | feature_ransac_multiscale_ncc (1), sift_ransac_full_sheet (1) | — |
| Meder_1989_MS-Excel | 267 | feature_ransac_multiscale_ncc (130), sift_ransac_full_sheet (83), page_geometry_multiscale_ncc (54) | — |
| Meder_1989_MS-Word5.0 | 184 | feature_ransac_multiscale_ncc (107), page_geometry_multiscale_ncc (55), sift_ransac_full_sheet (22) | — |
| Meder_1989_Multiplan | 175 | page_geometry_multiscale_ncc (122), feature_ransac_multiscale_ncc (37), sift_ransac_full_sheet (16) | — |
| Meder_1989_Multiplan4_0 | 502 | page_geometry_multiscale_ncc (326), feature_ransac_multiscale_ncc (175), sift_ransac_full_sheet (1) | — |
| Meder_1990_DiegoldeneRegelderKritik | 5 | sift_ransac_full_sheet (4), page_geometry_multiscale_ncc (1) | — |
| Meder_1992_OS22.0DasKompendium | 797 | page_geometry_multiscale_ncc (498), feature_ransac_multiscale_ncc (263), sift_ransac_full_sheet (36) | — |
| Meder_1992_ÜberlegungenzueinerAusbildungaufdemGebietderInformationstechnologieundallgemeinenWissensordnung | 4 | sift_ransac_full_sheet (3), page_geometry_multiscale_ncc (1) | — |
| Meder_1993_ObjektorientierteWissensdarstellung | 12 | sift_ransac_full_sheet (6), page_geometry_multiscale_ncc (4), feature_ransac_multiscale_ncc (2) | — |
| Meder_1994_Begriff | 12 | feature_ransac_multiscale_ncc (5), page_geometry_multiscale_ncc (5), sift_ransac_full_sheet (2) | — |
| Meder_1994_DieSkepsisunddieUnentscheidbarkeitderAlternativengründetinderunbestimmtenLimitationunseresendlichenWissens | 13 | sift_ransac_full_sheet (9), feature_ransac_multiscale_ncc (3), page_geometry_multiscale_ncc (1) | — |
| Meder_1994_DistinktionsbasisfürdenWandelderKommunikationsgemeinschaftistderWandelderMedien | 12 | sift_ransac_full_sheet (10), feature_ransac_multiscale_ncc (1), page_geometry_multiscale_ncc (1) | — |
| Meder_1994_SkepsisoderpädagogischeSkepsis | 14 | sift_ransac_full_sheet (6), page_geometry_multiscale_ncc (5), feature_ransac_multiscale_ncc (3) | — |
| Meder_1995_DidaktischeÜberlegungenzueinemverändertenUnterrichtdurchdenEinsatzneuerTechnologien | 27 | page_geometry_multiscale_ncc (14), feature_ransac_multiscale_ncc (8), sift_ransac_full_sheet (5) | — |
| Meder_1995_KonstruktionundRetrievalvonWissen | 183 | sift_ransac_full_sheet (94), page_geometry_multiscale_ncc (64), feature_ransac_multiscale_ncc (25) | — |
| Meder_1995_Mitarbeiter2000_2010 | 107 | page_geometry_multiscale_ncc (49), feature_ransac_multiscale_ncc (30), sift_ransac_full_sheet (28) | — |
| Meder_1995_MultimediaoderMcLuhanimneuenLicht | 13 | page_geometry_multiscale_ncc (6), sift_ransac_full_sheet (6), feature_ransac_multiscale_ncc (1) | — |
| Meder_1995_TechnikundBildung | 7 | sift_ransac_full_sheet (3), feature_ransac_multiscale_ncc (2), page_geometry_multiscale_ncc (2) | — |
| Meder_1996_DerSprachspieler | 6 | sift_ransac_full_sheet (3), page_geometry_multiscale_ncc (2), feature_ransac_multiscale_ncc (1) | — |
| Meder_1997_InternetOnlineundTelematikoderNeueZeitfensterfürWeiterbildung | 21 | sift_ransac_full_sheet (13), page_geometry_multiscale_ncc (7), feature_ransac_multiscale_ncc (1) | — |
| Meder_1997_ÜberlegungenzurBewertungvonEdutainment_Produkten | 2 | feature_ransac_multiscale_ncc (1), sift_ransac_full_sheet (1) | — |
| Meder_1998_ComputerspieleinderKinderkultur | 5 | page_geometry_multiscale_ncc (3), feature_ransac_multiscale_ncc (1), sift_ransac_full_sheet (1) | — |
| Meder_1998_MathematikfürdieAllgemeinheit | 1 | page_geometry_multiscale_ncc (1) | — |
| Meder_2004_WissenschaftstheoretischeÜberlegungenzurEvaluationsforschung | 2 | feature_ransac_multiscale_ncc (1), sift_ransac_full_sheet (1) | — |
| Meder_2007_DieGrenzenderErziehungswissenschaftsindAbsolut | 11 | sift_ransac_full_sheet (7), feature_ransac_multiscale_ncc (2), page_geometry_multiscale_ncc (2) | — |
| Meder_2009_MedientheoretischeGrundlagenderMedienpädagogik | 11 | page_geometry_multiscale_ncc (10), sift_ransac_full_sheet (1) | — |
| Meder_2010_SeinalsRelation | 7 | feature_ransac_multiscale_ncc (3), page_geometry_multiscale_ncc (2), sift_ransac_full_sheet (2) | — |

All input PDFs remained read-only. Output records contain no machine-specific paths.
