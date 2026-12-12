"""Synthetic full-page fixtures without real player or club information."""
import unittest

from html_to_csv import parse_matches


def event(kind="Mannschaft", fixture="League | Example Club II : Other Club",
          balance="1:1", initial="1200"):
    cells = ["02.10.2026, 20:00", fixture, "16", balance, "1,0", kind, initial, "+0"]
    return "<tr>" + "".join(f"<td>{value}</td>" for value in cells) + "</tr>"


def details():
    return (
        '<tr><td colspan="10"><table><thead><tr><th>Gegner</th><th>Ergebnis</th></tr></thead><tbody>'
        '<tr><td><a data-testid="click-tt-player-popup.trigger.999">Opponent A</a> (1250)</td>'
        '<td><strong>3 : 1</strong></td></tr>'
        '<tr><td><a data-testid="click-tt-player-popup.trigger.998">Opponent B</a> (1190)</td>'
        '<td><strong>1 : 3</strong></td></tr></tbody></table></td></tr>'
    )


def page(rows, metadata=" Example Player|Example Club|TTR 1203|NU101", second_curve=""):
    return (
        '<html><head><title>TTR-Historie</title></head><body><main><svg>'
        f'<path class="recharts-line-curve" name="{metadata}"></path>{second_curve}</svg>'
        '<div id="ttr-historie-tabelle"><table><thead><tr>'
        + "".join(f"<th>{key}</th>" for key in ["Datum", "Veranstaltung", "Äk", "Bi", "GE", "Typ", "TTR", "+/-"])
        + "</tr></thead><tbody>" + rows + "</tbody></table></div></main></body></html>"
    )


class HistoryTest(unittest.TestCase):
    def test_extracts_owner_not_opponent_and_pre_event_rating(self):
        identity, df = parse_matches(page(event() + details()
            + event("Turnier", "Example tournament", initial="1190") + details()))
        self.assertEqual(identity, "101")
        self.assertEqual(list(df.columns),
            ["Datum", "Mannschaft", "Spieler", "TTR_Gegner", "Ergebnis", "TTR_INITIAL"])
        self.assertEqual(df.Mannschaft.tolist(), ["Other Club", "Other Club", "", ""])
        self.assertEqual(df.TTR_INITIAL.tolist(), [1200, 1200, 1190, 1190])
        self.assertEqual(df.TTR_Gegner.tolist(), [1250, 1190, 1250, 1190])
        self.assertEqual(df.Ergebnis.tolist(), ["3:1", "1:3", "3:1", "1:3"])

    def test_rejects_collapsed_and_incomplete_events(self):
        for rows in (event(), event() + details() + event(),
                     event(balance="2:0") + details()):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "aufklappen"):
                parse_matches(page(rows))

    def test_rejects_ambiguous_or_missing_identity(self):
        for html in ("<table></table>", page(event()+details(), metadata="unknown"),
                     page(event()+details(), second_curve='<path class="recharts-line-curve" name="Other|Other Club|TTR 1300|NU102"></path>')):
            with self.subTest(html=html), self.assertRaises(ValueError):
                parse_matches(html)

    def test_rejects_unknown_club_and_invalid_rating(self):
        for rows in (event(fixture="League | Other Club : Third Club")+details(),
                     event(initial="unknown")+details(),
                     event()+details().replace("(1250)", "(?)")):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                parse_matches(page(rows))


if __name__ == "__main__":
    unittest.main()
