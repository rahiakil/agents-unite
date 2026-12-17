#!/usr/bin/env python3
"""Generate daily sentiment rollup index under data/_index/."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from assign_ticker import load_active_tickers  # noqa: E402
from validate_report import DATA_DIR, parse_report_sentiment  # noqa: E402

INDEX_DIR = DATA_DIR / "_index"


def collect_all_reports() -> dict[str, list[tuple[str, float | None]]]:
    """Every report in both layouts, grouped by date (one pass over data/)."""
    from ledger_format import iter_report_texts

    by_date: dict[str, list[tuple[str, float | None]]] = {}
    for date, ticker, _user, text, _path in iter_report_texts(DATA_DIR):
        score, _ = parse_report_sentiment(text)
        by_date.setdefault(date, []).append((ticker, score))
    for rows in by_date.values():
        rows.sort(key=lambda r: r[0])
    return by_date


def collect_day_reports(investigation_date: str) -> list[tuple[str, float | None]]:
    """Reports for one date from year files, daily shards, and the inbox."""
    from ledger_format import iter_records_on_date

    rows: list[tuple[str, float | None]] = []
    for rec in iter_records_on_date(investigation_date, DATA_DIR):
        score, _ = parse_report_sentiment(rec.get("report_md") or "")
        rows.append((rec.get("ticker") or "", score))
    rows.sort(key=lambda r: r[0])
    return rows


def sentiment_label(score: float | None) -> str:
    if score is None:
        return "unknown"
    if score >= 0.25:
        return "bullish"
    if score <= -0.25:
        return "bearish"
    return "neutral"


def summary_fingerprint(text: str) -> str:
    """Summary body with the Generated clock stamp removed."""
    kept = [line for line in text.splitlines() if not line.strip().startswith("Generated:")]
    return "\n".join(kept)


def write_summary_if_changed(path: Path, summary: str) -> bool:
    """Write summary unless the existing file has the same body.

    The Generated line is a clock stamp. Rewriting it stores a new blob for
    every historical summary. Keep the previous file when the overview and
    ticker table are unchanged.
    """
    if path.is_file():
        existing = path.read_text(encoding="utf-8")
        if summary_fingerprint(existing) == summary_fingerprint(summary):
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(summary, encoding="utf-8")
    return True


def render_summary(investigation_date: str, rows: list[tuple[str, float | None]]) -> str:
    universe_size = len(load_active_tickers())
    scored = [(t, s) for t, s in rows if s is not None]
    coverage_pct = len(rows) / universe_size * 100 if universe_size else 0.0

    lines = [
        f"# Daily Sentiment Summary — {investigation_date}",
        "",
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "",
        "## Overview",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Reports | {len(rows)} |",
        f"| Scored | {len(scored)} |",
        f"| Universe | {universe_size} |",
        f"| Coverage | {coverage_pct:.1f}% |",
    ]

    if scored:
        avg = sum(s for _, s in scored) / len(scored)
        bullish = sum(1 for _, s in scored if s >= 0.25)
        bearish = sum(1 for _, s in scored if s <= -0.25)
        neutral = len(scored) - bullish - bearish
        lines.extend(
            [
                f"| Avg sentiment | {avg:+.3f} |",
                f"| Bullish (≥0.25) | {bullish} |",
                f"| Neutral | {neutral} |",
                f"| Bearish (≤−0.25) | {bearish} |",
            ]
        )
    else:
        lines.append("| Avg sentiment | n/a |")

    lines.extend(["", "## Tickers", ""])
    if not rows:
        lines.append("_No reports for this date._")
    else:
        lines.extend(
            [
                "| Ticker | Score | Label |",
                "|--------|-------|-------|",
            ]
        )
        for ticker, score in sorted(rows, key=lambda item: (-(item[1] or -999), item[0])):
            score_str = f"{score:+.2f}" if score is not None else "n/a"
            lines.append(f"| {ticker} | {score_str} | {sentiment_label(score)} |")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build daily sentiment summary index.")
    parser.add_argument(
        "--date",
        help="Investigation date YYYY-MM-DD (default: today UTC)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Regenerate summaries for every date under data/",
    )
    args = parser.parse_args()

    dates: list[str]
    if args.all:
        if not DATA_DIR.is_dir():
            print("No data/ directory found.", file=sys.stderr)
            return 1
        all_rows = collect_all_reports()
        dates = sorted(d for d in all_rows if d)
    elif args.date:
        dates = [args.date]
    else:
        dates = [datetime.now(timezone.utc).date().isoformat()]

    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    wrote = 0
    kept = 0
    for investigation_date in dates:
        if args.all:
            rows = all_rows.get(investigation_date, [])
        else:
            rows = collect_day_reports(investigation_date)
        summary = render_summary(investigation_date, rows)
        out_path = INDEX_DIR / f"summary-{investigation_date}.md"
        if write_summary_if_changed(out_path, summary):
            wrote += 1
            print(f"Wrote {out_path.relative_to(REPO_ROOT)} ({len(rows)} reports)")
        else:
            kept += 1
    print(f"summaries_written={wrote} summaries_unchanged={kept}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
