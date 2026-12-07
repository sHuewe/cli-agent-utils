import argparse
import re
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup


def parse_matches(html: str, verein: str = "FC Pech") -> pd.DataFrame:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        raise ValueError("Keine HTML-Tabelle gefunden.")

    records = []
    datum = mannschaft = None

    for row in table.tbody.find_all("tr", recursive=False):
        cells = row.find_all("td", recursive=False)

        # Hauptzeile: Datum und Veranstaltung
        if len(cells) >= 8:
            datum = pd.to_datetime(
                cells[0].get_text(strip=True),
                format="%d.%m.%Y, %H:%M",
            ).strftime("%Y-%m-%d")

            veranstaltung = cells[1].get_text(" ", strip=True)
            typ = cells[5].get_text(strip=True)

            if typ == "Mannschaft":
                begegnung = veranstaltung.split("|", 1)[-1].strip()
                teams = re.split(r"\s+:\s+", begegnung)
                gegner = [
                    team for team in teams
                    if not (team == verein or team.startswith(verein + " "))
                ]
                if len(teams) != 2 or len(gegner) != 1:
                    raise ValueError(f"Gegner nicht eindeutig: {begegnung}")
                mannschaft = gegner[0]
            else:
                # Bei Turnieren ist keine gegnerische Mannschaft angegeben.
                mannschaft = ""

        # Detailzeile: verschachtelte Tabelle mit Einzelspielen
        elif len(cells) == 1 and datum is not None:
            details = cells[0].find("table")
            if details is None:
                continue

            for match in details.tbody.find_all("tr", recursive=False):
                fields = match.find_all("td", recursive=False)
                if len(fields) < 2:
                    continue

                text = fields[0].get_text(" ", strip=True)
                player = re.fullmatch(r"(.+?)\s*\((\d+)\)", text)
                if player is None:
                    raise ValueError(f"Spieler/TTR nicht lesbar: {text}")

                records.append({
                    "Datum": datum,
                    "Mannschaft": mannschaft,
                    "Spieler": player.group(1).strip(),
                    "TTR_Gegner": int(player.group(2)),
                    "Ergebnis": re.sub(r"\s+", "", fields[1].get_text(strip=True)),
                })

    return pd.DataFrame(records, columns=[
        "Datum", "Mannschaft", "Spieler", "TTR_Gegner", "Ergebnis"
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--verein", default="FC Pech")
    args = parser.parse_args()

    df = parse_matches(args.input.read_text(encoding="utf-8-sig"), args.verein)
    df.to_csv(args.output, index=False, encoding="utf-8")
    print(f"{len(df)} Einzelspiele exportiert: {args.output}")
