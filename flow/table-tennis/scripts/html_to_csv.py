"""Convert a full saved TTR-history HTML page into a player-ID-named Flow CSV."""
import argparse
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup


COLUMNS = ["Datum", "Mannschaft", "Spieler", "TTR_Gegner", "Ergebnis", "TTR_INITIAL"]
SCORES = {"3:0", "3:1", "3:2", "0:3", "1:3", "2:3"}
HEADERS = ["Datum", "Veranstaltung", "Äk", "Bi", "GE", "Typ", "TTR", "+/-"]


def _text(cell):
    return cell.get_text(" ", strip=True)


def _rating(value):
    if not re.fullmatch(r"[0-9]{1,4}", value) or int(value) > 4000:
        raise ValueError("Ungültiger oder fehlender TTR-Wert.")
    return int(value)


def parse_matches(html: str) -> tuple[str, pd.DataFrame]:
    soup = BeautifulSoup(html, "html.parser")
    if soup.html is None or soup.head is None or soup.body is None:
        raise ValueError("Vollständiges HTML-Dokument erforderlich, nicht nur die Tabelle.")
    curves = soup.select("main path.recharts-line-curve[name]")
    if len(curves) != 1:
        raise ValueError("Genau eine Spieler-Kurve in der TTR-Historie erforderlich.")
    metadata = [part.strip() for part in curves[0]["name"].split("|")]
    if (len(metadata) != 4 or not metadata[0] or not metadata[1]
            or not re.fullmatch(r"TTR [0-9]{1,4}", metadata[2])
            or not re.fullmatch(r"NU[0-9]{1,64}", metadata[3])):
        raise ValueError("Spieler-ID oder Verein in den Diagrammmetadaten nicht lesbar.")
    _, club, current, identity = metadata
    _rating(current.removeprefix("TTR "))
    player_id = identity.removeprefix("NU")

    sections = soup.select("#ttr-historie-tabelle")
    if len(sections) != 1:
        raise ValueError("TTR-Historientabelle nicht eindeutig gefunden.")
    tables = []
    for table in sections[0].find_all("table"):
        head = table.find("thead", recursive=False)
        row = head.find("tr", recursive=False) if head else None
        if row and [_text(cell) for cell in row.find_all("th", recursive=False)] == HEADERS:
            tables.append(table)
    if len(tables) != 1:
        raise ValueError("Genau eine Spielhistorientabelle mit erwarteten Spalten erforderlich.")
    body = tables[0].find("tbody", recursive=False)
    if body is None:
        raise ValueError("Spielhistorientabelle enthält kein tbody.")

    records = []
    event = None
    singles = []

    def finish_event():
        if event is None:
            return
        datum, team, initial, wins, losses = event
        actual_wins = sum(match["Ergebnis"].startswith("3:") for match in singles)
        if (actual_wins, len(singles) - actual_wins) != (wins, losses):
            raise ValueError(
                f"{datum}: Einzelspiel-Details fehlen oder stimmen nicht mit der Bilanz überein. "
                "Bitte alle Begegnungen des gewünschten Zeitraums aufklappen "
                "und das vollständige HTML erneut kopieren."
            )
        records.extend(singles)

    for row in body.find_all("tr", recursive=False):
        cells = row.find_all("td", recursive=False)
        if len(cells) == len(HEADERS):
            finish_event()
            singles = []
            datum = datetime.strptime(_text(cells[0]), "%d.%m.%Y, %H:%M").date().isoformat()
            kind = _text(cells[5])
            if kind == "Mannschaft":
                fixture = _text(cells[1]).split("|", 1)[-1].strip()
                teams = re.split(r"\s+:\s+", fixture)
                own = [team == club or team.startswith(club + " ") for team in teams]
                if len(teams) != 2 or own.count(True) != 1:
                    raise ValueError(f"{datum}: Gegner nicht eindeutig anhand des Profilvereins.")
                team = teams[own.index(False)]
            elif kind == "Turnier":
                team = ""
            else:
                raise ValueError(f"{datum}: Unbekannter Veranstaltungstyp.")
            initial = _rating(_text(cells[6]))
            balance = re.fullmatch(r"([0-9]+)\s*:\s*([0-9]+)", _text(cells[3]))
            if balance is None:
                raise ValueError(f"{datum}: Ungültige Einzelbilanz.")
            event = (datum, team, initial, int(balance[1]), int(balance[2]))
        elif len(cells) == 1 and event is not None:
            details = cells[0].find_all("table")
            if len(details) != 1:
                raise ValueError(f"{event[0]}: Einzelspiel-Detailtabelle fehlt oder ist mehrdeutig.")
            detail_body = details[0].find("tbody", recursive=False)
            if detail_body is None:
                raise ValueError(f"{event[0]}: Einzelspiel-Detailtabelle enthält kein tbody.")
            for match in detail_body.find_all("tr", recursive=False):
                fields = match.find_all("td", recursive=False)
                if len(fields) < 2:
                    raise ValueError(f"{event[0]}: Ungültige Einzelspielzeile.")
                opponent = re.fullmatch(r"(.+?)\s*\(([0-9]+)\)", _text(fields[0]))
                score = re.sub(r"\s+", "", _text(fields[1]))
                if opponent is None or score not in SCORES:
                    raise ValueError(f"{event[0]}: Gegner-TTR oder Einzelergebnis fehlt/ist ungültig.")
                singles.append({
                    "Datum": event[0],
                    "Mannschaft": event[1],
                    "Spieler": opponent[1].strip(),
                    "TTR_Gegner": _rating(opponent[2]),
                    "Ergebnis": score,
                    "TTR_INITIAL": event[2],
                })
        else:
            raise ValueError("Unerwartete Zeile in der Spielhistorientabelle.")
    finish_event()
    if not records:
        raise ValueError("Keine vollständigen Einzelspiele gefunden.")
    if len(records) > 200:
        raise ValueError("Mehr als 200 Einzelspiele. Bitte den gewünschten Zeitraum filtern.")
    return player_id, pd.DataFrame(records, columns=COLUMNS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Vollständiges HTML mit aufgeklappten Begegnungen")
    parser.add_argument("output_directory", type=Path, help="Zielverzeichnis für <player_id>.csv")
    args = parser.parse_args()
    try:
        player_id, df = parse_matches(args.input.read_text(encoding="utf-8-sig"))
        output = args.output_directory / f"{player_id}.csv"
        if args.input.resolve() == output.resolve():
            raise ValueError("Eingabe- und Ausgabedatei müssen verschieden sein.")
        content = df.to_csv(index=False, lineterminator="\n").encode("utf-8")
        if len(content) > 128_000:
            raise ValueError("CSV überschreitet das Flow-Bytelimit.")
        args.output_directory.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"{len(df)} Einzelspiele exportiert: {output}")


if __name__ == "__main__":
    main()
