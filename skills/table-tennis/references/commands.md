# Kommandos

Alle folgenden Kommandos werden mit agent__execute_skill_script und dem
exakten Skriptpfad "scripts/tt.py" aufgerufen (einschließlich scripts/,
niemals "tt.py").

## Tool-Aufruf: vollständige Argumente

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["search-club","--name","Example Club"],"inputs":[]}
```

- `args` beginnt mit dem Unterkommando, danach folgen dessen Optionen.
  Nur globale Optionen wie `--output /output/result.json` stehen davor.
- Jeder Parameter und jeder Wert ist ein eigenes String-Array-Element.
  Namen mit Leerzeichen bleiben ein Element, ohne zusätzliche Shell-Anführungszeichen.
- Bei normalen Online-Abfragen und dateilosen Offline-Rechnungen `inputs: []`
  verwenden. `inputs` dient ausschließlich der Dateiübergabe (siehe context-contract.md).
- Bei einer Korrektur immer den vollständigen Aufruf senden, nicht nur die
  fehlenden Argumente. Keine Unterkommandos oder Parameter erfinden.

Alle Beispiele beziehen sich auf das Skill-Root; die folgenden Kommandozeilen
sind args des Skript-Tools, keine alternativen Skriptpfade. IDs sind
Platzhalter. Python 3.11+ mit System-Zeitzonendaten (Europe/Berlin);
keine pip-Abhängigkeiten.

## Kürzesten passenden Workflow wählen

| Frage | Befehle |
|---|---|
| Verein finden | search-club |
| Mannschaften eines Vereins | search-club → club-teams |
| Spiele eines Vereins an einem bestimmten Tag | search-club → club-schedule → Datum und Spielstatus filtern |
| Spiele bekannter Mannschaften an einem bestimmten Tag (auch vergangen) | next-matches mit --team-id und --date |
| Nächster Gegner | next-matches ohne --date |
| Spielplan einer Mannschaft | team-schedule oder team-results |
| Ligatabelle | league-table |
| Meldung / Q-TTR | team-roster |
| Wahrscheinliche Aufstellung | team-analysis |
| Historische Doppel | doubles-analysis |
| Spielerperformance | player-analysis |
| Prognose bei festen Ratings und Aufstellungen | simulate-bundessystem |

Bereits bekannte, verifizierte Identitäten wiederverwenden. Für eine reine
Spielplanfrage keine Tabelle, Meldung, Spielerhistorie oder Prognose abrufen.

## Beispiel: Vereinsspiele an einem Kalendertag

1. Vereinsname über den obigen search-club-Aufruf auflösen, sofern unbekannt.
2. Aus dem eindeutig passenden Eintrag in `data.results` übernehmen:
   `clubnr` → `--club-number`, `organization_short` → `--association`.
   Die Vereinsnummer ist keine team_id.
3. Detaillierten Vereinsspielplan abrufen (Beispielwerte ersetzen):

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["club-schedule","--club-number","12345","--association","WTTV","--season","26--27"],"inputs":[]}
```

4. Aus `data` die Begegnungen am angefragten lokalen Datum (Europe/Berlin)
   ermitteln, Heim/Gast anhand der expliziten Mannschafts-IDs zuordnen und
   Spielstatus prüfen. Eine angesetzte Begegnung allein belegt kein gespieltes
   Match. Relative Datumsangaben zuerst als konkreten Kalendertag auflösen.

Falls nur die Mannschafts-IDs fehlen, liefert folgender Aufruf die
saisonbezogenen `team_id`, `team_name` und `group_id`:

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["club-teams","--club-number","12345","--association","WTTV","--season","26--27"],"inputs":[]}
```

Bei einer bereits verifizierten Mannschafts-ID kann eine exakte Datumsabfrage
auch direkt erfolgen (historische Begegnungen eingeschlossen):

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["next-matches","--team-id","1234567","--season","26--27","--date","2026-12-11"],"inputs":[]}
```

