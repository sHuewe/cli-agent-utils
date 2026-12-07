"""Convert a saved andro ranking HTML table to the Flow current-ratings CSV."""
import argparse
import re
from datetime import date
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup


COLUMNS = ["player_id", "ttr", "date", "player_name", "club"]
REQUIRED_HEADERS = {"Spieler", "Verein", "TTR"}
PLAYER_ID = re.compile(r"click-tt-player-popup\.trigger\.([0-9]{1,64})")
MAX_ROWS = 512
MAX_OUTPUT_BYTES = 128_000


def rating_date(value: str) -> str:
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("Datum muss YYYY-MM-DD sein.")
    return value


def parse_ratings(html: str, as_of: str) -> pd.DataFrame:
    as_of = rating_date(as_of)
    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    for table in soup.find_all("table"):
        head = table.find("thead", recursive=False)
        if head is None:
            continue
        row = head.find("tr", recursive=False)
        if row is None:
            continue
        headers = [cell.get_text(" ", strip=True)
                   for cell in row.find_all("th", recursive=False)]
        if REQUIRED_HEADERS <= set(headers):
            candidates.append((table, headers))
    if len(candidates) != 1:
        raise ValueError("Genau eine Tabelle mit Spieler, Verein und TTR erwartet.")
    table, headers = candidates[0]
    if len(headers) != len(set(headers)):
        raise ValueError("Doppelte Spaltenüberschriften.")
    body = table.find("tbody", recursive=False)
    if body is None:
        raise ValueError("Tabelle enthält kein tbody.")
    index = {name: headers.index(name) for name in REQUIRED_HEADERS}
    records = []
    seen = set()
    for line, row in enumerate(body.find_all("tr", recursive=False), 1):
        cells = row.find_all("td", recursive=False)
        if len(cells) != len(headers):
            raise ValueError(f"Tabellenzeile {line}: falsche Spaltenanzahl.")
        player_cell = cells[index["Spieler"]]
        links = [link for link in player_cell.find_all("a", attrs={"data-testid": True})
                 if PLAYER_ID.fullmatch(link["data-testid"])]
        if len(links) != 1:
            raise ValueError(f"Tabellenzeile {line}: keine eindeutige Spieler-ID.")
        player_id = PLAYER_ID.fullmatch(links[0]["data-testid"]).group(1)
        if player_id in seen:
            raise ValueError(f"Tabellenzeile {line}: doppelte Spieler-ID.")
        seen.add(player_id)
        player_name = links[0].get_text(" ", strip=True)
        club = cells[index["Verein"]].get_text(" ", strip=True)
        value = cells[index["TTR"]].get_text(" ", strip=True)
        if not re.fullmatch(r"[0-9]{1,4}", value) or not 0 <= int(value) <= 4000:
            raise ValueError(f"Tabellenzeile {line}: ungültiger oder fehlender TTR.")
        if not player_name:
            raise ValueError(f"Tabellenzeile {line}: Spielername fehlt.")
        records.append({"player_id": player_id, "ttr": int(value), "date": as_of,
                        "player_name": player_name, "club": club})
        if len(records) > MAX_ROWS:
            raise ValueError("Mehr als 512 Spieler; CSV überschreitet das Flow-Zeilenlimit.")
    if not records:
        raise ValueError("Keine Spieler gefunden.")
    return pd.DataFrame(records, columns=COLUMNS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--date", required=True, help="Stand der TTR-Werte (YYYY-MM-DD)")
    args = parser.parse_args()
    try:
        df = parse_ratings(args.input.read_text(encoding="utf-8-sig"), args.date)
        content = df.to_csv(index=False, lineterminator="\n").encode("utf-8")
        if len(content) > MAX_OUTPUT_BYTES:
            raise ValueError("CSV überschreitet das Flow-Bytelimit.")
        if args.input.resolve() == args.output.resolve():
            raise ValueError("Eingabe- und Ausgabedatei müssen verschieden sein.")
        args.output.write_bytes(content)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"{len(df)} TTR-Werte exportiert: {args.output}")


if __name__ == "__main__":
    main()
