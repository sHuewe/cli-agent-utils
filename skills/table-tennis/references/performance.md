# Statistische Spielstärke- und Performance-Analyse

Alle Kommandos sind deterministisch, offline und verwenden die Python-
Standardbibliothek. Bei JEDEM Sandbox-Aufruf skill="table-tennis" und
script="scripts/tt.py" (nicht "tt.py") verwenden; Kommando und Optionen
als args übergeben. Für matches-file JSON als explizite benannte Eingabe
unter /work/input bereitstellen.

Beispiel für Tool-Argumente:
```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["performance-analysis","--matches-file","/work/input/matches.json","--reference-ttr","1203","--rating-kind","ttr"],"inputs":[{"name":"matches.json","text":"[{\"date\":\"2026-09-10\",\"opponent_rating\":1250,\"won\":true,\"player_rating\":1200}]"}]}
```
Diese Kommandos berechnen oder aktualisieren keinen offiziellen TTR.

## CSV-Vertrag (ein Spieler pro Datei)

Kanonischer Feld-, Identitäts- und Übergabevertrag:
[context-contract.md](context-contract.md). Hier eine Zusammenfassung
der Parseranforderungen und statistischen Verwendung.

UTF-8 (optional BOM), Komma, eindeutige exakte Spaltenüberschriften.
Pflicht: Datum (ISO YYYY-MM-DD), TTR_Gegner und TTR_INITIAL (ganzzahlige
TTR vor dem Ereignis 0..4000), Ergebnis (3:0, 3:1, 3:2, 0:3, 1:3, 2:3).
Optional Mannschaft (gefüllt bei Ligaspielen, leer sonst) und Spieler
(Anzeigename des Gegners, für Berechnung ignoriert); weitere Spalten
werden ignoriert. Nur beendete gewertete Einzel; Datenbereitsteller
muss kampflose Spiele/Doppel ausschließen. Stabile Sortierung nach Datum;
tatsächliche Reihenfolge innerhalb eines Tages erhalten. Ungültige Zeilen
führen zu zeilenbezogenen Fehlern. JSON-Eingaben bleiben unterstützt.

```csv
Datum,Mannschaft,Spieler,TTR_Gegner,Ergebnis,TTR_INITIAL
2026-10-01,league-opponent-001,opponent-001,1250,3:1,1200
2026-10-01,league-opponent-001,opponent-002,1190,1:3,1200
```

Aktuelle Ratings separat: UTF-8-CSV mit eindeutiger exakter player_id,
ttr und date (ISO). Optionale player_name und club sind Anzeigemetadaten
in Einzel- und Mannschaftsergebnissen, keine Schlüssel oder Modellparameter.
Historien im Mannschafts-Flow heißen player_id.csv; player_id besteht
aus 1..64 ASCII-Buchstaben, Ziffern, Unterstrichen oder Bindestrichen.

```csv
player_id,ttr,date
player-001,1203,2026-10-02
```

