import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_explorer  # noqa: E402


class ExplorerIndexTest(unittest.TestCase):
    def test_parse_price_close_and_change(self):
        text = "# Price Snapshot\n\n| Field | Value |\n|---|---|\n| Close | 355.58 |\n| Change % | +0.43% |\n"
        self.assertEqual(build_explorer.parse_price(text), (355.58, 0.43))

    def test_parse_price_persona_layout(self):
        text = "# Price Snapshot\n\n| Field | Value |\n| --- | --- |\n| Price | 323.94 |\n| Change % | 2.20 |\n"
        self.assertEqual(build_explorer.parse_price(text), (323.94, 2.2))

    def test_front_matter(self):
        fm = build_explorer.parse_front("---\nticker: AAPL\nsentiment_score: 0.30\n---\nbody")
        self.assertEqual(fm["ticker"], "AAPL")
        self.assertEqual(build_explorer.num(fm["sentiment_score"]), 0.3)

    def test_build_writes_shards(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "explorer"
            sys.argv = ["x", str(out)]
            self.assertEqual(build_explorer.main(), 0)
            meta = json.loads((out / "data" / "meta.json").read_text())
            self.assertGreater(meta["reports"], 0)
            first = meta["tickers"][0][0]
            shard = json.loads((out / "data" / "t" / f"{first}.json").read_text())
            self.assertEqual(shard["cols"][0], "date")
            self.assertTrue((out / "data" / "leaderboard.json").is_file())


if __name__ == "__main__":
    unittest.main()