Mit bekannter Gruppen-ID und Verband den detaillierten Modus bevorzugen.
Ohne diese Metadaten liefert der einfache Modus keine gesicherte Heim/Gast-Zuordnung.
Für eine Ligatabelle ist die Gruppen-ID erforderlich, nicht die Vereinsnummer.
Bei reinen Berechnungen ist kein vorheriger Vereinsabruf nötig:

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["win-probability","--player","1200","--opponent","1300","--rating-kind","ttr"],"inputs":[]}
```

## Fehlerbehandlung

Bei exit_code=2 (Syntax) oder einer ungültigen Parameterkombination den
in stderr angebotenen Ressourcenaufruf nutzen, sofern die Referenz noch
nicht im Kontext vorliegt. Danach genau einen vollständig korrigierten
Aufruf versuchen. Fehlt weiterhin eine verifizierte Eingabe, diese gezielt
beschaffen oder die Einschränkung benennen; keine Argumente raten.
CSV-Vertragsfehler verweisen auf context-contract.md.
API-/Schemafehler sind keine Syntaxfehler: nicht mit geratenen Parametern
oder automatischen alternativen Endpunktaufrufen umgehen. Bei Zugriffslimit
oder HTTP 429 keine weiteren Abfragen durchführen.

## Befehlsreferenz

- `search-club --name "Example Club"` und `search-player --name "Example Player"`: gezielte anonyme Suche, optional --page.
- `club-teams --club-number 12345 --association WTTV --season 26--27`: exakter Saisonfilter, team_id, group_id, team_name und league_name.
- `team-players --team-id 123`: Namen und Meldeposition, kein garantierter Q-TTR.
- `team-schedule --team-id 123 --season 26--27`: Gegner-IDs und Termine.
- `club-schedule --club-number 12345 --association WTTV --season 26--27`: detaillierter Vereinsspielplan (optional verifizierter --club-slug).
- `group-schedule --association WTTV --season 26--27 --league x --group-id 456 --half gesamt`: vollständiger detaillierter Gruppenspielplan, normalisiert zu flachen Zeilen; x ist der dokumentierte Platzhalter für den Liga-URL-Slug.
- `next-matches --team-id 1234567 --season 26--27`: verifizierte ID direkt nutzen, ein Spielplanabruf je unterschiedlicher ID, keine Vereinssuche. --team-id für mehrere Mannschaften wiederholen. Saison explizit erforderlich. Einfacher Modus ohne Heim/Auswärts (is_home=null).
- `next-matches --team-id 1234567 --season 26--27 --association WTTV --group-id 456`: bevorzugter detaillierter Modus bei bekannter Gruppen-ID. Ein Gruppenspielplanabruf, Filter nach expliziten IDs. Optional --league mit verifiziertem URL-Slug (Standard x). Für mehrere IDs derselben Gruppe --team-id wiederholen. Bei Gruppen desselben Vereins --association WTTV --club-number 12345 statt --group-id, optional --club-slug. Liefert is_home, opponent_team_id/name, meeting_id und location soweit vorhanden. Unbekannte Schemas führen explizit zum Fehler; keine automatischen alternativen Endpunktaufrufe.
- `next-matches --club-number 12345 --association WTTV --team "Erwachsene II (4er)" --season 26--27`: Alternative mit exaktem Namen; --team für mehrere Mannschaften wiederholen, ein club-teams-Abruf. Mannschaftsnamen nicht aus Nummern raten. --team und --team-id nicht mischen. --date für nächsten Spieltag weglassen; `--date 2026-12-07` filtert exakt diesen lokalen Kalendertag. Ohne Datum beendete/abgesagte Spiele ausgeschlossen; explizite Datumsabfragen schließen historische Begegnungen ein. Für kleine Abfragen stdout.
- `group-roster --association WTTV --season 26--27 --league "Example League" --group-id 456 --half vr`: veröffentlichte Meldungen und Q-TTR.
- `team-roster --association WTTV --season 26--27 --league "Example League" --group-id 456 --half vr --team-name "Example Club III"`: eine exakte veröffentlichte Mannschaft.
- `team-results` und `team-statistics`: gleiche Gruppenparameter plus --team-id 123 --team-name "Example Club III"; --half gesamt (Standard), vr oder rr. team-results liest detaillierten Gruppenspielplan, filtert nach Mannschafts-ID (team-name aus CLI-Kompatibilität beibehalten); team-statistics nutzt mannschaftsspezifische Bilanzroute mit verifiziertem URL-Slug.
- `league-table --association WTTV --group-id 456`: Tabelle.
- `match-report --meeting-id 789`: Begegnungsdetails des anonymen Endpunkts; historische Ergebnisse können fehlen.
- `team-analysis --association WTTV --season 26--27 --league "Example League" --group-id 456 --team-id 123 --team-name "Example Club III" --half vr --squad-size 4 --last-matches 5`: begrenzte Heuristik. Exakter Mannschaftsname aus Meldung/Spielplan; Gruppen-Slug als --league möglich.
- `doubles-analysis --team-id 123 --association WTTV --season 26--27 --group-id 456 --half gesamt --last-matches 10`: deskriptive Ergebnisse tatsächlicher Doppel; optional verifiziertes --league (Standard x). Ein Gruppenspielplanabruf plus bis zu 19 beendete Berichte, Standard 10. Bei bekannten Begegnungen alternativ `doubles-analysis --team-id 123 --team-name "Example Club III" --meeting-id 789 --meeting-id 790` (IDs wiederholen, Gruppenargumente weglassen). Mannschaftsname nur zur exakten Seitenzuordnung bei fehlenden Berichts-IDs. Keine Ratings oder Simulationen. Ausgabe gruppiert ungeordnete Spieler-ID-Paare mit played, wins, losses, win_rate, Sätzen, einzelnen Spielbelegen, übersprungenen/fehlenden Berichten und Ausschlusszahlen. Siehe [doubles.md](doubles.md).
- `win-probability --player 1200 --opponent 1300 --rating-kind ttr`: Einzel-Siegwahrscheinlichkeit je Spieler anhand TTR-Formel.
- `simulate-bundessystem --home 1400 1300 1200 1100 --away 1350 1250 1200 1050 --rating-kind ttr`: alle zehn Spiele, standardmäßig 100 Simulationen. Optional `--n 10000`, `--seed 42` (Standard 0), `--home-doubles 1 4 2 3` und `--away-doubles 1 3 2 4` (Positionen von D1, dann D2; Standard jeweils 1 2 3 4). Ratings in tatsächlicher Aufstellungsreihenfolge, nicht sortiert.

CSV-Eingaben und exakter player_id-Zuordnungsvertrag: [context-contract.md](context-contract.md).
Vollständige Gegneranalyse mit Context-Resources, Aufstellungshistorie,
player-analysis und Simulation: [match-forecast.md](match-forecast.md).

- `player-analysis --matches-file /work/input/matches.csv --player-id player-001 --ratings-file /work/input/ratings.csv --windows 10 20 --rating-kind ttr`: vollständige Offline-Einzelanalyse. Alternativ `--reference-ttr` und optional `--reference-date`; `--k 16` ermöglicht explizite Prüfung der Ereigniskette. Bei großen Ergebnissen global `--output /output/result.json`.
- `team-compare --analyses-file /work/input/analyses.json --subset all`: exakte bedingte Spielstärke-Paarvergleiche und Holm-korrigierte p-Werte; optional `--subset league`. Eingabe ist ein Array von player-analysis-Ergebnissen mit eindeutigen Spieler-IDs.
- `performance-report --comparison-file /work/input/comparison.json`: deterministische deutsche Markdown-Tabellen aus team-compare mit Namen und Zeitfenstern; global `--output /output/tables.md`.
- `assemble-report --tables-file /work/input/tables.md --interpretation-file /work/input/interpretation.md`: Tabellen mit Interpretation verbinden; global `--output /output/report.md`.
- `performance-rating --opponents 1200 1250 1300 1350 --wins 3 --reference-ttr 1200 --rating-kind ttr`: geschätzter Performance-TTR und exaktes Konfidenzintervall.
- `performance-analysis --opponents 1200 1250 1300 1350 --wins 3 --player 1200 --rating-kind ttr`: erwartete vs. tatsächliche Siege, exakte Randwahrscheinlichkeiten und Performance-TTR.
- `performance-history --matches-file /work/input/matches.json --window 20 --stride 1 --rating-kind ttr`: gleitende Performance-Fenster, optionale historische eigene Ratings. Siehe [performance.md](performance.md) für alle Parameter, Eingabeformat, Interpretation und Grenzen.
- `ttr-calculate --player 1200 --opponents 1250 1300 --wins 1 --k 16 --rating-kind ttr`
- `ttr-scenarios --player 1200 --opponents 1250 1300 --k 16 --target 1210 --rating-kind qttr`

Einzelwahrscheinlichkeit, Bundessystem-Simulation und TTR-Rechnungen
benötigen keine Netzwerkanfragen. Die Simulation liefert alle 11 möglichen
Endergebnisse nach simulierter Häufigkeit sortiert, Anzahlen, Monte-Carlo-
Wahrscheinlichkeiten, exakte bedingte Modellwahrscheinlichkeiten,
Einzelspielwahrscheinlichkeiten und Heim-Sieg/Remis/Gast-Sieg. Vollständige
Spielfolge: D1-D1, D2-D2, A1-B2, A2-B1, A3-B4, A4-B3, A1-B1, A2-B2,
A3-B3, A4-B4 (DTTB WO E 6.3.1). Doppel nutzen mittleren TTR als Heuristik.
Grenzen siehe data-sources.md. Aktuelle vom Nutzer bereitgestellte oder
im Context vorhandene TTR bevorzugen; veröffentlichte Meldewerte sind
Q-TTR und können vom Tages-TTR abweichen. Bei gemischten Typen estimate
wählen. Die target-Option liefert null, wenn das Ziel im Ereignis
unerreichbar ist.