Direkte Context-Übergabe (keine CSV-Zeilen in Tool-Argumente kopieren).
Inline- und Resource-TTR-Dateien unterstützen context_file; tatsächliche
konfigurierte Namen jedes Vereins statt der Beispiele verwenden.
Exakte player_id dem Dateinamen ohne Endung zuordnen. Referenz optional:
ohne geeignete aktuelle Referenz --ratings-file/--reference-ttr weglassen.
Integrierte Gegnerprognose siehe [match-forecast.md](match-forecast.md).

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["player-analysis","--matches-file","/work/input/matches.csv","--player-id","player-001","--ratings-file","/work/input/ratings.csv","--rating-kind","ttr"],"inputs":[{"name":"matches.csv","context_file":"histories/player-001.csv"},{"name":"ratings.csv","context_file":"current_ratings"}]}
```

player-analysis liefert Schätzungen für alle Einzel und (bei bekannter
Zuordnung) nur Ligaspiele, exakte 68/80/90/95/99%-Intervalle, Fisher-
Information am endlichen Schätzwert, getrennte Erwartungswerte für
historische und aktuelle Referenzen, kompakte gleitende Fenster
(Standard 10 und 20, Schrittweite 5) sowie optionale Diagnostik der
täglichen Ereigniskette mit explizitem --k. Zu kurze Fenster werden als
nicht verfügbar ausgewiesen. Ein Ereignis pro Datum und festes K sind
Annahmen; mehrdeutige initiale Ratings desselben Tages werden nicht
stillschweigend verkettet. Bei unbeschränktem Schätzwert ist die
Information am Schätzwert null (JSON null, nicht numerisch null).
Bei großen Ausgaben --output /output/result.json vor dem Unterkommando.

team-compare akzeptiert ein JSON-Array von player-analysis-Ergebnissen
oder das Flow-foreach-Aggregat {"iterations":[{"id":"...","output":{...}}]}.
Im logistischen Modell wird auf die gemeinsame Siegzahl des jeweiligen
Paars bedingt; der gemeinsame Stärkenparameter als Störparameter fällt
heraus. Berechnet werden der bedingte Maximum-Likelihood-Schätzwert,
ein exaktes gleichseitiges Intervall für Stärke A minus B und ein
konservativer zweiseitiger Test auf Differenz null. JSON null bei
Schätzwert/Grenze kann unbeschränkt oder nicht identifizierbar bedeuten
(siehe estimate_status). Holm-Korrektur kontrolliert die Familie der
Paarvergleiche unter dem Modell; Intervalle sind punktweise, nicht simultan.
Unabhängigkeit, feste Gegner-TTR und konstante latente Spielstärke sind
Annahmen; direkte gemeinsame Begegnungen oder korrelierte Historien
können die Unabhängigkeit verletzen. Nichtsignifikanz ist keine Äquivalenz
und bestimmt niemals die gültige Meldereihenfolge.

## Eingaben und Kommandos

Bei aggregierten Daten einen Gegner-TTR pro gewertetem Einzel und die
Gesamtsiegzahl angeben. Zur Schätzung konstanter Spielstärke benötigt
das logistische TTR-Modell bei gegebenen Gegner-TTR nur diese Siegzahl,
nicht die Identität der besiegten Gegner.

```bash
python scripts/tt.py performance-rating --opponents 1200 1250 1300 1350 --wins 3 --reference-ttr 1200 --rating-kind ttr
python scripts/tt.py performance-analysis --opponents 1200 1250 1300 1350 --wins 3 --player 1200 --rating-kind ttr
```

Die Performance-Kommandos performance-rating, performance-analysis und
performance-history akzeptieren `--confidence` (Standard 0.95, Bereich
0.68..0.999), `--reference-ttr` (optionales Vergleichsrating) und
`--rating-kind` (`ttr`, `qttr`, `estimate`; Standard estimate).
ttr für echte TTR, qttr für Q-TTR-basierte Schätzungen, estimate für
gemischte/approximative Ratings. Eingaberatings müssen ganzzahlig 0..4000
sein; der kontinuierliche Performance-Schätzwert ist nicht auf diesen
Bereich beschränkt.

Alternativ `--matches-file /work/input/matches.json` statt
`--opponents` und `--wins` (für history erforderlich). Explizite
Sandbox-Eingabedatei mit chronologisch aufsteigendem Array:

```json
[
  {"date":"2026-09-10","opponent_rating":1250,"won":true,"player_rating":1200},
  {"date":"2026-09-10","opponent_rating":1180,"won":false,"player_rating":1200},
  {"date":"2026-09-17","opponent_rating":1290,"won":true,"player_rating":1201}
]
```

Nur `opponent_rating` und boolesches `won` sind Pflicht. Optionale Daten
müssen ISO YYYY-MM-DD, nicht fallend und entweder in allen oder keiner
Zeile vorhanden sein. Tatsächliche Reihenfolge am selben Tag erhalten.
Optionales `player_rating` bezeichnet eigenen TTR vor dem Ereignis und
muss in allen oder keiner Zeile vorkommen. Für alle gewerteten Einzel
eines Ereignisses denselben eigenen initialen TTR verwenden. Doppel,
ungewertete kampflose Spiele und unvollständige Einträge ausschließen;
Abdeckung benennen. Keine Ratings erfinden. Maximal 200 Einzel und
128.000 Bytes JSON-Eingabe.

Für analysis entweder `--player` (feste Referenz für erwartete Siege)
oder zeilenweise eigene Ratings, nie beides. Bei fester Basis bezieht
sich die Performance-Differenz auf diese, außer `--reference-ttr`
überschreibt sie explizit. Bei historischen Baselines ist die aktuelle
Referenz optional und unabhängig von der Erwartungsrechnung.

```bash
python scripts/tt.py --output /output/history.json performance-history --matches-file /work/input/matches.json --window 20 --stride 1 --reference-ttr 1200 --rating-kind ttr
```

history benötigt mindestens ein vollständiges Fenster (Standard 20,
min 2, max 100). Schrittweite standardmäßig ein Einzel (1..window);
das letzte vollständige Fenster ist immer enthalten. Jedes Fenster
enthält dieselbe Art von Performance-Schätzwert und Intervall sowie
bei vorhandenen eigenen Ratings Erwartung und Teststatistiken.
Bei historischen eigenen Ratings ist die Fensterreferenz der letzte
eigene TTR vor dem Spiel, kein TTR nach dem Ereignis. Eine optionale
aktuelle Referenz wird separat mit dem letzten Fenster verglichen.
Ohne zeilenweise Ratings liefert ein fester `--player` die Erwartungs-
basis; `--reference-ttr` die Vergleichsreferenz. Ohne beides nur
geschätzte Performance. Bei großen Historien globales --output vor
dem Kommando verwenden.

## Statistische Interpretation

Für jeden Gegner-TTR r_i und hypothetische konstante Spielstärke R
lautet die Siegchance p_i(R) = 1/(1+10^((r_i-R)/150)). Der Maximum-
Likelihood-Schätzwert erfüllt sum(p_i(R)) = beobachtete Siege.
Bei ausschließlich Siegen oder Niederlagen existiert kein endlicher
Maximum-Likelihood-Schätzwert: JSON null mit estimate_status
positive_infinity oder negative_infinity. Keine künstliche Begrenzung
oder Pseudosiege.

Das Konfidenzintervall entsteht durch Inversion exakter inklusiver
Poisson-Binomial-Randwahrscheinlichkeiten der Siegzahl bei
(1-confidence)/2. JSON null für Unter-/Obergrenze bedeutet minus bzw.
plus unendlich. Das diskrete gleichseitige Intervall ist im Modell
fester Ratings und unabhängiger Bernoulli-Spiele konservativ.
Beide Grenzen und Stichprobengröße angeben; ein breites Intervall
ist wichtige Information, kein Fehler.

Bei performance-analysis sind erwartete Siege sum(p_i), Varianz
sum(p_i*(1-p_i)) und Standardabweichung die Wurzel der Varianz.
Jede Wahrscheinlichkeit verwendet die bereitgestellte Basis (festes
Rating oder eigener TTR vor dem Ereignis). Die inklusive Wahrscheinlichkeit
mindestens der beobachteten Siege ist der einseitige p-Wert für
Überperformance; höchstens die beobachteten Siege entsprechend für
Unterperformance. Der konservative zweiseitige p-Wert ist das Doppelte
der kleineren inklusiven Randwahrscheinlichkeit, begrenzt auf eins.
Exakte Randwahrscheinlichkeiten durch Faltung, keine Normalapproximation
oder Zufallssimulation. Das standardisierte Residuum ist deskriptiv,
kein p-Wert eines Normaltests.

Die Rechnungen bedingen auf feste bekannte Ratings und unabhängige
Einzel. Fehler der Gegner-TTR, wechselnde Spielstärke, Spielauswahl,
korrelierte Ergebnisse oder Abhängigkeit aktualisierter historischer
Baselines von früheren Ergebnissen werden nicht berücksichtigt.
Historische/aktuelle Q-TTR-Stände sind keine verifizierten historischen
TTR. Tests adaptiver historischer Baselines sind deshalb bedingte
Modelldiagnostik, keine kalibrierten Längsschnitttests. Überlappende
gleitende Fenster sind abhängig; ihre Intervalle und Tests sind punktweise,
nicht simultan oder für multiple Vergleiche korrigiert.
Performance-Schätzungen sind weder offizieller TTR, Kausalitätsnachweis
noch garantierter zukünftiger TTR.

## Interpretation von Einzel- und Mannschaftsergebnissen

Verifizierte deterministische Ergebnisse als Evidenzbasis verwenden;
fehlende Statistiken nicht aus Spieler-IDs ableiten, Identitäten oder
Vereinszugehörigkeit nicht erfinden. Stichprobengröße, Performance-TTR
und Intervall, Referenz-TTR/Datum sowie Differenz angeben. Historische
Kalibrierung (tatsächliche vs. erwartete Siege beim jeweiligen initialen
TTR) von Vergleich mit aktuellem TTR (feste Basis und geschätzte konstante
Stärke) trennen. Tatsächliche p-Werte und Konfidenzniveaus verwenden;
Nichtverwerfen belegt weder Gleichwertigkeit noch korrekte Kalibrierung.

Fisher-Information und equivalent_equal_strength_matches am endlichen
geschätzten Leistungsniveau interpretieren: Ein Einzel gegen einen
gleichwertigen Gegner liefert mehr Information als ein nahezu
vorherbestimmtes Spiel. Die effektive Anzahl ist keine zusätzliche
Stichprobe oder unabhängige Beobachtung. Fehlender Schätzwert bzw.
Informationswert bedeutet nicht null. Erste und letzte gleitende Fenster
mit Intervall und Abdeckung erklären; keine signifikante Verbesserung
oder Verschlechterung allein aus Punktschätzungen oder überlappenden
Fenstern ableiten. Bei fehlendem Fenster unzureichende Spielzahl angeben.

Für team-compare direkte bedingte Differenz A minus B, punktweises
Intervall und Holm-korrigierten p-Wert/Signifikanz der berichteten
Vergleichsfamilie verwenden. Keine Rangfolge aus Überlappung einzelner
Intervalle ableiten oder unklare Differenzen als null behandeln.
Vorzeichen der geschätzten Differenz von statistisch gestützter
Rangfolge unterscheiden. estimate_status für unbeschränkte oder nicht
identifizierbare Differenzen verwenden; keine endlichen Werte erfinden.
Teilmenge, Ratingtyp und Annahmen angeben (konstante latente Spielstärke,
feste Gegner-TTR, Unabhängigkeit; mögliche korrelierte Historien und
wiederholte direkte Begegnungen). Spielberechtigung und offizielle
Meldereihenfolge bleiben getrennt von Performance; keine Umstellung
entgegen der gültigen Meldung empfehlen.

## Deterministischer Markdown-Bericht

```bash
python scripts/tt.py --output /output/tables.md performance-report --comparison-file /work/input/comparison.json
python scripts/tt.py --output /output/report.md assemble-report --tables-file /work/input/tables.md --interpretation-file /work/input/interpretation.md
```

Das erste Kommando akzeptiert das vollständige team-compare-JSON-Ergebnis
(oder dessen data-Objekt) und liefert UTF-8-Markdown statt der üblichen
JSON-Hülle. Es rendert Namen mit ID-Rückfall und Unterscheidung bei
Namensgleichheit, exakte analysierte Daten (alle Einzel), Stichtage der
Ratings, Bilanz/Siegquote, Performance und Intervalle, äquivalente
gleichstarke Einzel, getrennte historische/aktuelle Erwartungsdiagnostik,
erste/letzte Endpunkte aller angefragten Fenster einschließlich
nicht verfügbarer Fenster sowie alle Paar-Schätzungen und rohen/
Holm-korrigierten p-Werte. Rundung nur für Darstellung; Signifikanz
nutzt ungerundete Statistiken. Unbeschränkte und nicht identifizierbare
Schätzungen von fehlenden Daten unterscheiden. Keine Rangfolge von
Punktschätzungen begründet eine statistisch bewiesene Reihenfolge.
Das zweite Kommando hängt eine nichtleere Interpretation an, ohne
Zahlen neu zu erzeugen. Beide offline, nur Python-Standardbibliothek,
Markdown bei --output. Kein Trendtest.
