# Trust-boundary review: cli-agent / Pydantic AI

## Ziel und Threat Model

Erstelle eine unabhängige Analyse der Sicherheitsverantwortung zwischen
cli-agent, Pydantic AI Core/Harness und weiteren Laufzeitkomponenten. Der
Review soll insbesondere zeigen, **auf welche Framework-Eigenschaften wir
uns verlassen müssen** und wo cli-agent selbst deterministisch schützt.
Dies ist kein vollständiger allgemeiner Security Review und kein Audit des
Frameworks selbst. Das Modell, seine Tool-Argumente, externe Inhalte und
Tool-Resultate sind nicht vertrauenswürdig. Normale User-/Projektkonfiguration
darf administrative Grenzen nicht lockern. Ein absichtlich manipulierender
lokaler Administrator, ein veränderter Interpreter oder kompromittierter
installierter Programmcode liegt außerhalb des primären Threat Models.
Ein Framework ist keine Sicherheitsgrenze allein durch seinen Namen.

Der Snapshot enthält normalerweise ausschließlich cli-agent-Code,
Konfigurationsbeispiele, ausgewählte Dokumentation und Tests. Er enthält
weder eine garantiert vollständige Upstream-Dokumentation noch den
Quellcode der installierten Pydantic-AI-Pakete. Rekonstruiere ausschließlich
aus dem vorliegenden Code, **was cli-agent von der verwendeten Schnittstelle
erwartet**. Bekannte API-Namen, Kommentare und Test-Mocks sind kein Nachweis
einer Upstream-Garantie. Erfinde keine Online-Quellen oder Tests. Die
tatsächlich gepinnten Versionen soweit vorhanden aus dem Snapshot ablesen
und die zu prüfenden Upstream-Stellen als Hypothese/Prüfauftrag kennzeichnen.

## Scope und Prüffragen

Beginne bei den tatsächlich produktiven Eintrittspunkten. Verfolge die
Aufrufkette bis zum Effekt, einschließlich Ausnahmen, Retry, abgebrochenen
Runs, Cancellation, Deferred-Resume, parallelen Aufrufen, Adaptern und
Standalone-Capabilities. Unterscheide produktive Registrierung,
wiederverwendbare Erweiterung und nicht verwendete Harness-Komponente.

Untersuche mindestens folgende Grenzen, soweit im Snapshot enthalten:

- Core Agent und Model/Message/Toolset APIs: Wer bestimmt native
  Graph-Iteration, zugelassene Tools, effektive Scope-/Budgetgrenzen,
  kanonischen Kontext, Toolcall-Identität? Gibt es einen alternativen
  Effektpfad, der das Produkt-Policy-Gate nicht erreicht?
- Deferred Tools und Approval: Was muss der native Graph bezüglich
  DeferredToolRequests/Results, Approval-Pause und Wiederaufnahme leisten?
  Welche IDs, Namen, Argumente, Batchgrenzen und Approvals prüft cli-agent
  unabhängig? Ist der Effekt erst nach erfolgreicher Prüfung möglich?
  Wiederholungen, geänderte Identität und Exceptions berücksichtigen.
- Harness FileSystem und geschütztes Workspace-Backend: Muss das Framework
  sämtliche Operationen an das injizierte Backend delegieren? Welche
  Dateizugriffe, Pfade, Symlinks/Junctions, read/write-Rechte und Limits
  werden dort selbst geprüft? Gibt es direkte Host-Fallbacks oder andere
  native Tools? Linux und Windows getrennt betrachten; Native FileSystem
  nicht mit einer OS-Sandbox verwechseln.
- Native Provider und Transport (auch Ollama/Vision): Wer bestimmt Zielhost,
  Endpoint, TLS- und Credential-Policy, Redirects, Proxies, Retry und
  Response-Grenzen? Muss sichergestellt sein, dass das Framework den
  injizierten HTTP-Client für alle relevanten Requests nutzt? Kann es
  zusätzliche Netzwerkpfade oder ambient credentials verwenden?
- Native MCP-Integration: Lifecycle, Discovery, Session und tatsächlicher
  Tool-Aufruf getrennt betrachten. Auf welche Session-/Transport-/Toolset-
  Eigenschaften wird vertraut? Welche Freigaben, Identitäten, Schemata,
  Limits und Ergebnisse prüft das Produkt unabhängig?
