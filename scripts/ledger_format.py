#!/usr/bin/env python3
"""Ledger format utilities for reading and writing compacted yearly JSONL files.

New layout: data/TICKER/YEAR.jsonl
Inbox layout (for new PRs): data/DATE/TICKER/report.<user>.md + sources.<user>.json

Each JSONL record contains:
  - date: YYYY-MM-DD
  - ticker: stock symbol
  - user: contributor github username or persona
  - report_md: the full report markdown text
  - sources: array of source objects (from sources.json)
  - sentiment_score: float [-1.0, 1.0]
  - frontmatter: dict of all frontmatter fields
  - commit: git commit SHA that added this record
  - pr_number: PR number if available (optional)
  - compacted_at: ISO timestamp when this was compacted from inbox
  - inbox_path: original path in inbox (for provenance)

Records are sorted by date (ascending) then user (alphabetical) within each file.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_frontmatter(text: str) -> dict[str, str]:
    """Extract YAML frontmatter from markdown text."""
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    fm: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm


def extract_body(text: str) -> str:
    """Extract markdown body without frontmatter."""
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end >= 0:
        return text[end + 4:].lstrip("\n")
    return text


def read_jsonl_records(ticker: str, year: int) -> list[dict]:
    """Read all records for a ticker/year from the compacted JSONL file."""
    path = DATA_DIR / ticker / f"{year}.jsonl"
    if not path.is_file():
        return []
    records = []
    with path.open("r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"Warning: invalid JSON on line {line_num} of {path}: {e}", file=sys.stderr)
    return records


def write_jsonl_records(ticker: str, year: int, records: list[dict]) -> None:
    """Write records to a ticker/year JSONL file, sorted by date then user."""
    path = DATA_DIR / ticker / f"{year}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    
    # Sort records: by date ascending, then by user alphabetically
    sorted_records = sorted(records, key=lambda r: (r.get("date", ""), r.get("user", "")))
    
    with path.open("w", encoding="utf-8") as f:
        for rec in sorted_records:
            f.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")


def iter_all_reports() -> Iterator[tuple[str, str, str, str, dict]]:
    """Iterate over all reports in both inbox and compacted formats.
    
    Yields: (date, ticker, user, report_md, sources_dict)
    """
    # Read from compacted JSONL files
    if DATA_DIR.is_dir():
        for ticker_dir in sorted(DATA_DIR.iterdir()):
            if not ticker_dir.is_dir() or ticker_dir.name.startswith("_"):
                continue
            ticker = ticker_dir.name
            for jsonl_path in sorted(ticker_dir.glob("*.jsonl")):
                if not jsonl_path.stem.isdigit():
                    continue
                records = read_jsonl_records(ticker, int(jsonl_path.stem))
                for rec in records:
                    yield (
                        rec["date"],
                        rec["ticker"],
                        rec["user"],
                        rec["report_md"],
                        {**(rec.get("sources_meta") or {}), "ticker": rec["ticker"], "date": rec["date"], "sources": rec.get("sources", [])}
                    )
    
    # Read from inbox (per-day format)
    if DATA_DIR.is_dir():
        for date_dir in sorted(DATA_DIR.iterdir()):
            if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
                continue
            date = date_dir.name
            for ticker_dir in sorted(date_dir.iterdir()):
                if not ticker_dir.is_dir():
                    continue
                ticker = ticker_dir.name
                for report_path in sorted(ticker_dir.glob("report.*.md")):
                    user = report_path.name[len("report."):-len(".md")]
                    report_md = report_path.read_text(encoding="utf-8", errors="replace")
                    sources_path = ticker_dir / f"sources.{user}.json"
                    sources_dict = {}
                    if sources_path.is_file():
                        try:
                            sources_dict = json.loads(sources_path.read_text(encoding="utf-8"))
                        except json.JSONDecodeError:
                            sources_dict = {"ticker": ticker, "date": date, "sources": []}
                    yield (date, ticker, user, report_md, sources_dict)


def iter_report_texts(data_dir: Path | None = None) -> Iterator[tuple[str, str, str, str, str]]:
    """Yield (date, ticker, user, report_md, path) for every report in both layouts.

    Compacted records come from data/TICKER/YEAR.jsonl (path is the original
    inbox_path). Inbox reports come from data/DATE/TICKER/report*.md, including
    legacy report.md (user "legacy").
    """
    root = data_dir or DATA_DIR
    if not root.is_dir():
        return
    for ticker_dir in sorted(root.iterdir()):
        if not ticker_dir.is_dir() or ticker_dir.name.startswith("_") or DATE_RE.match(ticker_dir.name):
            continue
        for jsonl_path in sorted(ticker_dir.glob("*.jsonl")):
            if not jsonl_path.stem.isdigit():
                continue
            with jsonl_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    yield (
                        rec.get("date", ""),
                        rec.get("ticker", ticker_dir.name),
                        rec.get("user", ""),
                        rec.get("report_md", ""),
                        rec.get("inbox_path", jsonl_path.as_posix()),
                    )
    for date_dir in sorted(root.iterdir()):
        if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
            continue
        for report_path in sorted(date_dir.glob("*/report*.md")):
            name = report_path.name
            if name == "report.md":
                user = "legacy"
            elif name.startswith("report."):
                user = name[len("report."):-len(".md")]
            else:
                continue
            try:
                rel = report_path.relative_to(root.parent).as_posix()
            except ValueError:
                rel = report_path.as_posix()
            yield (
                date_dir.name,
                report_path.parent.name,
                user,
                report_path.read_text(encoding="utf-8", errors="replace"),
                rel,
            )


def find_inbox_reports() -> Iterator[tuple[Path, Path]]:
    """Find all reports in the inbox (per-day format).
    
    Yields: (report_path, sources_path) for each inbox report.
    """
    if not DATA_DIR.is_dir():
        return
    for date_dir in sorted(DATA_DIR.iterdir()):
        if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
            continue
        for ticker_dir in sorted(date_dir.iterdir()):
            if not ticker_dir.is_dir():
                continue
            for report_path in sorted(ticker_dir.glob("report.*.md")):
                user = report_path.name[len("report."):-len(".md")]
                sources_path = ticker_dir / f"sources.{user}.json"
                yield (report_path, sources_path if sources_path.is_file() else None)


def record_key(rec: dict) -> tuple:
    """Generate a unique key for deduplication: (date, ticker, user)."""
    return (rec.get("date", ""), rec.get("ticker", ""), rec.get("user", ""))


def merge_records_idempotent(existing: list[dict], new: list[dict]) -> list[dict]:
    """Merge new records into existing, deduplicating by (date, ticker, user).
    
    If a duplicate is found, the newer record (from new list) wins.
    Returns the merged and sorted list.
    """
    by_key: dict[tuple, dict] = {}
    
    # Add existing records
    for rec in existing:
        by_key[record_key(rec)] = rec
    
    # Add/overwrite with new records
    for rec in new:
        by_key[record_key(rec)] = rec
    
    # Return sorted list
    merged = list(by_key.values())
    merged.sort(key=lambda r: (r.get("date", ""), r.get("user", "")))
    return merged


if __name__ == "__main__":
    import sys
    
    # Simple test: count records in both formats
    print("Counting all reports...")
    count = 0
    for date, ticker, user, report_md, sources in iter_all_reports():
        count += 1
        if count <= 5:
            fm = parse_frontmatter(report_md)
            print(f"  {date} {ticker} {user}: score={fm.get('sentiment_score', 'N/A')}")
    print(f"Total reports found: {count}")
