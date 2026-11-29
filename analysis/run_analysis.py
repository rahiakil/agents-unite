#!/usr/bin/env python3
"""Deterministic analysis for one 'Analysis request' issue. No model, no tokens.

Reads the ledger's static JSON API (api/build_api.py output, served on GitHub
Pages) and, for backtraces, the committed sources files at the API's head
commit. Writes into --out:

  summary.md      the issue comment ({{ASSET_BASE}} is replaced with the image URL base)
  index.html      the shareable results page
  data.csv, data.parquet   the rows behind every number
  *.png           charts
  request.json    the parsed, bounded request and the data commit

  python3 analysis/run_analysis.py --issue issue.json --out results/12 [--api URL_OR_DIR]
"""
from __future__ import annotations

import argparse
import html
import json
import math
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import request as REQ  # noqa: E402

API = "https://rahiakil.github.io/agents-unite/api/v1"
SITE = "https://rahiakil.github.io/agents-unite"
REPO = "rahiakil/agents-unite"
_CACHE: dict = {}


def get_json(src: str, path: str):
    key = (src, path)
    if key in _CACHE:
        return _CACHE[key]
    if src.startswith("http"):
        req = urllib.request.Request(f"{src.rstrip('/')}/{path}", headers={"User-Agent": "agents-unite-analysis"})
        with urllib.request.urlopen(req, timeout=60) as r:
            val = json.loads(r.read())
    else:
        val = json.loads((Path(src) / path).read_text())
    _CACHE[key] = val
    return val


def frame(tj: dict):
    import pandas as pd
    df = pd.DataFrame(tj["rows"], columns=tj["cols"])
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    df["ret"] = df["chg"]
    df["next_ret"] = df["chg"].shift(-1)
    return df


def fmt(v, n=2, pct=False):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "n/a"
    return f"{v:+.{n}f}%" if pct else f"{v:.{n}f}"


def cumret(chg) -> float | None:
    vals = [c for c in chg if c is not None and not (isinstance(c, float) and math.isnan(c))]
    if not vals:
        return None
    p = 1.0
    for c in vals:
        p *= 1 + c / 100
    return (p - 1) * 100


def sessions_window(api: str, p: dict) -> list[str]:
    dates = [d for d, n in get_json(api, "dates.json")["rows"] if n >= 50]
    end = p["end"] or dates[-1]
    dates = [d for d in dates if d <= end]
    if p.get("start"):
        dates = [d for d in dates if d >= p["start"]]
    elif p.get("sessions"):
        dates = dates[-p["sessions"]:]
    return dates[-REQ.MAX_SESSIONS:]


