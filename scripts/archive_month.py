#!/usr/bin/env python3
"""Pack one month of daily shards into Parquet for a GitHub Release.

  python3 scripts/archive_month.py --out dist-archive
  python3 scripts/archive_month.py --month 2026-11 --out dist-archive --write-checkpoint

The default month is the previous UTC month. The script reads
data/days/YYYY/MM/*.jsonl.gz only. Frozen year files stay untouched.

--write-checkpoint records the reports Parquet sha256 in
chain/YYYY/MM/checkpoint.json. An existing checkpoint is left as-is.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from chain import write_month_checkpoint  # noqa: E402
from ledger_format import repo_relative, shard_paths_for_day  # noqa: E402
from chain import sha256_file  # noqa: E402
from ledger_format import _read_jsonl_lines, record_key  # noqa: E402


def previous_month(today: datetime | None = None) -> str:
    now = today or datetime.now(timezone.utc)
    first = now.date().replace(day=1)
    prev = first - timedelta(days=1)
    return prev.strftime("%Y-%m")


def normalize_month(text: str) -> str:
    text = text.strip().replace(".", "-")
    parts = text.split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
        raise ValueError(f"month must be YYYY-MM, got {text}")
    return f"{parts[0]}-{parts[1]}"


def month_days(month: str) -> list[str]:
    year, mm = month.split("-")
    start = datetime(int(year), int(mm), 1, tzinfo=timezone.utc).date()
    if int(mm) == 12:
        nxt = datetime(int(year) + 1, 1, 1, tzinfo=timezone.utc).date()
    else:
        nxt = datetime(int(year), int(mm) + 1, 1, tzinfo=timezone.utc).date()
    days = []
    cursor = start
    while cursor < nxt:
        days.append(cursor.isoformat())
        cursor += timedelta(days=1)
    return days


def load_month_records(month: str, data_dir: Path) -> tuple[list[dict], list[Path]]:
    paths: list[Path] = []
    for day in month_days(month):
        paths.extend(shard_paths_for_day(day, data_dir))
    seen: set[tuple] = set()
    records: list[dict] = []
    for path in paths:
        for rec in _read_jsonl_lines(path):
            key = record_key(rec)
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)
    records.sort(key=lambda rec: (rec.get("date", ""), rec.get("ticker", ""), rec.get("user", "")))
    return records, paths


def _num(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _body(text: str) -> str:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end >= 0:
            return text[end + 4:].lstrip("\n")
    return text


def export_tables(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Same report and source columns as scripts/export_dataset.py."""
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from build_explorer import parse_price  # noqa: E402

    reports = []
    sources = []
    for rec in records:
        fm = rec.get("frontmatter") or {}
        text = rec.get("report_md") or ""
        close, chg = parse_price(text)
        srcs = rec.get("sources") or []
        user = rec.get("user") or ""
        reports.append({
            "date": rec.get("date") or "",
            "ticker": rec.get("ticker") or "",
            "contributor": user,
            "github_username": fm.get("github_username") or user,
            "sentiment_score": rec.get("sentiment_score") if isinstance(rec.get("sentiment_score"), (int, float)) else _num(fm.get("sentiment_score")),
            "lexicon_score": _num(fm.get("lexicon_score")),
            "confidence": _num(fm.get("confidence")),
            "score_source": fm.get("score_source") or "",
            "method": fm.get("method") or "",
            "harness": fm.get("harness") or "",
            "focus": fm.get("focus") or "",
            "close": close,
            "change_pct": chg,
            "backfill": fm.get("backfill") == "true",
            "preliminary": fm.get("preliminary") == "true",
            "news_cutoff": fm.get("news_cutoff") or "",
            "collected_at": fm.get("collected_at") or "",
            "n_sources": len(srcs),
            "path": rec.get("inbox_path") or "",
            "commit": rec.get("commit") or "",
            "body": _body(text),
        })
        for src in srcs:
            if not isinstance(src, dict):
                continue
            sources.append({
                "date": rec.get("date") or "",
                "ticker": rec.get("ticker") or "",
                "contributor": user,
                "type": src.get("type") or "",
                "url": src.get("url") or "",
                "title": src.get("title") or "",
                "publisher": src.get("publisher") or "",
                "published": src.get("published_date") or src.get("published") or "",
                "date_precision": src.get("date_precision") or "",
                "sentiment": src.get("sentiment") or "",
                "snippet": src.get("snippet") or "",
                "commit": rec.get("commit") or "",
            })
    return reports, sources


REPORT_COLS = ["date", "ticker", "contributor", "github_username", "sentiment_score", "lexicon_score",
               "confidence", "score_source", "method", "harness", "focus", "close", "change_pct",
               "backfill", "preliminary", "news_cutoff", "collected_at", "n_sources", "path", "commit", "body"]
SOURCE_COLS = ["date", "ticker", "contributor", "type", "url", "title", "publisher", "published",
               "date_precision", "sentiment", "snippet", "commit"]


def write_parquet(path: Path, columns: list[str], rows: list[dict]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    columns_data = {col: [row.get(col) for row in rows] for col in columns}
    table = pa.table(columns_data)
    pq.write_table(table, path, compression="zstd")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Pack one month of daily shards into Parquet.")
    parser.add_argument("--month", help="YYYY-MM or YYYY.MM. Default: previous UTC month.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--write-checkpoint", action="store_true")
    parser.add_argument("--data-dir", type=Path, help="Override data directory")
    parser.add_argument("--repo", type=Path, help="Repository root for the checkpoint")
    args = parser.parse_args()
    month = normalize_month(args.month) if args.month else previous_month()
    repo = args.repo or REPO_ROOT
    data_dir = args.data_dir or (repo / "data")
    records, paths = load_month_records(month, data_dir)
    if not records:
        print(f"No shard records for {month}")
        return 0
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        print("pyarrow is required to write the monthly Parquet archive", file=sys.stderr)
        return 2
    reports, sources = export_tables(records)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    label = month.replace("-", ".")
    reports_name = f"month-shards-{month}.reports.parquet"
    sources_name = f"month-shards-{month}.sources.parquet"
    write_parquet(out / reports_name, REPORT_COLS, reports)
    write_parquet(out / sources_name, SOURCE_COLS, sources)
    files = {}
    for path in sorted(out.glob("*.parquet")):
        files[path.name] = {"bytes": path.stat().st_size, "sha256": file_sha256(path)}
    manifest = {
        "name": "agents-unite-month-shards",
        "month": month,
        "version": label,
        "reports": len(reports),
        "sources": len(sources),
        "files": files,
        "license": "MIT",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    reports_meta = files[reports_name]
    print(json.dumps({"month": month, "reports": len(reports), "sha256": reports_meta["sha256"], "bytes": reports_meta["bytes"]}))
    if args.write_checkpoint:
        rels = [repo_relative(path, data_dir) for path in paths]
        hashes = {rel: sha256_file(path) for rel, path in zip(rels, paths)}
        written = write_month_checkpoint(
            month,
            archive_tag=f"data-{label}",
            archive_name=reports_name,
            archive_sha256=reports_meta["sha256"],
            archive_bytes=reports_meta["bytes"],
            shard_rels=rels,
            shard_hashes=hashes,
            count=len(records),
            repo=repo,
        )
        if written is None:
            print(f"Checkpoint for {month} already exists")
        else:
            print(f"Wrote {written.relative_to(repo)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
