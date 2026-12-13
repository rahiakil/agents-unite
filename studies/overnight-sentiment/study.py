#!/usr/bin/env python3
"""Does overnight headline sentiment predict next-day moves for S&P 500 stocks?

Reproduce:  python3 studies/overnight-sentiment/study.py
            python3 studies/overnight-sentiment/study.py --naive   (leaky version)
Needs only the Python standard library and network access to the Yahoo chart
API for daily prices (cached in studies/overnight-sentiment/.prices/).

Method (point in time):
  * Headlines come from every sources.rahiakil-grokbot.json in data/, pooled per
    ticker and de-duplicated by URL. Only headlines with a full publish
    timestamp are used; date-only items are dropped.
  * Each headline already carries a lexicon label (bullish, bearish, neutral)
    written at collection time. Price never fed that label.
  * About 70 percent of Google News items carry only a date (encoded as
    midnight Pacific). They count as published at 23:59:59 Pacific that day,
    the same rule the collector uses for its news cutoff.
  * Overnight window for session D+1: published after the 4:00 pm ET close of
    session D and at or before the 9:30 am ET open of session D+1.
  * Signal = (bullish - bearish) / headlines in the window. Needs >= 1 headline.
  * Outcomes from Yahoo daily bars, market adjusted by subtracting the
    equal-weight mean across all tickers with a bar that day:
      gap     = open(D+1) / close(D) - 1       (not tradable from the signal)
      day     = close(D+1) / open(D+1) - 1     (tradable: act at the open)
  * A second, report-level test uses each report's sentiment_score on D against
    close(D+1)/close(D) - 1, only for backfilled reports whose news cutoff is
    the close of D (live reports were sometimes collected a day late).
"""
from __future__ import annotations

import json
import math
import random
import re
import statistics as st
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA = ROOT / "data"
CACHE = HERE / ".prices"
USER = "rahiakil-grokbot"
TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(Z|[+-]\d{2}:\d{2})")
NAIVE = "--naive" in sys.argv  # reproduce the leaky midnight-timestamp version
UA = "Mozilla/5.0 (agents-unite study; +https://github.com/rahiakil/agents-unite)"


def et_offset(d: date) -> int:
    """Hours from UTC to US Eastern for date d (DST: 2nd Sun Mar to 1st Sun Nov)."""
    mar = date(d.year, 3, 8)
    dst_start = mar + timedelta(days=(6 - mar.weekday()) % 7)
    nov = date(d.year, 11, 1)
    dst_end = nov + timedelta(days=(6 - nov.weekday()) % 7)
    return -4 if dst_start <= d < dst_end else -5


def et_time(d: date, h: int, m: int) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=timezone.utc) - timedelta(hours=et_offset(d))


def pt_offset(d: date) -> int:
    return et_offset(d) - 3


def effective_time(ts: datetime) -> datetime:
    """Google News gives many items only a date, encoded as midnight Pacific.
    Those may have been published any time that day, so, like the collector,
    treat them as known only at 23:59:59 Pacific. Using midnight instead would
    leak the next session's news into the overnight window."""
    if NAIVE:
        return ts
    loc = ts + timedelta(hours=pt_offset(ts.date()))
    if loc.hour == 0 and loc.minute == 0 and loc.second == 0:
        return ts + timedelta(hours=23, minutes=59, seconds=59)
    return ts


def _take_headline(heads, ticker, source):
    if source.get("type") != "news" or not source.get("url"):
        return
    match = TS_RE.search(source.get("snippet") or "")
    if not match:
        return
    ts = datetime.fromisoformat(match.group(1) + ("+00:00" if match.group(2) == "Z" else match.group(2)))
    ts = effective_time(ts.astimezone(timezone.utc))
    heads[ticker].setdefault(source["url"], (ts, source.get("sentiment", "neutral")))


