#!/usr/bin/env python3
"""Migrate a checkout that still has only the per-day inbox tree.

The nightly job does not run this script. Year files already on main are
frozen. See docs/STORAGE.md.

Migrate the ledger from per-day layout to compacted yearly JSONL files.

This is a ONE-TIME migration script that:
1. Reads all existing data/DATE/TICKER/report.<user>.md + sources.<user>.json files
2. Groups them by ticker and year
3. Writes compacted data/TICKER/YEAR.jsonl files
4. Preserves git commit provenance for each record
5. Verifies record counts match before and after
6. Optionally deletes the old per-day structure after verification

Usage:
  python3 scripts/migrate_to_compacted.py --verify-only    # Check counts without writing
  python3 scripts/migrate_to_compacted.py --migrate        # Write new files, keep old
  python3 scripts/migrate_to_compacted.py --migrate --delete-old  # Migrate and delete old

The script is idempotent: re-running it will produce the same output.
"""

from __future__ import annotations

import argparse
import hashlib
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
    record_key,
    write_jsonl_records,
)


_SUBJECTS: dict[str, str] = {}


def build_commits_cache() -> dict[str, str]:
    """Build a cache of all file commits with a single git log call.

    Also caches each commit subject so PR numbers need no extra git calls
    (one subprocess per report would be about 500k calls).
    """
    cache: dict[str, str] = {}
    try:
        result = subprocess.run(
            ["git", "log", "--no-renames", "--format=C %H %s", "--name-only", "--", "data/"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=3600,
            check=True,
        )
        current_commit = ""
        for line in result.stdout.splitlines():
            if line.startswith("C "):
                parts = line[2:].strip().split(" ", 1)
                current_commit = parts[0]
                _SUBJECTS[current_commit] = parts[1] if len(parts) > 1 else ""
            elif line and line not in cache:
                cache[line] = current_commit
        print(f"  Built commits cache with {len(cache)} entries", file=sys.stderr)
    except (subprocess.SubprocessError, subprocess.TimeoutExpired) as e:
        print(f"  Warning: Could not build commits cache: {e}", file=sys.stderr)
    return cache


def git_file_commit(rel_path: str, commits_cache: dict[str, str]) -> str:
    """Get the most recent commit that touched a file from cache."""
    return commits_cache.get(rel_path, "")


def git_pr_number_for_commit(commit: str) -> str | None:
    """Extract a PR number like "(#123)" from the cached commit subject."""
    if not commit:
        return None
    import re
    subject = _SUBJECTS.get(commit)
    if subject is None:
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
        except (subprocess.SubprocessError, subprocess.TimeoutExpired):
            subject = ""
        _SUBJECTS[commit] = subject
    match = re.search(r"#(\d+)", subject)
    return match.group(1) if match else None


PART_SUFFIX = ".jsonl.part"


def part_path(ticker: str, year: int) -> Path:
    return DATA_DIR / ticker / f"{year}{PART_SUFFIX}"


def _safe_score(fm: dict) -> float | None:
    raw = fm.get("sentiment_score")
    if not raw:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def collect_all_inbox_reports(write_parts: bool = False) -> dict[tuple[str, int], int]:
    """Collect all inbox reports grouped by (ticker, year).

    Streams records to data/TICKER/YEAR.jsonl.part files when write_parts is
    set, so the full ledger (several GB of text) is never held in memory.

    Returns: {(ticker, year): record count}
    """
    grouped: dict[tuple[str, int], int] = defaultdict(int)
    
    if not DATA_DIR.is_dir():
        return grouped
    started: set[tuple[str, int]] = set()
    
    # Build commits cache once upfront
    print("Building git commits cache...", file=sys.stderr)
    commits_cache = build_commits_cache()
    
    total = 0
    for date_dir in sorted(DATA_DIR.iterdir()):
        if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
            continue
        date = date_dir.name
        year = int(date.split("-")[0])
        
        for ticker_dir in sorted(date_dir.iterdir()):
            if not ticker_dir.is_dir():
                continue
            ticker = ticker_dir.name
            
            # report.<user>.md plus a few legacy report.md files (no user
            # suffix, early 2026-06-05 data). Legacy ones get user "legacy" so
            # delete_old does not drop them.
            for report_path in sorted(ticker_dir.glob("report*.md")):
                if report_path.name == "report.md":
                    user = "legacy"
                    sources_path = ticker_dir / "sources.json"
                elif report_path.name.startswith("report."):
                    user = report_path.name[len("report."):-len(".md")]
                    sources_path = ticker_dir / f"sources.{user}.json"
                else:
                    continue
                
                # Read report
                report_md = report_path.read_text(encoding="utf-8", errors="replace")
                fm = parse_frontmatter(report_md)
                
                # Read sources
                sources = []
                sources_meta: dict = {}
                sources_raw = None
                if sources_path.is_file():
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
                
                # Get git provenance
                rel_path = report_path.relative_to(REPO_ROOT).as_posix()
                commit = git_file_commit(rel_path, commits_cache)
                pr_number = git_pr_number_for_commit(commit) if commit else None
                
                # Build record
                record = {
                    "date": date,
                    "ticker": ticker,
                    "user": user,
                    "report_md": report_md,
                    "sources": sources,
                    "sources_meta": sources_meta,
                    "sentiment_score": _safe_score(fm),
                    "frontmatter": fm,
                    "commit": commit or "",
                    "inbox_path": rel_path,
                    "compacted_at": datetime.now(timezone.utc).isoformat(),
                }
                
                if sources_raw is not None:
                    record["sources_raw"] = sources_raw
                if pr_number:
                    record["pr_number"] = pr_number
                
                if write_parts:
                    key = (ticker, year)
                    pp = part_path(ticker, year)
                    if key not in started:
                        pp.parent.mkdir(parents=True, exist_ok=True)
                        mode = "w"
                        started.add(key)
                    else:
                        mode = "a"
                    with pp.open(mode, encoding="utf-8") as fh:
                        fh.write(json.dumps(record, separators=(",", ":"), ensure_ascii=False) + "\n")
                grouped[(ticker, year)] += 1
                total += 1
                
                if total % 10000 == 0:
                    print(f"  Processed {total} reports...", file=sys.stderr)
    
    print(f"Collected {total} reports from inbox", file=sys.stderr)
    return grouped


def write_compacted_files(grouped: dict[tuple[str, int], int]) -> int:
    """Turn each .jsonl.part file into a sorted, deduplicated YEAR.jsonl.

    Records already in an existing YEAR.jsonl are kept (merge, inbox wins on
    the same date/ticker/user). Returns the number of records written.
    """
    total_written = 0
    
    for (ticker, year) in sorted(grouped):
        pp = part_path(ticker, year)
        new_records: list[dict] = []
        with pp.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    new_records.append(json.loads(line))
        existing = read_jsonl_records(ticker, year)
        unique_records = merge_records_idempotent(existing, new_records)
        write_jsonl_records(ticker, year, unique_records)
        pp.unlink()
        total_written += len(unique_records)
        
        print(f"  Wrote {ticker}/{year}.jsonl ({len(unique_records)} records)", file=sys.stderr)
    
    return total_written


def count_jsonl_records() -> int:
    """Count all records in compacted JSONL files."""
    count = 0
    if not DATA_DIR.is_dir():
        return count
    
    for ticker_dir in DATA_DIR.iterdir():
        if not ticker_dir.is_dir() or ticker_dir.name.startswith("_"):
            continue
        for jsonl_path in ticker_dir.glob("*.jsonl"):
            if not jsonl_path.stem.isdigit():
                continue
            with jsonl_path.open("r", encoding="utf-8") as f:
                count += sum(1 for line in f if line.strip())
    
    return count


def delete_old_structure() -> tuple[int, int]:
    """Delete the old per-day directory structure.
    
    Returns: (dirs_deleted, files_deleted)
    """
    dirs_deleted = 0
    files_deleted = 0
    
    if not DATA_DIR.is_dir():
        return dirs_deleted, files_deleted
    
    for date_dir in sorted(DATA_DIR.iterdir()):
        if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
            continue
        
        # Count files in this date directory
        files_in_dir = sum(1 for _ in date_dir.rglob("*") if _.is_file())
        dirs_in_dir = sum(1 for _ in date_dir.rglob("*") if _.is_dir())
        
        # Delete the entire date directory
        shutil.rmtree(date_dir)
        dirs_deleted += dirs_in_dir + 1
        files_deleted += files_in_dir
        
        if dirs_deleted % 100 == 0:
            print(f"  Deleted {dirs_deleted} directories, {files_deleted} files...", file=sys.stderr)
    
    return dirs_deleted, files_deleted


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Migrate ledger from per-day to compacted yearly JSONL format."
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Only count and verify, don't write files",
    )
    parser.add_argument(
        "--migrate",
        action="store_true",
        help="Write compacted files (keeps old structure)",
    )
    parser.add_argument(
        "--delete-old",
        action="store_true",
        help="Delete old per-day structure after migration (requires --migrate)",
    )
    args = parser.parse_args()
    
    if args.delete_old and not args.migrate:
        print("Error: --delete-old requires --migrate", file=sys.stderr)
        return 1
    
    if not args.verify_only and not args.migrate:
        print("Error: specify --verify-only or --migrate", file=sys.stderr)
        return 1
    
    print("=" * 60)
    print("Ledger Migration: Per-Day → Compacted Yearly JSONL")
    print("=" * 60)
    print()
    
    # Step 1: Collect all inbox reports
    print("Step 1: Collecting all reports from per-day structure...")
    grouped = collect_all_inbox_reports(write_parts=args.migrate)
    inbox_count = sum(grouped.values())
    existing_count = count_jsonl_records()
    
    print()
    print(f"Found {inbox_count} reports across {len(grouped)} ticker/year combinations")
    print()
    
    if args.verify_only:
        print("Verification complete (no files written)")
        return 0
    
    # Step 2: Write compacted files
    if args.migrate:
        print("Step 2: Writing compacted JSONL files...")
        written_count = write_compacted_files(grouped)
        print()
        print(f"Wrote {written_count} records to compacted files")
        print()
        
        # Step 3: Verify counts match
        print("Step 3: Verifying record counts...")
        jsonl_count = count_jsonl_records()
        expected = inbox_count + existing_count
        if existing_count:
            print(f"  {existing_count} records were already compacted before this run")
        
        if jsonl_count == expected or (existing_count and inbox_count <= jsonl_count <= expected):
            print(f"✓ Verification passed: {jsonl_count} records in both formats")
            print()
        else:
            print(f"✗ Count mismatch: inbox={inbox_count}, existing={existing_count}, jsonl={jsonl_count}", file=sys.stderr)
            print("Migration verification FAILED", file=sys.stderr)
            return 1
        
        # Step 4: Delete old structure if requested
        if args.delete_old:
            print("Step 4: Deleting old per-day structure...")
            print("WARNING: This is irreversible (unless you have uncommitted git state)")
            print("Proceeding in 3 seconds...")
            import time
            time.sleep(3)
            
            dirs_deleted, files_deleted = delete_old_structure()
            print()
            print(f"Deleted {dirs_deleted} directories and {files_deleted} files")
            print()
        
        # Final summary
        print("=" * 60)
        print("Migration Summary")
        print("=" * 60)
        print(f"Reports migrated:       {written_count}")
        print(f"Ticker/year files:      {len(grouped)}")
        
        if args.delete_old:
            print(f"Old dirs deleted:       {dirs_deleted}")
            print(f"Old files deleted:      {files_deleted}")
            
            # Estimate disk space saved
            new_file_count = len(grouped)
            old_file_count = inbox_count * 2  # report + sources
            print()
            print(f"File count: {old_file_count:,} → {new_file_count:,} ({100 * (old_file_count - new_file_count) / old_file_count:.1f}% reduction)")
        
        print()
        print("Migration complete! ✓")
        return 0
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
