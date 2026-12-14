"""Deterministic Markdown presentation of verified team-compare results."""
from collections import Counter
import html
import re
from pathlib import Path


def read_text(path: Path) -> str:
    with path.open("rb") as source:
        raw = source.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("Report input exceeds byte limit")
    return raw.decode("utf-8-sig")


def cell(value):
    # Treat CSV labels as literal text, not Markdown, HTML or table syntax.
    text = " ".join(str(value).split())
    return re.sub(r"([\\|*_{}\[\]#\x60~])", r"\\\1", html.escape(text, quote=False))


def num(value, digits=0, signed=False):
    if value is None:
        return "—"
    return format(value, f"{'+' if signed else ''}.{digits}f").replace(".", ",")


def pvalue(value):
    if value is None:
        return "—"
    if 0 < value < .001:
        return "&lt;0,001"
    return num(value, 3)


def estimate(value, status, signed=False):
    if status == "positive_infinity":
        return "+∞"
    if status == "negative_infinity":
        return "−∞"
    if status == "unidentified":
        return "nicht identifizierbar"
    return num(value, signed=signed)


def interval(value, signed=False):
    if value is None:
        return "—"
    lower = "−∞" if value["lower"] is None else num(value["lower"], signed=signed)
    upper = "+∞" if value["upper"] is None else num(value["upper"], signed=signed)
    return f"[{lower}; {upper}]"


def table(headers, rows):
    return ["| " + " | ".join(headers) + " |",
            "| " + " | ".join(["---"] * len(headers)) + " |",
            *["| " + " | ".join(row) + " |" for row in rows], ""]


