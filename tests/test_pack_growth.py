"""Pack growth attribution and the operating vs per-day ledger budgets."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from measure_pack_growth import (  # noqa: E402
    AddedBlob,
    attribute_blobs,
    blob_disk_bytes,
    budget_failures,
    classify_path,
    ledger_by_day,
    operating_bytes,
    operating_prefix,
)


MB = 1024 * 1024


def _blob(
    disk: int,
    path: str,
    *,
    oid: str = "a" * 40,
    commit: str = "c" * 40,
    subject: str = "add",
) -> AddedBlob:
    bucket, day, kind = classify_path(path)
    return AddedBlob(oid, disk, path, commit, subject, bucket, day, kind)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


class ClassifyTests(unittest.TestCase):
    def test_ledger_paths_carry_the_calendar_day(self) -> None:
        self.assertEqual(classify_path("data/2026-12-15/AAPL/report.user.md"), ("ledger", "2026-12-15", "inbox"))
        self.assertEqual(classify_path("data/days/2026/12/15.jsonl.gz"), ("ledger", "2026-12-15", "shard"))
        self.assertEqual(classify_path("data/days/2026/12/14/p0002.jsonl.gz"), ("ledger", "2026-12-14", "shard"))
        self.assertEqual(classify_path("chain/2026/12/15.json"), ("ledger", "2026-12-15", "chain"))
        self.assertEqual(classify_path("chain/2021/12/31/a0001.json"), ("ledger", "2021-12-31", "chain"))

    def test_operating_paths_stay_off_the_ledger_budget(self) -> None:
        self.assertEqual(classify_path("data/_index/summary-2026-12-15.md")[0], "operating")
        self.assertEqual(classify_path("data/AAPL/2026.jsonl")[0], "operating")
        self.assertEqual(classify_path("docs/charts/latest.png")[0], "operating")
        self.assertEqual(classify_path("api/v1/accuracy.json")[0], "operating")
        self.assertEqual(classify_path("sim/metrics.db")[0], "operating")
        self.assertEqual(classify_path("chain/2026/12/checkpoint.json")[0], "operating")
        self.assertEqual(classify_path("README.md")[0], "operating")

    def test_operating_prefix_groups_year_files(self) -> None:
        self.assertEqual(operating_prefix("data/AAPL/2026.jsonl"), "data/TICKER/YEAR.jsonl")
        self.assertEqual(operating_prefix("data/_index/charts/cumulative.svg"), "data/_index")
        self.assertEqual(operating_prefix("docs/charts/latest.png"), "docs/charts")


class BudgetTests(unittest.TestCase):
    def test_catch_up_days_do_not_share_the_operating_cap(self) -> None:
        blobs = [
            _blob(10 * MB, f"data/{day}/AAPL/report.user.md", oid=f"{i:040x}")
            for i, day in enumerate(
                ["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2021-12-31"]
            )
        ]
        blobs.append(_blob(1 * MB, "README.md", oid="b" * 40))
        self.assertEqual(
            budget_failures(blobs, operating_limit=15 * MB, ledger_day_limit=13 * MB),
            [],
        )
        self.assertEqual(operating_bytes(blobs), 1 * MB)
        self.assertEqual(len(ledger_by_day(blobs)), 5)

    def test_year_file_rewrite_fails_the_operating_budget(self) -> None:
        blobs = [_blob(90 * MB, "data/AAPL/2026.jsonl")]
        self.assertEqual(
            budget_failures(blobs, operating_limit=15 * MB, ledger_day_limit=13 * MB),
            ["operating"],
        )

    def test_one_oversized_ledger_day_fails_on_its_own(self) -> None:
        blobs = [
            _blob(8 * MB, "data/2026-12-11/AAPL/report.user.md", oid="1" * 40),
            _blob(6 * MB, "data/days/2026/12/11.jsonl.gz", oid="2" * 40),
        ]
        self.assertEqual(
            budget_failures(blobs, operating_limit=15 * MB, ledger_day_limit=13 * MB),
            ["ledger:2026-12-11"],
        )

    def test_inbox_shard_and_chain_add_up_for_the_same_day(self) -> None:
        blobs = [
            _blob(100, "data/2026-12-14/AAPL/report.user.md", oid="1" * 40),
            _blob(40, "data/days/2026/12/14/p0002.jsonl.gz", oid="2" * 40),
            _blob(5, "chain/2026/12/14.json", oid="3" * 40),
        ]
        row = ledger_by_day(blobs)["2026-12-14"]
        self.assertEqual(row, {"inbox": 100, "shard": 40, "chain": 5, "total": 145})


class AttributeGitTests(unittest.TestCase):
    def _init(self, repo: Path) -> None:
        _git(repo, "init", "-q")
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "t")

    def test_attributes_inbox_and_readme_and_matches_disk_sum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._init(repo)
            (repo / "README.md").write_text("start\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-q", "-m", "init")
            base = _git(repo, "rev-parse", "HEAD").strip()

            inbox = repo / "data" / "2026-12-15" / "AAPL"
            inbox.mkdir(parents=True)
            (inbox / "report.user.md").write_text("report\n", encoding="utf-8")
            _git(repo, "add", "data")
            _git(repo, "commit", "-q", "-m", "sentiment: backfill 2026-12-15")

            (repo / "README.md").write_text("start\nmore\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-q", "-m", "docs: refresh")
            head = _git(repo, "rev-parse", "HEAD").strip()

            blobs, count = attribute_blobs(repo, base, head)
            disk, objects = blob_disk_bytes(repo, base, head)
            self.assertEqual(sum(blob.disk for blob in blobs), disk)
            self.assertEqual(count, objects)
            by_path = {blob.path: blob for blob in blobs}
            self.assertEqual(by_path["data/2026-12-15/AAPL/report.user.md"].bucket, "ledger")
            self.assertEqual(by_path["data/2026-12-15/AAPL/report.user.md"].day, "2026-12-15")
            self.assertEqual(by_path["README.md"].bucket, "operating")
            self.assertIn("backfill", by_path["data/2026-12-15/AAPL/report.user.md"].subject)
            self.assertEqual(
                budget_failures(blobs, operating_limit=15 * MB, ledger_day_limit=13 * MB),
                [],
            )

    def test_merge_blob_is_counted_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._init(repo)
            (repo / "README.md").write_text("start\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-q", "-m", "init")
            base = _git(repo, "rev-parse", "HEAD").strip()
            base_branch = _git(repo, "branch", "--show-current").strip()
            _git(repo, "checkout", "-q", "-b", "side")
            shard = repo / "data" / "days" / "2026" / "12"
            shard.mkdir(parents=True)
            (shard / "15.jsonl.gz").write_bytes(b"gzip-bytes")
            _git(repo, "add", "data")
            _git(repo, "commit", "-q", "-m", "data: seal inbox")
            _git(repo, "checkout", "-q", base_branch)
            (repo / "docs").mkdir()
            (repo / "docs" / "notes.md").write_text("note\n", encoding="utf-8")
            _git(repo, "add", "docs")
            _git(repo, "commit", "-q", "-m", "docs: note")
            _git(repo, "merge", "--no-ff", "-q", "-m", "merge side", "side")
            head = _git(repo, "rev-parse", "HEAD").strip()

            blobs, _count = attribute_blobs(repo, base, head)
            disk, _objects = blob_disk_bytes(repo, base, head)
            self.assertEqual(sum(blob.disk for blob in blobs), disk)
            paths = [blob.path for blob in blobs]
            self.assertEqual(paths.count("data/days/2026/12/15.jsonl.gz"), 1)
            shard_blob = next(blob for blob in blobs if blob.path.endswith("15.jsonl.gz"))
            self.assertEqual(shard_blob.kind, "shard")
            self.assertEqual(shard_blob.day, "2026-12-15")
            self.assertIn("docs/notes.md", paths)


if __name__ == "__main__":
    unittest.main()
