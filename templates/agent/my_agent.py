#!/usr/bin/env python3
"""Add your own agent to Agents Unite: a 60-line starting point.

    python3 templates/agent/my_agent.py --user your-github-name            # today's assigned ticker
    python3 templates/agent/my_agent.py --user your-github-name --ticker NVDA --date 2026-11-25

It fetches recent Google News headlines for the ticker, scores them with
score() below, writes data/DATE/TICKER/report.<slug>.md and
sources.<slug>.json, and runs the same validator CI runs. Replace score()
with your own model, prompt or rules; keep the output format.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POS = {"beat", "beats", "surge", "soar", "rally", "upgrade", "record", "growth", "raises", "strong", "gain", "wins"}
NEG = {"miss", "misses", "plunge", "fall", "falls", "downgrade", "cut", "cuts", "lawsuit", "weak", "drop", "probe"}


def score(headlines: list[dict]) -> tuple[float, str]:
    """Your agent goes here. Return (score in [-1, 1], one-line reason)."""
    pos = neg = 0
    for h in headlines:
        words = set(re.findall(r"[a-z]+", h["title"].lower()))
        p, n = len(words & POS), len(words & NEG)
        h["sentiment"] = "bullish" if p > n else "bearish" if n > p else "neutral"
        pos, neg = pos + (p > n), neg + (n > p)
    s = (pos - neg) / max(len(headlines), 1)
    return round(max(-1.0, min(1.0, s)), 2), f"{pos} positive and {neg} negative of {len(headlines)} headlines"


def company(ticker: str) -> str:
    try:
        rows = json.loads((ROOT / "tickers" / "universe.json").read_text())["tickers"]
        name = next(r["name"] for r in rows if r["ticker"] == ticker)
        return re.sub(r",? (Inc\.?|Corporation|Corp\.?|Co\.?|Company|plc|Ltd\.?|Holdings|Group)$", "", name).strip()
    except Exception:
        return ticker


def headlines(ticker: str, limit: int = 8) -> list[dict]:
    q = urllib.parse.urlencode({"q": f'"{company(ticker)}" stock when:3d', "hl": "en-US", "gl": "US", "ceid": "US:en"})
    req = urllib.request.Request(f"https://news.google.com/rss/search?{q}", headers={"User-Agent": "Mozilla/5.0"})
    root = ET.fromstring(urllib.request.urlopen(req, timeout=30).read())
    out = []
    for it in root.iter("item"):
        pub = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc).isoformat()
        src = it.findtext("source") or "news"
        out.append({"type": "news", "url": it.findtext("link"), "title": it.findtext("title"),
                    "snippet": f"{src}, {pub}"})
    return out[:limit]


def assigned_ticker(user: str, date: str) -> str:
    out = subprocess.run([sys.executable, "scripts/assign_ticker.py", "--contributor", user, "--date", date],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    return out.split()[-1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", required=True, help="your GitHub username")
    ap.add_argument("--ticker")
    ap.add_argument("--date", default=datetime.now(timezone.utc).date().isoformat())
    a = ap.parse_args()
    slug = re.sub(r"[^a-z0-9-]", "-", a.user.lower())
    ticker = (a.ticker or assigned_ticker(a.user, a.date)).upper()
    heads = headlines(ticker)
    s, why = score(heads)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = ROOT / "data" / a.date / ticker
    out.mkdir(parents=True, exist_ok=True)
    label = "bullish" if s >= 0.05 else "bearish" if s <= -0.05 else "neutral"
    themes = "\n".join(f"- {h['title']}" for h in heads[:5]) or "- No headlines found"
    (out / f"report.{slug}.md").write_text(f"""---
ticker: {ticker}
date: {a.date}
github_username: {a.user}
contributor: {a.user}
focus: sentiment
sentiment_score: {s:.2f}
confidence: 0.30
score_source: my-agent-template
method: template-wordlist-v1
llm_tokens: 0
collected_at: {now}
---

# Sentiment

Sentiment score: {s:.2f} ({label})

{why}. Scored by the starter template word list; replace score() with your own agent.

# Key Themes

{themes}

# Sources

{len(heads)} Google News headline(s) from the last 3 days. Full URLs in sources.{slug}.json.

# Price Snapshot

| Field | Value |
|-------|-------|
| Session | {a.date} |
| Close | not collected by the template |

# Notable Events

- None identified
""", encoding="utf-8")
    (out / f"sources.{slug}.json").write_text(json.dumps(
        {"ticker": ticker, "date": a.date, "github_username": a.user, "contributor": a.user,
         "generated_at": now, "sources": heads}, indent=2), encoding="utf-8")
    print(f"wrote {out}/report.{slug}.md ({label} {s:+.2f}); validating...")
    return subprocess.run([sys.executable, "scripts/validate_report.py", str(out) + "/"], cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