def load_headlines():
    """Headlines from inbox source files plus year files and daily shards."""
    heads: dict[str, dict[str, tuple]] = defaultdict(dict)
    reports: dict[tuple[str, str], float] = {}
    for src in sorted(DATA.glob(f"*/*/sources.{USER}.json")):
        try:
            payload = json.loads(src.read_text(encoding="utf-8"))
        except Exception:
            continue
        ticker = src.parent.name
        for source in payload.get("sources", []):
            _take_headline(heads, ticker, source)
        rep = src.with_name(f"report.{USER}.md")
        if payload.get("backfill") and rep.is_file():
            text = rep.read_text(encoding="utf-8")
            match = re.search(r"^sentiment_score:\s*([-\d.]+)", text, re.M)
            prelim = re.search(r"^preliminary:\s*true", text, re.M)
            if match and not prelim:
                reports[(ticker, src.parent.parent.name)] = float(match.group(1))
    sys.path.insert(0, str(ROOT / "scripts"))
    from ledger_format import iter_ledger_records  # noqa: E402

    for rec in iter_ledger_records(DATA):
        if rec.get("user") != USER or rec.get("_origin") == "inbox":
            continue
        ticker = rec.get("ticker") or ""
        for source in rec.get("sources") or []:
            if isinstance(source, dict):
                _take_headline(heads, ticker, source)
        fm = rec.get("frontmatter") or {}
        if fm.get("backfill") == "true" and fm.get("preliminary") != "true":
            score = rec.get("sentiment_score")
            if isinstance(score, (int, float)) and not isinstance(score, bool):
                reports.setdefault((ticker, rec.get("date") or ""), float(score))
    return heads, [(ticker, day, score) for (ticker, day), score in reports.items()]


def fetch_prices(ticker: str) -> dict[str, tuple[float, float]]:
    CACHE.mkdir(exist_ok=True)
    f = CACHE / f"{ticker}.json"
    if f.is_file() and time.time() - f.stat().st_mtime < 86400:
        raw = json.loads(f.read_text())
    else:
        sym = ticker.replace(".", "-")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=2y&interval=1d"
        raw = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                raw = json.loads(urllib.request.urlopen(req, timeout=30).read())
                break
            except Exception:
                time.sleep(2 + attempt * 3)
        if raw is None:
            return {}
        f.write_text(json.dumps(raw))
    try:
        r = raw["chart"]["result"][0]
        q = r["indicators"]["quote"][0]
        off = r.get("meta", {}).get("gmtoffset", -18000)
        out = {}
        for ts, o, c in zip(r["timestamp"], q["open"], q["close"]):
            if o and c:
                d = datetime.fromtimestamp(ts + off, tz=timezone.utc).date().isoformat()
                out[d] = (o, c)
        return out
    except Exception:
        return {}


def net(labs):
    return (labs.count("bullish") - labs.count("bearish")) / len(labs)


def residual(rows, y, x):
    """Per-day OLS residual of y on x, so a test can hold the opening gap fixed."""
    by = defaultdict(list)
    for r in rows:
        by[r["day"]].append(r)
    out = []
    for rs in by.values():
        if len(rs) < 3:
            continue
        mx, my = st.fmean(r[x] for r in rs), st.fmean(r[y] for r in rs)
        vx = sum((r[x] - mx) ** 2 for r in rs)
        b = sum((r[x] - mx) * (r[y] - my) for r in rs) / vx if vx else 0
        out += [{**r, "resid": r[y] - my - b * (r[x] - mx)} for r in rs]
    return out


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2
        i = j + 1
    return r


def pearson(a, b):
    if len(a) < 3:
        return float("nan")
    ma, mb = st.fmean(a), st.fmean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else float("nan")


def daily_ic(rows, key):
    """Spearman correlation per day, then mean and t-stat across days (Fama-MacBeth style)."""
    by = defaultdict(list)
    for r in rows:
        by[r["day"]].append(r)
    ics = []
    for d, rs in by.items():
        if len(rs) >= 20:
            ics.append(pearson(ranks([r["signal"] for r in rs]), ranks([r[key] for r in rs])))
    ics = [x for x in ics if not math.isnan(x)]
    if len(ics) < 2:
        return {"days": len(ics), "mean_ic": None, "t": None}
    m, s = st.fmean(ics), st.stdev(ics)
    return {"days": len(ics), "mean_ic": round(m, 4), "t": round(m / (s / math.sqrt(len(ics))), 2) if s else None}


