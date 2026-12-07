#!/usr/bin/env python3
"""Flatten the ledger into a dataset: reports and sources, as CSV and Parquet.

  python3 scripts/export_dataset.py OUTDIR [--label 2026.11]

Writes:
  reports.csv.gz / reports.parquet   one row per report file
  sources.csv.gz / sources.parquet   one row per cited source
  manifest.json                      counts, date range, head commit, sha256 of each file

Parquet needs pyarrow; without it only CSV is written. Every row carries the
commit that last touched its file, so any row can be checked against git.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_explorer import DATE_RE, file_commits, head_sha, num, parse_front, parse_price  # noqa: E402

REPORT_COLS = ["date", "ticker", "contributor", "github_username", "sentiment_score", "lexicon_score",
               "confidence", "score_source", "method", "harness", "focus", "close", "change_pct",
               "backfill", "preliminary", "news_cutoff", "collected_at", "n_sources", "path", "commit", "body"]
SOURCE_COLS = ["date", "ticker", "contributor", "type", "url", "title", "publisher", "published",
               "date_precision", "sentiment", "snippet", "commit"]
TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})")


def body_of(text: str) -> str:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end >= 0:
            return text[end + 4:].lstrip("\n")
    return text


def rows():
    commits = file_commits()
    head = head_sha()
    
    # Read from compacted JSONL files
    for ticker_dir in sorted(p for p in (ROOT / "data").iterdir() if p.is_dir() and not p.name.startswith("_")):
        ticker = ticker_dir.name
        for jsonl_path in sorted(ticker_dir.glob("*.jsonl")):
            if not jsonl_path.stem.isdigit():
                continue
            try:
                with jsonl_path.open("r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            rec = json.loads(line)
                            date = rec.get("date", "")
                            user = rec.get("user", "")
                            report_md = rec.get("report_md", "")
                            fm = rec.get("frontmatter", {})
                            srcs = rec.get("sources", [])
                            commit = rec.get("commit", head)
                            inbox_path = rec.get("inbox_path", f"data/{ticker}/{jsonl_path.stem}.jsonl")
                            
                            close, chg = parse_price(report_md)
                            
                            r = {
                                "date": date, "ticker": ticker, "contributor": user,
                                "github_username": fm.get("github_username", user),
                                "sentiment_score": rec.get("sentiment_score"), "lexicon_score": num(fm.get("lexicon_score")),
                                "confidence": num(fm.get("confidence")), "score_source": fm.get("score_source", ""),
                                "method": fm.get("method", ""), "harness": fm.get("harness", ""), "focus": fm.get("focus", ""),
                                "close": close, "change_pct": chg, "backfill": fm.get("backfill") == "true",
                                "preliminary": fm.get("preliminary") == "true", "news_cutoff": fm.get("news_cutoff", ""),
                                "collected_at": fm.get("collected_at", ""), "n_sources": len(srcs), "path": inbox_path,
                                "commit": commit, "body": body_of(report_md),
                            }
                            
                            s_rows = []
                            for s in srcs:
                                snip = s.get("snippet") or ""
                                m = TS_RE.search(snip)
                                s_rows.append({
                                    "date": date, "ticker": ticker, "contributor": user, "type": s.get("type", ""),
                                    "url": s.get("url", ""), "title": s.get("title", ""),
                                    "publisher": s.get("publisher") or (snip.split(",")[0] if m else ""),
                                    "published": m.group(0) if m else s.get("published_date", ""),
                                    "date_precision": s.get("date_precision", ""), "sentiment": s.get("sentiment", ""),
                                    "snippet": snip, "commit": commit,
                                })
                            
                            yield r, s_rows
                        except (json.JSONDecodeError, KeyError):
                            continue
            except OSError:
                continue
    
    # Read from inbox (per-day format)
    for ddir in sorted(p for p in (ROOT / "data").iterdir() if p.is_dir() and DATE_RE.match(p.name)):
        for tdir in sorted(p for p in ddir.iterdir() if p.is_dir()):
            for rep in sorted(tdir.glob("report.*.md")):
                user = rep.name[len("report."):-len(".md")]
                text = rep.read_text(encoding="utf-8", errors="replace")
                fm = parse_front(text)
                close, chg = parse_price(text)
                rel = rep.relative_to(ROOT).as_posix()
                src = tdir / f"sources.{user}.json"
                srcs = []
                if src.is_file():
                    try:
                        srcs = json.loads(src.read_text(encoding="utf-8")).get("sources", [])
                    except Exception:
                        srcs = []
                r = {
                    "date": ddir.name, "ticker": tdir.name, "contributor": user,
                    "github_username": fm.get("github_username", ""),
                    "sentiment_score": num(fm.get("sentiment_score")), "lexicon_score": num(fm.get("lexicon_score")),
                    "confidence": num(fm.get("confidence")), "score_source": fm.get("score_source", ""),
                    "method": fm.get("method", ""), "harness": fm.get("harness", ""), "focus": fm.get("focus", ""),
                    "close": close, "change_pct": chg, "backfill": fm.get("backfill") == "true",
                    "preliminary": fm.get("preliminary") == "true", "news_cutoff": fm.get("news_cutoff", ""),
                    "collected_at": fm.get("collected_at", ""), "n_sources": len(srcs), "path": rel,
                    "commit": commits.get(rel, head), "body": body_of(text),
                }
                s_rel = src.relative_to(ROOT).as_posix() if src.is_file() else ""
                s_rows = []
                for s in srcs:
                    snip = s.get("snippet") or ""
                    m = TS_RE.search(snip)
                    s_rows.append({
                        "date": ddir.name, "ticker": tdir.name, "contributor": user, "type": s.get("type", ""),
                        "url": s.get("url", ""), "title": s.get("title", ""),
                        "publisher": s.get("publisher") or (snip.split(",")[0] if m else ""),
                        "published": m.group(0) if m else s.get("published_date", ""),
                        "date_precision": s.get("date_precision", ""), "sentiment": s.get("sentiment", ""),
                        "snippet": snip, "commit": commits.get(s_rel, head),
                    })
                yield r, s_rows


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    label = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else datetime.now(timezone.utc).strftime("%Y.%m")
    reports, sources = [], []
    for r, s in rows():
        reports.append(r)
        sources.extend(s)
    for name, cols, data in (("reports", REPORT_COLS, reports), ("sources", SOURCE_COLS, sources)):
        with gzip.open(out / f"{name}.csv.gz", "wt", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(data)
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
        for name, cols, data in (("reports", REPORT_COLS, reports), ("sources", SOURCE_COLS, sources)):
            table = pa.table({c: [d[c] for d in data] for c in cols})
            pq.write_table(table, out / f"{name}.parquet", compression="zstd")
    except ImportError:
        print("pyarrow not installed: CSV only", file=sys.stderr)
    dates = sorted({r["date"] for r in reports})
    manifest = {
        "name": "agents-unite-ledger", "version": label, "repo": "https://github.com/rahiakil/agents-unite",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "head_commit": head_sha(),
        "reports": len(reports), "sources": len(sources), "tickers": len({r["ticker"] for r in reports}),
        "contributors": len({r["contributor"] for r in reports}), "sessions": len(dates),
        "first_date": dates[0] if dates else None, "last_date": dates[-1] if dates else None,
        "files": {p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)}
                  for p in sorted(out.iterdir()) if p.suffix in (".gz", ".parquet")},
        "license": "MIT", "columns": {"reports": REPORT_COLS, "sources": SOURCE_COLS},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k not in ("files", "columns")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
