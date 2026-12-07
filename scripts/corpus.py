#!/usr/bin/env python3
"""Snapshot the sentiment corpus and the Git hash chain.

Writes data/_index/corpus.json and SVG charts under data/_index/charts/.
Used by the live README and GitHub Pages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from charts import CHART_DIR, write_charts  # noqa: E402
from validate_report import DATA_DIR, parse_frontmatter, parse_report_sentiment  # noqa: E402

INDEX_DIR = DATA_DIR / "_index"
CORPUS_JSON = INDEX_DIR / "corpus.json"
REPO_URL = "https://github.com/rahiakil/agents-unite"
SAMPLE_REPORT = DATA_DIR / "2026-11-27" / "AAPL" / "report.rahiakil-grokbot.md"


def _git(*args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def collect_rows(data_dir: Path = DATA_DIR) -> list[dict]:
    rows: list[dict] = []
    if not data_dir.is_dir():
        return rows
    
    # Read from compacted JSONL files
    for ticker_dir in data_dir.iterdir():
        if not ticker_dir.is_dir() or ticker_dir.name.startswith("_"):
            continue
        for jsonl_path in ticker_dir.glob("*.jsonl"):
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
                            fm = rec.get("frontmatter", {})
                            score = rec.get("sentiment_score")
                            n_urls = len(rec.get("sources", []))
                            rows.append({
                                "date": rec.get("date", ""),
                                "ticker": rec.get("ticker", ""),
                                "score": score,
                                "github_username": (fm.get("github_username") or fm.get("contributor") or rec.get("user") or "unknown").strip(),
                                "method": (fm.get("method") or "unspecified").strip() or "unspecified",
                                "harness": (fm.get("harness") or "unspecified").strip() or "unspecified",
                                "score_source": (fm.get("score_source") or "unspecified").strip() or "unspecified",
                                "llm_model": (fm.get("llm_model") or "").strip(),
                                "urls": n_urls,
                            })
                        except json.JSONDecodeError:
                            continue
            except OSError:
                continue
    
    # Read from inbox (per-day format)
    for report_path in data_dir.glob("*/*/report*.md"):
        if report_path.parent.parent.name.startswith("_"):
            continue
        if not (report_path.name == "report.md" or report_path.name.startswith("report.")):
            continue
        text = report_path.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(text[:4000] if text.startswith("---") else text[:4000])
        score, _ = parse_report_sentiment(text)
        sources_path = report_path.parent / report_path.name.replace("report.", "sources.", 1).replace(
            ".md", ".json"
        )
        if not sources_path.is_file():
            sources_path = report_path.parent / "sources.json"
        n_urls = 0
        if sources_path.is_file():
            try:
                payload = json.loads(sources_path.read_text(encoding="utf-8"))
                n_urls = len(payload.get("sources") or [])
            except json.JSONDecodeError:
                n_urls = 0
        rows.append(
            {
                "date": report_path.parent.parent.name,
                "ticker": report_path.parent.name,
                "score": score,
                "github_username": (fm.get("github_username") or fm.get("contributor") or "unknown").strip(),
                "method": (fm.get("method") or "unspecified").strip() or "unspecified",
                "harness": (fm.get("harness") or "unspecified").strip() or "unspecified",
                "score_source": (fm.get("score_source") or "unspecified").strip() or "unspecified",
                "llm_model": (fm.get("llm_model") or "").strip(),
                "urls": n_urls,
            }
        )
    return rows


def git_chain() -> dict:
    head = _git("rev-parse", "HEAD")
    parent = _git("rev-parse", "HEAD^") if head else ""
    genesis = _git("rev-list", "--max-parents=0", "HEAD").splitlines()
    genesis_sha = genesis[-1] if genesis else ""
    shallow = _git("rev-parse", "--is-shallow-repository") == "true"
    commit_n = _git("rev-list", "--count", "HEAD")
    data_n = _git("rev-list", "--count", "HEAD", "--", "data")
    log = _git("log", "-8", "--format=%H\t%h\t%ci\t%s")
    recent = []
    for line in log.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        full, short, ts, subject = parts
        recent.append(
            {
                "sha": full,
                "short": short,
                "date": ts[:10],
                "subject": subject[:72],
                "url": f"{REPO_URL}/commit/{full}",
                "head": full == head,
            }
        )
    recent.reverse()
    sample_sha = ""
    sample_rel = ""
    if SAMPLE_REPORT.is_file():
        sample_sha = hashlib.sha256(SAMPLE_REPORT.read_bytes()).hexdigest()
        sample_rel = str(SAMPLE_REPORT.relative_to(REPO_ROOT))
    return {
        "head": head,
        "parent": parent,
        "genesis": genesis_sha,
        "shallow": shallow,
        "commits": int(commit_n) if commit_n.isdigit() else 0,
        "data_commits": int(data_n) if data_n.isdigit() else 0,
        "recent": recent,
        "sample_path": sample_rel,
        "sample_sha256": sample_sha,
        "verify": [
            "git log --oneline -- data/ | head",
            "git rev-parse HEAD",
            f"sha256sum {sample_rel}" if sample_rel else "sha256sum data/<date>/<ticker>/report.<you>.md",
        ],
    }


def build_corpus(rows: list[dict] | None = None, data_dir: Path = DATA_DIR) -> dict:
    rows = rows if rows is not None else collect_rows(data_dir)
    dates = sorted({r["date"] for r in rows})
    tickers = {r["ticker"] for r in rows}
    by_date: dict[str, int] = defaultdict(int)
    mood: Counter[str] = Counter()
    methods: Counter[str] = Counter()
    harness: Counter[str] = Counter()
    users: Counter[str] = Counter()
    models: Counter[str] = Counter()
    urls = 0
    scored = 0
    score_sum = 0.0
    for row in rows:
        by_date[row["date"]] += 1
        methods[row["score_source"]] += 1
        harness[row["harness"]] += 1
        users[row["github_username"]] += 1
        urls += int(row["urls"])
        if row["llm_model"]:
            models[row["llm_model"]] += 1
        if row["score"] is not None:
            scored += 1
            score_sum += float(row["score"])
            if row["score"] >= 0.25:
                mood["bullish"] += 1
            elif row["score"] <= -0.25:
                mood["bearish"] += 1
            else:
                mood["neutral"] += 1
    daily = [(d, by_date[d]) for d in dates]
    latest = dates[-1] if dates else None
    latest_rows = [r for r in rows if r["date"] == latest] if latest else []
    latest_rows.sort(
        key=lambda row: row["score"] if row["score"] is not None else -999.0,
        reverse=True,
    )
    week = []
    for day in dates[-7:]:
        day_rows = [r for r in rows if r["date"] == day]
        scores = [float(r["score"]) for r in day_rows if r["score"] is not None]
        week.append(
            {
                "date": day,
                "reports": len(day_rows),
                "tickers": len({r["ticker"] for r in day_rows}),
                "avg": (sum(scores) / len(scores)) if scores else None,
            }
        )
    chain = git_chain()
    corpus = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reports": len(rows),
        "tickers": len(tickers),
        "session_days": len(dates),
        "first_day": dates[0] if dates else None,
        "last_day": dates[-1] if dates else None,
        "source_urls": urls,
        "contributors": len(users),
        "contributor_leaders": users.most_common(8),
        "avg_sentiment": (score_sum / scored) if scored else 0.0,
        "mood": dict(mood),
        "score_source": dict(methods),
        "harness": dict(harness.most_common()),
        "llm_models": dict(models.most_common(12)),
        "daily_reports": daily,
        "latest_pulse": [
            {"ticker": r["ticker"], "score": r["score"]} for r in latest_rows[:12]
        ],
        "latest_pulse_extra": max(0, len(latest_rows) - 12),
        "week": week,
        "chain": chain,
        "analogy": {
            "block": "git commit on main",
            "transaction": "data/YYYY-MM-DD/TICKER/report.<user>.md + sources.json",
            "parent_hash": "commit parent SHA",
            "validator": "Contributor Guard + report schema CI",
            "finality": "merged pull request",
            "state_root": "git rev-parse HEAD",
        },
    }
    write_charts(corpus)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    CORPUS_JSON.write_text(json.dumps(corpus, indent=2) + "\n", encoding="utf-8")
    return corpus


def load_corpus() -> dict:
    if CORPUS_JSON.is_file():
        try:
            return json.loads(CORPUS_JSON.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return build_corpus()


def format_readme_corpus(corpus: dict) -> str:
    chain = corpus.get("chain", {})
    first = corpus.get("first_day") or "—"
    last = corpus.get("last_day") or "—"
    return "\n".join(
        [
            "| Reports | Tickers | Session days | Source URLs | Contributors | Avg sentiment |",
            "|---------|---------|--------------|-------------|--------------|---------------|",
            f"| **{corpus['reports']:,}** | **{corpus['tickers']:,}** | **{corpus['session_days']}** "
            f"({first} → {last}) | **{corpus['source_urls']:,}** | **{corpus['contributors']}** | "
            f"**{corpus['avg_sentiment']:+.3f}** |",
            "",
            f"HEAD `{chain.get('head', '—')[:12] or '—'}` · "
            f"{chain.get('data_commits', 0)} commits touch `data/` · "
            f"[verify on GitHub]({REPO_URL}/commits/main)",
        ]
    )


def format_readme_charts() -> str:
    rel = "data/_index/charts"
    return "\n".join(
        [
            "Live charts regenerated with the README. Dark-mode safe SVG.",
            "",
            f"![Reports collected per session day]({rel}/daily-volume.svg)",
            "",
            f"![Corpus size over time]({rel}/cumulative.svg)",
            "",
            "| Sentiment mix | How it was collected |",
            "|:-------------:|:--------------------:|",
            f"| ![Sentiment mix]({rel}/sentiment-mix.svg) | ![Collection method]({rel}/method-mix.svg) |",
            "",
            f"![Hash-linked Git chain]({rel}/git-chain.svg)",
        ]
    )


def format_readme_chain(corpus: dict) -> str:
    chain = corpus.get("chain", {})
    analogy = corpus.get("analogy", {})
    recent = chain.get("recent") or []
    head = chain.get("head") or "—"
    parent = chain.get("parent") or "—"
    genesis = chain.get("genesis") or "—"
    sample = chain.get("sample_path") or "data/<date>/<ticker>/report.md"
    sample_sha = chain.get("sample_sha256") or "—"
    rows = [
        "Git is the chain. Not a coin — the same structure: **hash-linked, append-only, independently verifiable.**",
        "",
        "| Blockchain | agents-unite |",
        "|------------|--------------|",
        f"| Block | {analogy.get('block', 'git commit')} |",
        f"| Transaction | `{analogy.get('transaction', 'report.md')}` |",
        f"| Parent hash | `{analogy.get('parent_hash', 'commit parent SHA')}` |",
        f"| Validators | {analogy.get('validator', 'CI')} |",
        f"| Finality | {analogy.get('finality', 'merged PR')} |",
        f"| State root | `{analogy.get('state_root', 'git rev-parse HEAD')}` |",
        "",
        f"**HEAD** [`{head[:12]}`]({REPO_URL}/commit/{head})  ",
        f"**Parent** [`{parent[:12]}`]({REPO_URL}/commit/{parent})  ",
        f"**Genesis** (oldest reachable) [`{genesis[:12]}`]({REPO_URL}/commit/{genesis})"
        + (" · _shallow clone; CI snapshots use full history_" if chain.get("shallow") else ""),
        "",
        f"**Content hash** of [`{sample}`]({REPO_URL}/blob/main/{sample}): `{sample_sha}`",
        "",
        "Recent blocks:",
        "",
        "| Block | When | Subject |",
        "|-------|------|---------|",
    ]
    for commit in recent[-6:]:
        short = commit.get("short", "")
        mark = " **HEAD**" if commit.get("head") else ""
        rows.append(
            f"| [`{short}`]({commit.get('url', '#')}){mark} | {commit.get('date', '')} | {commit.get('subject', '')} |"
        )
    rows += [
        "",
        "Verify locally:",
        "",
        "```bash",
        "git clone https://github.com/rahiakil/agents-unite.git && cd agents-unite",
        "git log --oneline -- data/ | head",
        "git rev-parse HEAD",
        f"sha256sum {sample}",
        "```",
        "",
        f"Anyone with the repo can check that HEAD `{head[:12]}` still parents `{parent[:12]}` "
        "and that the sample report hashes to the SHA-256 above. That is the proof.",
    ]
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Snapshot corpus metrics and Git chain charts.")
    parser.add_argument("--json", action="store_true", help="Print corpus.json to stdout")
    args = parser.parse_args()
    corpus = build_corpus()
    print(
        f"Corpus {corpus['reports']} reports · {corpus['tickers']} tickers · "
        f"{corpus['source_urls']} URLs · charts in {CHART_DIR.relative_to(REPO_ROOT)}"
    )
    if args.json:
        print(json.dumps(corpus, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