def buckets(rows, key):
    out = {}
    for name, f in (("bearish (< -0.1)", lambda s: s < -0.1), ("neutral", lambda s: -0.1 <= s <= 0.1),
                    ("bullish (> 0.1)", lambda s: s > 0.1)):
        v = [r[key] for r in rows if f(r["signal"])]
        out[name] = {"n": len(v), "mean_bp": round(st.fmean(v) * 1e4, 2) if v else None,
                     "se_bp": round(st.stdev(v) / math.sqrt(len(v)) * 1e4, 2) if len(v) > 1 else None}
    return out


def hit_rate(rows, key):
    v = [(r["signal"] > 0) == (r[key] > 0) for r in rows if abs(r["signal"]) > 0.1 and r[key] != 0]
    return {"n": len(v), "hit": round(sum(v) / len(v), 4) if v else None}


def bar_svg(path: Path, title: str, data: dict, note: str):
    labels = list(data)
    vals = [data[k]["mean_bp"] or 0 for k in labels]
    ses = [data[k]["se_bp"] or 0 for k in labels]
    W, H, pad = 640, 320, 60
    lim = max([abs(v) + 2 * s for v, s in zip(vals, ses)] + [1])
    mid = H / 2 + 10
    sc = (H / 2 - 50) / lim
    bw = (W - 2 * pad) / len(labels) * 0.5
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="sans-serif">',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             f'<text x="{W/2}" y="24" text-anchor="middle" font-size="16" font-weight="bold">{title}</text>',
             f'<line x1="{pad}" x2="{W-pad}" y1="{mid}" y2="{mid}" stroke="#888"/>']
    colors = ["#cf222e", "#8c959f", "#1a7f37"]
    for i, (k, v, s) in enumerate(zip(labels, vals, ses)):
        cx = pad + (W - 2 * pad) / len(labels) * (i + 0.5)
        h = v * sc
        y = mid - h if h > 0 else mid
        parts.append(f'<rect x="{cx-bw/2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{abs(h):.1f}" fill="{colors[i % 3]}"/>')
        parts.append(f'<line x1="{cx}" x2="{cx}" y1="{mid-(v+2*s)*sc:.1f}" y2="{mid-(v-2*s)*sc:.1f}" stroke="#333"/>')
        parts.append(f'<text x="{cx}" y="{H-36}" text-anchor="middle" font-size="12">{k.replace("<", "&lt;").replace(">", "&gt;")}</text>')
        parts.append(f'<text x="{cx}" y="{H-20}" text-anchor="middle" font-size="12">{v:+.1f} bp, n={data[k]["n"]:,}</text>')
    parts.append(f'<text x="{W/2}" y="{H-4}" text-anchor="middle" font-size="11" fill="#555">{note}</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts), encoding="utf-8")


def main() -> int:
    heads, reports = load_headlines()
    tickers = sorted(heads)
    print(f"{len(tickers)} tickers, {sum(len(v) for v in heads.values()):,} timestamped headlines", file=sys.stderr)
    prices = {}
    for i, t in enumerate(tickers):
        prices[t] = fetch_prices(t)
        if i % 50 == 0:
            print(f"prices {i}/{len(tickers)}", file=sys.stderr)
    # Trading days = union of bar dates; market mean per day for adjustment.
    days = sorted({d for p in prices.values() for d in p})
    nxt = {d: days[i + 1] for i, d in enumerate(days[:-1])}
    prev = {d: days[i - 1] for i, d in enumerate(days) if i}
    gap_mkt, day_mkt, cc_mkt = defaultdict(list), defaultdict(list), defaultdict(list)
    for t, p in prices.items():
        for d, d1 in nxt.items():
            if d in p and d1 in p:
                gap_mkt[d1].append(p[d1][0] / p[d][1] - 1)
                day_mkt[d1].append(p[d1][1] / p[d1][0] - 1)
                cc_mkt[d1].append(p[d1][1] / p[d][1] - 1)
    gap_m = {d: st.fmean(v) for d, v in gap_mkt.items() if len(v) > 50}
    day_m = {d: st.fmean(v) for d, v in day_mkt.items() if len(v) > 50}
    cc_m = {d: st.fmean(v) for d, v in cc_mkt.items() if len(v) > 50}

    rows = []
    for t in tickers:
        p = prices.get(t) or {}
        by_day = defaultdict(list)
        for url, (ts, lab) in heads[t].items():
            by_day[ts].append(lab)
        items = sorted(heads[t].values())
        for d, d1 in nxt.items():
            if d not in p or d1 not in p or d1 not in gap_m:
                continue
            lo = et_time(date.fromisoformat(d), 16, 0)
            hi = et_time(date.fromisoformat(d1), 9, 30)
            early = et_time(date.fromisoformat(d1), 4, 0)
            labs = [lab for ts, lab in items if lo < ts <= hi]
            if not labs:
                continue
            o1, c1 = p[d1]
            c0 = p[d][1]
            row = {"ticker": t, "day": d1, "n_head": len(labs), "signal": net(labs),
                   "gap": (o1 / c0 - 1) - gap_m[d1], "intraday": (c1 / o1 - 1) - day_m[d1]}
            # Robustness windows
            e = [lab for ts, lab in items if lo < ts <= early]
            row["signal_early"] = net(e) if e else None
            prv = prev.get(d)
            if prv:
                lo0 = et_time(date.fromisoformat(prv), 16, 0)
                pl = [lab for ts, lab in items if lo0 < ts <= et_time(date.fromisoformat(d), 9, 30)]
                row["signal_prev_night"] = net(pl) if pl else None
            same = [lab for ts, lab in items if hi < ts <= et_time(date.fromisoformat(d1), 16, 0)]
            row["signal_same_day"] = net(same) if same else None
            rows.append(row)
    rows = [r for r in rows if abs(r["gap"]) < 0.5 and abs(r["intraday"]) < 0.5]

    rep_rows = []
    for t, d, s in reports:
        p = prices.get(t) or {}
        d1 = nxt.get(d)
        if d in p and d1 in p and d1 in cc_m:
            r = p[d1][1] / p[d][1] - 1 - cc_m[d1]
            if abs(r) < 0.5:
                rep_rows.append({"ticker": t, "day": d1, "signal": s, "next_cc": r})

    ov_days = sorted({r["day"] for r in rows})
    res = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overnight": {
            "observations": len(rows), "tickers": len({r["ticker"] for r in rows}),
            "sessions": len(ov_days), "first": ov_days[0] if ov_days else None, "last": ov_days[-1] if ov_days else None,
            "median_headlines": st.median([r["n_head"] for r in rows]) if rows else None,
            "gap": {"ic": daily_ic(rows, "gap"), "buckets": buckets(rows, "gap"), "hit": hit_rate(rows, "gap")},
            "intraday": {"ic": daily_ic(rows, "intraday"), "buckets": buckets(rows, "intraday"),
                         "hit": hit_rate(rows, "intraday")},
        },
        "report_level": {
            "observations": len(rep_rows), "sessions": len({r["day"] for r in rep_rows}),
            "next_close_to_close": {"ic": daily_ic(rep_rows, "next_cc"),
                                    "buckets": buckets(rep_rows, "next_cc"), "hit": hit_rate(rep_rows, "next_cc")},
        },
    }
    # Placebo: shuffle signals within each day; the IC should be near zero.
    rnd = random.Random(7)
    by = defaultdict(list)
    for r in rows:
        by[r["day"]].append(r)
    plac = []
    for d, rs in by.items():
        sigs = [r["signal"] for r in rs]
        rnd.shuffle(sigs)
        plac += [{**r, "signal": s} for r, s in zip(rs, sigs)]
    res["overnight"]["placebo_intraday_ic"] = daily_ic(plac, "intraday")

    def sub(key):
        return [{**r, "signal": r[key]} for r in rows if r.get(key) is not None]
    early = sub("signal_early")
    prevn = sub("signal_prev_night")
    same = sub("signal_same_day")
    res["robustness"] = {
        "intraday_given_gap": daily_ic(residual(rows, "intraday", "gap"), "resid"),
        "early_window_to_4am": {"n": len(early), "gap": daily_ic(early, "gap"), "intraday": daily_ic(early, "intraday"),
                                "intraday_given_gap": daily_ic(residual(early, "intraday", "gap"), "resid")},
        "previous_night_headlines": {"n": len(prevn), "intraday": daily_ic(prevn, "intraday")},
        "same_session_headlines": {"n": len(same), "intraday": daily_ic(same, "intraday")},
    }

    res["naive_timestamps"] = NAIVE
    (HERE / ("results-naive.json" if NAIVE else "results.json")).write_text(json.dumps(res, indent=1), encoding="utf-8")
    if NAIVE:
        print(json.dumps(res, indent=1))
        return 0
    ch = HERE / "charts"
    ch.mkdir(exist_ok=True)
    o = res["overnight"]
    bar_svg(ch / "gap.svg", "Overnight headlines vs the opening gap", o["gap"]["buckets"],
            "Market-adjusted open(D+1)/close(D), mean with 2 standard error bars")
    bar_svg(ch / "intraday.svg", "Overnight headlines vs the next session (open to close)",
            o["intraday"]["buckets"], "Market-adjusted close(D+1)/open(D+1), mean with 2 standard error bars")
    bar_svg(ch / "report-next-day.svg", "Report sentiment on D vs close-to-close D+1",
            res["report_level"]["next_close_to_close"]["buckets"],
            "Backfilled point-in-time reports only, market adjusted")
    naive = HERE / "results-naive.json"
    if naive.is_file():
        nv = json.loads(naive.read_text())["overnight"]["intraday"]["ic"]
        ic_svg(ch / "leak.svg", [("Naive timestamps", nv), ("Point in time", o["intraday"]["ic"]),
                                  ("Shuffled placebo", o["placebo_intraday_ic"])])
    print(json.dumps(res, indent=1))
    return 0