# ---------------------------------------------------------------- analyses
def a_differential(api, p, plt, out):
    import pandas as pd
    win = sessions_window(api, p)
    if p.get("baseline_start") and p.get("baseline_end"):
        a = [d for d, n in get_json(api, "dates.json")["rows"] if p["baseline_start"] <= d <= p["baseline_end"] and n >= 50]
        b = win
        labels = (f"A {a[0]} to {a[-1]}" if a else "A (empty)", f"B {b[0]} to {b[-1]}")
    else:
        half = len(win) // 2
        a, b = win[:half], win[half:]
        labels = (f"A {a[0]} to {a[-1]}", f"B {b[0]} to {b[-1]}")
    rows, frames = [], []
    for t in p["tickers"]:
        df = frame(get_json(api, f"ticker/{t}.json"))
        df["ticker"] = t
        frames.append(df[df["date"].isin(pd.to_datetime(a + b))])
        for lab, ds in (("A", a), ("B", b)):
            s = df[df["date"].isin(pd.to_datetime(ds))]
            rows.append({"ticker": t, "period": lab, "sessions": len(s), "avg_score": s["score"].mean(),
                         "bullish_share": (s["score"] >= 0.25).mean() if len(s) else None,
                         "headlines_per_session": s["headlines"].mean(), "return_pct": cumret(s["chg"]),
                         "volatility_pct": s["chg"].std(), "avg_vol_ratio": s["vol_ratio"].mean(),
                         "last_pe": s["pe"].dropna().iloc[-1] if s["pe"].notna().any() else None})
    res = pd.DataFrame(rows)
    md = [f"Period {labels[0]} ({len(a)} sessions) vs period {labels[1]} ({len(b)} sessions).", "",
          "| Ticker | Avg score A | Avg score B | Change | Return A | Return B | Headlines/session A | B | Volatility A | B |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for t in p["tickers"]:
        ra, rb = res[(res.ticker == t) & (res.period == "A")].iloc[0], res[(res.ticker == t) & (res.period == "B")].iloc[0]
        md.append(f"| {t} | {fmt(ra.avg_score)} | {fmt(rb.avg_score)} | {fmt(rb.avg_score - ra.avg_score)} | "
                  f"{fmt(ra.return_pct, 1, True)} | {fmt(rb.return_pct, 1, True)} | {fmt(ra.headlines_per_session, 1)} | "
                  f"{fmt(rb.headlines_per_session, 1)} | {fmt(ra.volatility_pct)} | {fmt(rb.volatility_pct)} |")
    if len(p["tickers"]) > 1:
        bb = res[res.period == "B"].set_index("ticker")
        top_s, top_r = bb["avg_score"].idxmax(), bb["return_pct"].idxmax()
        md += ["", f"In period B, {top_s} had both the highest average score and the highest return." if top_s == top_r
               else f"In period B, {top_s} had the highest average score and {top_r} the highest return."]
    data = pd.concat(frames)
    fig, ax = plt.subplots(1, 2, figsize=(11, 4))
    x = range(len(p["tickers"]))
    w = 0.38
    for i, lab in enumerate(("A", "B")):
        s = res[res.period == lab].set_index("ticker").reindex(p["tickers"])
        ax[0].bar([j + (i - 0.5) * w for j in x], s["avg_score"], w, label=labels[i])
        ax[1].bar([j + (i - 0.5) * w for j in x], s["return_pct"], w, label=labels[i])
    for k, title in enumerate(("Average sentiment score", "Cumulative return, %")):
        ax[k].set_xticks(list(x), p["tickers"])
        ax[k].set_title(title)
        ax[k].axhline(0, color="#888", lw=0.6)
    ax[0].legend(fontsize=8)
    save(fig, out / "differential.png")
    ts_chart(data, p["tickers"], plt, out / "timeline.png", split=b[0] if b else None)
    return md, data, ["differential.png", "timeline.png"]


def ts_chart(data, tickers, plt, path, split=None, mark=None):
    fig, ax = plt.subplots(2, 1, figsize=(11, 6), sharex=True)
    for t in tickers:
        s = data[data.ticker == t].sort_values("date")
        if s.empty:
            continue
        c = s["close"].astype(float)
        ax[0].plot(s["date"], c / c.dropna().iloc[0] * 100 if c.notna().any() else c, label=t)
        ax[1].plot(s["date"], s["score"].rolling(5, min_periods=1).mean(), label=t)
    ax[0].set_title("Price, indexed to 100")
    ax[1].set_title("Sentiment score, 5-session average")
    ax[1].axhline(0, color="#888", lw=0.6)
    for a in ax:
        if split is not None:
            a.axvline(__import__("pandas").to_datetime(split), color="#c33", ls="--", lw=0.8)
        if mark is not None:
            a.axvline(__import__("pandas").to_datetime(mark), color="#c33", lw=1)
    ax[0].legend(fontsize=8, ncol=min(5, len(tickers)))
    save(fig, path)


def a_sentiment_returns(api, p, plt, out):
    import pandas as pd
    win = pd.to_datetime(sessions_window(api, p))
    md = ["Next-day return is the following ledger session's close-to-close move. A score is graded only when "
          "|score| >= 0.05.", "",
          "| Ticker | Sessions | Corr(score, same-day return) | Corr(score, next-day return) | Next-day hit rate | "
          "Next-day return, top third of scores | bottom third |", "|---|---|---|---|---|---|---|"]
    frames = []
    for t in p["tickers"]:
        df = frame(get_json(api, f"ticker/{t}.json"))
        df["ticker"] = t
        df = df[df["date"].isin(win)]
        frames.append(df)
        g = df.dropna(subset=["score", "next_ret"])
        graded = g[g.score.abs() >= 0.05]
        hit = ((graded.score > 0) == (graded.next_ret > 0)).mean() if len(graded) else None
        if len(g) >= 6:
            q = g.score.rank(pct=True)
            top, bot = g[q > 2 / 3].next_ret.mean(), g[q <= 1 / 3].next_ret.mean()
        else:
            top = bot = None
        md.append(f"| {t} | {len(df)} | {fmt(df[['score', 'chg']].corr().iloc[0, 1] if len(df) > 3 else None)} | "
                  f"{fmt(g[['score', 'next_ret']].corr().iloc[0, 1] if len(g) > 3 else None)} | "
                  f"{fmt(hit * 100 if hit is not None else None, 0)}{'%' if hit is not None else ''} ({len(graded)}) | "
                  f"{fmt(top, 2, True)} | {fmt(bot, 2, True)} |")
    data = pd.concat(frames)
    md += ["", "Same-day correlation mostly reflects headlines reacting to the move. The next-day columns are the "
           "test of whether the score knew something first."]
    fig, ax = plt.subplots(figsize=(7, 5))
    for t in p["tickers"]:
        s = data[data.ticker == t]
        ax.scatter(s["score"], s["next_ret"], s=14, label=t, alpha=0.7)
    ax.axhline(0, color="#888", lw=0.6)
    ax.axvline(0, color="#888", lw=0.6)
    ax.set_xlabel("sentiment score on day D")
    ax.set_ylabel("return on the next session, %")
    ax.legend(fontsize=8)
    ax.set_title("Score vs next-session return")
    save(fig, out / "scatter.png")
    ts_chart(data, p["tickers"], plt, out / "timeline.png")
    return md, data, ["scatter.png", "timeline.png"]


def a_event_study(api, p, plt, out):
    import pandas as pd
    win = sessions_window(api, p)
    lo, hi = win[0], win[-1]
    events, paths = [], []
    for t in p["tickers"]:
        df = frame(get_json(api, f"ticker/{t}.json"))
        seen = set()
        for i, r in df.iterrows():
            for f in r["filings"] or []:
                form, fd = f.split(" ")
                if not (lo <= fd <= hi) or (form, fd) in seen:
                    continue
                seen.add((form, fd))
                idx = df.index[df["date"] >= pd.Timestamp(fd)]
                if not len(idx):
                    continue
                k = idx[0]
                for off in range(-3, 6):
                    j = k + off
                    if 0 <= j < len(df):
                        paths.append({"ticker": t, "form": form, "filed": fd, "offset": off,
                                      "date": df.at[j, "date"], "chg": df.at[j, "chg"], "score": df.at[j, "score"],
                                      "headlines": df.at[j, "headlines"]})
                events.append({"ticker": t, "form": form, "filed": fd})
    if not events:
        return (["No 8-K, 10-Q or 10-K filings in the ledger for these tickers in the window. Try a longer range "
                 "(Sessions: 260) or tickers that reported earnings in it."], pd.DataFrame(), [])
    data = pd.DataFrame(paths)
    data["kind"] = data["form"].map(lambda f: "periodic (10-Q/10-K)" if f.startswith("10-") else "8-K")
    md = [f"{len(events)} filing event(s) from {lo} to {hi}. Day 0 is the first ledger session on or after the "
          "filing date. Returns are raw, not market-adjusted.", "",
          "| Kind | Events | Avg return day 0 | Avg cumulative return days 0 to +5 | Avg score days -3 to -1 | "
          "Avg score days 0 to +2 | Avg headlines day 0 |", "|---|---|---|---|---|---|---|"]
    fig, ax = plt.subplots(1, 2, figsize=(11, 4))
    for kind, g in data.groupby("kind"):
        ev = g.groupby(["ticker", "form", "filed"])
        car = ev.apply(lambda e: cumret(e[e.offset >= 0].sort_values("offset")["chg"]))
        md.append(f"| {kind} | {ev.ngroups} | {fmt(g[g.offset == 0].chg.mean(), 2, True)} | {fmt(car.mean(), 2, True)} | "
                  f"{fmt(g[g.offset < 0].score.mean())} | {fmt(g[(g.offset >= 0) & (g.offset <= 2)].score.mean())} | "
                  f"{fmt(g[g.offset == 0].headlines.mean(), 1)} |")
        avg = g.groupby("offset").agg(chg=("chg", "mean"), score=("score", "mean"))
        cum = [0.0]
        for o in sorted(avg.index):
            if o >= 0:
                cum.append((1 + cum[-1] / 100) * (1 + (avg.at[o, "chg"] or 0) / 100) * 100 - 100)
        ax[0].plot(range(-1, len(cum) - 1), cum, marker="o", label=kind)
        ax[1].plot(avg.index, avg["score"], marker="o", label=kind)
    ax[0].set_title("Average cumulative return from day 0, %")
    ax[1].set_title("Average sentiment score by day")
    for a in ax:
        a.axvline(0, color="#c33", lw=0.8)
        a.axhline(0, color="#888", lw=0.6)
        a.set_xlabel("sessions from filing")
        a.legend(fontsize=8)
    save(fig, out / "event_study.png")
    md += ["", "Events: " + ", ".join(f"{e['ticker']} {e['form']} {e['filed']}" for e in events[:30])
           + (" ..." if len(events) > 30 else "")]
    return md, data, ["event_study.png"]


def a_sector(api, p, plt, out):
    import pandas as pd
    win = sessions_window(api, p)[-120:]
    rows = []
    for d in win:
        dj = get_json(api, f"date/{d}.json")
        for s, v in dj.get("sectors", {}).items():
            rows.append({"date": d, "sector": s, **v})
    data = pd.DataFrame(rows)
    if p.get("sector"):
        focus = [p["sector"]]
    elif p["tickers"]:
        tk = {r[0]: r[2] for r in get_json(api, "tickers.json")["rows"]}
        focus = sorted({tk.get(t) for t in p["tickers"] if tk.get(t)})
    else:
        focus = []
    agg = data.groupby("sector").agg(tickers=("tickers", "max"), avg_score=("avg_score", "mean"))
    agg["return_pct"] = data.sort_values("date").groupby("sector")["avg_chg"].apply(lambda s: cumret(list(s)))
    agg = agg[agg.index != "Unknown"].sort_values("return_pct", ascending=False)
    md = [f"Equal-weight sector averages over {len(win)} sessions ({win[0]} to {win[-1]}), from every ledger ticker "
          "with a report that day." + (f" Focus: {', '.join(focus)}." if focus else ""), "",
          "| Sector | Tickers | Avg sentiment | Equal-weight return |", "|---|---|---|---|"]
    for s, r in agg.iterrows():
        b = "**" if s in focus else ""
        md.append(f"| {b}{s}{b} | {int(r.tickers)} | {fmt(r.avg_score)} | {fmt(r.return_pct, 1, True)} |")
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.5))
    ax[0].barh(agg.index, agg["avg_score"], color=["#c33" if s in focus else "#4a7" for s in agg.index])
    ax[0].set_title("Average sentiment score")
    ax[1].barh(agg.index, agg["return_pct"], color=["#c33" if s in focus else "#47a" for s in agg.index])
    ax[1].set_title("Equal-weight return, %")
    for a in ax:
        a.axvline(0, color="#888", lw=0.6)
        a.tick_params(axis="y", labelsize=8)
    save(fig, out / "sectors.png")
    return md, data, ["sectors.png"]


