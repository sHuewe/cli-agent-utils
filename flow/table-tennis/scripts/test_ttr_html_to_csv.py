"""Synthetic tests: no real player or club information."""
import unittest

from ttr_html_to_csv import parse_ratings


def table(rows):
    return ("<table><thead><tr><th>Rang</th><th>D-Rang</th><th>Spieler</th>"
            "<th>Verein</th><th>TTR</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table>")


def row(identity="101", ttr="1250", href="/community/external-profile?player-id=example"):
    return (f'<tr><td>1</td><td>42</td><td><span>m</span>'
            f'<a data-testid="click-tt-player-popup.trigger.{identity}" href="{href}">'
            'Example Player &amp; Co</a></td><td><a>Example Club</a></td>'
            f'<td><div><span>{ttr}</span></div></td></tr>')


class RatingsTest(unittest.TestCase):
    def test_extracts_numeric_ids_for_both_profile_link_types(self):
        df = parse_ratings(table([row("101"), row("102", "1203",
                           "/community/external-profile?user-id=example")]), "2026-10-02")
        self.assertEqual(list(df.columns), ["player_id", "ttr", "date", "player_name", "club"])
        self.assertEqual(df.player_id.tolist(), ["101", "102"])
        self.assertEqual(df.ttr.tolist(), [1250, 1203])
        self.assertEqual(df.date.tolist(), ["2026-10-02", "2026-10-02"])
        self.assertEqual(df.player_name.tolist(), ["Example Player & Co"] * 2)
        self.assertEqual(df.club.tolist(), ["Example Club"] * 2)

    def test_invalid_inputs(self):
        for html in (table([]), table([row(), row()]), table([row(ttr="-")]),
                     table([row(ttr="4001")]), table([row(identity="unknown")]),
                     "<table></table>"):
            with self.subTest(html=html), self.assertRaises(ValueError):
                parse_ratings(html, "2026-10-02")
        with self.assertRaises(ValueError):
            parse_ratings(table([row()]), "2026-02-30")


if __name__ == "__main__":
    unittest.main()
