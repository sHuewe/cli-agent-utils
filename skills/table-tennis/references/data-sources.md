# Datenquellen und Einschränkungen

Endpunktverträge: [Inoffizielle myTT-OpenAPI-Dokumentation](https://notmycupofteetee.github.io/mytt-api/),
[Quellcode](https://github.com/notMYcupofTeeTee/mytt-api). Keine offiziell
unterstützte Anbieter-API. Kein HTML-Scraping, Login oder Premium-Endpunkt.
Dokumentiertes API-Limit: 90 Anfragen/Stunde; je Skriptlauf höchstens
20 HTTP-Anfragen, Cache nur innerhalb des Prozesses, Abbruch bei Fehlern.
Dies ist kein gemeinsames Stundenlimit; keine weiteren Läufe starten, um
das Anbieterlimit zu umgehen. Nutzung nur bei Autorisierung gemäß
Anbieterbedingungen. Keine Weiterleitungen, Proxys oder beliebige Basis-URLs.

Veröffentlichter Q-TTR stammt aus Mannschaftsmeldungen einer Gruppe
(player_qttr), nicht aus dem Tages-TTR-Endpunkt. team-players liefert
Meldeposition und Namen. Die Meeting-Live-Route ist für beendete und
laufende Begegnungen dokumentiert; ob ältere Einzelergebnisse im
Amateurbereich vorhanden sind, muss geprüft werden. Fehlende Berichte
offenlegen. API-Schemas können sich ändern; synthetische Tests belegen
keine Live-Verfügbarkeit.

TTR-Formel: [DTTB Beschreibung der andro-Rangliste, 24. September 2026](https://media.mytischtennis.de/dhxa5zkhm/image/upload/v1790664147/rankings/andro-rangliste/20260924-beschreibung-der-andro-rangliste.pdf),
S. 5–7. Ereignisänderung = K mal (tatsächliche minus erwartete Siege),
einmal auf eine ganze Zahl gerundet. Bei exakten Halbwerten rundet die
Implementierung von null weg; die Beschreibung nennt keine Sonderregel.
K wird angegeben (16–32 in Viererschritten); Ersteinstufung, Inaktivität,
Nachwuchsboni, Korrekturen und Änderungen zwischen Ereignissen sind
nicht Bestandteil des Rechners.

Mannschaftsprognose: [DTTB Wettspielordnung mit WTTV-Durchführungsbestimmungen, 1. Juli 2026](https://wttv.de/wp-content/uploads/Wettspielrodnung-DTTB.pdf#page=43),
E 6.3.1, S. 43, definiert die Spielfolge des Bundessystems. Der Simulator
berechnet stets alle zehn Spiele, keine verkürzten Begegnungen, Ausfälle
oder ausschließlich im Doppel eingesetzte Spieler. Einzelwahrscheinlichkeit
nach logistischer TTR-Formel. Doppel sind nicht TTR-gewertet; das
arithmetische Mittel der Einzelratings als effektives Doppelrating ist
eine Modellannahme, keine DTTB-Regel. Kein Heimvorteil oder Korrelation
zwischen Spielen. Exakte Ergebnisverteilung im unabhängigen
Bernoulli-Modell per Faltung; Monte-Carlo-Häufigkeiten sind bei explizitem
Seed (Standard 0) reproduzierbar und bei n=100 verrauscht. Keine der
Methoden ist eine kalibrierte Garantie des tatsächlichen Ergebnisses.

Performance-Analyse nutzt ausschließlich bereitgestellte gewertete Einzel
und Gegner-TTR. Keine Abfrage historischer Tages-TTR oder Rekonstruktion
fehlender Ergebnisse. Verifizierte TTR vor dem Ereignis bevorzugen;
veröffentlichte Q-TTR oder spätere Werte sind Approximationen. Likelihood
konstanter Spielstärke, exakte bedingte Poisson-Binomial-Randwahrscheinlichkeiten
und gleichseitige Konfidenzintervalle siehe [performance.md](performance.md).

Detaillierte Spielpläne: Die Community-OpenAPI-Spezifikation dokumentiert
data.meetings nach Datum gruppiert beim Gruppenloader und flach beim
Vereinsloader. Der Client akzeptiert auch datumsgruppierte Sammlungen
beim Vereinsloader sowie eine explizite schedule-Sammlung. team-results
filtert den Gruppenloader nach Mannschafts-ID und vermeidet den
mannschaftsspezifischen Spielplan-Slug. Detaillierte Zeilen müssen
verschiedene Heim- und Gast-IDs enthalten. Fehlende/unbekannte Schemas
führen zu einem Fehler statt erfundenen oder leeren Ergebnissen. Die
einfache Antwort /api/ttr/team/schedule garantiert nur Gegner und Datum.
Detaillierte Loader-Schemas und Zugriff für tatsächliche Amateurspiele
müssen noch live bestätigt werden; Tests verwenden synthetische Beispiele
auf Grundlage des dokumentierten Vertrags. Keine automatischen
Wiederholungen über alternative Endpunkte.

Die Doppelhistorie nutzt dokumentierte Felder von /api/meeting/{id}/live:
game_type=double, sets_home/sets_guest, mm_player11/mm_player12 und
mm_player21/mm_player22 mit person_id. Keine Ableitung von Doppelergebnissen
aus Einzeln und keine Ratingabfragen. Berichte müssen abgeschlossen und
die Seiten der gewählten Mannschaft zuordenbar sein. Nicht markierte
kampflose Spiele sind ggf. nicht erkennbar; unbekannte Spieltypen und
ungültige Ergebnisse werden ausgeschlossen. Der detaillierte
Gruppenspielplan liefert zulässige Begegnungs-IDs für das begrenzte
Abfragefenster. Keine automatischen Wiederholungen nach Zugriffsfehlern.
Die Aggregation ist durch synthetische Tests abgedeckt; das Live-Schema
von Amateurspielberichten muss noch bestätigt werden.
