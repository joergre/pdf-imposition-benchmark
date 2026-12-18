STATUS: fertig

# Kreuztabelle: 164er-Layout-Klassifikation × reference/Einspielstatus

Messzeitpunkt: 2026-12-18T21:37:49+01:00

Quellen: manuelle 164er-Datei (06.10.), Jahresauswertung (07.10.), Live-`werke.json` und `reference_store` auf verified_reference_store, lokale Root-PDFs/Einzelseiten und `meder-web-einspielstatus.md`. Nur lesend.

Die Klassensummen wurden programmatisch gegen 58/70/20/16 in der Jahresauswertung verifiziert. Drift B = Anzahl oder erster/letzter SHA-256 der lokalen und reference-`tmp/seite_*.pdf` abweichend. `M` = Seiten des eindeutigen lokalen Root-PDF, `N` = reference-Einzelseiten.

## Matrix

| Klasse | Gesamt | ✅ driftfrei | ✅ Drift B | ✂️ offen | ⬜ | ❌ | nativ_text | DOS | Sonderfall |
|---|---|---|---|---|---|---|---|---|---|
| 1->1 | 58 | 25 | 1 | 10 | 10 | 0 | 11 | 0 | 1 |
| 2->1 | 70 | 27 | 8 | 32 | 2 | 0 | 1 | 0 | 0 |
| 2->1 (90°) | 20 | 0 | 5 | 12 | 2 | 0 | 1 | 0 | 0 |
| 4->1 | 16 | 0 | 16 | 0 | 0 | 0 | 0 | 0 | 0 |

## Alle 20 Werke 2->1 (90°)

| Nr. | Werk-ID | M | N reference store | N lokal | Status |
|---|---|---|---|---|---|
| 20 | Meder_1985_BildungimZeitalterderneuenTechnologien | 11 | 22 | 11 | ✅ mit Drift B |
| 38 | Meder_1988_SprachspieleundFamilienähnlichkeit | 16 | 30 | 16 | ✅ mit Drift B |
| 67 | Meder_1996_SimulationderGewichtungheterogenerArgumente | 10 | 19 | 10 | ✅ mit Drift B |
| 72 | Meder_1998_ComputerspieleinderKinderkultur | 60 | 120 | 60 | ✅ mit Drift B |
| 74 | Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 9 | 17 | 9 | ✅ mit Drift B |
| 82 | Meder_1999_DieEinheitvonTourismus | 5 | 0 | 5 | ✂️ offen |
| 84 | Meder_1999_PädagogikderFreizeit&Medien | 10 | 0 | 10 | ⬜ |
| 86 | Meder_1999_Rethorik_DasbesondereSprachspielfürTheorie | 9 | 0 | 9 | ✂️ offen |
| 87 | Meder_1999_SpektrumFreizeit_Heft2_Hg | 10 | 0 | 21 | ✂️ offen |
| 88 | Meder_1999_ÜberEinheitundDifferenzvonSozialpädagogik | 10 | 0 | 10 | ✂️ offen |
| 93 | Meder_2000_ÜberlegungenzuWolfgangCramersphilosophischerGrundlegungdesBildungsgedanken | 7 | 0 | 7 | ✂️ offen |
| 98 | Meder_2001_MultimediainderAusbildungvonPädagogen | 7 | 0 | 7 | ✂️ offen |
| 102 | Meder_2002_DieGeltungsproblematikbeiRichardHönigwald | 17 | 0 | 17 | ✂️ offen |
| 105 | Meder_2002_NichtinformellesLernen | 8 | 0 | 8 | ✂️ offen |
| 112 | Meder_2003_PädagogikderFreizeit&Medien | 10 | 0 | 10 | ✂️ offen |
| 117 | Meder_2005_GlobaleBildungsmärkteinderWissensgesellschaft | 3 | 0 | 3 | ✂️ offen |
| 120 | Meder_2006_Web-Didaktik_old | — | 0 | 178 | ⬜ |
| 125 | Meder_2007_TheoriederMedienbildung | 9 | 19 | 9 | nativ_text |
| 127 | Meder_2008_BildungundvirtuelleWeltenCyberbildung | 7 | 0 | 7 | ✂️ offen |
| 145 | Meder_2014_DasBildungskonzeptalspolitischerKampfbegriff | 11 | 0 | 11 | ✂️ offen |