def ic_svg(path: Path, items):
    W, H, pad = 640, 320, 70
    lim = 0.1
    mid = H - 80
    sc = (mid - 50) / lim
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="sans-serif">',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             f'<text x="{W/2}" y="24" text-anchor="middle" font-size="16" font-weight="bold">'
             'Mean daily rank IC: overnight headlines vs next session</text>',
             f'<line x1="{pad}" x2="{W-pad}" y1="{mid}" y2="{mid}" stroke="#888"/>']
    colors = ["#cf222e", "#0969da", "#8c959f"]
    bw = (W - 2 * pad) / len(items) * 0.5
    for i, (name, ic) in enumerate(items):
        v = ic["mean_ic"] or 0
        cx = pad + (W - 2 * pad) / len(items) * (i + 0.5)
        h = max(v, -0.02) * sc
        y = mid - h if h > 0 else mid
        parts.append(f'<rect x="{cx-bw/2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{max(abs(h), 1):.1f}" fill="{colors[i % 3]}"/>')
        parts.append(f'<text x="{cx}" y="{y-6:.1f}" text-anchor="middle" font-size="13">{v:+.3f} (t={ic["t"]})</text>')
        parts.append(f'<text x="{cx}" y="{mid+22}" text-anchor="middle" font-size="13">{name}</text>')
    parts.append(f'<text x="{W/2}" y="{H-12}" text-anchor="middle" font-size="11" fill="#555">'
                 'Naive reads date-only items as midnight, so later news leaks into the window.</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
