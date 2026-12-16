"""Ledger sentiment vs forward returns, for the storage layout after 2026-12-06.

Same method as forward_returns.py (next-day and 5-day close-to-close returns,
never same day, market adjusted by the cross-sectional mean of each date), but
it reads every record through scripts/ledger_format.iter_ledger_records(), so
frozen year files, daily shards and the inbox are all included once.

    python3 research/learnings/forward_returns_ledger.py --from 2026-12-01 --to 2026-12-15 --out out.json

--cache FILE writes (or, if it exists, reads) a compact JSONL extract so reruns
skip the 5 GB scan. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from forward_returns import summarize  # noqa: E402

CLOSE = re.compile(r"^\|\s*Close\s*\|\s*([0-9.,]+)\s*\|", re.M)
GROK = "rahiakil-grokbot"


def extract(data: Path):
    import ledger_format as lf
    for rec in lf.iter_ledger_records(data):
        md = rec.get("report_md") or ""
        fm = rec.get("frontmatter") or lf.parse_frontmatter(md)
        c = CLOSE.search(md)
        yield {"d": rec.get("date"), "t": rec.get("ticker"), "u": rec.get("user"),
               "s": rec.get("sentiment_score"),
               "c": float(c.group(1).replace(",", "")) if c else None,
               "bf": str(fm.get("backfill")), "pre": str(fm.get("preliminary")),
               "ss": fm.get("score_source"), "ca": fm.get("collected_at") or fm.get("generated_at")}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--from", dest="start", required=True)
    ap.add_argument("--to", dest="end", required=True)
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)

    if a.cache and a.cache.exists():
        recs = [json.loads(line) for line in a.cache.open()]
    else:
        recs = list(extract(a.data))
        if a.cache:
            with a.cache.open("w") as f:
                for r in recs:
                    f.write(json.dumps(r) + "\n")

    reports, per_date = {}, defaultdict(Counter)
    for r in recs:
        d = r["d"]
        if r["u"] != GROK:
            per_date[d]["persona_reports"] += 1
            continue
        if r["c"] is None or r["s"] is None:
            per_date[d]["unparsed"] += 1
            continue
        reports[(d, r["t"])] = r
        c = per_date[d]
        c["reports"] += 1
        c["backfill" if r["bf"] == "true" else "live"] += 1
        c["preliminary"] += r["pre"] == "true"
        c["zero_score"] += r["s"] == 0
    tcal = sorted(d for d, c in per_date.items() if c.get("reports", 0) >= 50)
    idx = {d: i for i, d in enumerate(tcal)}
    rows = []
    for (d, t), m in reports.items():
        i = idx.get(d)
        if i is None:
            continue
        row = {"date": d, "ticker": t, "s": float(m["s"]), "live": m["bf"] != "true",
               "pre": m["pre"] == "true", "src": m["ss"]}
        for h, k in (("r1", 1), ("r5", 5)):
            j = i + k
            nxt = reports.get((tcal[j], t)) if j < len(tcal) else None
            if nxt and m["c"] > 0:
                ret = nxt["c"] / m["c"] - 1
                row[h] = ret if abs(ret) < 1.0 else None
            else:
                row[h] = None
        rows.append(row)
    for h in ("r1", "r5"):
        by = defaultdict(list)
        for r in rows:
            if r[h] is not None:
                by[r["date"]].append(r[h])
        mean = {d: st.fmean(v) for d, v in by.items()}
        for r in rows:
            if r[h] is not None:
                r[h] -= mean[r["date"]]

    win = lambda r: a.start <= r["date"] <= a.end
    groups = {
        "window_all": win,
        "window_live": lambda r: win(r) and r["live"],
        "window_nonzero": lambda r: win(r) and r["s"] != 0,
        "window_not_preliminary": lambda r: win(r) and not r["pre"],
        "cumulative_all": lambda r: True,
        "cumulative_nonzero": lambda r: r["s"] != 0,
        "cumulative_not_preliminary": lambda r: not r["pre"],
        "cumulative_live": lambda r: r["live"],
        "cumulative_llm_review": lambda r: r["src"] == "llm-review",
    }
    for y in sorted({r["date"][:4] for r in rows}):
        groups[f"year_{y}"] = (lambda yy: (lambda r: r["date"][:4] == yy))(y)
    result = {
        "calendar_first": tcal[0], "calendar_last": tcal[-1], "calendar_sessions": len(tcal),
        "total_grokbot_reports": len(reports), "total_records": len(recs),
        "per_date_window": {d: dict(per_date[d]) for d in sorted(per_date) if a.start <= d <= a.end},
        "zero_score_share_all": round(sum(r["s"] == 0 for r in rows) / len(rows), 4),
        "zero_score_share_window": round(sum(r["s"] == 0 for r in rows if win(r)) / max(1, sum(1 for r in rows if win(r))), 4),
        "tests": {},
    }
    for g, f in groups.items():
        rs = [r for r in rows if f(r)]
        result["tests"][g] = {"sentiment_vs_r1": summarize(rs, "s", "r1"),
                              "sentiment_vs_r5": summarize(rs, "s", "r5")}
    js = json.dumps(result, indent=1, sort_keys=True)
    if a.out:
        a.out.write_text(js + "\n")
    print(js)


if __name__ == "__main__":
    main()
