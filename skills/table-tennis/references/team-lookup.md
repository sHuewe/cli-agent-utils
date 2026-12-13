# Mannschaftsidentität, Spielpläne, Meldung und Historie

Diese Referenz gilt für Mannschaftsabfragen und Aufstellungen. Für eine
umfassende Prognose folge zusätzlich [match-forecast.md](match-forecast.md).

## Mannschaftsidentität und Spielplanabfragen

Konfiguriere `default_team` als Zeichenkettenalias (z.B. "2") und `teams`
als Tabelle mit diesen Aliasen als Schlüsseln. Jede Mannschaftsreferenz
enthält einen verifizierten `name` (exakter team_name aus club-teams,
kein geratener Vereinsanzeigename) und/oder `team_id` sowie die zugehörige
verifizierte `season` (YY--YY). Optionale group_id und league_name sind
ebenfalls saisonbezogen. Siehe references/config.example.toml. Alias "3"
bezeichnet die konfigurierte dritte Mannschaft, ist aber keine API-ID
oder API-Bezeichnung. Alte numerische Arrays sind mehrdeutig und keine
exakten Mannschaftsreferenzen. Aus 3 niemals einen Vereins-/Mannschaftsnamen
oder eine API-Zeichenkette raten. Bei einer Anfrage zu einer Mannschaft
nicht alle konfigurierten Mannschaften abfragen.

Ist die Mannschafts-ID für die angefragte Saison bekannt, verwende sie
direkt, ohne Verein oder Mannschaft erneut zu suchen. Nächster Gegner:
`next-matches --team-id 314159 --season 26--27` (Beispiel-ID; durch
verifizierte Werte ersetzen). Bei bekannter saisonbezogener group_id und
bekanntem Verband den detaillierten Gruppenspielplan bevorzugen:
`next-matches --team-id 314159 --season 26--27 --association WTTV --group-id 123456`.
--league nur mit verifiziertem URL-Slug der Liga angeben, andernfalls
gilt der dokumentierte Platzhalter x. Der Gruppenspielplan wird einmal
abgerufen und nach exakten Mannschafts-IDs statt Namen gefiltert.
Für mehrere Mannschaften eines Vereins in verschiedenen Gruppen kann
alternativ der detaillierte Vereinsspielplan mit --association und
--club-number (ohne --group-id) gewählt werden. --team-id für mehrere
Mannschaften wiederholen. Nur IDs der gewählten Gruppe bzw. des Vereins
verwenden. is_home ist true bei eigener ID = team_home_id, false bei
eigener ID = team_away_id; team_home steht zuerst, team_away danach.
meeting_id, opponent_team_id und location aus diesem Ergebnis verwenden.
Heim/Auswärts niemals aus der Reihenfolge des einfachen Spielplans
ableiten, der nur Gegner angibt. Bei is_home=null bzw. fehlendem location
Unbekanntheit angeben. Keine zusätzlichen Berichte für bereits bekannte
Details abrufen. --date für "nächster", "kommender" bzw. "nächster Gegner"
weglassen; nur bei explizit angefragtem lokalem Kalendertag angeben
(auch heute/morgen). Standardmäßig wird der früheste kommende Spieltag
der angefragten Mannschaften geliefert. Bei unbekannter oder saisonfremder
ID den exakten konfigurierten Namen für die angefragte Saison über
club-teams auflösen oder bei Mehrdeutigkeit nachfragen. Keine alten oder
geratenen IDs verwenden. Alternative mit exaktem Namen:
`next-matches --club-number 12345 --association WTTV --team "Erwachsene III (4er)" --season 26--27`
(nur Beispielwerte). Namen aus club-teams können von group-roster- oder
URL-Namen abweichen; nicht ungeprüft austauschen.

## Gegneranalyse

