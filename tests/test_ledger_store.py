"""Daily shards, chain headers, and pack-growth guards."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import compact_inbox  # noqa: E402
import ledger_format  # noqa: E402
from chain import canonical_report_hash, merkle_root, verify_chain, write_month_checkpoint  # noqa: E402
from cleanup_branches import BranchInfo, should_delete  # noqa: E402
from compact_inbox import seal_inbox  # noqa: E402
from ledger_format import (  # noqa: E402
    iter_ledger_records,
    next_shard_path,
    write_jsonl_records,
    write_shard,
)
from measure_pack_growth import simulate  # noqa: E402


def _report(root: Path, day: str, ticker: str, user: str, score: float) -> None:
    folder = root / "data" / day / ticker
    folder.mkdir(parents=True, exist_ok=True)
    text = (
        f"---\nticker: {ticker}\ndate: {day}\ngithub_username: {user}\n"
        f"sentiment_score: {score}\n---\n\n# Sentiment\n\nScore {score}.\n"
    )
    (folder / f"report.{user}.md").write_text(text, encoding="utf-8")
    (folder / f"sources.{user}.json").write_text(
        json.dumps({"ticker": ticker, "date": day, "sources": [{"type": "news", "url": "https://example.com/a"}]}),
        encoding="utf-8",
    )


class ShardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self._old_data = ledger_format.DATA_DIR
        self._old_root = ledger_format.REPO_ROOT
        ledger_format.DATA_DIR = self.data
        ledger_format.REPO_ROOT = self.root

    def tearDown(self) -> None:
        ledger_format.DATA_DIR = self._old_data
        ledger_format.REPO_ROOT = self._old_root
        self.tmp.cleanup()

    def test_seal_writes_shard_and_header_without_touching_year_file(self) -> None:
        write_jsonl_records("AAPL", 2026, [{
            "date": "2026-01-02",
            "ticker": "AAPL",
            "user": "old",
            "report_md": "old",
            "sources": [],
            "sentiment_score": 0.1,
            "frontmatter": {},
        }], self.data)
        year = self.data / "AAPL" / "2026.jsonl"
        digest = hashlib.sha256(year.read_bytes()).hexdigest()
        _report(self.root, "2026-12-13", "AAPL", "alice", 0.4)
        sealed, deleted, _already = seal_inbox()
        self.assertEqual(sealed, 1)
        self.assertGreater(deleted, 0)
        self.assertEqual(hashlib.sha256(year.read_bytes()).hexdigest(), digest)
        shard = self.data / "days" / "2026" / "12" / "13.jsonl.gz"
        self.assertTrue(shard.is_file())
        header = self.root / "chain" / "2026" / "12" / "13.json"
        self.assertTrue(header.is_file())
        self.assertEqual(verify_chain(self.root, self.data), [])
        keys = {(rec["date"], rec["ticker"], rec["user"]) for rec in iter_ledger_records(self.data)}
        self.assertIn(("2026-01-02", "AAPL", "old"), keys)
        self.assertIn(("2026-12-13", "AAPL", "alice"), keys)

    def test_second_seal_appends_a_part_and_keeps_the_first_shard(self) -> None:
        _report(self.root, "2026-12-14", "MSFT", "alice", 0.2)
        seal_inbox()
        first = self.data / "days" / "2026" / "12" / "14.jsonl.gz"
        first_bytes = first.read_bytes()
        _report(self.root, "2026-12-14", "MSFT", "bob", -0.3)
        seal_inbox()
        self.assertEqual(first.read_bytes(), first_bytes)
        part = self.data / "days" / "2026" / "12" / "14" / "p0002.jsonl.gz"
        self.assertTrue(part.is_file())
        self.assertTrue((self.root / "chain" / "2026" / "12" / "14" / "a0002.json").is_file())
        self.assertEqual(verify_chain(self.root, self.data), [])
        users = {rec["user"] for rec in iter_ledger_records(self.data)}
        self.assertEqual(users, {"alice", "bob"})

    def test_year_file_key_is_not_sealed_again(self) -> None:
        write_jsonl_records("NVDA", 2026, [{
            "date": "2026-12-15",
            "ticker": "NVDA",
            "user": "alice",
            "report_md": "frozen",
            "sources": [],
            "sentiment_score": 0.2,
            "frontmatter": {"sentiment_score": "0.2"},
        }], self.data)
        _report(self.root, "2026-12-15", "NVDA", "alice", 0.9)
        sealed, _deleted, _already = seal_inbox()
        self.assertEqual(sealed, 0)
        self.assertFalse((self.data / "days" / "2026" / "12" / "15.jsonl.gz").exists())
        scores = [rec["sentiment_score"] for rec in iter_ledger_records(self.data)]
        self.assertEqual(scores, [0.2])

    def test_year_file_duplicate_is_deleted_and_reported(self) -> None:
        write_jsonl_records("NVDA", 2026, [{
            "date": "2026-12-21",
            "ticker": "NVDA",
            "user": "alice",
            "report_md": "frozen copy",
            "sources": [],
            "sentiment_score": 0.2,
            "frontmatter": {"sentiment_score": "0.2"},
        }], self.data)
        year = self.data / "NVDA" / "2026.jsonl"
        digest = hashlib.sha256(year.read_bytes()).hexdigest()
        _report(self.root, "2026-12-21", "NVDA", "alice", 0.9)
        report = self.root / "data" / "2026-12-21" / "NVDA" / "report.alice.md"
        sources = self.root / "data" / "2026-12-21" / "NVDA" / "sources.alice.json"
        buf = io.StringIO()
        with redirect_stdout(buf):
            sealed, deleted, already = seal_inbox()
        self.assertEqual(sealed, 0)
        self.assertEqual(already, 1)
        self.assertGreaterEqual(deleted, 2)
        self.assertFalse(report.is_file())
        self.assertFalse(sources.is_file())
        self.assertFalse((self.data / "days" / "2026" / "12" / "21.jsonl.gz").exists())
        self.assertEqual(hashlib.sha256(year.read_bytes()).hexdigest(), digest)
        self.assertIn("Already in the ledger: 1 inbox report", buf.getvalue())
        scores = [rec["sentiment_score"] for rec in iter_ledger_records(self.data)]
        self.assertEqual(scores, [0.2])

    def test_shard_duplicate_is_deleted_and_the_shard_stays(self) -> None:
        _report(self.root, "2026-12-22", "MSFT", "alice", 0.2)
        seal_inbox()
        shard = self.data / "days" / "2026" / "12" / "22.jsonl.gz"
        first = shard.read_bytes()
        header = (self.root / "chain" / "2026" / "12" / "22.json").read_bytes()
        _report(self.root, "2026-12-22", "MSFT", "alice", 0.8)
        report = self.root / "data" / "2026-12-22" / "MSFT" / "report.alice.md"
        buf = io.StringIO()
        with redirect_stdout(buf):
            sealed, deleted, already = seal_inbox()
        self.assertEqual(sealed, 0)
        self.assertEqual(already, 1)
        self.assertGreaterEqual(deleted, 2)
        self.assertFalse(report.is_file())
        self.assertEqual(shard.read_bytes(), first)
        self.assertEqual((self.root / "chain" / "2026" / "12" / "22.json").read_bytes(), header)
        self.assertFalse((self.data / "days" / "2026" / "12" / "22" / "p0002.jsonl.gz").exists())
        self.assertIn("Already in the ledger: 1 inbox report", buf.getvalue())
        self.assertEqual(verify_chain(self.root, self.data), [])

    def test_failed_shard_write_keeps_the_inbox_file(self) -> None:
        _report(self.root, "2026-12-20", "IBM", "dave", -0.4)
        report = self.root / "data" / "2026-12-20" / "IBM" / "report.dave.md"
        sources = self.root / "data" / "2026-12-20" / "IBM" / "sources.dave.json"
        with patch.object(compact_inbox, "write_shard", side_effect=RuntimeError("shard write failed")):
            with self.assertRaises(RuntimeError):
                seal_inbox()
        self.assertTrue(report.is_file())
        self.assertTrue(sources.is_file())
        self.assertFalse((self.data / "days" / "2026" / "12" / "20.jsonl.gz").exists())
        self.assertFalse((self.root / "chain").exists())

    def test_new_report_is_removed_only_after_the_shard_write(self) -> None:
        _report(self.root, "2026-12-19", "IBM", "carol", 0.5)
        report = self.root / "data" / "2026-12-19" / "IBM" / "report.carol.md"
        real = compact_inbox.write_shard
        seen: dict[str, bool] = {}

        def wrapped(path, records):
            seen["present_during_write"] = report.is_file()
            real(path, records)

        buf = io.StringIO()
        with patch.object(compact_inbox, "write_shard", wrapped):
            with redirect_stdout(buf):
                sealed, deleted, already = seal_inbox()
        self.assertEqual((sealed, already), (1, 0))
        self.assertGreaterEqual(deleted, 2)
        self.assertTrue(seen["present_during_write"])
        self.assertFalse(report.is_file())
        self.assertIn("Already in the ledger: 0 inbox reports", buf.getvalue())
        self.assertIn("Sealed 1 new report", buf.getvalue())
        users = {rec["user"] for rec in iter_ledger_records(self.data)}
        self.assertEqual(users, {"carol"})
        self.assertEqual(verify_chain(self.root, self.data), [])

    def test_shard_write_refuses_to_overwrite(self) -> None:
        path = next_shard_path("2026-12-16", self.data)
        write_shard(path, [{"date": "2026-12-16", "ticker": "IBM", "user": "a", "report_md": "x"}])
        with self.assertRaises(FileExistsError):
            write_shard(path, [{"date": "2026-12-16", "ticker": "IBM", "user": "b", "report_md": "y"}])

    def test_month_checkpoint_is_written_once(self) -> None:
        _report(self.root, "2026-12-18", "IBM", "alice", 0.2)
        seal_inbox()
        shard = self.data / "days" / "2026" / "12" / "18.jsonl.gz"
        rel = f"data/days/2026/12/18.jsonl.gz"
        digest = hashlib.sha256(shard.read_bytes()).hexdigest()
        first = write_month_checkpoint(
            "2026-12",
            archive_tag="data-2026.12",
            archive_name="month-shards-2026-12.reports.parquet",
            archive_sha256="a" * 64,
            archive_bytes=10,
            shard_rels=[rel],
            shard_hashes={rel: digest},
            count=1,
            repo=self.root,
        )
        self.assertIsNotNone(first)
        second = write_month_checkpoint(
            "2026-12",
            archive_tag="data-2026.12",
            archive_name="other.parquet",
            archive_sha256="b" * 64,
            archive_bytes=11,
            shard_rels=[rel],
            shard_hashes={rel: digest},
            count=1,
            repo=self.root,
        )
        self.assertIsNone(second)
        self.assertEqual(verify_chain(self.root, self.data), [])

    def test_tampered_header_fails_verification(self) -> None:
        _report(self.root, "2026-12-17", "IBM", "alice", 0.1)
        seal_inbox()
        header = self.root / "chain" / "2026" / "12" / "17.json"
        header.write_text(header.read_text(encoding="utf-8").replace("0.1", "0.9"), encoding="utf-8")
        errors = verify_chain(self.root, self.data)
        self.assertTrue(errors)


class ChainMathTests(unittest.TestCase):
    def test_merkle_is_stable(self) -> None:
        records = [
            {"date": "2026-12-01", "ticker": "A", "user": "z", "sentiment_score": 0.5, "report_md": "a", "sources": []},
            {"date": "2026-12-01", "ticker": "A", "user": "a", "sentiment_score": -0.25, "report_md": "b", "sources": [{"url": "https://e.com"}]},
        ]
        one = merkle_root(canonical_report_hash(rec) for rec in records)
        two = merkle_root(canonical_report_hash(rec) for rec in reversed(records))
        self.assertEqual(one, two)
        self.assertEqual(len(one), 64)


class CleanupTests(unittest.TestCase):
    def test_keeps_young_unmerged_and_open_prs(self) -> None:
        self.assertFalse(should_delete(BranchInfo("bot/compact-1", 1, False, 0)))
        self.assertFalse(should_delete(BranchInfo("bot/compact-2", 30, True, 1)))
        self.assertFalse(should_delete(BranchInfo("report/x", 30, True, 0)))

    def test_deletes_merged_or_stale_without_an_open_pr(self) -> None:
        self.assertTrue(should_delete(BranchInfo("bot/compact-3", 1, True, 0)))
        self.assertTrue(should_delete(BranchInfo("bot/compact-4", 8, False, 0)))


class PullRequestPathspecTests(unittest.TestCase):
    def test_missing_chain_directory_blocks_staging_deletions(self) -> None:
        """create-pull-request runs `git add -- data/ chain/` and ignores failure.

        When chain/ does not exist, git aborts the whole add and the inbox
        deletions stay unstaged. An empty chain directory lets the same
        command stage those deletions. An untracked scratch log does not.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    ["git", *args],
                    cwd=root,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            git("init")
            git("config", "user.email", "t@example.com")
            git("config", "user.name", "t")
            folder = root / "data" / "2026-12-09" / "AAA"
            folder.mkdir(parents=True)
            report = folder / "report.user.md"
            report.write_text("report\n", encoding="utf-8")
            git("add", "data")
            git("commit", "-m", "init")
            report.unlink()
            (root / "compact.log").write_text("scratch\n", encoding="utf-8")

            failed = subprocess.run(
                ["git", "add", "--", "data/", "chain/"],
                cwd=root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("pathspec", failed.stderr)
            self.assertEqual(git("diff", "--cached", "--name-only").stdout.strip(), "")

            (root / "chain").mkdir()
            git("add", "--", "data/", "chain/")
            staged = git("diff", "--cached", "--name-only").stdout
            self.assertIn("data/2026-12-09/AAA/report.user.md", staged)
            self.assertNotIn("compact.log", staged)
            git("commit", "-m", "drop duplicate inbox")
            status = git("status", "--porcelain").stdout
            self.assertNotIn("report.user.md", status)
            self.assertIn("compact.log", status)


class PackSimTests(unittest.TestCase):
    def test_shard_days_stay_under_the_rewrite_path(self) -> None:
        result = simulate(days=2, files=4, file_bytes=8_000, records=6, body=10)
        shard_max = max(row["pack_bytes"] for row in result["shards"])
        rewrite_max = max(row["pack_bytes"] for row in result["rewrite_no_delta"])
        self.assertLess(shard_max, rewrite_max)
        self.assertLess(shard_max, 10 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
