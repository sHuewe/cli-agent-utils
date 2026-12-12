# Context-Datenvertrag

Das installierte Skript durchsucht den Context-Ordner des Nutzers niemals
selbst. Der Core löst registrierte Dateien auf und übergibt ausschließlich
explizit ausgewählte Eingaben an die Sandbox. Dieses Dokument definiert
die kanonischen CSV-Formate für den Skill und die vorhandenen Python-Parser.

## Context-Resources und installierte Skill-Resources

- Installierte Skill-Resources (references/*.md usw.) sind relativ zum
  Skill-Verzeichnis und werden mit agent__read_skill_resource(skill,path)
  gelesen. Sie beschreiben Methodik und Tool-Syntax, keine privaten Nutzerdaten.
- Registrierte Context-Dateien sind Benutzer-/Projektdaten. Im Inline-Modus
  werden Inhalte eingebunden, im Resource-Modus Metadaten bereitgestellt
  und Inhalte bei Bedarf mit agent__read_skill_context(skill,name) gelesen.
  Collections stellen einzelne Resource-Namen wie collection/player-001.csv
  bereit, keine Verzeichniseingabe.
- Inline- und Resource-Dateien können direkt als context_file-Eingaben an
  installierte Skripte übergeben werden. Ein registrierter Name ist kein
  OS-Pfad. Skill-Referenzen und Sandbox-Artefakte haben eigene Namensräume.
- Siehe config.example.toml für Beispiele beider Vereine. Bevorzuge kompakte
  Inline-TTR-Tabellen und Historien als Collections. Echte Spielerdaten
  bleiben im privaten Context-Ordner außerhalb des Skills.

## Allgemeine CSV-Anforderungen

UTF-8 (optional BOM), Komma, eindeutige exakte Spaltenüberschriften
(Groß-/Kleinschreibung beachten), mindestens eine Datenzeile, konsistente
Spaltenanzahl. Weitere Spalten werden akzeptiert, aber ignoriert, sofern
unten nicht ausdrücklich beschrieben. Keine automatischen Aliasnamen oder
Umwandlung der Groß-/Kleinschreibung. Maximal 128.000 Bytes je CSV,
512 TTR-Zeilen und 200 Einzel je Historie. Ungültige Pflichtwerte führen
zu einem Fehler, nicht zu erfundenen Daten.

## CSV der aktuellen TTR-Werte

Kanonischer vollständiger Header:

```csv
player_id,ttr,date,player_name,club
player-001,1203,2026-10-04,Example Player,Example Club
```

| Feld | Pflicht im Parser | Bedeutung |
|---|---|---|
| player_id | ja | Eindeutiger exakter Zeichenkettenschlüssel, 1..64 ASCII-Zeichen; beginnt mit Buchstabe/Ziffer, danach Buchstaben/Ziffern/_/-. Duplikate auch bei abweichender Groß-/Kleinschreibung unzulässig; Zuordnung unterscheidet Groß-/Kleinschreibung. Numerische IDs als Zeichenketten erhalten. |
| ttr | ja | Tatsächlicher aktueller Tages-TTR, ganze Zahl 0..4000, kein Q-TTR oder Performance-Schätzwert. |
| date | ja | Stichtag, ISO YYYY-MM-DD. Für player-analysis nicht vor dem letzten erfassten Spiel. |
| player_name | nein, empfohlen | Anzeigename des Spielers; ermöglicht verständliche Berichte. |
| club | nein, empfohlen | Vereinsname des Spielers; keine Mannschafts-/Aufstellungs-ID. |

Weitere Spieler in der Rangliste sind zulässig; die Einzelanalyse verwendet
nur den ausgewählten exakten player_id. Veröffentlichter Q-TTR ist ein
anderer Ratingtyp; nicht stillschweigend als aktuellen TTR speichern.
Für eine bekannte approximative Referenz explizit --reference-ttr und
passenden rating-kind verwenden sowie Herkunft offenlegen, statt sie
als aktuell auszugeben. Ohne geeignete Referenz beide Referenzoptionen
weglassen.

## CSV gewerteter Einzel

Kanonischer vollständiger Header (Historie eines Spielers pro Datei):

```csv
Datum,Mannschaft,Spieler,TTR_Gegner,Ergebnis,TTR_INITIAL
2026-10-01,Example Opponent II,Opponent A,1250,3:1,1200
2026-10-01,Example Opponent II,Opponent B,1190,1:3,1200
```

| Feld | Pflicht im Parser | Bedeutung |
|---|---|---|
| Datum | ja | Datum des gewerteten Ereignisses, ISO YYYY-MM-DD. |
| Mannschaft | nein, empfohlen | Gegnerische Mannschaft; leer bei Nicht-Ligaspielen (z.B. Turnier). Fehlt die Spalte, ist die Klassifikation unbekannt. Keine eigene Mannschaft, Position oder Wettbewerbs-ID. |
| Spieler | nein, empfohlen | Anzeigename des Gegners, niemals Inhaber der Historie. Kein Zuordnungsschlüssel und statistisch nicht verwendet. |
| TTR_Gegner | ja | Gegnerischer TTR vor dem Ereignis, ganze Zahl 0..4000. |
| Ergebnis | ja | Beendetes Einzel über drei Gewinnsätze aus Sicht des Inhabers: 3:0,3:1,3:2,0:3,1:3,2:3. |
| TTR_INITIAL | ja | Eigener TTR des Inhabers vor dem Ereignis, ganze Zahl 0..4000. Alle gewerteten Einzel desselben Ereignisses nutzen dessen initialen TTR. |

Ein gewertetes Einzel pro Zeile, keine Doppel oder ungewerteten kampflosen
Spiele. Tatsächliche Reihenfolge innerhalb eines Tages erhalten; der Parser
sortiert stabil nach Datum. Die Datei kann mehrere Mannschaften und Turniere
umfassen. Eigene Aufstellung, aktueller TTR oder genaue Ereignisgrenzen
lassen sich daraus allein nicht ableiten.

## Identität und Übergabe

Benenne Historien als <player_id>.csv. Der Dateiname ohne Endung entspricht
dem exakten player_id in der passenden TTR-Tabelle. Das ist der Vertrag
zwischen Context, player-analysis und Mannschafts-Flow. Gegnernamen,
Vereinsnamen, Meldepositionen und Collection-Präfixe sind keine
Zuordnungsschlüssel. API-IDs erst nach Prüfung des ID-Namensraums zuordnen.
Bei widersprüchlicher Identität oder mehrfachen Ressourcen Mehrdeutigkeit
auflösen oder benennen; keine beliebige Datei wählen. Konverter und Skript
benötigen keine mit dem Skill ausgelieferten Echtdaten.

Beispiel für direkte Übergabe (Namen durch tatsächlich registrierte
Context-Namen ersetzen; die folgenden sind Platzhalter):

```json
{
  "skill": "table-tennis",
  "script": "scripts/tt.py",
  "args": [
    "player-analysis",
    "--matches-file", "/work/input/matches.csv",
    "--player-id", "player-001",
    "--ratings-file", "/work/input/ratings.csv",
    "--windows", "10", "20",
    "--rating-kind", "ttr"
  ],
  "inputs": [
    {"name": "matches.csv", "context_file": "histories_opponent/player-001.csv"},
    {"name": "ratings.csv", "context_file": "current_ratings_opponent"}
  ]
}
```

Denselben Aufruf für den anderen Verein mit dessen passenden Namen und ID
verwenden. Der Sandbox-Dateiname darf matches.csv lauten, obwohl die
Quelldatei player-001.csv heißt: Der Agent übergibt die exakte Quell-ID
als --player-id. CSV nicht aus modellseitig sichtbaren Zeilen rekonstruieren,
keine OS-Tools zur Suche nach privaten Context-Pfaden einsetzen. Auch
Inline-TTR-Dateien sind unter ihrem registrierten Namen als context_file
verwendbar. Ressourcen nur bei Bedarf zur Identitätsprüfung lesen.
Für eine explizite skalare Referenz --reference-ttr und optional
--reference-date statt --ratings-file nutzen; ohne Referenz weglassen.
Siehe performance.md für Ergebnisfelder und match-forecast.md für den
integrierten Workflow.

Der Python-Parser prüft Pflichtfelder, Typen und Grenzen. Die vollständigen
kanonischen Header sind eine Empfehlung zur Interoperabilität, keine neue
inkompatible Pflicht. Die Zuordnung von Dateiname und ID erfolgt durch
Aufrufer/Flow, da die Sandbox explizit benannte Eingaben erhält.