Für eine umfassende Prognose gilt zusätzlich
`references/match-forecast.md`. Eine Meldung ist keine beobachtete
Aufstellung; bevorzuge `team-analysis` mit jüngeren Berichten bei
unbestätigten Teilnehmern. Vergleiche bei verfügbaren Berichten tatsächliche
gemeinsame Aufstellungen, nicht nur individuelle Einsatzhäufigkeiten.
Eine historische Aufstellung ist ein Kandidat, keine bestätigte Verfügbarkeit.

1. Ermittle die Begegnung aus bekanntem Context oder beschaffe nur fehlende
   Details über search-club, club-teams, next-matches und team-schedule.
   Bei namentlich genanntem Gegner exakte Mannschaft und Saison bestätigen;
   tatsächliche Gruppen-ID und Liga verwenden (beide Mannschaften sollten
   derselben Gruppe angehören). API-Saisonformat YY--YY. Richtige Halbserie
   (vr/rr) nach Wettbewerbsspielplan, nicht allein nach Datum wählen.
2. team-analysis für wahrscheinliche Teilnehmer, team-roster für reine
   Meldungsfragen mit Verband, Saison, Liga, Gruppen-ID, exakter
   Mannschafts-ID/-Name, Halbserie und tatsächlicher Einzelspielerzahl
   (2/3/4/6) verwenden. Bei mehrdeutigem Namen/ID nachfragen. Spielsystem
   anhand head_infos prüfen, nicht vier Spieler unterstellen.
3. team-analysis sortiert nach jüngeren beobachteten Einsätzen, dann
   Saisoneinsätzen und Meldeposition. Heuristik, keine bestätigte Aufstellung.
   Status und fehlende Daten prüfen; keine Spielberechtigung, Verfügbarkeit
   oder exakten Aufstellungswahrscheinlichkeiten behaupten. club-schedule
   und weitere Mannschaftsergebnisse nur bei Bedarf für konkurrierende
   Begegnungen oder regelmäßige Ersatzeinsätze nutzen. Fehlende Q-TTR von
   Ersatzspielern ohne bereitgestellten aktuellen TTR oder geeigneten Q-TTR
   können aus der jeweiligen veröffentlichten Meldung stammen, nicht geraten werden.
4. Meldereihenfolge, wahrscheinliche Spieler, Alternativen, verfügbare
   aktuelle TTR mit Quelle/Datum, veröffentlichte Q-TTR und Halbserie,
   Stichprobengröße, Quellenlinks und Abrufdatum angeben. Keine
   veröffentlichten Ratings allein zur Duplizierung ausreichender aktueller
   Werte abrufen. Prognose von Tatsachen und Q-TTR von Tages-TTR trennen.

## Einzelreihenfolge (verbindlich)

Im deutschen Mannschaftsspielbetrieb bestimmt die gültige Mannschaftsmeldung
für Wettbewerb und Halbserie die relative Einzelreihenfolge (DTTB WO I 4.2, E 4).
Die Auswahl der Spieler ist variabel, ihre Reihenfolge nicht frei taktisch
veränderbar. Die Rangfolge aus team-analysis ist eine Einsatzheuristik,
KEINE gültige Positionsaufstellung. Wähle zunächst wahrscheinliche Teilnehmer,
ordne sie dann nach verifizierter Meldereihenfolge, einschließlich zulässiger
Ersatzspieler gemäß ihrer maßgeblichen Reihenfolge. Nicht nach TTR/Q-TTR
oder Einsatzanzahl sortieren. Position 2 und 3 niemals für ein taktisches
Szenario vertauschen, wenn die Meldung sie festlegt. Explizit bestätigte
Nutzerreihenfolge beachten und Konflikte mit verifizierter Meldung benennen,
nicht stillschweigend umsortieren. Bei unbekannter Reihenfolge von
Ersatzspielern oder neuer Halbserie die Unsicherheit angeben und nur nötige
Meldedaten abrufen. Keine Reihenfolge erfinden oder unbestätigtes Szenario
als regelkonform ausgeben. Tatsächliche Halbserie verwenden (verlegtes
Vorrundenspiel bleibt vr).

