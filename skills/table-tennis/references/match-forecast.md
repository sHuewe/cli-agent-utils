# Integrierte Gegneranalyse und Mannschaftsprognose

Diesen Workflow bei Analyse eines kommenden Gegners und Prognose des
Mannschaftsergebnisses anwenden, auch ohne gesonderte Nachfrage nach
Aufstellungshistorie, individueller Performance oder Schlüsselspielen.
Tiefe an die Anfrage anpassen. Für eine reine Wahrscheinlichkeitsrechnung
mit festen Aufstellungen/Ratings direkt den Offline-Rechner verwenden.
Nur autorisierte installierte Skripte mit skill="table-tennis",
script="scripts/tt.py". commands.md für Syntax, performance.md für
statistische Interpretation lesen, falls nicht bereits verfügbar.
Kanonischer CSV- und Identitätsvertrag: [context-contract.md](context-contract.md).

## 1. Vorhandenen Context zuerst identifizieren und nutzen

- Aktive Skill-Konfiguration, Inline-Context-Dateien, Resource-Katalog
  und verifizierte frühere Ergebnisse prüfen. Identitäten und verfügbare
  TTR-/Historienressourcen beider Mannschaften vor neuen Ratingabfragen
  auflösen. default_team ist ein Rückfallwert, kein Beleg der Begegnung.
- Ranglisten-CSV enthält player_id,ttr,date sowie optional player_name,club.
  Resource-Rangliste bei notwendiger Identitätszuordnung einmal lesen.
  Relevante Spieler über exakten Dateinamen ohne Endung (player_id)
  ihrer Historie zuordnen. API-IDs müssen nachweislich im selben
  ID-Namensraum liegen; keine Meldeposition oder fremde ID einsetzen.
  Collection-Namen sind frei konfigurierbar.
- Historien enthalten gewertete Einzel mit Gegner-TTR, Ergebnis und
  eigenem TTR vor dem Ereignis. Sie können mehrere Mannschaften und
  Turniere umfassen. Spieler bezeichnet den Gegner, Mannschaft die
  gegnerische Mannschaft, nicht die eigene Mannschaft oder Einzelposition.
  Eigene Aufstellung daraus nicht allein ableiten; Spielberichte zur
  Feststellung tatsächlicher Mannschaft/Position nutzen.
- Datierten aktuellen TTR aus Nutzerangaben oder Context für **beide
  Seiten** bevorzugen. Datum und Herkunft erhalten. Nicht durch
  veröffentlichten Q-TTR, letzten initialen TTR oder rekonstruierten
  Wert ersetzen, nur weil dieser verfügbar ist. Nur Fehlendes abfragen.
  Ist nur Q-TTR bekannt, als datierten Stand und Vergleich als
  Approximation kennzeichnen.

## 2. Realistische Aufstellungen ermitteln

Tatsächliche Begegnung, Saison, Halbserie, Gruppe, Heim/Auswärts und
Spielsystem bestimmen. Genannte eigene Aufstellung beachten und
maßgebliche Meldereihenfolge prüfen. team-analysis (jüngere Berichte,
höchstens fünf pro Aufruf) verwenden; vorhandene verifizierte Berichte
und Ergebnisse wiederverwenden. likely_players ist eine Einsatzrangfolge,
keine bestätigte oder positionsrichtige Aufstellung. Soweit verfügbar
tatsächliche gemeinsame Einzelaufstellungen und Positionen einer
begrenzten jüngeren Stichprobe betrachten, statt erste gemeldete
Spieler oder höchste individuelle Einsatzanzahlen zu wählen. Einzel-
und reine Doppelteilnahmen unterscheiden. Abdeckung und Widersprüche
benennen; fehlende Berichte nicht als Abwesenheit interpretieren.
team-players/team-roster für notwendige Meldedaten; bei Ersatzspielern
außerhalb des Kaders maßgebliche Reihenfolge ggf. zusätzlich prüfen.
Regelmäßige Ersatzspieler aus unteren Mannschaften sind nach WO I 4.3
bei bestehender Einsatzberechtigung und ohne Sperrvermerk unbegrenzt
einsetzbar. Sie können faktisch zur Standardbesetzung gehören. Fehlende
Meldung im Zielkader (registered=false) ist kein Ausschlussgrund und
kein Indiz für eine notwendige Sondergenehmigung. Ein in allen bisherigen
Begegnungen beobachteter Spieler ist ohne gegenteilige Evidenz ein
besonders plausibler Kandidat der Hauptvariante. Keine Abwertung allein
wegen Ersatzspielerstatus; keine Sonderstatus oder Regelverstöße aus
Einsatzhäufigkeit ableiten. Siehe team-lookup.md für die Regelgrundlage.
Konkurrierende Begegnungen nur bei Relevanz betrachten. Bei unbestätigter
Meldereihenfolge Szenario als bedingt kennzeichnen, keine Regelkonformität
behaupten. Keine beliebigen Permutationen oder Verfügbarkeitswahrscheinlichkeiten
erfinden. Bei unsicherem Gegner eine historisch gestützte Hauptvariante
und wenige plausible Alternativen auswählen; volle nominelle Besetzung
kann ein gekennzeichneter Stresstest sein, nicht ohne Beleg Standardprognose.
Bestätigte Nutzeraufstellung hat Vorrang vor historischen Mustern.

