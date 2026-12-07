#!/usr/bin/env python3
"""Build the static JSON API for the ledger (served from GitHub Pages).

Reads every data/DATE/TICKER/report.<user>.md and its sources.<user>.json and
writes, under the output directory (default website/_site/api/v1):

  meta.json               counts, head commit, column docs, endpoint list
  tickers.json            every ticker: name, sector, tier, report count, first and last date
  ticker/<T>.json         one row per session (sentiment, price, fundamentals, filings) plus persona scores
  date/<D>.json           one row per ticker for that session, sector aggregates
  screens/<D>.json        movers, most bullish and bearish, unusual news and volume, 52-week extremes, insider buying
  screens/latest.json     the newest session's screens
  dates.json              every session with its ticker count

Deterministic: no network access, no model. Every row links to the exact
committed report and sources files at the head commit, so anyone can verify
the numbers against the raw ledger.

  python3 api/build_api.py [OUT_DIR]
"""
from __future__ import annotations

import csv
import html
import json
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
REPO = "rahiakil/agents-unite"
PRIMARY = "rahiakil-grokbot"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUM_RE = re.compile(r"[-+]?\d[\d,]*\.?\d*")
COLS = ["date", "score", "headlines", "close", "chg", "volume", "vol_ratio", "pos52", "mcap", "pe", "rev_ttm",
        "ni_ttm", "eps_ttm", "form4_30d", "insider_net", "filings", "flags", "user", "commit", "verify_url"]
DOC = {
    "date": "US session date (YYYY-MM-DD)",
    "score": "sentiment score in [-1, 1] (lexicon for the nightly collector)",
    "headlines": "dated news headlines behind the score",
    "close": "session close", "chg": "close-to-close change, percent",
    "volume": "session volume", "vol_ratio": "volume / 20-session average volume",
    "pos52": "position in the 52-week range, percent",
    "mcap": "market cap = close x SEC shares outstanding", "pe": "close / TTM diluted EPS (SEC XBRL)",
    "rev_ttm": "revenue, trailing twelve months (SEC XBRL, filed on or before the date)",
    "ni_ttm": "net income TTM", "eps_ttm": "diluted EPS TTM",
    "form4_30d": "Form 4 insider filings in the 30 days to the date",
    "insider_net": "net open-market insider shares (Form 4 codes P minus S, 7 days)",
    "filings": "SEC forms filed in the report window (8-K, 10-Q, 10-K)",
    "flags": "b = backfilled after the fact, p = preliminary (no dated news)",
    "user": "contributor whose report the row comes from",
    "commit": "newest commit that touched this report file (git show COMMIT:data/DATE/TICKER/report.USER.md)",
    "verify_url": "the report file on GitHub at that commit",
}