def a_backtrace(api, p, plt, out):
    import pandas as pd
    d = p["as_of"]
    meta = get_json(api, "meta.json")
    head = meta["head"]
    md = [f"What the ledger had on **{d}**, from files committed at `{head[:10]}`, and what happened next.", ""]
    frames = []
    for t in p["tickers"]:
        tj = get_json(api, f"ticker/{t}.json")
        df = frame(tj)
        df["ticker"] = t
        on = df[df["date"] <= pd.Timestamp(d)]
        if on.empty:
            md += [f"### {t}", "", f"No {t} report on or before {d}.", ""]
            continue
        k = on.index[-1]
        r = df.loc[k]
        day = r["date"].date().isoformat()
        after = df.loc[k + 1:]
        fwd = {n: cumret(list(after["chg"].iloc[:n])) if len(after) >= n else None for n in (1, 5, 20)}
        frames.append(df.loc[max(0, k - 20):k + 20])
        user = r["user"]
        src_url = tj["sources_url"].format(date=day, ticker=t, user=user)
        rep_url = tj["report_url"].format(date=day, ticker=t, user=user)
        md += [f"### {t} on {day}" + ("" if day == d else f" (latest report on or before {d})"), "",
               f"Score {fmt(r['score'])} from {int(r['headlines'] or 0)} headline(s); close {fmt(r['close'])} "
               f"({fmt(r['chg'], 2, True)}); P/E {fmt(r['pe'])}; Form 4 filings in 30 days: {r['form4_30d'] if r['form4_30d'] is not None else 'n/a'}. "
               f"Flags: {r['flags'] or 'live'}. [report]({rep_url}) · [sources]({src_url})", "",
               f"Afterwards: next session {fmt(fwd[1], 2, True)}, 5 sessions {fmt(fwd[5], 2, True)}, "
               f"20 sessions {fmt(fwd[20], 2, True)}. Average score over the next 5 sessions: "
               f"{fmt(after['score'].iloc[:5].mean() if len(after) else None)}.", ""]
        try:
            req = urllib.request.Request(src_url, headers={"User-Agent": "agents-unite-analysis"})
            sj = json.loads(urllib.request.urlopen(req, timeout=30).read())
            news = [s for s in sj.get("sources", []) if s.get("type") == "news"][:8]
            if news:
                md += ["Headlines known by the close (publish time, lexicon reading):", ""]
                for s in news:
                    title = s.get("title", "").replace("|", "/").replace("[", "(").replace("]", ")")
                    md.append(f"- {s.get('published') or s.get('published_date') or ''} {title} "
                              f"({s.get('publisher') or 'news'}, {s.get('sentiment', 'n/a')}) [link]({s.get('url')})")
                md.append("")
            if sj.get("news_cutoff"):
                md += [f"News cutoff: {sj['news_cutoff']}. Backfilled: {sj.get('backfill')}. Generated: {sj.get('generated_at')}.", ""]
        except Exception as exc:  # noqa: BLE001
            md += [f"(sources file not readable: {str(exc)[:80]})", ""]
    data = pd.concat(frames) if frames else pd.DataFrame()
    charts = []
    if frames:
        ts_chart(data, p["tickers"], plt, out / "backtrace.png", mark=d)
        charts = ["backtrace.png"]
    return md, data, charts


