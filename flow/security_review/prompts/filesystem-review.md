# Gezielter Workspace- und Filesystem-Security-Review

Prüfe die tatsächliche Dateisystemgrenze von cli-agent einschließlich
Harness FileSystem, eigener Workspace-Adapter, OS MCP und Flow-Dateioperationen
soweit im Snapshot vorhanden. Der untrusted Modelloutput und normale
Projektkonfiguration dürfen die gewährten Workspace-/Read-/Write-Grenzen
nicht überschreiten. Ein lokaler Administrator, der Programm oder
Maschinenpolicy bewusst manipuliert, liegt außerhalb des primären
Threat Models. Ein durch den Operator ausdrücklich gewählter read-only
Knowledge-Root kann eine eigene beabsichtigte Boundary sein; nicht
automatisch als Workspace-Bypass einstufen.

Verfolge die autorisierte Operation vom Modell/Interface bis zum tatsächlichen
Datei-I/O; unterscheide native Graph/Toolset-Checks, eigene Pfadprüfungen,
geschütztes Backend und OS-Primitiven. Berücksichtige insbesondere:
- Normalisierung virtueller/absoluter/relativer Pfade und Traversal;
  erlaubte Roots, effektive read/write/mkdir/edit/delete/move/copy-Grants,
  schützenswerte Dateien, ausgeschlossene Pfade und admin/project policy.
- Windows (Laufwerks-/UNC-/Device-Pfade, ADS, Reparse Points/Junctions,
  Case- und Namenssemantik) und Linux (Symlinks, Hardlinks, fd-relative
  Operationen, Pfad-/Link-Wechsel und TOCTOU). Beurteile nur belegte Effekte;
  unterscheide dokumentierte Restfenster und nachgewiesene Bypässe.
- Lesen, Schreiben, Erzeugen, Ersetzen, Verzeichnisoperationen,
  Metadaten/Inventory/Search, Artefakte, Kontextdateien und Session/Flow-
  Checkpoints. Abbruch, Fehler, atomare Mutation, Ressourcenlimits und
  alternative/native/standalone Toolregistrierungen berücksichtigen.
- Welche Eigenschaften von Pydantic AI/Harness, Python und OS werden
  vorausgesetzt? Eine fehlende Upstream-Quelle ist kein bestätigter Defekt.
  Keine Schlüsse über die Framework-Implementierung ohne Evidenz.
- Tests: prüfen sie die produktive Aufrufkette oder nur Helper/Mocks?
  Negative Regressionstests auf Windows und Linux sowie wichtige
  ungetestete Fälle vorschlagen; keine Ausführung der Tests behaupten.

Ausgabe: kurze Bewertung, Trust-Boundary-/Operationsmatrix (Pfad, Effekt,
Policy, Prüfung vor I/O, Plattform, Evidenz, Restrisiko), konkrete
priorisierte Findings mit Codepfaden/Symbolen/Zeilen und Voraussetzungen,
offene Framework-/OS-Annahmen, Testlücken mit konkreten negativen
Testfällen und Empfehlungen. Severity nur für belegte Defekte; Hypothesen
und Hardening separat. Keine globale Bewertung oder Freigabe: score=null,
category=null, gate=NOT_ASSESSED. Confidence begründen.