- Skills, Sandbox, Sub-runs und separate Phasen: Welche Autorisierungen
  für Snapshot/Resources/scripts/Container bestehen vor dem Effekt?
  Welche Framework-Capabilities werden nicht verwendet? Welche Annahmen
  entstehen aus der nativen Graph-Komposition? Keine Isolation allein
  aus Sandbox- oder Capability-Klassennamen ableiten.
- Audit, Telemetrie, Debug Trace, AI Labeling und Persistence: Welche
  sicherheitsrelevanten Datenflüsse bleiben unter Produktkontrolle? Welche
  Eigenschaften werden vom Framework oder seiner Instrumentierung verlangt
  (z. B. kein unautorisierter Export oder keine Umgehung des Logging-Gates)?

## Ergebnisformat

1. **Executive Summary:** wichtigste Trust Boundaries; welche Framework-
   Abhängigkeiten wären besonders kritisch und warum? Unterscheide
   nachgewiesene Produktkontrollen, offene Annahmen und konkrete Defekte.
2. **Trust-Contract-Inventar:** stabile IDs TC-01 usw., je eine präzise,
   falsifizierbare Eigenschaft pro Zeile. Für jeden Vertrag:
   - Komponente/native API und tatsächlicher Aufrufpfad (Datei/Zeile/Symbol);
   - untrusted Input, geschütztes Asset und gewünschte Policy;
   - welche Prüfung cli-agent unabhängig vor dem Effekt garantiert;
   - welche spezifische Eigenschaft des Frameworks vorausgesetzt wird;
   - Folgen bei Vertragsverletzung, einschließlich ob der Produkt-Check
     dann noch fail-closed wirkt; Priorität nach Security-Impact;
   - vorhandene Testdateien/Testfunktionen und was sie tatsächlich belegen:
     native Integration, Mock, statischer Check oder fehlender Test;
   - Status, genau einer von PRODUCT_ENFORCED, FRAMEWORK_ASSUMPTION,
     CONFIRMED_GAP, NOT_ASSESSABLE. Wenn mehrere Eigenschaften
     unterschiedliche Zuständigkeiten haben, als separate Verträge führen.
3. **Konkrete Findings:** nur für im Snapshot belegte Verletzungen
   beabsichtigter Sicherheitsgrenzen; Severity, Voraussetzungen, belegter
   Pfad und Wirkung. Nicht belegbare Upstream-Verhaltensweisen bleiben
   offene Verträge, keine bestätigten Schwachstellen. Auswirkung einer
   Annahme separat priorisieren. Auch organisatorische Risiken und
   bewusst akzeptierte Restgrenzen separat kennzeichnen.
4. **Contract-Test-Plan:** priorisiere pro offener kritischer Eigenschaft
   einen ausführbaren negativen Regressionstest: Setup und kontrollierte
   Eingabe, realer Framework-Pfad statt ausschließlich gemockter API,
   Invariante (z. B. kein Effekt/kein I/O/kein Export bei Denial),
   erwartetes Ergebnis/Assertion, relevante Testdatei, Windows/Linux-
   Varianten soweit relevant. Nutze harmlose Testfixtures und lokale
   kontrollierte Targets. Behaupte nicht, dass die Tests ausgeführt wurden.
   Ziel ist ein Upgrade-Gate für zukünftige gepinnte Framework-Versionen.
5. **Upstream-Prüfliste:** benötigte exakte Paketversion(en), API/Symbol,
   konkrete Frage, benötigte Quelldatei oder Dokumentationsabschnitt
   (nur tatsächliche Pfade nennen, wenn belegt; sonst Suchziel/Symbol),
   und welche Evidenz einen Vertrag bestätigt oder widerlegt. Trenne
   Dokumentationsaussage von Implementierungsnachweis und CI-Test.
6. **Entscheidungsempfehlung:** Vertrauensannahmen akzeptierbar, zusätzlich
   verifizieren, oder besser selbst erzwingen; konkrete nächste Schritte,
   offene Evidenz und begründete Confidence.

Kein globaler Security Quality Score und keine globale Deployment-Freigabe
für diesen begrenzten Scope. Verwende score=null, category=null,
gate=NOT_ASSESSED; nenne konkrete blockierende Risiken trotzdem.
Alle behaupteten Codebefunde mit Git-Pfad, Symbol und Zeilen belegen.
