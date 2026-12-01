"""Ledger sentiment vs forward returns, for the 15-day learnings report.

Reads every data/DATE/TICKER/report.rahiakil-grokbot.md, takes sentiment_score,
lexicon_score, score_source, backfill and the Close from the Price Snapshot, and
measures sentiment on session D against close-to-close returns from D to the next
ledger session (1 day) and to the fifth ledger session after D (5 days).
Same-day returns are never used. Returns are market adjusted by subtracting the
cross-sectional mean of that date. Standard library only.

    python3 research/learnings/forward_returns.py --from 2026-11-16 --to 2026-11-30 --out out.json
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

FM = re.compile(r"^---\n(.*?)\n---\n", re.S)
CLOSE = re.compile(r"^\|\s*Close\s*\|\s*([0-9.,]+)\s*\|", re.M)


def parse(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    m = FM.match(text)
    if not m:
        return None
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    c = CLOSE.search(text)
    try:
        meta["close"] = float(c.group(1).replace(",", "")) if c else None
        meta["sentiment_score"] = float(meta.get("sentiment_score", "nan"))
        meta["lexicon_score"] = float(meta.get("lexicon_score", meta["sentiment_score"]))
    except ValueError:
        return None
    return meta


def rank(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2.0
        i = j + 1
    return r


def pearson(x, y):
    if len(x) < 3:
        return None
    mx, my = st.fmean(x), st.fmean(y)
    sx = math.sqrt(sum((a - mx) ** 2 for a in x))
    sy = math.sqrt(sum((b - my) ** 2 for b in y))
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy)


def spearman(x, y):
    return pearson(rank(x), rank(y))


def summarize(rows, key, horizon):
    """rows: dicts with date, score, adj return. Returns stats."""
    rows = [r for r in rows if r.get(horizon) is not None]
    out = {"pairs": len(rows), "days": len({r["date"] for r in rows}),
           "tickers": len({r["ticker"] for r in rows})}
    if len(rows) < 3:
        return out
    x = [r[key] for r in rows]
    y = [r[horizon] for r in rows]
    out["pooled_spearman"] = round(spearman(x, y) or 0.0, 4)
    by_day = defaultdict(list)
    for r in rows:
        by_day[r["date"]].append(r)
    ics = []
    for d, rs in sorted(by_day.items()):
        if len(rs) >= 10:
            ic = spearman([r[key] for r in rs], [r[horizon] for r in rs])
            if ic is not None:
                ics.append((d, ic))
    if ics:
        vals = [v for _, v in ics]
        out["ic_days"] = len(vals)
        out["mean_daily_ic"] = round(st.fmean(vals), 4)
        if len(vals) <= 15:
            out["daily_ic"] = {d: round(v, 4) for d, v in ics}
        if len(vals) > 1 and st.pstdev(vals) > 0:
            out["ic_t"] = round(st.fmean(vals) / (st.stdev(vals) / math.sqrt(len(vals))), 2)
        if horizon == "r5" and len(vals) >= 10:
            sub = vals[::5]
            if len(sub) > 2:
                out["ic_t_nonoverlap_every5"] = round(st.fmean(sub) / (st.stdev(sub) / math.sqrt(len(sub))), 2)
                out["ic_days_nonoverlap"] = len(sub)
    strong = [r for r in rows if abs(r[key]) > 0.1]
    if strong:
        hits = sum(1 for r in strong if (r[key] > 0) == (r[horizon] > 0))
        out["hit_rate_abs_gt_0_1"] = round(hits / len(strong), 4)
        out["hit_n"] = len(strong)
    for name, f in (("bearish_lt_-0.1", lambda s: s < -0.1), ("neutral", lambda s: -0.1 <= s <= 0.1), ("bullish_gt_0.1", lambda s: s > 0.1)):
        b = [r[horizon] for r in rows if f(r[key])]
        if b:
            out[f"mean_adj_bp_{name}"] = round(st.fmean(b) * 1e4, 2)
            out[f"n_{name}"] = len(b)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--from", dest="start", default="2026-11-16")
    ap.add_argument("--to", dest="end", default="2026-11-30")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--extra-closes", type=Path, default=None,
                    help="JSON {ticker: {date: close}} (for example Yahoo daily bars) used only for sessions after the last ledger session and not after --to, so forward returns can reach past the newest ledger day")
    a = ap.parse_args(argv)

    cal = sorted(p.name for p in a.data.iterdir() if p.is_dir() and re.match(r"\d{4}-\d{2}-\d{2}$", p.name))
    reports = {}
    per_date = {}
    for d in cal:
        c = Counter()
        for rp in (a.data / d).glob("*/report.rahiakil-grokbot.md"):
            m = parse(rp)
            if not m or m.get("close") is None or math.isnan(m["sentiment_score"]):
                c["unparsed"] += 1
                continue
            t = rp.parent.name
            reports[(d, t)] = m
            c["reports"] += 1
            c["backfill" if m.get("backfill") == "true" else "live"] += 1
            c["src_" + m.get("score_source", "?")] += 1
            if m["sentiment_score"] == 0:
                c["zero_score"] += 1
        others = Counter(p.name.split(".", 1)[1].rsplit(".", 1)[0] for p in (a.data / d).glob("*/report.*.md") if not p.name.endswith("rahiakil-grokbot.md"))
        c["persona_reports"] = sum(others.values())
        per_date[d] = dict(c)
    # ledger calendar = dates with at least 50 grokbot reports
    tcal = [d for d in cal if per_date[d].get("reports", 0) >= 50]
    closes = {k: m["close"] for k, m in reports.items()}
    extra_sessions = []
    if a.extra_closes:
        extra = json.loads(a.extra_closes.read_text())
        dates = sorted({d for v in extra.values() for d in (v or {}) if tcal[-1] < d <= a.end})
        for d in dates:
            tcal.append(d)
            extra_sessions.append(d)
            for t, v in extra.items():
                if v and v.get(d):
                    closes[(d, t)] = float(v[d])
    idx = {d: i for i, d in enumerate(tcal)}
    rows = []
    for (d, t), m in reports.items():
        if d not in idx:
            continue
        i = idx[d]
        r = {"date": d, "ticker": t, "s": m["sentiment_score"], "lex": m["lexicon_score"],
             "live": m.get("backfill") != "true", "src": m.get("score_source", "?")}
        for h, k in (("r1", 1), ("r5", 5)):
            j = i + k
            if j < len(tcal) and (tcal[j], t) in closes:
                c0, c1 = m["close"], closes[(tcal[j], t)]
                ret = c1 / c0 - 1 if c0 > 0 else None
                r[h] = ret if ret is not None and abs(ret) < 1.0 else None  # drop >100% moves as data errors
            else:
                r[h] = None
        rows.append(r)
    # market adjust
    for h in ("r1", "r5"):
        by = defaultdict(list)
        for r in rows:
            if r[h] is not None:
                by[r["date"]].append(r[h])
        mean = {d: st.fmean(v) for d, v in by.items()}
        for r in rows:
            if r[h] is not None:
                r[h] = r[h] - mean[r["date"]]

    def sel(f):
        return [r for r in rows if f(r)]

    win = lambda r: a.start <= r["date"] <= a.end
    result = {
        "calendar_first": tcal[0], "calendar_last": tcal[-1], "calendar_sessions": len(tcal),
        "total_grokbot_reports": len(reports),
        "extra_close_sessions": extra_sessions,
        "per_date_window": {d: per_date[d] for d in cal if a.start <= d <= a.end},
        "zero_score_share_all": round(sum(1 for r in rows if r["s"] == 0) / len(rows), 4),
        "zero_score_share_window": round(sum(1 for r in rows if r["s"] == 0 and win(r)) / max(1, len(sel(win))), 4),
        "tests": {},
    }
    groups = {
        "window_all": win,
        "window_live": lambda r: win(r) and r["live"],
        "cumulative_all": lambda r: True,
        "cumulative_live": lambda r: r["live"],
        "cumulative_backfill": lambda r: not r["live"],
        "cumulative_llm_review": lambda r: r["src"] == "llm-review",
        "cumulative_lexicon_source": lambda r: r["src"] == "lexicon",
        "cumulative_nonzero": lambda r: r["s"] != 0,
        "cumulative_2025": lambda r: r["date"] < "2026-01-01",
        "cumulative_2026": lambda r: r["date"] >= "2026-01-01",
    }
    for g, f in groups.items():
        rs = sel(f)
        result["tests"][g] = {
            "sentiment_vs_r1": summarize(rs, "s", "r1"),
            "sentiment_vs_r5": summarize(rs, "s", "r5"),
            "lexicon_vs_r1": summarize(rs, "lex", "r1"),
        }
    js = json.dumps(result, indent=1, sort_keys=True)
    if a.out:
        a.out.write_text(js + "\n")
    print(js)


if __name__ == "__main__":
    main()
