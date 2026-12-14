import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from player_performance import player_analysis, team_compare
from performance_report import render_report, assemble_report
from tt import main


def analysis(identity, name, n, wins):
    rows = [{"date": f"2026-10-{i+1:02d}", "player_rating": 1190,
             "opponent_rating": 1200, "won": i < wins} for i in range(n)]
    return player_analysis(rows, identity, 1200, "2026-11-01",
                           windows=(10, 20), player_name=name, club="Example Club")


class PerformanceReportTest(unittest.TestCase):
    def test_names_and_sorting_and_all_sections(self):
        comparison = team_compare([
            analysis("a", "Player A", 20, 7),
            analysis("b", "Player B", 20, 14),
            analysis("c", "Player C", 4, 0),
        ])
        self.assertEqual([p["player_id"] for p in comparison["player_summaries"]], ["b", "a", "c"])
        self.assertEqual(comparison["pairs"][0]["player_a_name"], "Player A")
        self.assertEqual(comparison["pairs"][0]["player_b_name"], "Player B")
        result = render_report(comparison)
        self.assertIn("3 Spieler, 44 Einzel, 21 Siege, 23 Niederlagen", result)
        self.assertLess(result.index("| Player B |"), result.index("| Player A |"))
        self.assertIn("2026-10-01 bis 2026-10-20", result)
        self.assertIn("Aktuell erwartet", result)
        self.assertIn("| Player B | 20 | Letztes |", result)
        self.assertIn("| Player C | 10 | zu wenige Einzel |", result)
        self.assertIn("| Player C | −∞ |", result)
        self.assertIn("| Player A | Player C | +∞ |", result)
        self.assertIn("p Holm", result)
        self.assertEqual(render_report({"command": "team-compare", "data": comparison}), result)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            source = path / "comparison.json"
            source.write_text(json.dumps({"command": "team-compare", "data": comparison}), encoding="utf-8")
            tables = path / "tables.md"
            self.assertEqual(main(["--output", str(tables), "performance-report", "--comparison-file", str(source)]), 0)
            self.assertEqual(tables.read_text(encoding="utf-8"), result.rstrip("\n")+"\n")
            interpretation = path / "interpretation.md"
            interpretation.write_text("Example conclusion.", encoding="utf-8")
            report = path / "report.md"
            self.assertEqual(main(["--output", str(report), "assemble-report", "--tables-file",
                                   str(tables), "--interpretation-file", str(interpretation)]), 0)
            self.assertEqual(report.read_text(encoding="utf-8"),
                "> **AI-generated content** — includes AI-generated interpretation; statistics are computed deterministically.\n\n"
                + result.rstrip()+"\n\n## Fachliche Interpretation\n\nExample conclusion.\n")

    def test_name_collisions_escaping_and_unidentified(self):
        comparison = team_compare([
            analysis("a", "Same | Name <tag>", 4, 4),
            analysis("b", "Same | Name <tag>", 4, 4),
            analysis("c", None, 4, 3),
        ])
        report = render_report(comparison)
        self.assertIn(r"Same \| Name &lt;tag&gt; (a)", report)
        self.assertIn(r"Same \| Name &lt;tag&gt; (b)", report)
        self.assertIn("| c |", report)
        self.assertIn("nicht identifizierbar", report)
        with self.assertRaises(ValueError):
            assemble_report(report, " ")


if __name__ == "__main__":
    unittest.main()