Wenn sinnvoll Ligabilanz, Tabellenplatz und tatsächliche Doppelhistorie
einbeziehen (begrenzte Berichte wiederverwenden oder doubles-analysis).
Heim-/Auswärtsergebnisse aus der richtigen Mannschaftsperspektive
interpretieren. Keine spekulativen API-Wiederholungen oder Überschreitung
von Zugriffslimits. Bei fehlenden Live-Daten bereitgestellte Daten für
ausdrücklich bedingte Prognosen nutzen und Lücke benennen.

## 3. Spielerperformance aus registrierten Dateien analysieren

Für relevante Spieler der festen eigenen und plausiblen gegnerischen
Aufstellungen bei passender Historie player-analysis bevorzugen. Eine
Analyse pro eindeutigem Spieler, Ergebnisse über Szenarien und Rückfragen
wiederverwenden. Nicht jede CSV-Zeile manuell zählen/übertragen,
ttr-calculate für jedes vergangene Ereignis aufrufen oder bereits
registrierte Historien abrufen. Das Skript berechnet Saison-Schätzungen,
Unsicherheit, Erwartungsdiagnostik, effektive Stichprobengröße und
gleitende Fenster. team-compare nur bei zusätzlich benötigten formalen
Paarvergleichen.

Beispiel (Namen sind Platzhalter; tatsächliche registrierte Namen
verwenden; TTR-Datei darf inline oder resource sein):

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["player-analysis","--matches-file","/work/input/matches.csv","--player-id","player-001","--ratings-file","/work/input/ratings.csv","--windows","10","20","--rating-kind","ttr"],"inputs":[{"name":"matches.csv","context_file":"histories_opponent/player-001.csv"},{"name":"ratings.csv","context_file":"current_ratings_opponent"}]}
```

Wenn nur ein geeigneter expliziter Referenzwert vorliegt,
--reference-ttr und optional --reference-date statt --ratings-file.
Referenzdatum darf nicht vor dem letzten erfassten Spiel liegen;
historischer Q-TTR darf nicht als aktueller Vergleich ausgegeben werden.
Ohne geeignete Referenz beide Referenzoptionen weglassen und Historie
dennoch analysieren. Keine fehlenden Namen, Daten, Ratings oder
Resource-Namen erfinden. --rating-kind ttr für echte TTR, qttr/estimate
für approximative/gemischte Eingaben. Direkte context_file-Übergabe
für beide Mannschaften. Bei großen Ausgaben global
--output /output/result.json vor dem Unterkommando; zurückgegebenes
registriertes Artefakt über autorisierte Tools prüfen/wiederverwenden.
Keine Workspace-Pfade erfinden oder read_skill_resource für Artefakte nutzen.

Einheitlichen Historienumfang wählen: z.B. alle gewerteten Einzel der
vorliegenden Saison oder nur Ligaspiele, wenn Ligazugehörigkeit für
beide Seiten erkennbar ist. Kompakte gleitende Fenster von player-analysis
umfassen alle übergebenen Einzel, nicht zwingend nur Ligaspiele.
Unterschiede in Zeitraum, Abdeckung oder Stichprobenauswahl offenlegen;
Fenster- und Saisonschätzungen nicht stillschweigend mischen.
Schätzwert, Intervall, Stichprobengröße, Referenz-TTR/Datum und Differenz
berichten. Rekonstruierter TTR nach dem Ereignis (falls angefragt oder
nötig und durch vollständige Daten und explizite K-Annahme begründet)
ist kein Performance-Schätzwert. Bei ausschließlich Siegen oder
Niederlagen existiert keine endliche Performance-Schätzung; für
Prognosen gekennzeichneten Referenzwert statt willkürlicher Begrenzung
verwenden. Breite Intervalle und wenige informative Einzel erfordern
Vorsicht, keine falsche Präzision. Gleitende Fenster sind deskriptiv,
keine Verbesserungstests.

## 4. Prognosen konsistent vergleichen

Gültige Einzelreihenfolge jeder gewählten Aufstellung festhalten und
bestätigte Doppelpositionen oder klar gekennzeichnete Doppelannahme
verwenden. simulate-bundessystem nur für vollständiges Bundessystem
mit zehn Spielen.

- Basisprognose: beste verfügbare datierte TTR aller ausgewählten
  Spieler (Q-TTR oder andere approximative Rückfallwerte einzeln kennzeichnen).
- Saison-Performance-Sensitivität: bei endlicher Schätzung aus Historien
  Saison-Performance für **beide Mannschaften** mit gleichem Historienumfang
  und gleichen Rückfallregeln verwenden. Simulator akzeptiert ganze Zahlen;
  endliche Schätzwerte im gültigen Bereich auf nächste ganze Zahl runden,
  offenlegen und rating-kind estimate verwenden. Keine endlichen Werte
  für unbeschränkte Schätzungen erfinden oder außerhalb des Bereichs
  liegende Schätzungen stillschweigend begrenzen. Bei hohem Anteil fehlender
  oder unsicherer Werte Einschränkung angeben. Performance-Szenario ist
  nicht automatisch prognosestärker als aktuelle TTR-Basis.
- Aufstellungs- oder Formsensitivität: jeweils einen Faktor variieren
  (andere Ratings, Reihenfolge und Doppelannahmen soweit zulässig konstant
  halten; erforderliche Positionsänderungen bei Ersatz erläutern).
  Für allgemeines Formszenario dasselbe Kriterium beider Mannschaften
  verwenden. Einzelne Spieleränderung ist gekennzeichneter Sensitivitätstest,
  kein Ersatz der Hauptprognose. Keine Aufstellungsszenario-Wahrscheinlichkeiten
  ohne Evidenz zuweisen.

Exakte Sieg-/Remis-/Niederlagenwahrscheinlichkeiten und exakte
Ergebnisverteilung von simulate-bundessystem vergleichen, nicht
Monte-Carlo-Rauschen. Tatsächliche Szenarioeingaben und Ergebnisse belegen
und mit gespeicherter Evidence abgleichen. Wesentliche Revisionen mit
agent__update_evidence festhalten. Bedingte Wahrscheinlichkeiten enthalten
keine Unsicherheit über Teilnehmer oder geschätzte Ratings; Szenariobereiche
sind keine Konfidenzintervalle.

## 5. Erklären, was das Spiel entscheidet

Wahrscheinliche Aufstellung und Alternativen mit Evidenz und Abdeckung
berichten. Aktuelle TTR und Performance-Befunde relevanter Spieler
zusammenfassen. Kompakte Szenariotabelle mit exakten Wahrscheinlichkeiten
für Sieg/Remis/Niederlage und wahrscheinlichstem Endergebnis angeben.
Anhand tatsächlicher Spielliste des Simulators erklären: erwartete Siege
im oberen und unteren Paarkreuz und in den Doppeln, günstige und schwierige
Einzel, Schlüsselspiele. Relevante Spielwahrscheinlichkeiten bei Bedarf
mit autorisiertem Rechner summieren. Im vollständigen Vierer-Bundessystem
spielt jeder ausgewählte Spieler genau zwei Einzel gegen das entsprechende
gegnerische Paarkreuz; nicht drei Spiele gegen einen Gegner zählen oder
weitere Paarungen ableiten. Gute Einzelbilanz kann mit schwieriger
Mannschaftsprognose vereinbar sein. Positionsbezogene Nutzerbeobachtungen
auf dieser Ebene behandeln, nicht mit Gesamtbilanz vermeintlich korrigieren.

Beobachtungen, deterministische bedingte Berechnungen und Hypothesen
trennen. Verfügbarkeit, Spielberechtigung, tatsächliche Form oder
kalibrierte reale Wahrscheinlichkeiten nicht über Evidenz hinaus behaupten.
Bei Nutzereinwand relevante Modelleingaben und Spielaufschlüsselung
prüfen; nur bei neuer Evidenz oder nachweisbarem Fehler revidieren.