## Alle 16 Werke 4->1

| Nr. | Werk-ID | M | N reference store | N lokal | Status |
|---|---|---|---|---|---|
| 5 | Meder_1978_Gegenstandsbereich | 2 | 8 | 2 | ✅ mit Drift B |
| 6 | Meder_1978_Gesetz | 3 | 12 | 3 | ✅ mit Drift B |
| 7 | Meder_1978_Isomorphie | 2 | 8 | 2 | ✅ mit Drift B |
| 8 | Meder_1978_Kausalitaet | 3 | 12 | 3 | ✅ mit Drift B |
| 9 | Meder_1978_Lernen | 2 | 8 | 2 | ✅ mit Drift B |
| 10 | Meder_1978_Metrisierung | 3 | 12 | 3 | ✅ mit Drift B |
| 11 | Meder_1978_Operationalisierung | 3 | 12 | 3 | ✅ mit Drift B |
| 12 | Meder_1978_Parameter | 2 | 8 | 2 | ✅ mit Drift B |
| 13 | Meder_1978_Physikalismus | 3 | 12 | 3 | ✅ mit Drift B |
| 42 | Meder_1989_InformationstechnischeBildung | 7 | 28 | 7 | ✅ mit Drift B |
| 49 | Meder_1990_DiegoldeneRegelderKritik | 7 | 28 | 27 | ✅ mit Drift B |
| 54 | Meder_1993_ObjektorientierteWissensdarstellung | 9 | 36 | 9 | ✅ mit Drift B |
| 66 | Meder_1996_DerSprachspieler | 7 | 28 | 7 | ✅ mit Drift B |
| 115 | Meder_2004_WissenschaftstheoretischeÜberlegungenzurEvaluationsforschung | 7 | 28 | 7 | ✅ mit Drift B |
| 123 | Meder_2007_DieGrenzenderErziehungswissenschaftsindAbsolut | 6 | 24 | 6 | ✅ mit Drift B |
| 143 | Meder_2010_SeinalsRelation | 8 | 32 | 8 | ✅ mit Drift B |

## Abgleich der 20 verbindlich gezogenen Werke

Von 20 Zeilen liegen 11 mit reference-Einzelseiten vor.

| Werk-ID | 164er-Klasse | N reference store | Status |
|---|---|---|---|
| Meder_1997_ÜberlegungenzurBewertungvonEdutainment_Produkten | 2->1 | 11 | ✅ driftfrei |
| Meder_2001_MöglichkeitenundUnmöglichkeitenpädagogischerZukunftsantizipationen | 2->1 | 0 | ✂️ offen |
| Meder_1987_DasProblemderGrundlegungeinerTheoriedesSubjektesimVergleichvonHönigswaldundCramer | 2->1 | 23 | ✅ driftfrei |
| Meder_2000_DasSprachspielderVernunft | 2->1 | 0 | ✂️ offen |
| Meder_1989_DestruktionderVerbindlichkeiten | 1->1 | 8 | ✅ driftfrei |
| Meder_1990_DiegoldeneRegelderKritik | 4->1 | 28 | ✅ mit Drift B |
| Meder_2006_Web-Didaktik | 2->1 | 0 | ✂️ offen |
| Meder_2003_L3-eindidaktischesModellalsImpulsgeber. | 1->1 | 0 | ✂️ offen |
| Meder_1986_Zeitgestalten | 1->1 | 393 | ✂️ offen |
| Meder_1998_NeueTechnologienundErziehung_Bildung | 2->1 | 23 | ✅ driftfrei |
| Meder_1999_Rethorik_DasbesondereSprachspielfürTheorie | 2->1 (90°) | 0 | ✂️ offen |
| Meder_2008_LuhmannscheSystemtheorie | 1->1 | 0 | ✂️ offen |
| Meder_2002_Raummethapher | 2->1 | 0 | ✂️ offen |
| Meder_1982_Operationsanalyse | 1->1 | 67 | ✅ driftfrei |
| Meder_2007_Kontingenz | 1->1 | 13 | ✅ driftfrei |
| Meder_2005_GlobaleBildungsmärkteinderWissensgesellschaft | 2->1 (90°) | 0 | ✂️ offen |
| Meder_1998_DasKonzeptzurEinrichtungderNationalenUmweltinformationsstellefürberuflicheBildung | 1->1 | 8 | nativ_text |
| Hartwich_Meder_2008_BielefeldeBloesse | 1->1 | 19 | nativ_text |
| Meder_2001_Computerspiele_Theorie | 1->1 | 25 | ✅ driftfrei |
| Meder_2014_DasBildungskonzeptalspolitischerKampfbegriff | 2->1 (90°) | 0 | ✂️ offen |