ANALYSES = {"differential": a_differential, "sentiment_returns": a_sentiment_returns, "event_study": a_event_study,
            "sector": a_sector, "backtrace": a_backtrace}


def save(fig, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    import matplotlib.pyplot as plt
    plt.close(fig)


def page(title: str, md_lines: list[str], charts: list[str], number: int, p: dict, head: str) -> str:
    """A small static page. Markdown tables and lists are rendered with a tiny converter."""
    import re
    body, in_table, in_list = [], False, False
    def inline(s):
        s = html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
        return re.sub(r"\[(.+?)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
    for line in md_lines:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            if not in_table:
                body.append("<table><tr>" + "".join(f"<th>{inline(c)}</th>" for c in cells) + "</tr>")
                in_table = True
            else:
                body.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            body.append("</table>")
            in_table = False
        if line.startswith("- "):
            if not in_list:
                body.append("<ul>")
                in_list = True
            body.append(f"<li>{inline(line[2:])}</li>")
            continue
        if in_list:
            body.append("</ul>")
            in_list = False
        if line.startswith("### "):
            body.append(f"<h3>{inline(line[4:])}</h3>")
        elif line.strip():
            body.append(f"<p>{inline(line)}</p>")
    if in_table:
        body.append("</table>")
    if in_list:
        body.append("</ul>")
    imgs = "".join(f'<img src="{c}" alt="{c}">' for c in charts)
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#222}}
table{{border-collapse:collapse;margin:10px 0;font-size:13px;display:block;overflow-x:auto}}td,th{{border:1px solid #ddd;padding:4px 8px;text-align:right}}
th{{background:#f4f4f4}}td:first-child,th:first-child{{text-align:left}}img{{max-width:100%;margin:10px 0;border:1px solid #eee}}
.meta{{color:#666;font-size:13px}}a{{color:#0b5cad}}</style></head><body>
<p class="meta"><a href="../../">Agents Unite</a> · <a href="../">All results</a> · <a href="../../ask/">Ask another question</a></p>
<h1>{html.escape(title)}</h1>
<p class="meta">Analysis type: {html.escape(REQ.TYPES[p['type']])}. Request: <a href="https://github.com/{REPO}/issues/{number}">issue #{number}</a>.
Data: ledger commit <a href="https://github.com/{REPO}/tree/{head}"><code>{head[:10]}</code></a>. Deterministic script, no language model.
Downloads: <a href="data.csv">data.csv</a> · <a href="data.parquet">data.parquet</a> · <a href="request.json">request.json</a></p>
{''.join(body)}{imgs}
<p class="meta">Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by analysis/run_analysis.py. Not investment advice.</p>
</body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issue", required=True, help="issue JSON (gh issue view --json number,title,body)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--api", default=API)
    args = ap.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    issue = json.loads(Path(args.issue).read_text())
    number = int(issue["number"])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    meta = get_json(args.api, "meta.json")
    known = {r[0] for r in get_json(args.api, "tickers.json")["rows"]}
    sess = [d for d, n in get_json(args.api, "dates.json")["rows"] if n >= 50]
    p, probs = REQ.parse(issue.get("title", ""), issue.get("body", ""), known, sess[0], sess[-1])
    status = {"ok": False, "problems": probs}
    if p is None:
        lines = ["### The analysis bot could not run this request", ""] + [f"- {x}" for x in probs] + [
            "", "Edit the issue (the bot reruns on every edit) or open a new one from the "
            f"[Ask page]({SITE}/ask/). Fields: **Tickers** (up to {REQ.MAX_TICKERS} symbols), **Analysis type**, "
            f"**Start date** / **End date** (YYYY-MM-DD) or **Sessions** (5 to {REQ.MAX_SESSIONS}), and for a backtrace "
            f"**As of date**. The ledger covers {sess[0]} to {sess[-1]}."]
        (out / "summary.md").write_text("\n".join(lines) + "\n")
        (out / "status.json").write_text(json.dumps(status))
        return 0
    md, data, charts = ANALYSES[p["type"]](args.api, p, plt, out)
    title = f"{REQ.TYPES[p['type']].split(':')[0]}: " + (", ".join(p["tickers"]) or p.get("sector") or "all sectors")
    if p["type"] == "backtrace":
        title += f" as of {p['as_of']}"
    if len(data):
        data = data.copy()
        for c in data.columns:
            if data[c].dtype == object:
                data[c] = data[c].map(lambda v: ";".join(v) if isinstance(v, list) else v)
        data.to_csv(out / "data.csv", index=False)
        try:
            data.to_parquet(out / "data.parquet", index=False)
        except Exception as exc:  # noqa: BLE001
            probs.append(f"parquet not written: {exc}")
    else:
        (out / "data.csv").write_text("")
    req = {**p, "issue": number, "data_head": meta["head"], "api": args.api, "api_generated_at": meta["generated_at"],
           "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "charts": charts}
    (out / "request.json").write_text(json.dumps(req, indent=1, default=str))
    (out / "index.html").write_text(page(title, md, charts, number, p, meta["head"]))
    rng = f"{p['start'] or ''} to {p['end']}" if p.get("start") else f"last {p['sessions']} sessions to {p['end']}"
    lines = [f"### {title}", "",
             f"Parsed request: type **{p['type']}**, tickers {', '.join(p['tickers']) or 'none'}"
             + (f", sector {p['sector']}" if p.get("sector") else "")
             + (f", as of {p['as_of']}" if p["type"] == "backtrace" else f", {rng}") + "."]
    if probs:
        lines += [""] + [f"- Note: {x}" for x in probs]
    lines += [""] + md + [""]
    lines += [f"![{c}]({{{{ASSET_BASE}}}}/{c})" for c in charts]
    lines += ["", f"**Results page:** {SITE}/results/{number}/ (live a minute or two after this comment) · "
              f"downloads: [data.csv]({{{{ASSET_BASE}}}}/data.csv), [data.parquet]({{{{ASSET_BASE}}}}/data.parquet), "
              f"[request.json]({{{{ASSET_BASE}}}}/request.json)", "",
              f"Data: ledger commit `{meta['head'][:10]}` via the static API ({args.api}). Deterministic script "
              "(analysis/run_analysis.py), no language model, zero tokens. Edit the issue to rerun. Not investment advice."]
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    status["ok"] = True
    (out / "status.json").write_text(json.dumps(status))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