## Ersatzgestellung und Stamm-/Ist-Aufstellung

Nach [DTTB-WO mit WTTV-Durchführungsbestimmungen, Stand 1.7.2026,
S. 69, I 4.1–4.4](https://wttv.de/wp-content/uploads/Wettspielrodnung-DTTB.pdf#page=69)
ist die Meldung der einzelnen Zielmannschaft nicht der vollständige Kreis
der einsatzberechtigten Spieler. Spieler aus unteren Mannschaften derselben
Altersklasse können bei gültiger Mannschaftsmeldung, fehlendem Sperrvermerk
und bestehender Einsatzberechtigung ohne zahlenmäßiges Limit in höheren
Mannschaften desselben Vereins aushelfen (auch in derselben Gruppe).
Die Einsatzhäufigkeit allein erfordert weder eine Ummeldung noch eine
Sondergenehmigung und führt nicht zum Festspielen. Ersatzspieler kommen
von unten, nicht von oben. Gleichzeitige Einsätze sind verboten; bei
aufeinanderfolgenden Begegnungen muss die frühere beendet sein, bevor
die spätere beginnt. Besondere Einsatzbeschränkungen, Sperren und
Entscheidungsspiele sind nach den jeweils geltenden Vorschriften zu prüfen.

Regelmäßige Ersatzeinsätze sind insbesondere in unteren Klassen plausibel,
auch über eine ganze Halbserie. Unterscheide "nicht in der Zielmannschaft
gemeldet" von "nicht in der gültigen Vereinsmeldung enthalten". Ein
`registered=false` aus team-analysis bezieht sich auf den ausgewerteten
Meldepool, nicht auf die Einsatzberechtigung im gesamten Verein.
Verwende tatsächliche Einsätze als Prognoseevidenz, auch für Spieler
außerhalb dieses Pools. Wer in allen bisherigen Spielen mitwirkte,
gehört ohne gegenteilige Hinweise in die Hauptvariante, unabhängig
von der nominellen Mannschaftszugehörigkeit. Verifiziere bei Bedarf
die Reihenfolge anhand der gültigen Meldung der unteren Mannschaft;
keine Sondergenehmigungen, WES-/RES- oder sonstige Sonderstatus allein
aus vielen Einsätzen ableiten. Fehlende Meldedetails neutral benennen,
nicht als Verdacht eines Regelverstoßes darstellen.

## Doppelhistorie

doubles-analysis analysiert historische Doppelpaare einer bestimmten
Mannschaft und Saison. Es liest begrenzten Gruppenspielplan und beendete
Berichte (Standard 10, maximal 19) oder bekannte meeting-IDs. Tatsächliche
Paare werden unabhängig von Partnerreihenfolge nach Spieler-IDs gruppiert,
Siege/Niederlagen und Sätze gezählt sowie beobachtete Doppelresultate und
Abdeckung ausgegeben. Siehe references/commands.md und
[references/doubles.md](doubles.md). Bei geplanter Paarung historische
Belege verwenden, wenn der Nutzer Analyse wünscht oder sie bereits
vorliegen; nicht alle hypothetischen Paare oder jeden Gegner automatisch
untersuchen. Stichprobengröße, Zeitraum, fehlende Berichte und beobachtete
Siegquote angeben. Die Quote ist deskriptiv und gegnerabhängig, keine
bereinigte Wahrscheinlichkeit oder ein eigenständiges Synergiemaß.
Doppelhistorie bleibt getrennt von simulate-bundessystem: Mittelwertheuristik
nicht ersetzen, empirische Siegquoten nicht in die Simulation einspeisen
oder behaupten, dass sie Paarhistorien einbezieht. Gute historische Leistung
kann qualitativ berücksichtigt werden.