## Vollständige 164er-Einzelmatrix

| Nr. | Werk-ID | Klasse | M | N reference store | Status | Metadaten |
|---|---|---|---|---|---|---|
| 1 | Fromme_Meder_Vollmer_Computerspiele_in_der_Kinderkultur | 1->1 | 255 | 0 | ⬜ | — |
| 2 | Hartwich_Meder_2008_BielefeldeBloesse | 1->1 | 19 | 19 | nativ_text | gruen |
| 3 | Meder_1975_Prinzip_OCR | 2->1 | 88 | 88 | ✅ mit Drift B | gelb |
| 4 | Meder_1977_AnsaetzeZurProzessanalyseDesUnterrichts | 2->1 | 34 | 68 | ✅ mit Drift B | gelb |
| 5 | Meder_1978_Gegenstandsbereich | 4->1 | 2 | 8 | ✅ mit Drift B | grau |
| 6 | Meder_1978_Gesetz | 4->1 | 3 | 12 | ✅ mit Drift B | grau |
| 7 | Meder_1978_Isomorphie | 4->1 | 2 | 8 | ✅ mit Drift B | grau |
| 8 | Meder_1978_Kausalitaet | 4->1 | 3 | 12 | ✅ mit Drift B | gelb |
| 9 | Meder_1978_Lernen | 4->1 | 2 | 8 | ✅ mit Drift B | grau |
| 10 | Meder_1978_Metrisierung | 4->1 | 3 | 12 | ✅ mit Drift B | gelb |
| 11 | Meder_1978_Operationalisierung | 4->1 | 3 | 12 | ✅ mit Drift B | gelb |
| 12 | Meder_1978_Parameter | 4->1 | 2 | 8 | ✅ mit Drift B | grau |
| 13 | Meder_1978_Physikalismus | 4->1 | 3 | 12 | ✅ mit Drift B | gelb |
| 14 | Meder_1982_DieResultatederUntersuchung | 1->1 | 44 | 44 | ✅ driftfrei | gelb |
| 15 | Meder_1982_Familyresemblanceandempiricalclassification | 2->1 | 9 | 9 | ✅ mit Drift B | gelb |
| 16 | Meder_1982_Interaktionsanalyse | 1->1 | 130 | 130 | ✅ driftfrei | gelb |
| 17 | Meder_1982_Operationsanalyse | 1->1 | 67 | 67 | ✅ driftfrei | gelb |
| 18 | Meder_1984_WittgensteinoderdiePoetikderPostmodernen | 1->1 | 6 | 6 | ✅ driftfrei | gruen |
| 19 | Meder_1985_ArtificialIntelligenceasaToolofClassification | 2->1 | 5 | 10 | ✅ driftfrei | gruen |
| 20 | Meder_1985_BildungimZeitalterderneuenTechnologien | 2->1 (90°) | 11 | 22 | ✅ mit Drift B | gelb |
| 21 | Meder_1985_FordertdiecomputergestützteInformationsverarbeitungneueLernziele | 1->1 | 10 | 10 | ✅ driftfrei | gruen |
| 22 | Meder_1985_RezensionzuDeMeyMarc_TheCognitiveParadigm | 2->1 | 3 | 6 | ✅ mit Drift B | gruen |
| 23 | Meder_1986_DatenbanksystemMicrosoftRbase | 2->1 | 91 | 181 | ✅ driftfrei | gelb |
| 24 | Meder_1986_KreativitätalsSelbstkonzept | 2->1 | 12 | 24 | ✅ driftfrei | gruen |
| 25 | Meder_1986_Superzeichensemantik | 2->1 | 12 | 24 | ✅ driftfrei | gruen |
| 26 | Meder_1986_TypologischeKlassifikation | 2->1 | 9 | 17 | ✅ driftfrei | gruen |
| 27 | Meder_1986_Zeitgestalten | 1->1 | 393 | 393 | ✂️ offen | gruen |
| 28 | Meder_1987_DasProblemderGrundlegungeinerTheoriedesSubjektesimVergleichvonHönigswaldundCramer | 2->1 | 12 | 23 | ✅ driftfrei | gruen |
| 29 | Meder_1987_DerSprachspieler | 1->1 | 7 | 0 | ⬜ | — |
| 30 | Meder_1987_DerSprachspielerDerpostmoderneMensch | 2->1 | 111 | 221 | ✅ driftfrei | gruen |
| 31 | Meder_1987_MS-OS2Einführung | 2->1 | 159 | 311 | ✅ driftfrei | gelb |
| 32 | Meder_1988_DestruktionderVerbindlichkeiten | 1->1 | — | 0 | ⬜ | — |
| 33 | Meder_1988_Interaktion | 1->1 | 225 | 0 | ⬜ | — |
| 34 | Meder_1988_Interaktion_public | 1->1 | 225 | 0 | ⬜ | — |
| 35 | Meder_1988_MicrosoftRBaseSystemRelationaleDatenbank | 2->1 | 110 | 219 | ✅ driftfrei | gelb |
| 36 | Meder_1988_OS2fürAnwender | 2->1 | 164 | 0 | ✂️ offen | gelb |
| 37 | Meder_1988_OS2fürjedermann | 2->1 | 47 | 0 | ✂️ offen | gelb |
| 38 | Meder_1988_SprachspieleundFamilienähnlichkeit | 2->1 (90°) | 16 | 30 | ✅ mit Drift B | gelb |
| 39 | Meder_1989_DestruktionderVerbindlichkeiten | 1->1 | 8 | 8 | ✅ driftfrei | gruen |
| 40 | Meder_1989_EinKolloquium | 1->1 | 10 | 10 | ✅ driftfrei | gruen |
| 41 | Meder_1989_EinKolloquium_Zum100GeburtstagvonLudwigWittgenstein | 2->1 | 12 | 23 | ✅ mit Drift B | gruen |
| 42 | Meder_1989_InformationstechnischeBildung | 4->1 | 7 | 28 | ✅ mit Drift B | gelb |
| 43 | Meder_1989_KognitiveEntwicklunginZeitgestalten | 1->1 | 1 | 393 | Sonderfall Platzhalter-Root-PDF | gruen |
| 44 | Meder_1989_MS-Excel | 2->1 | 257 | 512 | ✅ mit Drift B | gelb |
| 45 | Meder_1989_MS-Word5.0 | 2->1 | 308 | 506 | ✅ mit Drift B | gelb |
| 46 | Meder_1989_Multiplan | 2->1 | 92 | 183 | ✅ driftfrei | gruen |
| 47 | Meder_1989_Multiplan4_0 | 2->1 | 252 | 503 | ✅ driftfrei | gruen |
| 48 | Meder_1989_OS2LanManager | 2->1 | 48 | 0 | ⬜ | grau |
| 49 | Meder_1990_DiegoldeneRegelderKritik | 4->1 | 7 | 28 | ✅ mit Drift B | gelb |
| 50 | Meder_1992_OS22.0DasKompendium | 2->1 | 481 | 948 | ✅ driftfrei | gruen |
| 51 | Meder_1992_ÜberlegungenzueinerAusbildungaufdemGebietderInformationstechnologieundallgemeinenWissensordnung | 2->1 | 8 | 15 | ✅ driftfrei | gruen |
| 52 | Meder_1993_InformationTechnologyinEducationinGermanyasaWhole | 1->1 | 29 | 29 | ✅ driftfrei | gruen |
| 53 | Meder_1993_OS2_DasKompendiumEinführungArbeitsbuchNachschlagewerk | 2->1 | 509 | 0 | ✂️ offen | gelb |
| 54 | Meder_1993_ObjektorientierteWissensdarstellung | 4->1 | 9 | 36 | ✅ mit Drift B | gelb |
| 55 | Meder_1994_Begriff | 1->1 | 19 | 18 | ✅ mit Drift B | gelb |
| 56 | Meder_1994_DieSkepsisunddieUnentscheidbarkeitderAlternativengründetinderunbestimmtenLimitationunseresendlichenWissens | 2->1 | 7 | 14 | ✅ driftfrei | gruen |
| 57 | Meder_1994_DistinktionsbasisfürdenWandelderKommunikationsgemeinschaftistderWandelderMedien | 2->1 | 6 | 12 | ✅ driftfrei | gruen |
| 58 | Meder_1994_SkepsisoderpädagogischeSkepsis | 2->1 | 14 | 27 | ✅ driftfrei | gruen |
| 59 | Meder_1995_DasKompendium | 2->1 | 445 | 0 | ✂️ offen | gelb |
| 60 | Meder_1995_DidaktischeÜberlegungenzueinemverändertenUnterrichtdurchdenEinsatzneuerTechnologien | 2->1 | 15 | 29 | ✅ driftfrei | gruen |
| 61 | Meder_1995_KonstruktionundRetrievalvonWissen | 2->1 | 138 | 275 | ✅ driftfrei | gruen |
| 62 | Meder_1995_Mitarbeiter2000_2010 | 2->1 | 65 | 129 | ✅ driftfrei | gruen |
| 63 | Meder_1995_Multimedia_eineHerausforderungfürdieBildungoderLesenundSchreibeninderInformationsgesellschaft | 1->1 | 7 | 7 | ✅ driftfrei | gruen |
| 64 | Meder_1995_MultimediaoderMcLuhanimneuenLicht | 2->1 | 8 | 15 | ✅ driftfrei | gruen |
| 65 | Meder_1995_TechnikundBildung | 2->1 | 10 | 20 | ✅ driftfrei | gruen |
| 66 | Meder_1996_DerSprachspieler | 4->1 | 7 | 28 | ✅ mit Drift B | gelb |
| 67 | Meder_1996_SimulationderGewichtungheterogenerArgumente | 2->1 (90°) | 10 | 19 | ✅ mit Drift B | gelb |
| 68 | Meder_1997_AbbildungvonSachverhalten | 2->1 | 14 | 0 | ✂️ offen | grau |
| 69 | Meder_1997_Ethik | 2->1 | 17 | 0 | ✂️ offen | grau |
| 70 | Meder_1997_InternetOnlineundTelematikoderNeueZeitfensterfürWeiterbildung | 2->1 | 14 | 27 | ✅ driftfrei | gruen |
| 71 | Meder_1997_ÜberlegungenzurBewertungvonEdutainment_Produkten | 2->1 | 6 | 11 | ✅ driftfrei | gruen |
| 72 | Meder_1998_ComputerspieleinderKinderkultur | 2->1 (90°) | 60 | 120 | ✅ mit Drift B | gelb |
| 73 | Meder_1998_DasKonzeptzurEinrichtungderNationalenUmweltinformationsstellefürberuflicheBildung | 1->1 | 8 | 8 | nativ_text | gruen |
| 74 | Meder_1998_EdutainmentunddasSich_zu_Tode_Vergnügen | 2->1 (90°) | 9 | 17 | ✅ mit Drift B | gelb |
| 75 | Meder_1998_EdutainmentunddasSichzuTodeVergnügenderPostmoderne | 1->1 | 10 | 0 | ⬜ | — |
| 76 | Meder_1998_MathematikfürdieAllgemeinheit | 1->1 | 25 | 25 | ✅ driftfrei | gruen |
| 77 | Meder_1998_NeueTechnologienundErziehung_Bildung | 2->1 | 13 | 23 | ✅ driftfrei | gruen |
| 78 | Meder_1998_StudienbriefzumweiterbildendenwissenschaftlichenStudiengangCongress_undTagungsmanagement | 1->1 | — | 29 | ✅ driftfrei | — |
| 79 | Meder_1998_Wissensorganisation_StudienbriefzumwissenschaftlichenStudiengangCongress_undTagungsmanagement | 1->1 | 29 | 29 | ✅ driftfrei | gelb |
| 80 | Meder_1999_ActionFunoderSinn_ | 2->1 | 6 | 0 | ✂️ offen | gelb |
| 81 | Meder_1999_DasWelthafteimMotivdervirtuellenWelten | 2->1 | 11 | 0 | ✂️ offen | grau |
| 82 | Meder_1999_DieEinheitvonTourismus | 2->1 (90°) | 5 | 0 | ✂️ offen | gelb |
| 83 | Meder_1999_InternetundBildung | 1->1 | 18 | 0 | ✂️ offen | gelb |
| 84 | Meder_1999_PädagogikderFreizeit&Medien | 2->1 (90°) | 10 | 0 | ⬜ | — |
| 85 | Meder_1999_PädagogischeDifferenz | 2->1 | 4 | 0 | ✂️ offen | gelb |
| 86 | Meder_1999_Rethorik_DasbesondereSprachspielfürTheorie | 2->1 (90°) | 9 | 0 | ✂️ offen | gelb |
| 87 | Meder_1999_SpektrumFreizeit_Heft2_Hg | 2->1 (90°) | 10 | 0 | ✂️ offen | gelb |
| 88 | Meder_1999_ÜberEinheitundDifferenzvonSozialpädagogik | 2->1 (90°) | 10 | 0 | ✂️ offen | gelb |
| 89 | Meder_2000_BildungswertInternet | 2->1 | 17 | 0 | ✂️ offen | grau |
| 90 | Meder_2000_DasSprachspielderVernunft | 2->1 | 19 | 0 | ✂️ offen | gelb |
| 91 | Meder_2000_DidaktischeOntologien | 2->1 | 15 | 0 | ✂️ offen | gelb |
| 92 | Meder_2000_FordertdiecomputergestützteInformationsverarbeitungneueLernziele | 2->1 | 7 | 0 | ✂️ offen | grau |
| 93 | Meder_2000_ÜberlegungenzuWolfgangCramersphilosophischerGrundlegungdesBildungsgedanken | 2->1 (90°) | 7 | 0 | ✂️ offen | gelb |
| 94 | Meder_2001_Computerspiele_Theorie | 1->1 | 25 | 25 | ✅ driftfrei | gruen |
| 95 | Meder_2001_Computerspiele_Vorwort | 1->1 | 7 | 7 | ✅ driftfrei | gruen |
| 96 | Meder_2001_DidaktischeOntologien | 2->1 | 12 | 0 | ✂️ offen | gelb |
| 97 | Meder_2001_DieBildungsreiseTraditionundProblemorientierung | 1->1 | 13 | 0 | ✂️ offen | grau |
| 98 | Meder_2001_MultimediainderAusbildungvonPädagogen | 2->1 (90°) | 7 | 0 | ✂️ offen | gelb |
| 99 | Meder_2001_MöglichkeitenundUnmöglichkeitenpädagogischerZukunftsantizipationen | 2->1 | 12 | 0 | ✂️ offen | gelb |
| 100 | Meder_2001_ProblemorientierteSystematikderErziehungswissenschaft | 2->1 | 12 | 0 | ✂️ offen | gelb |
| 101 | Meder_2001_ZeitundGrammatikimSprachpiel | 2->1 | 15 | 0 | ✂️ offen | gelb |
| 102 | Meder_2002_DieGeltungsproblematikbeiRichardHönigwald | 2->1 (90°) | 17 | 0 | ✂️ offen | gelb |
| 103 | Meder_2002_LernenderAutomatLernmatrix | 1->1 | 4 | 0 | ⬜ | grau |
| 104 | Meder_2002_Lernmatrix | 1->1 | 4 | 0 | ⬜ | — |
| 105 | Meder_2002_NichtinformellesLernen | 2->1 (90°) | 8 | 0 | ✂️ offen | gelb |
| 106 | Meder_2002_Raummethapher | 2->1 | 16 | 0 | ✂️ offen | grau |
| 107 | Meder_2003_DerNeukantianismusalsHintergrund | 2->1 | 10 | 0 | ✂️ offen | grau |
| 108 | Meder_2003_GrundlagenzueinerTheoriederDidaktik | 2->1 | 17 | 0 | ✂️ offen | gelb |
| 109 | Meder_2003_KritikundSkepsis | 2->1 | 5 | 0 | ✂️ offen | grau |
| 110 | Meder_2003_L3-eindidaktischesModellalsImpulsgeber. | 1->1 | 11 | 0 | ✂️ offen | gelb |
| 111 | Meder_2003_NeueChancenfürdieJugendinderWissensgesellschaft | 2->1 | 8 | 0 | ✂️ offen | gelb |
| 112 | Meder_2003_PädagogikderFreizeit&Medien | 2->1 (90°) | 10 | 0 | ✂️ offen | gelb |
| 113 | Meder_2004_DerSprachspieler | 2->1 | 138 | 0 | ✂️ offen | gelb |
| 114 | Meder_2004_NeueChanceninderWissensgesellschaft | 2->1 | 91 | 0 | ✂️ offen | grau |
| 115 | Meder_2004_WissenschaftstheoretischeÜberlegungenzurEvaluationsforschung | 4->1 | 7 | 28 | ✅ mit Drift B | gelb |
| 116 | Meder_2005_Analogien | 1->1 | 12 | 0 | ✂️ offen | gelb |
| 117 | Meder_2005_GlobaleBildungsmärkteinderWissensgesellschaft | 2->1 (90°) | 3 | 0 | ✂️ offen | gelb |
| 118 | Meder_2005_HandlungundZeit_NichtHandlungundFreizeit | 2->1 | 12 | 0 | ✂️ offen | gelb |
| 119 | Meder_2006_Web-Didaktik | 2->1 | 154 | 0 | ✂️ offen | gelb |
| 120 | Meder_2006_Web-Didaktik_old | 2->1 (90°) | — | 0 | ⬜ | — |
| 121 | Meder_2006_web_didaktik_new_ohneOCR | 2->1 | — | 0 | ⬜ | — |
| 122 | Meder_2007_DerLernprozessalsPerformanteKorrelationvonEinzelnemundkulturellerWelt. | 1->1 | 17 | 0 | nativ_text | gruen |
| 123 | Meder_2007_DieGrenzenderErziehungswissenschaftsindAbsolut | 4->1 | 6 | 24 | ✅ mit Drift B | gelb |
| 124 | Meder_2007_Kontingenz | 1->1 | 13 | 13 | ✅ driftfrei | gelb |
| 125 | Meder_2007_TheoriederMedienbildung | 2->1 (90°) | 9 | 19 | nativ_text | gruen |
| 126 | Meder_2008_30JahreFreizeitpädagogik | 1->1 | 13 | 13 | nativ_text | gruen |
| 127 | Meder_2008_BildungundvirtuelleWeltenCyberbildung | 2->1 (90°) | 7 | 0 | ✂️ offen | gelb |
| 128 | Meder_2008_DasRadikaledenkenÜberdasUnverträglichedesRealen | 2->1 | 12 | 0 | ✂️ offen | gelb |
| 129 | Meder_2008_HilfeoderDienstleistung | 1->1 | 16 | 0 | ✂️ offen | gelb |
| 130 | Meder_2008_LachenundWeinenalsGrenzerfahrungendesMenschen | 2->1 | 13 | 0 | ✂️ offen | gelb |
| 131 | Meder_2008_LaudatioPeterDiepold_DGfE-Mitteilungen37 | 1->1 | 8 | 8 | nativ_text | gruen |
| 132 | Meder_2008_LuhmannscheSystemtheorie | 1->1 | 20 | 0 | ✂️ offen | gelb |
| 133 | Meder_2008_PersonundPersonalitätinderPostmoderne | 2->1 | 13 | 0 | ✂️ offen | gelb |
| 134 | Meder_2008_WalterBenjamin | 1->1 | 19 | 0 | ✂️ offen | gelb |
| 135 | Meder_2008_ÜberdieÄsthetisierungunsererWelt | 2->1 | 12 | 0 | ✂️ offen | gelb |
| 136 | Meder_2009_Assurance | 1->1 | 9 | 9 | ✅ driftfrei | gelb |
| 137 | Meder_2009_KlassifikationderMedien | 2->1 | 12 | 22 | ✅ mit Drift B | gruen |
| 138 | Meder_2009_LernprozesseAlsPerformanz | 1->1 | 17 | 17 | nativ_text | gruen |
| 139 | Meder_2009_MedientheoretischeGrundlagenderMedienpädagogik | 2->1 | 10 | 19 | ✅ driftfrei | gruen |
| 140 | Meder_2009_Prüfungsverfahren | 1->1 | 33 | 33 | ✅ driftfrei | gelb |
| 141 | Meder_2009_Qualitätssicherung | 1->1 | 9 | 9 | ✅ driftfrei | gelb |
| 142 | Meder_2009_RQCC | 1->1 | 9 | 9 | ✅ driftfrei | gelb |
| 143 | Meder_2010_SeinalsRelation | 4->1 | 8 | 32 | ✅ mit Drift B | gelb |
| 144 | Meder_2013_Habitus | 1->1 | 14 | 14 | ✅ driftfrei | gelb |
| 145 | Meder_2014_DasBildungskonzeptalspolitischerKampfbegriff | 2->1 (90°) | 11 | 0 | ✂️ offen | gelb |
| 146 | Meder_2014_DasMediumalsFaktizitätderWechselwirkungvonIchundWelt | 1->1 | 25 | 25 | ✅ driftfrei | — |
| 147 | Meder_2014_EinleitungPerspektivenderMedienbildung | 1->1 | 3 | 3 | ✅ driftfrei | — |
| 148 | Meder_2014_EmpirievonProzessen | 2->1 | 12 | 24 | ✅ driftfrei | gelb |
| 149 | Meder_2014_Perpektive_Einleitung | 1->1 | 9 | 0 | ✂️ offen | gelb |
| 150 | Meder_2014_Perpektiven_Medium | 1->1 | 33 | 0 | ✂️ offen | gelb |
| 151 | Meder_2014_WissensartenundDesignvonLernumgebungen | 2->1 | 15 | 0 | ✂️ offen | gelb |
| 152 | Meder_2014_meder-iske_empirie-von-prozessen | 2->1 | — | 24 | ✅ driftfrei | — |
| 153 | Meder_2015_Bildungsphilosophie | 1->1 | 21 | 21 | nativ_text | gruen |
| 154 | Meder_2015_BildungsphilosophieAnfangUndFortgang | 1->1 | — | 0 | ⬜ | — |
| 155 | Meder_2015_ComputerspieleinderKinderkultur | 1->1 | 255 | 255 | ✅ driftfrei | gruen |
| 156 | Meder_2015_Technologien | 1->1 | 12 | 12 | ✅ driftfrei | gelb |
| 157 | Meder_2015_materiaquantitatedesignata | 1->1 | 16 | 16 | nativ_text | gruen |
| 158 | Meder_2017_KonstitutionDerMedienpaedagogik | 1->1 | 16 | 16 | nativ_text | gruen |
| 159 | Meder_2018_Freizeit40_ocred | 2->1 | 6 | 0 | ✂️ offen | gelb |
| 160 | Meder_2020_Chapter_BildungUndDaten-Kapitalismus | 1->1 | 15 | 15 | ✅ driftfrei | gelb |
| 161 | Meder_2021_BildungAlsKorrelation | 2->1 | 17 | 34 | nativ_text | gruen |
| 162 | Meder_2022_Immanenz_in_der_Transzendenz | 1->1 | 26 | 26 | nativ_text | gruen |
| 163 | Meder_2026_InterviewGeschichteMedienpaedagogik_Iske | 1->1 | 15 | 15 | nativ_text | gruen |
| 164 | Meder_Barberi_2019_ Walter_Benjamin | 1->1 | 8 | 0 | ⬜ | — |

Hinweis: Der 20er-Verbindlichkeitsreport nennt `Meder_1990_DiegoldeneRegelderKritik` abweichend „2->1 übereinander“, die maßgebliche 164er-Datei dagegen 4->1; ebenso ist `Meder_2014_DasBildungskonzeptalspolitischerKampfbegriff` dort 1->1, in der 164er-Datei 2->1 (90°). Diese Widersprüche werden ausgewiesen, nicht still harmonisiert.
