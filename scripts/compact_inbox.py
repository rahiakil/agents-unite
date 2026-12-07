#!/usr/bin/env python3
"""Compact inbox reports into yearly JSONL files.

This script is run periodically (by CI or manually) to merge new reports from
the inbox (data/DATE/TICKER/) into the compacted yearly files (data/TICKER/YEAR.jsonl).

The compaction is idempotent: re-running it on the same inbox reports will not
create duplicates.

After successfully compacting a report, its inbox files are deleted.

Usage:
  python3 scripts/compact_inbox.py               # Compact all inbox reports
  python3 scripts/compact_inbox.py --dry-run     # Show what would be done
  python3 scripts/compact_inbox.py --date 2024-11-15  # Compact specific date only
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from ledger_format import (  # noqa: E402
    DATA_DIR,
    DATE_RE,
    merge_records_idempotent,
    parse_frontmatter,
    read_jsonl_records,
    write_jsonl_records,
)


def git_file_commit(rel_path: str) -> str:
    """Get the most recent commit that touched a file."""
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%H", "--", rel_path],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return result.stdout.strip()
    except (subprocess.SubprocessError, subprocess.TimeoutExpired):
        return ""


def git_pr_number_for_commit(commit: str) -> str | None:
    """Try to extract PR number from commit message."""
    if not commit:
        return None
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%s", commit],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        subject = result.stdout.strip()
        import re
        match = re.search(r"#(\d+)", subject)
        return match.group(1) if match else None
    except (subprocess.SubprocessError, subprocess.TimeoutExpired):
        return None


def find_inbox_reports(target_date: str | None = None) -> list[tuple[Path, Path, str, str, str]]:
    """Find all reports in the inbox.
    
    Returns: [(report_path, sources_path, date, ticker, user)]
    """
    found = []
    
    if not DATA_DIR.is_dir():
        return found
    
    for date_dir in sorted(DATA_DIR.iterdir()):
        if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
            continue
        
        date = date_dir.name
        if target_date and date != target_date:
            continue
        
        for ticker_dir in sorted(date_dir.iterdir()):
            if not ticker_dir.is_dir():
                continue
            ticker = ticker_dir.name
            
            for report_path in sorted(ticker_dir.glob("report.*.md")):
                user = report_path.name[len("report."):-len(".md")]
                sources_path = ticker_dir / f"sources.{user}.json"
                
                found.append((
                    report_path,
                    sources_path if sources_path.is_file() else None,
                    date,
                    ticker,
                    user,
                ))
    
    return found


def build_record(
    report_path: Path,
    sources_path: Path | None,
    date: str,
    ticker: str,
    user: str,
) -> dict:
    """Build a compacted record from inbox files."""
    report_md = report_path.read_text(encoding="utf-8", errors="replace")
    fm = parse_frontmatter(report_md)
    
    sources = []
    sources_meta: dict = {}
    sources_raw = None
    if sources_path and sources_path.is_file():
        raw = sources_path.read_text(encoding="utf-8", errors="replace")
        try:
            sources_data = json.loads(raw)
            if isinstance(sources_data, dict):
                sources = sources_data.get("sources", []) or []
                # Keep every other field (market_data, news_stats, llm_tokens,
                # collected_at, ...) so deleting the inbox loses nothing.
                sources_meta = {k: v for k, v in sources_data.items() if k != "sources"}
            else:
                sources_raw = raw
        except json.JSONDecodeError:
            sources_raw = raw
    
    rel_path = report_path.relative_to(REPO_ROOT).as_posix()
    commit = git_file_commit(rel_path)
    pr_number = git_pr_number_for_commit(commit) if commit else None
    
    record = {
        "date": date,
        "ticker": ticker,
        "user": user,
        "report_md": report_md,
        "sources": sources,
        "sources_meta": sources_meta,
        "sentiment_score": float(fm.get("sentiment_score", 0.0)) if fm.get("sentiment_score") else None,
        "frontmatter": fm,
        "commit": commit or "",
        "inbox_path": rel_path,
        "compacted_at": datetime.now(timezone.utc).isoformat(),
    }
    
    if sources_raw is not None:
        record["sources_raw"] = sources_raw
    if pr_number:
        record["pr_number"] = pr_number
    
    return record


def compact_reports(
    inbox_reports: list[tuple[Path, Path, str, str, str]],
    dry_run: bool = False,
) -> tuple[int, int]:
    """Compact inbox reports into yearly JSONL files.
    
    Returns: (reports_compacted, files_deleted)
    """
    if not inbox_reports:
        return 0, 0
    
    # Group by ticker and year
    by_ticker_year: dict[tuple[str, int], list[dict]] = defaultdict(list)
    inbox_paths: list[tuple[Path, Path | None]] = []
    
    for report_path, sources_path, date, ticker, user in inbox_reports:
        year = int(date.split("-")[0])
        record = build_record(report_path, sources_path, date, ticker, user)
        by_ticker_year[(ticker, year)].append(record)
        inbox_paths.append((report_path, sources_path))
    
    if dry_run:
        print(f"DRY RUN: Would compact {len(inbox_reports)} reports into {len(by_ticker_year)} files")
        for (ticker, year), records in sorted(by_ticker_year.items()):
            print(f"  {ticker}/{year}.jsonl: +{len(records)} records")
        return len(inbox_reports), 0
    
    # Merge new records into existing files
    compacted_count = 0
    for (ticker, year), new_records in sorted(by_ticker_year.items()):
        existing = read_jsonl_records(ticker, year)
        merged = merge_records_idempotent(existing, new_records)
        write_jsonl_records(ticker, year, merged)
        compacted_count += len(new_records)
        print(f"  Compacted {ticker}/{year}.jsonl: {len(existing)} + {len(new_records)} = {len(merged)} records")
    
    # Delete inbox files
    files_deleted = 0
    empty_dirs = set()
    
    for report_path, sources_path in inbox_paths:
        # Delete report and sources
        report_path.unlink()
        files_deleted += 1
        if sources_path:
            sources_path.unlink()
            files_deleted += 1
        
        # Mark parent directories for cleanup
        ticker_dir = report_path.parent
        date_dir = ticker_dir.parent
        empty_dirs.add(ticker_dir)
        empty_dirs.add(date_dir)
    
    # Remove empty directories
    for d in sorted(empty_dirs, reverse=True):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            print(f"  Removed empty directory: {d.relative_to(REPO_ROOT)}")
    
    return compacted_count, files_deleted


def main() -> int:
    parser = argparse.ArgumentParser(description="Compact inbox reports into yearly JSONL files.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be done")
    parser.add_argument("--date", help="Compact only this date (YYYY-MM-DD)")
    args = parser.parse_args()
    
    print("Compacting inbox reports...")
    print()
    
    # Find inbox reports
    inbox_reports = find_inbox_reports(target_date=args.date)
    
    if not inbox_reports:
        print("No inbox reports to compact")
        return 0
    
    print(f"Found {len(inbox_reports)} inbox reports")
    print()
    
    # Compact
    compacted, deleted = compact_reports(inbox_reports, dry_run=args.dry_run)
    
    print()
    if args.dry_run:
        print(f"DRY RUN complete: would compact {compacted} reports")
    else:
        print(f"Compacted {compacted} reports, deleted {deleted} inbox files")
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
