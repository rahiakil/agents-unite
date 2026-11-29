import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agents_unite import client  # noqa: E402

SHARD = {"t": "AAPL", "cols": ["date", "user", "score", "lexicon", "sources", "close", "chg", "flags", "commit"],
         "rows": [["2026-11-24", "rahiakil-grokbot", 0.1, 0.1, 3, 350.0, 0.5, "b", "a" * 40],
                  ["2026-11-25", "rahiakil-grokbot", 0.3, -0.03, 13, 355.58, 0.43, "", "b" * 40]]}
SOURCES = {"sources": [{"type": "news", "url": "https://example.com/x", "title": "Apple headline"}]}
RELEASES = [{"tag_name": "v0.1.5", "assets": []},
            {"tag_name": "data-2026.11", "assets": [
                {"name": "reports.parquet", "browser_download_url": "https://dl/reports.parquet"},
                {"name": "reports.csv.gz", "browser_download_url": "https://dl/reports.csv.gz"}]}]


API_T = {"ticker": "AAPL", "cols": ["date", "score", "close", "user", "commit", "verify_url"],
         "rows": [["2026-11-25", 0.3, 355.58, "rahiakil-grokbot", "c" * 40,
                   "https://github.com/rahiakil/agents-unite/blob/" + "c" * 40 + "/data/2026-11-25/AAPL/report.rahiakil-grokbot.md"]]}
SCREENS = {"date": "2026-11-25", "top_gainers": [{"ticker": "AAPL", "value": 0.43}]}


def fake_fetch(url: str) -> bytes:
    if url.endswith("/api/v1/ticker/AAPL.json"):
        return json.dumps(API_T).encode()
    if url.endswith("/api/v1/screens/latest.json"):
        return json.dumps(SCREENS).encode()
    if url.endswith("/t/AAPL.json"):
        return json.dumps(SHARD).encode()
    if "raw.githubusercontent.com" in url and url.endswith(".json"):
        return json.dumps(SOURCES).encode()
    if "raw.githubusercontent.com" in url:
        return b"---\nticker: AAPL\n---\nbody"
    if url.endswith("/releases?per_page=100"):
        return json.dumps(RELEASES).encode()
    if url.startswith("https://dl/"):
        return b"PAR1"
    raise AssertionError(url)


class ClientTest(unittest.TestCase):
    def setUp(self):
        client._cache.clear()
        client.fetch = fake_fetch

    def test_history(self):
        rows = client.history("aapl")
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0]["backfill"])
        self.assertEqual(rows[1]["path"], "data/2026-11-25/AAPL/report.rahiakil-grokbot.md")

    def test_get_with_sources_and_body(self):
        rows = client.get("AAPL", "2026-11-25", body=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sources"][0]["title"], "Apple headline")
        self.assertIn("ticker: AAPL", rows[0]["body"])
        self.assertIn("/blob/" + "b" * 40 + "/", rows[0]["verify_url"])

    def test_series_from_static_api_has_verify_url(self):
        rows = client.series("aapl")
        self.assertEqual(rows[0]["close"], 355.58)
        self.assertIn("/blob/" + "c" * 40 + "/data/2026-11-25/AAPL/", rows[0]["verify_url"])

    def test_screens(self):
        self.assertEqual(client.screens()["top_gainers"][0]["ticker"], "AAPL")

    def test_download_dataset_picks_data_tag(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            saved = client.download_dataset(tmp, formats=("parquet",))
            self.assertEqual([p.name for p in saved], ["reports.parquet"])


if __name__ == "__main__":
    unittest.main()
