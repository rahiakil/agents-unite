#!/usr/bin/env python3
"""Seal inbox reports into immutable daily shards.

The nightly job used to rewrite every data/TICKER/YEAR.jsonl file. Those
year files stay frozen. This script writes one new gzip per calendar day
(or a numbered part, when that day already has a shard) and a chain header.
It never opens an existing shard or year file for writing.

Usage:
  python3 scripts/compact_inbox.py
  python3 scripts/compact_inbox.py --dry-run
  python3 scripts/compact_inbox.py --date 2026-12-13
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import ledger_format  # noqa: E402
from chain import seal_unlisted  # noqa: E402
from ledger_format import (  # noqa: E402
    DATE_RE,
    load_inbox_record,
    next_shard_path,
    read_jsonl_records,
    record_key,
    repo_relative,
    shard_paths_for_day,
    write_shard,
    _read_jsonl_lines,
)

_COMMITS: dict[str, str] = {}
_SUBJECTS: dict[str, str] = {}


def build_inbox_commit_cache() -> None:
    """One git log call for every inbox path (added or modified), newest first.

    A per-file `git log -1 -- path` walks history each time, which is far too
    slow for thousands of inbox files. Deletions are skipped on purpose: the
    migration commit deleted about 1.1M paths and would flood the output.
    """
    root = ledger_format.REPO_ROOT
    try:
        result = subprocess.run(
            ["git", "log", "--no-renames", "--diff-filter=AM", "--format=C %H %s", "--name-only",
             "--", ":(glob)data/[0-9][0-9][0-9][0-9]-*/**"],
            cwd=root, capture_output=True, text=True, timeout=3600, check=True,
        )
    except (subprocess.SubprocessError, subprocess.TimeoutExpired) as exc:
        print(f"  Warning: could not build commit cache: {exc}", file=sys.stderr)
        return
    current = ""
    for line in result.stdout.splitlines():
        if line.startswith("C "):
            parts = line[2:].strip().split(" ", 1)
            current = parts[0]
            _SUBJECTS[current] = parts[1] if len(parts) > 1 else ""
        elif line and line not in _COMMITS:
            _COMMITS[line] = current
    print(f"  Built commit cache with {len(_COMMITS)} paths", file=sys.stderr)


def git_file_commit(rel_path: str) -> str:
    return _COMMITS.get(rel_path, "")


def git_pr_number_for_commit(commit: str) -> str | None:
    import re
    match = re.search(r"#(\d+)", _SUBJECTS.get(commit, ""))
    return match.group(1) if match else None


def find_inbox_reports(target_date: str | None = None) -> list[tuple[Path, str, str, str]]:
    """Return (report_path, date, ticker, user) for inbox reports."""
    data_dir = ledger_format.DATA_DIR
    found = []
    if not data_dir.is_dir():
        return found
    for date_dir in sorted(data_dir.iterdir()):
        if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
            continue
        date = date_dir.name
        if target_date and date != target_date:
            continue
        for report_path in sorted(date_dir.glob("*/report*.md")):
            rec = load_inbox_record(report_path, data_dir)
            if rec is None:
                continue
            found.append((report_path, rec["date"], rec["ticker"], rec["user"]))
    return found


def _year_fingerprints(tickers: set[str], dates: set[str]) -> dict[Path, tuple[int, int]]:
    data_dir = ledger_format.DATA_DIR
    years = {date[:4] for date in dates if len(date) >= 4 and date[:4].isdigit()}
    fingerprints: dict[Path, tuple[int, int]] = {}
    for ticker in tickers:
        for year in years:
            path = data_dir / ticker / f"{year}.jsonl"
            if path.is_file():
                stat = path.stat()
                fingerprints[path] = (stat.st_mtime_ns, stat.st_size)
    return fingerprints


def _assert_year_files_frozen(before: dict[Path, tuple[int, int]]) -> None:
    for path, fingerprint in before.items():
        if not path.is_file():
            raise RuntimeError(f"frozen year file disappeared: {path}")
        stat = path.stat()
        if (stat.st_mtime_ns, stat.st_size) != fingerprint:
            raise RuntimeError(f"frozen year file was rewritten: {path}")


def _sealed_keys(tickers: set[str], dates: set[str]) -> set[tuple]:
    """Keys already stored in frozen year files or daily shards."""
    data_dir = ledger_format.DATA_DIR
    keys: set[tuple] = set()
    years = {int(date[:4]) for date in dates if date[:4].isdigit()}
    for ticker in sorted(tickers):
        for year in sorted(years):
            for rec in read_jsonl_records(ticker, year, data_dir):
                if rec.get("date") in dates:
                    keys.add(record_key(rec))
    wanted = dates
    for path in shard_paths_covering(wanted):
        for rec in _read_jsonl_lines(path):
            if rec.get("ticker") in tickers and rec.get("date") in dates:
                keys.add(record_key(rec))
    return keys


def shard_paths_covering(dates: set[str]) -> list[Path]:
    data_dir = ledger_format.DATA_DIR
    paths: list[Path] = []
    for day in sorted(dates):
        paths.extend(shard_paths_for_day(day, data_dir))
    return paths


def _decorate(report_path: Path) -> dict | None:
    data_dir = ledger_format.DATA_DIR
    rec = load_inbox_record(report_path, data_dir)
    if rec is None:
        return None
    rel = rec["inbox_path"]
    commit = git_file_commit(rel)
    rec["commit"] = commit or ""
    rec["compacted_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pr_number = git_pr_number_for_commit(commit) if commit else None
    if pr_number:
        rec["pr_number"] = pr_number
    return rec


def _remove_inbox(paths: list[Path]) -> int:
    root = ledger_format.REPO_ROOT
    deleted = 0
    empty_dirs: set[Path] = set()
    for report_path in paths:
        if report_path.is_file():
            report_path.unlink()
            deleted += 1
        user = report_path.name[len("report."):-len(".md")] if report_path.name.startswith("report.") else ""
        for name in (f"sources.{user}.json", "sources.json"):
            sources = report_path.parent / name
            if sources.is_file():
                sources.unlink()
                deleted += 1
                break
        empty_dirs.add(report_path.parent)
        empty_dirs.add(report_path.parent.parent)
    for directory in sorted(empty_dirs, reverse=True):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
            try:
                print(f"  Removed empty directory: {directory.relative_to(root)}")
            except ValueError:
                print(f"  Removed empty directory: {directory}")
    return deleted


def seal_inbox(target_date: str | None = None, dry_run: bool = False) -> tuple[int, int]:
    """Seal inbox reports. Returns (records_sealed, files_deleted)."""
    inbox = find_inbox_reports(target_date)
    if not inbox:
        if not dry_run:
            written = seal_unlisted(ledger_format.REPO_ROOT, ledger_format.DATA_DIR)
            for path in written:
                print(f"  Sealed header for existing shard: {path.relative_to(ledger_format.REPO_ROOT)}")
        return 0, 0

    tickers = {ticker for _path, _date, ticker, _user in inbox}
    dates = {date for _path, date, _ticker, _user in inbox}
    year_files = _year_fingerprints(tickers, dates)
    sealed = _sealed_keys(tickers, dates)

    fresh: dict[str, dict[tuple, dict]] = defaultdict(dict)
    drop_paths: list[Path] = []
    for report_path, date, ticker, user in inbox:
        rec = _decorate(report_path)
        if rec is None:
            continue
        key = record_key(rec)
        drop_paths.append(report_path)
        if key in sealed:
            continue
        fresh[date][key] = rec

    new_count = sum(len(group) for group in fresh.values())
    if dry_run:
        print(f"DRY RUN: would seal {new_count} new reports and drop {len(drop_paths)} inbox files")
        for date in sorted(fresh):
            path = next_shard_path(date, ledger_format.DATA_DIR)
            print(f"  {repo_relative(path, ledger_format.DATA_DIR)}: +{len(fresh[date])} records")
        print("  Year files were not modified.")
        return new_count, 0

    for date in sorted(fresh):
        records = list(fresh[date].values())
        if not records:
            continue
        path = next_shard_path(date, ledger_format.DATA_DIR)
        write_shard(path, records)
        print(f"  Wrote {repo_relative(path, ledger_format.DATA_DIR)} ({len(records)} records)")

    headers = seal_unlisted(ledger_format.REPO_ROOT, ledger_format.DATA_DIR)
    for path in headers:
        print(f"  Wrote {path.relative_to(ledger_format.REPO_ROOT)}")

    deleted = _remove_inbox(drop_paths)
    _assert_year_files_frozen(year_files)
    print("  Year files were not modified.")
    return new_count, deleted


def main() -> int:
    parser = argparse.ArgumentParser(description="Seal inbox reports into immutable daily shards.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be written")
    parser.add_argument("--date", help="Seal only this date (YYYY-MM-DD)")
    args = parser.parse_args()

    print("Sealing inbox reports into daily shards...")
    print()
    inbox = find_inbox_reports(target_date=args.date)
    if inbox:
        print(f"Found {len(inbox)} inbox reports")
        print()
        build_inbox_commit_cache()
    else:
        print("No inbox reports to seal")

    sealed, deleted = seal_inbox(target_date=args.date, dry_run=args.dry_run)
    print()
    if args.dry_run:
        print(f"DRY RUN complete: would seal {sealed} reports")
    elif sealed or deleted:
        print(f"Sealed {sealed} reports, deleted {deleted} inbox files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
