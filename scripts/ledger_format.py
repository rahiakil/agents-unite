#!/usr/bin/env python3
"""Read the sentiment ledger from frozen year files, daily shards, and the inbox.

Layouts:

  data/TICKER/YEAR.jsonl
      Frozen history. The nightly job does not rewrite these files.
  data/days/YYYY/MM/DD.jsonl.gz
      One immutable gzip of JSONL for the reports sealed on that calendar day.
      A later seal of the same day writes data/days/YYYY/MM/DD/pNNNN.jsonl.gz
      and leaves the earlier gzip in place.
  data/YYYY-MM-DD/TICKER/report.<user>.md + sources.<user>.json
      Inbox. Contributors still open report PRs in this shape. The nightly
      job seals the inbox into a shard and then deletes the inbox copies.

Each JSONL record uses the same fields the year files already use:

  date, ticker, user, report_md, sources, sources_meta, sentiment_score,
  frontmatter, commit, inbox_path, compacted_at
  pr_number and sources_raw when present

Readers should call iter_ledger_records(). The first copy of a
(date, ticker, user) key wins, in this order: year file, shard, inbox.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DAYS_NAME = "days"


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


def record_key(rec: dict) -> tuple:
    """Unique key for deduplication: (date, ticker, user)."""
    return (rec.get("date", ""), rec.get("ticker", ""), rec.get("user", ""))


def _is_ticker_dir(path: Path) -> bool:
    name = path.name
    if not path.is_dir():
        return False
    if name.startswith("_") or name == DAYS_NAME:
        return False
    if DATE_RE.match(name):
        return False
    return True


def _read_jsonl_lines(path: Path) -> Iterator[dict]:
    opener = gzip.open if path.name.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as handle:
        for line_num, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"Warning: invalid JSON on line {line_num} of {path}: {exc}", file=sys.stderr)
                continue
            if isinstance(rec, dict):
                yield rec


def read_jsonl_records(ticker: str, year: int, data_dir: Path | None = None) -> list[dict]:
    """Read all records for a ticker/year from the frozen JSONL file."""
    path = (data_dir or DATA_DIR) / ticker / f"{year}.jsonl"
    if not path.is_file():
        return []
    return list(_read_jsonl_lines(path))


def write_jsonl_records(ticker: str, year: int, records: list[dict], data_dir: Path | None = None) -> None:
    """Write a ticker/year JSONL file. The nightly seal does not call this.

    Year files on main are frozen. migrate_to_compacted.py and unit tests
    still use this helper for a checkout that has no year file yet.
    """
    root = data_dir or DATA_DIR
    path = root / ticker / f"{year}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    sorted_records = sorted(records, key=lambda r: (r.get("date", ""), r.get("user", "")))
    with path.open("w", encoding="utf-8") as handle:
        for rec in sorted_records:
            stored = {k: v for k, v in rec.items() if not str(k).startswith("_")}
            handle.write(json.dumps(stored, separators=(",", ":"), ensure_ascii=False) + "\n")


def days_root(data_dir: Path | None = None) -> Path:
    return (data_dir or DATA_DIR) / DAYS_NAME


def shard_paths_for_day(day: str, data_dir: Path | None = None) -> list[Path]:
    """Immutable shard files for one calendar day, primary first."""
    year, month, dd = day.split("-")
    root = days_root(data_dir) / year / month
    paths: list[Path] = []
    primary = root / f"{dd}.jsonl.gz"
    if primary.is_file():
        paths.append(primary)
    part_dir = root / dd
    if part_dir.is_dir():
        paths.extend(sorted(p for p in part_dir.glob("p*.jsonl.gz") if p.is_file()))
    return paths


def iter_shard_files(data_dir: Path | None = None) -> Iterator[Path]:
    root = days_root(data_dir)
    if not root.is_dir():
        return
    for year in sorted(p for p in root.iterdir() if p.is_dir()):
        for month in sorted(p for p in year.iterdir() if p.is_dir()):
            for child in sorted(month.iterdir()):
                if child.is_file() and child.name.endswith(".jsonl.gz"):
                    yield child
                elif child.is_dir():
                    for part in sorted(child.glob("p*.jsonl.gz")):
                        if part.is_file():
                            yield part


def list_shard_days(data_dir: Path | None = None) -> list[str]:
    days: set[str] = set()
    root = days_root(data_dir)
    if not root.is_dir():
        return []
    for year in sorted(p for p in root.iterdir() if p.is_dir() and p.name.isdigit()):
        for month in sorted(p for p in year.iterdir() if p.is_dir() and p.name.isdigit()):
            for child in month.iterdir():
                if child.is_file() and child.name.endswith(".jsonl.gz") and child.name[:2].isdigit():
                    days.add(f"{year.name}-{month.name}-{child.name[:2]}")
                elif child.is_dir() and len(child.name) == 2 and child.name.isdigit():
                    days.add(f"{year.name}-{month.name}-{child.name}")
    return sorted(days)


def next_shard_path(day: str, data_dir: Path | None = None) -> Path:
    """Path for a new shard. Never returns a path that already exists."""
    year, month, dd = day.split("-")
    root = days_root(data_dir) / year / month
    primary = root / f"{dd}.jsonl.gz"
    if not primary.exists():
        return primary
    part_dir = root / dd
    n = 2
    while (part_dir / f"p{n:04d}.jsonl.gz").exists():
        n += 1
    return part_dir / f"p{n:04d}.jsonl.gz"


def dumps_record(rec: dict) -> str:
    stored = {k: v for k, v in rec.items() if not str(k).startswith("_")}
    return json.dumps(stored, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def write_shard(path: Path, records: list[dict]) -> None:
    """Write one gzip shard. Raises if the path already exists."""
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(records, key=lambda r: (r.get("date", ""), r.get("ticker", ""), r.get("user", "")))
    raw = "".join(dumps_record(rec) + "\n" for rec in ordered).encode("utf-8")
    with path.open("wb") as handle:
        with gzip.GzipFile(filename="", mode="wb", fileobj=handle, mtime=0, compresslevel=9) as gz:
            gz.write(raw)


def iter_year_records(data_dir: Path | None = None) -> Iterator[dict]:
    root = data_dir or DATA_DIR
    if not root.is_dir():
        return
    for ticker_dir in sorted(p for p in root.iterdir() if _is_ticker_dir(p)):
        for jsonl_path in sorted(ticker_dir.glob("*.jsonl")):
            if not jsonl_path.stem.isdigit():
                continue
            for rec in _read_jsonl_lines(jsonl_path):
                stamped = dict(rec)
                stamped["_origin"] = "year"
                yield stamped


def iter_shard_records(data_dir: Path | None = None) -> Iterator[dict]:
    for path in iter_shard_files(data_dir):
        for rec in _read_jsonl_lines(path):
            stamped = dict(rec)
            stamped["_origin"] = "shard"
            stamped["_shard"] = path.as_posix()
            yield stamped


def iter_shard_records_for_day(day: str, data_dir: Path | None = None) -> Iterator[dict]:
    for path in shard_paths_for_day(day, data_dir):
        for rec in _read_jsonl_lines(path):
            if rec.get("date") not in (None, "", day) and rec.get("date") != day:
                continue
            stamped = dict(rec)
            stamped["_origin"] = "shard"
            stamped["_shard"] = path.as_posix()
            yield stamped


def _report_user(name: str) -> str | None:
    if name == "report.md":
        return "legacy"
    if name.startswith("report.") and name.endswith(".md"):
        return name[len("report."):-len(".md")]
    return None


def _sources_for_report(report_path: Path, user: str) -> tuple[list, dict, str | None]:
    names = []
    if user and user != "legacy":
        names.append(f"sources.{user}.json")
    names.append("sources.json")
    for name in names:
        path = report_path.parent / name
        if not path.is_file():
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return [], {}, raw
        if isinstance(payload, dict):
            sources = payload.get("sources", []) or []
            meta = {k: v for k, v in payload.items() if k != "sources"}
            return sources, meta, None
        return [], {}, raw
    return [], {}, None


def _sentiment(fm: dict[str, str]) -> float | None:
    raw = fm.get("sentiment_score")
    if raw in (None, ""):
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def load_inbox_record(report_path: Path, data_dir: Path | None = None) -> dict | None:
    """Build a ledger record from one inbox report. commit stays empty."""
    user = _report_user(report_path.name)
    if user is None:
        return None
    root = data_dir or DATA_DIR
    date = report_path.parent.parent.name
    ticker = report_path.parent.name
    if not DATE_RE.match(date):
        return None
    text = report_path.read_text(encoding="utf-8", errors="replace")
    fm = parse_frontmatter(text)
    sources, sources_meta, sources_raw = _sources_for_report(report_path, user)
    try:
        rel = report_path.relative_to(root.parent).as_posix()
    except ValueError:
        rel = report_path.as_posix()
    record = {
        "date": date,
        "ticker": ticker,
        "user": user,
        "report_md": text,
        "sources": sources,
        "sources_meta": sources_meta,
        "sentiment_score": _sentiment(fm),
        "frontmatter": fm,
        "commit": "",
        "inbox_path": rel,
    }
    if sources_raw is not None:
        record["sources_raw"] = sources_raw
    record["_origin"] = "inbox"
    return record


def iter_inbox_records(data_dir: Path | None = None) -> Iterator[dict]:
    root = data_dir or DATA_DIR
    if not root.is_dir():
        return
    for date_dir in sorted(p for p in root.iterdir() if p.is_dir() and DATE_RE.match(p.name)):
        for report_path in sorted(date_dir.glob("*/report*.md")):
            rec = load_inbox_record(report_path, root)
            if rec is not None:
                yield rec


def iter_ledger_records(data_dir: Path | None = None) -> Iterator[dict]:
    """Every report once: frozen year files, then shards, then the inbox."""
    seen: set[tuple] = set()
    for rec in iter_year_records(data_dir):
        key = record_key(rec)
        if key in seen:
            continue
        seen.add(key)
        yield rec
    for rec in iter_shard_records(data_dir):
        key = record_key(rec)
        if key in seen:
            continue
        seen.add(key)
        yield rec
    for rec in iter_inbox_records(data_dir):
        key = record_key(rec)
        if key in seen:
            continue
        seen.add(key)
        yield rec


def iter_records_on_date(
    day: str,
    data_dir: Path | None = None,
    origins: tuple[str, ...] = ("year", "shard", "inbox"),
) -> Iterator[dict]:
    """Reports for one calendar day, deduped in year, shard, inbox order."""
    root = data_dir or DATA_DIR
    seen: set[tuple] = set()
    if "year" in origins and len(day) >= 4 and day[:4].isdigit():
        year = day[:4]
        if root.is_dir():
            for ticker_dir in sorted(p for p in root.iterdir() if _is_ticker_dir(p)):
                path = ticker_dir / f"{year}.jsonl"
                if not path.is_file():
                    continue
                for rec in _read_jsonl_lines(path):
                    if rec.get("date") != day:
                        continue
                    key = record_key(rec)
                    if key in seen:
                        continue
                    seen.add(key)
                    stamped = dict(rec)
                    stamped["_origin"] = "year"
                    yield stamped
    if "shard" in origins:
        for rec in iter_shard_records_for_day(day, root):
            key = record_key(rec)
            if key in seen:
                continue
            seen.add(key)
            yield rec
    if "inbox" in origins:
        day_dir = root / day
        if day_dir.is_dir():
            for report_path in sorted(day_dir.glob("*/report*.md")):
                rec = load_inbox_record(report_path, root)
                if rec is None:
                    continue
                key = record_key(rec)
                if key in seen:
                    continue
                seen.add(key)
                yield rec


def iter_all_reports(data_dir: Path | None = None) -> Iterator[tuple[str, str, str, str, dict]]:
    """Yield (date, ticker, user, report_md, sources_dict) from every layout."""
    for rec in iter_ledger_records(data_dir):
        yield (
            rec.get("date", ""),
            rec.get("ticker", ""),
            rec.get("user", ""),
            rec.get("report_md", ""),
            {
                **(rec.get("sources_meta") or {}),
                "ticker": rec.get("ticker", ""),
                "date": rec.get("date", ""),
                "sources": rec.get("sources", []),
            },
        )


def iter_report_texts(data_dir: Path | None = None) -> Iterator[tuple[str, str, str, str, str]]:
    """Yield (date, ticker, user, report_md, path) for every report.

    Path is the original inbox_path when the record has one.
    """
    for rec in iter_ledger_records(data_dir):
        yield (
            rec.get("date", ""),
            rec.get("ticker", ""),
            rec.get("user", ""),
            rec.get("report_md", ""),
            rec.get("inbox_path") or rec.get("_shard") or "",
        )


def find_inbox_reports(data_dir: Path | None = None) -> Iterator[tuple[Path, Path | None]]:
    """Yield (report_path, sources_path) for each inbox report."""
    root = data_dir or DATA_DIR
    if not root.is_dir():
        return
    for date_dir in sorted(p for p in root.iterdir() if p.is_dir() and DATE_RE.match(p.name)):
        for report_path in sorted(date_dir.glob("*/report*.md")):
            user = _report_user(report_path.name)
            if user is None:
                continue
            sources_path = None
            if user != "legacy":
                candidate = report_path.parent / f"sources.{user}.json"
                if candidate.is_file():
                    sources_path = candidate
            if sources_path is None:
                candidate = report_path.parent / "sources.json"
                if candidate.is_file():
                    sources_path = candidate
            yield report_path, sources_path


def merge_records_idempotent(existing: list[dict], new: list[dict]) -> list[dict]:
    """Merge records, deduped by (date, ticker, user). The new list wins ties."""
    by_key: dict[tuple, dict] = {}
    for rec in existing:
        by_key[record_key(rec)] = rec
    for rec in new:
        by_key[record_key(rec)] = rec
    merged = list(by_key.values())
    merged.sort(key=lambda r: (r.get("date", ""), r.get("user", "")))
    return merged


def repo_relative(path: Path, data_dir: Path | None = None) -> str:
    root = (data_dir or DATA_DIR).parent
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


if __name__ == "__main__":
    print("Counting all reports...")
    count = 0
    for date, ticker, user, report_md, _sources in iter_all_reports():
        count += 1
        if count <= 5:
            fm = parse_frontmatter(report_md)
            print(f"  {date} {ticker} {user}: score={fm.get('sentiment_score', 'N/A')}")
    print(f"Total reports found: {count}")
