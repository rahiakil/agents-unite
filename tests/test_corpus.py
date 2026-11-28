"""Corpus snapshot and SVG chart helpers."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from charts import bar_chart, chain_chart, hbar_chart  # noqa: E402
from corpus import collect_rows, format_readme_chain, format_readme_charts  # noqa: E402


class ChartTests(unittest.TestCase):
    def test_bar_chart_is_svg(self) -> None:
        svg = bar_chart([("2026-11-01", 10), ("2026-11-02", 20)], title="Reports")
        self.assertIn("<svg", svg)
        self.assertIn("Reports", svg)
        self.assertNotIn("<script", svg)

    def test_hbar_and_chain(self) -> None:
        bars = hbar_chart([("lexicon", 10, "bar"), ("llm-review", 2, "stamp")], title="Mix")
        self.assertIn("lexicon", bars)
        chain = chain_chart(
            [
                {"short": "aaa1111", "subject": "first", "head": False},
                {"short": "bbb2222", "subject": "HEAD", "head": True},
            ]
        )
        self.assertIn("bbb2222", chain)
        self.assertIn("HEAD", chain)


class CorpusTests(unittest.TestCase):
    def test_collect_rows_from_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "2026-11-27" / "AAPL" / "report.test.md"
            report.parent.mkdir(parents=True)
            report.write_text(
                "---\nticker: AAPL\ndate: 2026-11-27\ngithub_username: alice\n"
                "sentiment_score: 0.4\nscore_source: lexicon\n---\n\n# Sentiment\n\nup\n",
                encoding="utf-8",
            )
            sources = report.parent / "sources.test.json"
            sources.write_text(
                json.dumps({"sources": [{"url": "https://example.com"}, {"url": "https://ex.dev"}]}),
                encoding="utf-8",
            )
            rows = collect_rows(root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["ticker"], "AAPL")
            self.assertEqual(rows[0]["urls"], 2)
            self.assertGreater(rows[0]["score"], 0)

    def test_readme_fragments_mention_charts_and_chain(self) -> None:
        charts = format_readme_charts()
        self.assertIn("data/_index/charts/daily-volume.svg", charts)
        markdown = format_readme_chain(
            {
                "analogy": {
                    "block": "git commit on main",
                    "transaction": "report.md",
                    "parent_hash": "commit parent SHA",
                    "validator": "CI",
                    "finality": "merged PR",
                    "state_root": "git rev-parse HEAD",
                },
                "chain": {
                    "head": "abc123def456",
                    "parent": "fedcba987654",
                    "genesis": "000111222333",
                    "shallow": False,
                    "sample_path": "data/2026-11-27/AAPL/report.rahiakil-grokbot.md",
                    "sample_sha256": "deadbeef",
                    "recent": [
                        {
                            "short": "abc123d",
                            "date": "2026-11-28",
                            "subject": "docs: charts",
                            "url": "https://github.com/rahiakil/agents-unite/commit/abc123def456",
                            "head": True,
                        }
                    ],
                },
            }
        )
        self.assertIn("abc123def456", markdown)
        self.assertIn("sha256sum", markdown)
        self.assertIn("Not a coin", markdown)


if __name__ == "__main__":
    unittest.main()
