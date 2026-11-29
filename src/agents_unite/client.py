"""Read the Agents Unite ledger from Python with no API key and no dependencies.

    from agents_unite import client
    client.get("AAPL", "2026-11-25")          # that day's reports, with sources
    client.history("AAPL")                    # one dict per report, every day
    client.tickers()                          # covered tickers
    client.download_dataset("./au-data")      # newest monthly CSV + Parquet release
    client.series("AAPL")                     # static API: sentiment, price, fundamentals, verify_url per session
    client.screens()                          # static API: movers, most bullish, unusual news, ...

Data comes from the explorer index on GitHub Pages and from raw files at the
exact commit, so every value can be checked with `git show <commit>:<path>`.
Pass ``as_frame=True`` to get a pandas DataFrame when pandas is installed.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

REPO = "rahiakil/agents-unite"
INDEX_URL = os.environ.get("AGENTS_UNITE_INDEX", "https://rahiakil.github.io/agents-unite/explorer/data")
RAW_URL = f"https://raw.githubusercontent.com/{REPO}"
STATIC_API = os.environ.get("AGENTS_UNITE_API", "https://rahiakil.github.io/agents-unite/api/v1")
API_URL = f"https://api.github.com/repos/{REPO}"
USER_AGENT = "agents-unite-client"

_cache: dict[str, Any] = {}


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


fetch: Callable[[str], bytes] = _fetch  # swapped out in tests


def _json(url: str) -> Any:
    if url not in _cache:
        _cache[url] = json.loads(fetch(url).decode("utf-8"))
    return _cache[url]


def _frame(rows: list[dict], as_frame: bool):
    if not as_frame:
        return rows
    import pandas as pd  # optional dependency

    return pd.DataFrame(rows)


def meta() -> dict:
    """Index metadata: totals, dates, head commit."""
    return _json(f"{INDEX_URL}/meta.json")


def tickers() -> list[str]:
    return [t[0] for t in meta()["tickers"]]


def history(ticker: str, *, as_frame: bool = False):
    """Every report for a ticker: date, user, score, lexicon, sources, close, chg, flags, commit."""
    t = ticker.upper().strip()
    shard = _json(f"{INDEX_URL}/t/{urllib.parse.quote(t)}.json")
    cols = shard["cols"]
    rows = []
    for r in shard["rows"]:
        d = dict(zip(cols, r))
        d["ticker"] = t
        d["backfill"] = "b" in (d.get("flags") or "")
        d["preliminary"] = "p" in (d.get("flags") or "")
        d["path"] = f"data/{d['date']}/{t}/report.{d['user']}.md"
        rows.append(d)
    return _frame(rows, as_frame)


def get(ticker: str, date: str, *, user: str | None = None, sources: bool = True, body: bool = False,
        as_frame: bool = False):
    """Reports for one ticker on one date (YYYY-MM-DD), optionally with sources and Markdown body."""
    out = []
    for row in history(ticker):
        if row["date"] != date or (user and row["user"] != user):
            continue
        base = f"{RAW_URL}/{row['commit']}/"
        if sources:
            sp = row["path"].replace("/report.", "/sources.")[:-3] + ".json"
            try:
                row["sources"] = _json(base + sp).get("sources", [])
            except Exception:
                row["sources"] = []
        if body:
            row["body"] = fetch(base + row["path"]).decode("utf-8")
        row["verify_url"] = f"https://github.com/{REPO}/blob/{row['commit']}/{row['path']}"
        out.append(row)
    return _frame(out, as_frame)


def day(date: str, *, as_frame: bool = False):
    """One row per ticker for a date: ticker, score, chg, close, user."""
    j = _json(f"{INDEX_URL}/d/{date}.json")
    return _frame([dict(zip(j["cols"], r)) for r in j["rows"]], as_frame)


def api_meta() -> dict:
    """Static API metadata: counts, head commit, column docs, endpoints."""
    return _json(f"{STATIC_API}/meta.json")


def series(ticker: str, *, as_frame: bool = False):
    """One row per session from the static API: score, headlines, close, chg, volume, vol_ratio, pos52,
    mcap, pe, rev_ttm, ni_ttm, eps_ttm, form4_30d, insider_net, filings, flags, user, commit, verify_url."""
    t = ticker.upper().strip()
    j = _json(f"{STATIC_API}/ticker/{urllib.parse.quote(t)}.json")
    rows = []
    for r in j["rows"]:
        d = dict(zip(j["cols"], r))
        d["ticker"] = t
        if not d.get("verify_url") and d.get("commit"):
            d["verify_url"] = f"https://github.com/{REPO}/blob/{d['commit']}/data/{d['date']}/{t}/report.{d['user']}.md"
        rows.append(d)
    return _frame(rows, as_frame)


def screens(date: str = "latest") -> dict:
    """Daily screens from the static API (top_gainers, most_bullish, unusual_news_volume, ...)."""
    return _json(f"{STATIC_API}/screens/{date}.json")


def releases() -> list[dict]:
    """Dataset releases (tags starting with data-), newest first."""
    rel = _json(f"{API_URL}/releases?per_page=100")
    return [r for r in rel if r.get("tag_name", "").startswith("data-")]


def download_dataset(dest: str | os.PathLike = ".", label: str = "latest", *, formats=("parquet", "json")) -> list[Path]:
    """Download a monthly snapshot. label is 'latest' or 'YYYY.MM'. Returns the saved paths."""
    rels = releases()
    if not rels:
        raise RuntimeError("no dataset releases found")
    rel = rels[0] if label == "latest" else next((r for r in rels if r["tag_name"] == f"data-{label}"), None)
    if rel is None:
        raise RuntimeError(f"no release data-{label}")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    for a in rel.get("assets", []):
        name = a["name"]
        if formats and not any(name.endswith(f) or name.endswith(f + ".gz") for f in formats):
            continue
        p = dest / name
        p.write_bytes(fetch(a["browser_download_url"]))
        saved.append(p)
    return saved
