#!/usr/bin/env python3
"""Build the compact JSON index behind the live explorer.

Reads every data/DATE/TICKER/report.<user>.md (front matter plus the price
table) and writes small shards under website/_site/explorer/data/:

  meta.json          tickers, dates, contributors, totals, head commit
  t/<TICKER>.json    one row per report for that ticker
  d/<DATE>.json      one row per ticker for that day (best report)
  leaderboard.json   contributor stats plus the trust simulation reputations

Each row carries the commit that last touched the file so the explorer can
link to the exact, immutable version on GitHub. No network access is needed.
"""
from __future__ import annotations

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
SRC = ROOT / "website" / "explorer"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUM_RE = re.compile(r"[-+]?\d[\d,]*\.?\d*")


def file_commits() -> dict[str, str]:
    """Map each data/ path to the newest commit that touched it."""
    try:
        out = subprocess.run(
            ["git", "log", "--format=C %H", "--name-only", "--", "data/"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout
    except Exception:
        return {}
    seen: dict[str, str] = {}
    sha = ""
    for line in out.splitlines():
        if line.startswith("C "):
            sha = line[2:].strip()
        elif line and line not in seen:
            seen[line] = sha
    return seen


def head_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return "main"


def parse_front(text: str) -> dict:
    meta: dict = {}
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    if end < 0:
        return meta
    for line in text[3:end].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    return meta


def num(v) -> float | None:
    if v is None:
        return None
    m = NUM_RE.search(str(v))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def parse_price(text: str) -> tuple[float | None, float | None]:
    i = text.find("# Price Snapshot")
    if i < 0:
        return None, None
    close = chg = None
    for line in text[i:].splitlines()[1:40]:
        if line.startswith("# "):
            break
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        key = cells[0].lower()
        if close is None and key in ("close", "price", "last close", "last"):
            close = num(cells[1])
        elif chg is None and key.startswith("change"):
            chg = num(cells[1])
    return close, chg


def round2(v):
    return None if v is None else round(v, 3)


def main() -> int:
    out = ROOT / "website" / "_site" / "explorer"
    if len(sys.argv) > 1:
        out = Path(sys.argv[1])
    if out.exists():
        shutil.rmtree(out)
    (out / "data" / "t").mkdir(parents=True)
    (out / "data" / "d").mkdir(parents=True)
    if SRC.is_dir():
        for f in SRC.iterdir():
            if f.is_file():
                shutil.copy(f, out / f.name)

    commits = file_commits()
    head = head_sha()
    by_ticker: dict[str, list] = defaultdict(list)
    by_date: dict[str, dict] = defaultdict(dict)
    contrib = defaultdict(lambda: {"reports": 0, "tickers": set(), "days": set(),
                                   "hits": 0, "graded": 0})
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
                            user = rec.get("user", "")
                            report_md = rec.get("report_md", "")
                            fm = rec.get("frontmatter", {})
                            commit = rec.get("commit", head)
                            inbox_path = rec.get("inbox_path", f"data/{ticker}/{jsonl_path.stem}.jsonl")
                            
                            if not DATE_RE.match(date):
                                continue
                            
                            close, chg = parse_price(report_md)
                            n_src = len(rec.get("sources", []))
                            
                            flags = ""
                            if fm.get("backfill") == "true":
                                flags += "b"
                            if fm.get("preliminary") == "true":
                                flags += "p"
                            
                            row = [date, user, round2(rec.get("sentiment_score")),
                                   round2(num(fm.get("lexicon_score"))), n_src,
                                   close, chg, flags, commit]
                            by_ticker[ticker].append(row)
                            prev = by_date[date].get(ticker)
                            if prev is None or user == "rahiakil-grokbot" and prev[1] != "rahiakil-grokbot":
                                by_date[date][ticker] = [ticker, row[2], chg, close, user]
                            c = contrib[user]
                            c["reports"] += 1
                            c["tickers"].add(ticker)
                            c["days"].add(date)
                            total += 1
                        except (json.JSONDecodeError, KeyError):
                            continue
            except OSError:
                continue
    
    # Read from inbox (per-day format)
    for ddir in sorted(p for p in DATA.iterdir() if p.is_dir() and DATE_RE.match(p.name)):
        for tdir in sorted(p for p in ddir.iterdir() if p.is_dir()):
            for rep in sorted(tdir.glob("report.*.md")):
                user = rep.name[len("report."):-len(".md")]
                try:
                    text = rep.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                fm = parse_front(text)
                close, chg = parse_price(text)
                n_src = 0
                src = tdir / f"sources.{user}.json"
                if src.is_file():
                    try:
                        n_src = len(json.loads(src.read_text(encoding="utf-8")).get("sources", []))
                    except Exception:
                        n_src = 0
                flags = ""
                if fm.get("backfill") == "true":
                    flags += "b"
                if fm.get("preliminary") == "true":
                    flags += "p"
                rel = f"data/{ddir.name}/{tdir.name}/{rep.name}"
                row = [ddir.name, user, round2(num(fm.get("sentiment_score"))),
                       round2(num(fm.get("lexicon_score"))), n_src,
                       close, chg, flags, commits.get(rel, head)]
                by_ticker[tdir.name].append(row)
                prev = by_date[ddir.name].get(tdir.name)
                if prev is None or user == "rahiakil-grokbot" and prev[1] != "rahiakil-grokbot":
                    by_date[ddir.name][tdir.name] = [tdir.name, row[2], chg, close, user]
                c = contrib[user]
                c["reports"] += 1
                c["tickers"].add(tdir.name)
                c["days"].add(ddir.name)
                total += 1

    # Direction hit rate: did the report's score sign match the NEXT session's move?
    for ticker, rows in by_ticker.items():
        rows.sort(key=lambda r: (r[0], r[1]))
        days = sorted({r[0] for r in rows})
        nxt = {d: days[i + 1] for i, d in enumerate(days[:-1])
               if (datetime.fromisoformat(days[i + 1]) - datetime.fromisoformat(d)).days <= 4}
        move = {}
        for r in rows:
            if r[6] is not None:
                move.setdefault(r[0], r[6])
        for r in rows:
            s = r[2]
            nd = nxt.get(r[0])
            if s is None or abs(s) < 0.05 or nd is None or move.get(nd) in (None, 0):
                continue
            c = contrib[r[1]]
            c["graded"] += 1
            if (s > 0) == (move[nd] > 0):
                c["hits"] += 1

    for ticker, rows in by_ticker.items():
        (out / "data" / "t" / f"{ticker}.json").write_text(
            json.dumps({"t": ticker, "cols": ["date", "user", "score", "lexicon", "sources",
                                              "close", "chg", "flags", "commit"],
                        "rows": rows}, separators=(",", ":")), encoding="utf-8")
    for d, m in by_date.items():
        (out / "data" / "d" / f"{d}.json").write_text(
            json.dumps({"d": d, "cols": ["ticker", "score", "chg", "close", "user"],
                        "rows": sorted(m.values())}, separators=(",", ":")), encoding="utf-8")

    rep_path = ROOT / "sim" / "reputation.json"
    sim_rep = []
    if rep_path.is_file():
        try:
            for k, v in json.loads(rep_path.read_text()).get("contributors", {}).items():
                sim_rep.append({"user": k, "reputation": v.get("reputation"),
                                "passes": v.get("passes"), "failures": v.get("failures")})
        except Exception:
            pass
    sim_rep.sort(key=lambda x: -(x["reputation"] or 0))
    board = []
    for u, c in contrib.items():
        board.append({"user": u, "reports": c["reports"], "tickers": len(c["tickers"]),
                      "days": len(c["days"]), "graded": c["graded"],
                      "hit_rate": round(c["hits"] / c["graded"], 4) if c["graded"] else None})
    board.sort(key=lambda x: -x["reports"])
    (out / "data" / "leaderboard.json").write_text(json.dumps(
        {"contributors": board, "trust_simulation": sim_rep,
         "note": "hit_rate = share of non-neutral scores (|score| >= 0.05) whose sign matched "
                 "the next ledger session's close-to-close move for that ticker."},
        indent=1), encoding="utf-8")

    dates = sorted(by_date)
    meta = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "head": head, "repo": "rahiakil/agents-unite", "reports": total,
        "tickers": sorted((t, len(r), r[-1][0]) for t, r in by_ticker.items()),
        "dates": [[d, len(by_date[d])] for d in dates],
        "contributors": len(contrib),
        # Flat counts for README badges (shields.io dynamic JSON).
        "ticker_count": len(by_ticker), "day_count": len(dates),
        "first_day": dates[0] if dates else None, "last_day": dates[-1] if dates else None,
        "reports_label": f"{total:,}",
    }
    (out / "data" / "meta.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8")
    print(f"explorer index: {total} reports, {len(by_ticker)} tickers, {len(dates)} days -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