def render_report(comparison):
    if "data" in comparison:
        if comparison.get("command") != "team-compare":
            raise ValueError("Expected team-compare result")
        comparison = comparison["data"]
    players = comparison["player_summaries"]
    if not players:
        raise ValueError("No included players to report")
    # Keep identifiers as keys. Disambiguate identical names, including
    # collisions with a fallback ID; never merge players by display name.
    base = {p["player_id"]: p.get("player_name") or p["player_id"] for p in players}
    counts = Counter(name.casefold() for name in base.values())
    labels = {key: cell(f"{name} ({key})" if counts[name.casefold()] > 1 else name)
              for key, name in base.items()}
    def label(p):
        return labels[p["player_id"]]
    def order(p):
        fit = p["fit"]
        return ({"positive_infinity": 0, "finite": 1, "negative_infinity": 2}[fit["estimate_status"]],
                -(fit["performance_ttr"] or 0), p["player_id"])
    players = sorted(players, key=order)
    confidence = num(comparison["confidence"] * 100, 1).removesuffix(",0")
    count = sum(p["fit"]["matches"] for p in players)
    wins = sum(p["fit"]["wins"] for p in players)
    subset = {"all": "Alle Einzel", "league": "Nur Mannschaftsspiele"}[comparison["subset"]]
    rating_kind = cell(comparison["rating_kind"])
    lines = ["# Mannschafts-Performance", "",
             f"**Datenbasis:** {len(players)} Spieler, {count} Einzel, {wins} Siege, "
             f"{count-wins} Niederlagen ({num(100*wins/count, 1)} %). "
             f"Teilmenge: {subset}; Rating-Art: {rating_kind}. "
             f"Konfidenzniveau: {confidence} %.", "",
             "## 1. Spielerübersicht", ""]
    lines += table(["Spieler", "Verein", "Zeitraum", "Referenz-TTR", "Stand", "Einzel", "S:N", "Siegquote"],
        [[label(p), cell(p.get("club") or "—"),
          f"{cell(p.get('start_date') or '—')} bis {cell(p.get('end_date') or '—')}",
          num(p["reference_ttr"]), cell(p.get("reference_date") or "—"),
          str(p["fit"]["matches"]), f"{p['fit']['wins']}:{p['fit']['losses']}",
          num(p["fit"]["win_rate"]*100, 1)+" %"] for p in players])
    lines += ["## 2. Geschätzte Spielstärke", "",
              "Sortiert nach Punktschätzer (keine statistisch gesicherte Rangfolge).", ""]
    rows = []
    for p in players:
        f = p["fit"]
        rows.append([label(p), estimate(f["performance_ttr"], f["estimate_status"]),
                     interval(f["confidence_interval"]),
                     estimate(f["difference_to_reference"], f["estimate_status"], True)
                     if p["reference_ttr"] is not None else "—",
                     interval(f["difference_interval"], True),
                     num((p.get("information") or {}).get("equivalent_equal_strength_matches"), 1)])
    lines += table(["Spieler", "Performance-TTR", f"{confidence}-%-KI", "Δ Referenz-TTR",
                    "KI Δ", "Äquivalente gleichstarke Einzel"], rows)
    lines += ["## 3. Siege gegenüber Modellerwartung", "",
              "Historisch: eigene TTR vor dem jeweiligen Ereignis; aktuell: fester Referenz-TTR. "
              "Die zweiseitigen p-Werte sind Modelldiagnostik, keine Trendtests.", ""]
    lines += table(["Spieler", "Siege", "Historisch erwartet", "p historisch", "Aktuell erwartet", "p aktuell"],
        [[label(p), str(p["fit"]["wins"]), num(p["historical_expected_wins"], 2),
          pvalue(p["historical_model_p_value"]), num(p["current_expected_wins"], 2),
          pvalue(p["current_model_p_value"])] for p in players])
    if comparison["subset"] == "all":
        lines += ["## 4. Zeitliche Entwicklung", "",
                  "Erstes und letztes vollständiges Fenster; punktweise Intervalle, "
                  "überlappende Fenster sind abhängig. Kein Test einer Veränderung.", ""]
        rows = []
        for p in players:
            for h in sorted(p.get("history_endpoints", []), key=lambda h: h["window"]):
                if h.get("status", "calculated") != "calculated":
                    rows.append([label(p), str(h["window"]), "zu wenige Einzel"] + ["—"]*5)
                    continue
                for endpoint, title in (("first", "Erstes"), ("last", "Letztes")):
                    w = h[endpoint]
                    rows.append([label(p), str(h["window"]), title,
                                 f"{cell(w['start_date'])} bis {cell(w['end_date'])}",
                                 f"{w['wins']}:{w['matches']-w['wins']}",
                                 estimate(w["performance_ttr"], w["estimate_status"]),
                                 interval(w["confidence_interval"]),
                                 num(w["confidence_interval"]["level"]*100, 1)+" %"])
        lines += table(["Spieler", "Fenster", "Position", "Zeitraum", "S:N", "Performance-TTR",
                        "KI", "Niveau"], rows)
    lines += ["## 5. Direkte Paarvergleiche" if comparison["subset"] == "all"
              else "## 4. Direkte Paarvergleiche", "",
              "Δ = Stärke A minus Stärke B. Signifikanz nach Holm-Korrektur; "
              "Konfidenzintervalle sind punktweise, nicht simultan.", ""]
    pairs = comparison["pairs"]
    lines += table(["A", "B", "Δ TTR", f"{confidence}-%-KI", "p roh", "p Holm", "Signifikant"],
        [[labels[p["player_a"]], labels[p["player_b"]],
          estimate(p["difference_ttr_a_minus_b"], p["estimate_status"], True),
          interval(p["confidence_interval"], True), pvalue(p["p_value"]),
          pvalue(p["holm_adjusted_p_value"]), "Ja" if p["significant_after_holm"] else "Nein"]
         for p in pairs])
    if comparison.get("excluded"):
        lines += ["Ausgeschlossene IDs (keine Daten für die Teilmenge): "
                  + ", ".join(cell(v) for v in comparison["excluded"]) + ".", ""]
    lines += ["## Methodische Grenzen", "",
              "- Die Schätzungen setzen konstante latente Spielstärke, unabhängige Einzel und feste Gegner-TTR voraus.",
              "- Ratingfehler, Spielauswahl, gemeinsame Gegner und korrelierte Ergebnisse können die Aussagekraft begrenzen.",
              "- Nicht signifikant bedeutet nicht gleich stark. Performance-TTR ist kein offizieller TTR.",
              "- Unbegrenzte Schätzwerte (+∞/−∞) sind keine endlichen Leistungswerte; — bezeichnet fehlende Angaben.",
              "- Die Melde- und Aufstellungsregeln bleiben unabhängig von der Analyse maßgeblich.", ""]
    return "\n".join(lines)


def assemble_report(tables, interpretation):
    if not tables.strip() or not interpretation.strip():
        raise ValueError("Both report components must be nonempty")
    # The statistics are deterministic; the narrative is model-generated in the Flow.
    label = "> **AI-generated content** — includes AI-generated interpretation; statistics are computed deterministically.\n\n"
    return label + tables.rstrip() + "\n\n## Fachliche Interpretation\n\n" + interpretation.strip() + "\n"
