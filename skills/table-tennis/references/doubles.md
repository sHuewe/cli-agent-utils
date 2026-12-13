# Analyse historischer Doppel

Für Sandbox-Aufrufe stets skill="table-tennis" und script="scripts/tt.py"
(einschließlich scripts/) mit Unterkommando und Optionen als args verwenden.

Vergleiche beobachtete Paarungen einer Mannschaft, nicht alle denkbaren
Doppelkombinationen prognostizieren.

```bash
python scripts/tt.py doubles-analysis --team-id 123 --association WTTV --season 26--27 --group-id 456 --half gesamt --last-matches 10
```

Mannschafts-ID, Verband, Saison und Gruppen-ID müssen verifiziert sein.
Der optionale URL-Slug der Liga hat den Standardwert x. Standardmäßig
werden die letzten 10 beendeten Mannschaftsspiele, maximal 19, innerhalb
der gewählten Halbserie (gesamt, vr, rr) betrachtet. Das Skript ruft den
Gruppenspielplan einmal und je ausgewähltem Spiel höchstens einen Bericht
ab. Fehlende Berichte werden nicht durch ältere Begegnungen ersetzt.
Abgesagte, geplante und nicht abgeschlossene Spiele sind ausgeschlossen.

Sind verifizierte Begegnungs-IDs bereits bekannt:

```bash
python scripts/tt.py doubles-analysis --team-id 123 --team-name "Example Club III" --meeting-id 789 --meeting-id 790
```

Hier sind keine Spielplan- oder Gruppenparameter notwendig. Der exakte
Mannschaftsname ist nur bei fehlenden IDs im Bericht nötig; kein geratener
Alias. Doppelte IDs werden entfernt.

Jedes Doppel wird unabhängig von der Partnerreihenfolge über die beiden
Spieler-IDs identifiziert. Das Ergebnis enthält played, wins, losses,
win_rate (0..1), sets_won, sets_lost und tatsächliche Spiele mit
Gegnerpaarung, Datum (soweit bekannt), Heim/Auswärts und Begegnungs-ID.
Paarungen sind nach Stichprobengröße, dann Siegen sortiert, nicht nach
kalibrierter Spielstärke. Fehlende Berichte, nicht verifizierte
Mannschaftsidentität, unbekannte Spieltypen und unvollständige/ungültige
Ergebnisse werden separat ausgewiesen. Explizit markierte kampflose Spiele
sind ausgeschlossen; nicht markierte können unter Umständen nicht erkannt
werden. Kein Ergebnis für ein Doppel bedeutet keine auswertbare
Beobachtung im Zeitraum, nicht null Siege oder schlechte Leistung.

Berücksichtige Stichprobengröße, Zeitraum und Gegnerstärke beim Vergleich
roher Siegquoten. Es werden weder aktueller TTR noch historische Gegner-TTR
abgerufen. Die Analyse bleibt vom Monte-Carlo-Modell getrennt: Die
Simulation nutzt weiterhin das arithmetische Mittel der beiden Einzel-TTR
als Doppelheuristik.
