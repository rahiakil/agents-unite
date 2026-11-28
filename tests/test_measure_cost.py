"""Tests for ledger cost measurement and Pages health helpers."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "harness"))

from harness.artifacts import upsert_frontmatter  # noqa: E402
from measure_cost import (  # noqa: E402
    blended_usd_per_million,
    estimate_usd,
    snapshot,
    tokens_for_planning_bound,
)
from site_health import STALE_HOURS, parse_ts  # noqa: E402


def _write_report(root: Path, date: str, ticker: str, front: str) -> None:
    path = root / date / ticker / "report.test.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{front}\n---\n\n# Sentiment\n\nok\n", encoding="utf-8")


class MeasureCostTests(unittest.TestCase):
    def test_planning_bound_is_about_57k_gpt4o_tokens(self) -> None:
        n = tokens_for_planning_bound(2.50, 10.00)
        self.assertGreaterEqual(n, 55_000)
        self.assertLessEqual(n, 60_000)
        self.assertAlmostEqual(estimate_usd(n, 2.50, 10.00), 0.25, places=2)

    def test_mini_bound_is_much_larger(self) -> None:
        n = tokens_for_planning_bound(0.15, 0.60)
        self.assertGreater(n, 800_000)
        self.assertAlmostEqual(blended_usd_per_million(0.15, 0.60), 0.2625)

    def test_snapshot_splits_lexicon_metered_and_unmetered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_report(
                root,
                "2026-11-27",
                "AAA",
                "ticker: AAA\ndate: 2026-11-27\nscore_source: lexicon\nmethod: lexicon-vader-fin-v1\nllm_tokens: 0",
            )
            _write_report(
                root,
                "2026-11-27",
                "BBB",
                "ticker: BBB\ndate: 2026-11-27\nscore_source: llm-review\nllm_model: openai/gpt-oss-20b\nllm_tokens: 0",
            )
            _write_report(
                root,
                "2026-11-27",
                "CCC",
                "ticker: CCC\ndate: 2026-11-27\nscore_source: llm-review\nllm_model: gpt-4o\nllm_tokens: 57143",
            )
            snap = snapshot(root)
            self.assertEqual(snap["reports"], 3)
            self.assertEqual(snap["reports_lexicon"], 1)
            self.assertEqual(snap["reports_unmetered_llm"], 1)
            self.assertEqual(snap["reports_metered"], 1)
            self.assertEqual(snap["llm_token_sum"], 57143)
            self.assertAlmostEqual(snap["implied_usd"]["gpt-4o"], 0.25, places=2)

    def test_upsert_frontmatter_adds_and_replaces(self) -> None:
        text = "---\nticker: AAPL\nllm_tokens: 0\n---\n\nbody\n"
        out = upsert_frontmatter(text, {"llm_tokens": "1200", "llm_cost_usd": "0.01"})
        self.assertIn("llm_tokens: 1200", out)
        self.assertIn("llm_cost_usd: 0.01", out)
        self.assertIn("ticker: AAPL", out)
        self.assertTrue(out.endswith("body\n"))

    def test_parse_ts_and_stale_threshold(self) -> None:
        ts = parse_ts("2026-11-28T08:00:00Z")
        self.assertIsNotNone(ts)
        assert ts is not None
        self.assertEqual(ts.year, 2026)
        self.assertEqual(STALE_HOURS, 48)


if __name__ == "__main__":
    unittest.main()