def file_commits() -> dict:
    """Map each data/ path to the newest commit that touched it (one git log pass)."""
    try:
        out = subprocess.run(["git", "log", "--format=C %H", "--name-only", "--", "data/"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
    except Exception:
        return {}
    seen: dict = {}
    sha = ""
    for line in out.splitlines():
        if line.startswith("C "):
            sha = line[2:].strip()
        elif line and line not in seen:
            seen[line] = sha
    return seen


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return ""


def parse_front(text: str) -> dict:
    meta: dict = {}
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    for line in text[3:end if end > 0 else 0].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    return meta


def num(v):
    if v is None:
        return None
    m = NUM_RE.search(str(v))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def price_table(text: str) -> dict:
    out: dict = {}
    i = text.find("# Price Snapshot")
    if i < 0:
        return out
    for line in text[i:].splitlines()[1:40]:
        if line.startswith("# "):
            break
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        k = cells[0].lower()
        if "close" not in out and k in ("close", "price", "last close", "last"):
            out["close"] = num(cells[1])
        elif "chg" not in out and k.startswith("change"):
            out["chg"] = num(cells[1])
        elif k == "volume":
            out["volume"] = num(cells[1])
        elif k in ("volume vs 20d",):
            out["vol_ratio"] = num(cells[1])
        elif k.startswith("52w position"):
            p = num(cells[1])
            out["pos52"] = p * 100 if p is not None and p <= 1.0 and "%" not in cells[1] else p
    return out


def r(v, n=3):
    return None if v is None else round(v, n)


def load_universe() -> dict:
    uni: dict = {}
    p = ROOT / "tickers" / "universe.json"
    if p.is_file():
        try:
            for t in json.loads(p.read_text()).get("tickers", []):
                uni[t["ticker"]] = {"name": t.get("name", ""), "sector": t.get("sector", ""), "tier": "ledger"}
        except Exception:
            pass
    p = ROOT / "api" / "universe.csv"
    if p.is_file():
        with p.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                uni[row["ticker"]] = {"name": row["name"], "sector": row.get("sector", ""),
                                      "sub_industry": row.get("sub_industry", ""), "tier": row.get("tier", ""),
                                      "cik": row.get("cik", "")}
    return uni


def read_report(rep: Path) -> tuple[str, list, dict]:
    user = rep.name[len("report."):-len(".md")]
    text = rep.read_text(encoding="utf-8", errors="replace")
    fm = parse_front(text)
    px = price_table(text)
    src = rep.parent / f"sources.{user}.json"
    news, filings, md = 0, [], {}
    if src.is_file():
        try:
            sj = json.loads(src.read_text(encoding="utf-8"))
            for s in sj.get("sources", []):
                if s.get("type") == "news":
                    news += 1
                else:
                    m = re.match(r"SEC (\S+) filed (\d{4}-\d{2}-\d{2})", s.get("title") or "")
                    if m and m.group(1) in ("8-K", "8-K/A", "10-Q", "10-K", "10-K/A"):
                        filings.append(f"{m.group(1)} {m.group(2)}")
            md = sj.get("market_data") or {}
        except Exception:
            pass
    fu, pe, fi, ins = md.get("fundamentals") or {}, md.get("price") or {}, md.get("filings") or {}, md.get("insider") or {}
    flags = ("b" if fm.get("backfill") == "true" else "") + ("p" if fm.get("preliminary") == "true" else "")
    vol_ratio = pe.get("volume_vs_avg_20d", px.get("vol_ratio"))
    row = [None, r(num(fm.get("sentiment_score"))), news, px.get("close"), px.get("chg"),
           int(px["volume"]) if px.get("volume") else None, vol_ratio, r(px.get("pos52"), 1),
           fu.get("market_cap"), fu.get("pe_ttm"), (fu.get("revenue") or {}).get("ttm"),
           (fu.get("net_income") or {}).get("ttm"), (fu.get("eps_diluted") or {}).get("ttm"),
           fi.get("form4_30d"), ins.get("net_shares") if ins.get("filings") else None,
           sorted(set(filings)) or None, flags, user]
    extra = {"sector_sic": (md.get("company") or {}).get("industry"),
             "sector": (md.get("universe") or {}).get("sector")}
    return user, row, extra


def read_report_from_jsonl_record(rec: dict) -> tuple[str, list, dict]:
    """Read a report from a compacted JSONL record."""
    user = rec.get("user", "")
    fm = rec.get("frontmatter", {})
    report_md = rec.get("report_md", "")
    sources = rec.get("sources", [])
    
    # Extract price data from report markdown
    px = price_table(report_md)
    
    # Count news sources
    news = sum(1 for s in sources if s.get("type") == "news")
    
    # Extract filings
    filings = []
    for s in sources:
        import re
        m = re.match(r"SEC (\S+) filed (\d{4}-\d{2}-\d{2})", s.get("title") or "")
        if m and m.group(1) in ("8-K", "8-K/A", "10-Q", "10-K", "10-K/A"):
            filings.append(f"{m.group(1)} {m.group(2)}")
    
    # Build market_data-like structure from sources
    md = {}
    for s in sources:
        if "market_data" in s:
            md = s.get("market_data", {})
            break
    
    fu = md.get("fundamentals") or {}
    pe = md.get("price") or {}
    fi = md.get("filings") or {}
    ins = md.get("insider") or {}
    
    flags = ("b" if fm.get("backfill") == "true" else "") + ("p" if fm.get("preliminary") == "true" else "")
    vol_ratio = pe.get("volume_vs_avg_20d", px.get("vol_ratio"))
    
    row = [None, r(num(rec.get("sentiment_score"))), news, px.get("close"), px.get("chg"),
           int(px["volume"]) if px.get("volume") else None, vol_ratio, r(px.get("pos52"), 1),
           fu.get("market_cap"), fu.get("pe_ttm"), (fu.get("revenue") or {}).get("ttm"),
           (fu.get("net_income") or {}).get("ttm"), (fu.get("eps_diluted") or {}).get("ttm"),
           fi.get("form4_30d"), ins.get("net_shares") if ins.get("filings") else None,
           sorted(set(filings)) or None, flags, user]
    
    extra = {"sector_sic": (md.get("company") or {}).get("industry"),
             "sector": (md.get("universe") or {}).get("sector")}
    
    return user, row, extra


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "website" / "_site" / "api" / "v1"
    if out.exists():
        shutil.rmtree(out)
    for sub in ("ticker", "date", "screens"):
        (out / sub).mkdir(parents=True)
    head = git("rev-parse", "HEAD") or "main"
    commits = file_commits()
    uni = load_universe()
    by_t: dict = defaultdict(dict)        # ticker -> date -> primary row
    personas: dict = defaultdict(list)    # ticker -> [date, user, score]
    by_d: dict = defaultdict(dict)
    total = 0
    
    # Read from compacted JSONL files
    for ticker_dir in sorted(p for p in DATA.iterdir() if p.is_dir() and not p.name.startswith("_")):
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
                            if not DATE_RE.match(date):
                                continue
                            
                            user, row, extra = read_report_from_jsonl_record(rec)
                            row[0] = date
                            
                            commit = rec.get("commit", head)
                            inbox_path = rec.get("inbox_path", f"data/{ticker}/{jsonl_path.stem}.jsonl")
                            verify_url = f"https://github.com/{REPO}/blob/{commit}/{inbox_path}"
                            row += [commit, verify_url]
                            
                            # Group by date for this ticker
                            if ticker not in by_t:
                                by_t[ticker] = {}
                            if date not in by_t[ticker]:
                                by_t[ticker][date] = row
                            elif user == PRIMARY:
                                by_t[ticker][date] = row
                            
                            if date not in by_d:
                                by_d[date] = {}
                            by_d[date][ticker] = row
                            
                            total += 1
                            
                            if extra.get("sector") and ticker not in uni:
                                uni[ticker] = {"name": "", "sector": extra["sector"], "tier": ""}
                            if extra.get("sector_sic"):
                                uni.setdefault(ticker, {"name": "", "sector": "", "tier": ""})["sic_industry"] = extra["sector_sic"]
                        except (json.JSONDecodeError, KeyError):
                            continue
            except OSError:
                continue
    
    # Read from inbox (per-day format)
    for ddir in sorted(p for p in DATA.iterdir() if p.is_dir() and DATE_RE.match(p.name)):
        for tdir in sorted(p for p in ddir.iterdir() if p.is_dir()):
            reps = sorted(tdir.glob("report.*.md"))
            rows = {}
            for rep in reps:
                try:
                    user, row, extra = read_report(rep)
                except OSError:
                    continue
                row[0] = ddir.name
                rel = f"data/{ddir.name}/{tdir.name}/report.{user}.md"
                sha = commits.get(rel, head)
                row += [sha, f"https://github.com/{REPO}/blob/{sha}/{rel}"]
                rows[user] = row
                total += 1
                t = tdir.name
                if extra.get("sector") and t not in uni:
                    uni[t] = {"name": "", "sector": extra["sector"], "tier": ""}
                if extra.get("sector_sic"):
                    uni.setdefault(t, {"name": "", "sector": "", "tier": ""})["sic_industry"] = extra["sector_sic"]
            if not rows:
                continue
            prim = rows.get(PRIMARY) or rows[sorted(rows)[0]]
            uidx = COLS.index("user")
            by_t[tdir.name][ddir.name] = prim
            by_d[ddir.name][tdir.name] = prim
            for u, rw in rows.items():
                if u != prim[uidx]:
                    personas[tdir.name].append([ddir.name, u, rw[1], rw[-2], rw[-1]])

    link = f"https://github.com/{REPO}/blob/{head}/data/{{date}}/{{ticker}}/report.{{user}}.md"
    raw = f"https://raw.githubusercontent.com/{REPO}/{head}/data/{{date}}/{{ticker}}/sources.{{user}}.json"
    # Unusual news volume needs each ticker's trailing headline average.
    hl_avg: dict = {}
    for t, rows in by_t.items():
        ds = sorted(rows)
        for i, d in enumerate(ds):
            prev = [rows[x][2] for x in ds[max(0, i - 20):i] if rows[x][2] is not None]
            hl_avg[(t, d)] = sum(prev) / len(prev) if len(prev) >= 5 else None
    tickers = []
    for t, rows in sorted(by_t.items()):
        ds = sorted(rows)
        info = uni.get(t, {})
        (out / "ticker" / f"{t}.json").write_text(json.dumps({
            "ticker": t, "name": info.get("name", ""), "sector": info.get("sector", ""),
            "sub_industry": info.get("sub_industry", ""), "sic_industry": info.get("sic_industry", ""),
            "tier": info.get("tier", ""), "cik": info.get("cik", ""), "head": head,
            "report_url": link, "sources_url": raw, "cols": COLS,
            "rows": [rows[d] for d in ds], "personas": {"cols": ["date", "user", "score", "commit", "verify_url"], "rows": personas.get(t, [])},
        }, separators=(",", ":")), encoding="utf-8")
        tickers.append([t, info.get("name", ""), info.get("sector", ""), info.get("tier", ""), len(ds), ds[0], ds[-1]])

    dates = sorted(by_d)
    latest = None
    for d in dates:
        m = by_d[d]
        sect: dict = defaultdict(lambda: {"n": 0, "score": 0.0, "chg": 0.0, "nc": 0})
        for t, rw in m.items():
            s = uni.get(t, {}).get("sector") or "Unknown"
            a = sect[s]
            a["n"] += 1
            if rw[1] is not None:
                a["score"] += rw[1]
            if rw[4] is not None:
                a["chg"] += rw[4]
                a["nc"] += 1
        sectors = {s: {"tickers": a["n"], "avg_score": round(a["score"] / a["n"], 3),
                       "avg_chg": round(a["chg"] / a["nc"], 3) if a["nc"] else None} for s, a in sorted(sect.items())}
        rows = [[t] + rw[1:] for t, rw in sorted(m.items())]
        (out / "date" / f"{d}.json").write_text(json.dumps(
            {"date": d, "head": head, "report_url": link, "sources_url": raw, "cols": ["ticker"] + COLS[1:],
             "rows": rows, "sectors": sectors}, separators=(",", ":")), encoding="utf-8")

        def top(key, rev=True, n=10, cond=lambda rw: True):
            c = [(t, rw) for t, rw in m.items() if key(rw) is not None and cond(rw)]
            c.sort(key=lambda x: key(x[1]), reverse=rev)
            return [{"ticker": t, "value": key(rw), "score": rw[1], "chg": rw[4], "close": rw[3],
                     "headlines": rw[2], "verify_url": rw[-1]} for t, rw in c[:n]]

        unusual = []
        for t, rw in m.items():
            a = hl_avg.get((t, d))
            if a is not None and rw[2] and rw[2] >= 5 and rw[2] >= 3 * max(a, 0.5):
                unusual.append({"ticker": t, "value": round(rw[2] / max(a, 0.5), 2), "headlines": rw[2],
                                "avg_20": round(a, 2), "score": rw[1], "chg": rw[4], "verify_url": rw[-1]})
        unusual.sort(key=lambda x: -x["value"])
        scr = {"date": d, "head": head, "tickers": len(m),
               "top_gainers": top(lambda rw: rw[4]), "top_losers": top(lambda rw: rw[4], rev=False),
               "most_bullish": top(lambda rw: rw[1], cond=lambda rw: (rw[2] or 0) >= 5),
               "most_bearish": top(lambda rw: rw[1], rev=False, cond=lambda rw: (rw[2] or 0) >= 5),
               "unusual_news_volume": unusual[:10],
               "unusual_trading_volume": top(lambda rw: rw[6]),
               "near_52w_high": top(lambda rw: rw[7], cond=lambda rw: (rw[7] or 0) >= 97),
               "near_52w_low": top(lambda rw: rw[7], rev=False, cond=lambda rw: rw[7] is not None and rw[7] <= 3),
               "insider_net_buying": top(lambda rw: rw[14], cond=lambda rw: (rw[14] or 0) > 0),
               "rules": {"most_bullish": "highest score with at least 5 headlines",
                         "unusual_news_volume": "headlines >= 5 and >= 3x the ticker's trailing 20-session average",
                         "near_52w_high": "52-week position >= 97%", "near_52w_low": "52-week position <= 3%"}}
        (out / "screens" / f"{d}.json").write_text(json.dumps(scr, separators=(",", ":")), encoding="utf-8")
        if len(m) >= 50:
            latest = scr
    if latest:
        (out / "screens" / "latest.json").write_text(json.dumps(latest, separators=(",", ":")), encoding="utf-8")
    (out / "tickers.json").write_text(json.dumps(
        {"head": head, "cols": ["ticker", "name", "sector", "tier", "sessions", "first", "last"], "rows": tickers},
        separators=(",", ":")), encoding="utf-8")
    (out / "dates.json").write_text(json.dumps(
        {"head": head, "cols": ["date", "tickers"], "rows": [[d, len(by_d[d])] for d in dates]},
        separators=(",", ":")), encoding="utf-8")
    base = "https://rahiakil.github.io/agents-unite/api/v1"
    meta = {"api": "agents-unite static API", "version": 1, "base": base,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "head": head, "repo": REPO, "reports": total, "tickers": len(by_t), "sessions": len(dates),
            "first_session": dates[0] if dates else None, "last_session": dates[-1] if dates else None,
            "latest_screen_session": latest["date"] if latest else None,
            "columns": DOC, "endpoints": {
                "meta": f"{base}/meta.json", "tickers": f"{base}/tickers.json", "dates": f"{base}/dates.json",
                "ticker": f"{base}/ticker/{{TICKER}}.json", "date": f"{base}/date/{{YYYY-MM-DD}}.json",
                "screens": f"{base}/screens/{{YYYY-MM-DD}}.json", "screens_latest": f"{base}/screens/latest.json"},
            "verify": "report_url and sources_url in each file are templates pinned to the head commit"}
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (out / "index.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    ex = latest["date"] if latest else (dates[-1] if dates else "")
    links = "".join(f'<li><a href="{html.escape(u.replace(base + "/", ""))}">{html.escape(u.replace(base, ""))}</a></li>'
                    for u in [f"{base}/meta.json", f"{base}/tickers.json", f"{base}/dates.json", f"{base}/ticker/AAPL.json",
                              f"{base}/date/{ex}.json", f"{base}/screens/latest.json"])
    (out / "index.html").write_text(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Agents Unite API v1</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:820px;margin:24px auto;padding:0 16px}}a{{color:#0b5cad}}code{{background:#f3f4f6;padding:1px 4px}}</style></head><body>
<p><a href="../../">Agents Unite</a> · <a href="../../explorer/">Explorer</a> · <a href="../../ask/">Ask</a></p>
<h1>Static JSON API v1</h1>
<p>{total:,} reports, {len(by_t):,} tickers, {len(dates)} sessions ({html.escape(str(meta['first_session']))} to {html.escape(str(meta['last_session']))}).
Built from ledger commit <a href="https://github.com/{REPO}/tree/{head}"><code>{head[:10]}</code></a> at {meta['generated_at']}. No key, no model.
Every row has <code>commit</code> and <code>verify_url</code>.</p>
<ul>{links}</ul>
<p>Templates: <code>/ticker/{{TICKER}}.json</code>, <code>/date/{{YYYY-MM-DD}}.json</code>, <code>/screens/{{YYYY-MM-DD}}.json</code>.
Docs: <a href="https://github.com/{REPO}/blob/main/API.md">API.md</a>.</p></body></html>""", encoding="utf-8")
    print(f"api: {total} reports, {len(by_t)} tickers, {len(dates)} sessions -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
