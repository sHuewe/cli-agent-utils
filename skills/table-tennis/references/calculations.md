# Offline-Rechner und Ratingsemantik

## Skriptaufrufe

Jeder agent__execute_skill_script-Aufruf dieses Skills verwendet
skill="table-tennis" und script="scripts/tt.py" (relativ zum Skill-Root,
einschließlich scripts/). Nie script="tt.py" oder absolute Pfade. Dies
gilt für alle Kommandos, auch Performance-, Simulations- und TTR-Rechner,
sowie parallele Aufrufe. Vor erstem Aufruf bei unbekannter exakter Syntax
references/commands.md lesen. args beginnt mit dem Unterkommando, z.B.
["next-matches", "--team-id", "314159", "--season", "26--27"].
Nur das optionale globale --output PATH steht davor. Für kleine
Abfragen (club-teams, next-matches, team-schedule) standardmäßig stdout;
--output nur bei benötigtem Artefakt oder zu großer Ausgabe. Sandbox-Artefakt
ist keine Skill-Resource. Vorhandenes Artefakt als explizite Sandbox-Eingabe
wiederverwenden, nicht über read_skill_resource oder erneuten Abruf.
match-report niemals mit Platzhalter-ID aufrufen; Heim/Auswärts, Rang
oder fehlende Felder nicht raten. Bei unerwartetem Endpunkt-Schema
fehlende Information offenlegen statt wiederholt Argumente zu raten
oder auf sachfremde Anfragen auszuweichen.

## Ratingsemantik (verbindlich)

Über anonyme Skripte aus veröffentlichten Meldungen oder Ranglistenständen
abgerufene Werte sind **Q-TTR (QTTR)**, nicht aktueller Tages-TTR.
Aktueller TTR kann deutlich abweichen. Abgerufene Werte nicht als aktuellen
TTR bezeichnen, auch wenn ein API-Feld ohne verifizierten Typ ttr heißt.
Der Tages-TTR-Endpunkt wird nicht unterstützt. Vom Nutzer bereitgestellte
aktuelle TTR-Werte eigener oder gegnerischer Spieler (auch in konfigurierten
Context-Dateien) direkt verwenden, nie durch abgerufenen Q-TTR ersetzen.
Bei unklarem Datum, Identität oder Ratingtyp Ergebnis qualifizieren oder
nur fehlende Angaben erfragen. Sind alle benötigten Ratings vorhanden,
nur Offline-Rechner nutzen, keine HTTP-Anfragen zur Bestätigung oder
Anreicherung. Nur fehlende Gegnerwerte ermitteln. Typ und Datum/Halbserie
jedes Werts erhalten. Bei Q-TTR oder gemischten TTR/Q-TTR Änderungen und
Wahrscheinlichkeiten ausdrücklich als Schätzungen kennzeichnen und
qttr bzw. estimate wählen. Rechnerergebnisse aus bereitgestellten Werten
von myTT-abgerufenen Ratings unterscheiden.

## TTR

ttr-calculate für ein beendetes Ereignis, ttr-scenarios für zukünftige
Ergebnisse. Alle gewerteten Einzel eines Ereignisses nutzen die Ratings
vor dem Ereignis; Einzeländerungen nicht runden, keine Doppel oder
ungewerteten kampflosen Spiele einbeziehen. K (Standard 16 bei etablierten
Erwachsenen; bei Unsicherheit bestätigen) und Ratingtyp angeben. Bei Q-TTR
sind Ergebnisse Schätzungen. Szenariowahrscheinlichkeiten setzen
unabhängige Einzel voraus. Keinen Zugriff auf Tages-TTR/-Historie,
Login oder Premium-Zugriff behaupten.

## Einzelwahrscheinlichkeit und Mannschaftsprognose

`win-probability` für zwei bekannte Ratings und `simulate-bundessystem`
für eine vollständige Begegnung mit vier Spielern pro Mannschaft.
Beides offline, deterministisch bei gleichen Eingaben und Seed.
Bereitgestellte Ratings wiederverwenden; bei ausreichenden Werten
keine HTTP-Anfragen. Heim- und Gast-Ratings in gültiger Einzelreihenfolge
(Positionen 1–4) der ausgewählten Spieler übergeben, niemals nach TTR
oder taktisch umsortieren. Für Szenarien exakte bedingte Modell-
wahrscheinlichkeiten statt Monte-Carlo-Stichprobenunterschiede vergleichen.
Vollständiges Bundessystem mit zehn Spielen (zwei Doppel, acht Einzel)
prüfen, nicht Werner-Scheffler oder Abbruch am Siegpunkt.

Standardmäßig 100 vollständige Begegnungen mit Seed 0 simulieren.
Bekannte Doppelpositionen in D1-, D2-Reihenfolge angeben; sonst explizite
Annahme 1+2 und 3+4 auf beiden Seiten. Doppelwahrscheinlichkeiten anhand
arithmetischen Mittels der TTR des Paars, keine offiziellen Doppelratings;
keine Form-, Synergie- oder Heimvorteilskorrektur. Alle zehn Spiele bei
festen Ratings unabhängig. Häufigste simulierte Ergebnisse,
Anzahlen/Wahrscheinlichkeiten und Heim-Sieg/Remis/Gast-Sieg angeben.
Exakte bedingte Modellwahrscheinlichkeiten (Poisson-Binomial) ergänzen,
um Stichprobenrauschen von Modellannahmen zu unterscheiden. Nach
Simulationshäufigkeit sortieren oder exakte Rangfolge separat kennzeichnen.
Keine garantierten oder kalibrierten realen Wahrscheinlichkeiten behaupten.
rating-kind ttr/qttr/estimate entsprechend Eingabedaten.
