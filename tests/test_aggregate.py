"""Daily index summaries skip timestamp-only rewrites."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from aggregate import summary_fingerprint, write_summary_if_changed  # noqa: E402


class SummaryWriteTests(unittest.TestCase):
    def test_timestamp_only_rewrite_keeps_the_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary-2026-12-01.md"
            original = "# Daily\n\nGenerated: 2026-12-01T00:00:00Z\n\n| AAPL | +0.10 |\n"
            path.write_text(original, encoding="utf-8")
            fresh = "# Daily\n\nGenerated: 2026-12-16T03:05:48Z\n\n| AAPL | +0.10 |\n"
            self.assertEqual(summary_fingerprint(original), summary_fingerprint(fresh))
            self.assertFalse(write_summary_if_changed(path, fresh))
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_score_change_rewrites_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary-2026-12-01.md"
            path.write_text(
                "# Daily\n\nGenerated: 2026-12-01T00:00:00Z\n\n| AAPL | +0.10 |\n",
                encoding="utf-8",
            )
            fresh = "# Daily\n\nGenerated: 2026-12-16T03:05:48Z\n\n| AAPL | +0.40 |\n"
            self.assertTrue(write_summary_if_changed(path, fresh))
            self.assertEqual(path.read_text(encoding="utf-8"), fresh)

    def test_missing_file_is_created(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "summary-2026-12-15.md"
            body = "# Daily\n\nGenerated: 2026-12-16T18:15:50Z\n\n| MSFT | -0.20 |\n"
            self.assertTrue(write_summary_if_changed(path, body))
            self.assertEqual(path.read_text(encoding="utf-8"), body)


if __name__ == "__main__":
    unittest.main()
