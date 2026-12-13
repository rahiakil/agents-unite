#!/usr/bin/env python3
"""Load agents-unite reports for algo / RAG / backtest pipelines."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA = REPO_ROOT / "data"

SCORE_RE = re.compile(r"^sentiment_score:\s*(-?\d+(?:\.\d+)?)", re.MULTILINE)


def parse_frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    fm: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            fm[k.strip()] = v.strip()
    return fm


def load_reports(
    *,
    ticker: str | None = None,
    since: str | None = None,
    until: str | None = None,
    last_n_days: int | None = None,
) -> list[dict]:
    """Load year files, daily shards, and inbox reports."""
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from ledger_format import iter_ledger_records  # noqa: E402

    rows: list[dict] = []
    if not DATA.is_dir():
        return rows

    since_d = datetime.strptime(since, "%Y-%m-%d").date() if since else None
    until_d = datetime.strptime(until, "%Y-%m-%d").date() if until else None

    for rec in iter_ledger_records(DATA):
        day_s = rec.get("date") or ""
        tick = (rec.get("ticker") or "")
        if ticker and tick.upper() != ticker.upper():
            continue
        try:
            day = date.fromisoformat(day_s)
        except ValueError:
            continue
        if since_d and day < since_d:
            continue
        if until_d and day > until_d:
            continue
        text = rec.get("report_md") or ""
        fm = rec.get("frontmatter") or parse_frontmatter(text)
        score = rec.get("sentiment_score")
        if score is None:
            raw = fm.get("sentiment_score")
            if raw is None:
                match = SCORE_RE.search(text)
                raw = match.group(1) if match else None
            score = float(raw) if raw is not None else None
        rows.append(
            {
                "date": day_s,
                "ticker": tick.upper(),
                "path": rec.get("inbox_path") or rec.get("_shard") or "",
                "sentiment_score": float(score) if score is not None else None,
                "github_username": fm.get("github_username"),
                "focus": fm.get("focus"),
                "prompt_hash": fm.get("prompt_hash"),
                "sources_count": len(rec.get("sources") or []),
            }
        )

    rows.sort(key=lambda r: (r["date"], r["ticker"]))
    if last_n_days and rows:
        dates = sorted({r["date"] for r in rows})
        cutoff = dates[-last_n_days] if len(dates) > last_n_days else dates[0]
        rows = [r for r in rows if r["date"] >= cutoff]
    return rows


def main() -> int:
    p = argparse.ArgumentParser(description="Export agents-unite reports for builders.")
    p.add_argument("--ticker")
    p.add_argument("--since")
    p.add_argument("--until")
    p.add_argument("--last", type=int, dest="last_n_days")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    rows = load_reports(
        ticker=args.ticker,
        since=args.since,
        until=args.until,
        last_n_days=args.last_n_days,
    )
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for r in rows:
            s = f"{r['sentiment_score']:+.2f}" if r["sentiment_score"] is not None else "n/a"
            print(f"{r['date']} {r['ticker']:6} score={s} sources={r['sources_count']} {r['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
