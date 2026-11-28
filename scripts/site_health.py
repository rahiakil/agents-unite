#!/usr/bin/env python3
"""Compare Pages deploy lag vs README and print a GitHub Actions summary."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
COST_JSON = REPO_ROOT / "data" / "_index" / "cost.json"
STALE_HOURS = 48


def parse_ts(raw: str | None) -> datetime | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def age(ts: datetime | None, now: datetime) -> str:
    if ts is None:
        return "never"
    hours = (now - ts).total_seconds() / 3600
    return f"{ts.strftime('%Y-%m-%d %H:%M UTC')} ({hours:.1f}h ago)"


def main() -> int:
    now = datetime.now(timezone.utc)
    pages = parse_ts(os.environ.get("PAGES_AT"))
    readme = parse_ts(os.environ.get("README_AT"))
    data = parse_ts(os.environ.get("DATA_AT"))
    gists = parse_ts(os.environ.get("GISTS_AT"))
    website = parse_ts(os.environ.get("WEBSITE_AT"))

    lag_h = None
    if pages and readme:
        lag_h = (readme - pages).total_seconds() / 3600

    lines = [
        "## Pages vs live README",
        "",
        "| Surface | Last update |",
        "|---------|-------------|",
        f"| Pages deploy (success) | {age(pages, now)} |",
        f"| README.md on main | {age(readme, now)} |",
        f"| data/_index on main | {age(data, now)} |",
        f"| gists/ | {age(gists, now)} |",
        f"| website/ | {age(website, now)} |",
        "",
    ]
    if lag_h is None:
        lines.append("Could not compute lag (missing Pages or README timestamp).")
    elif lag_h <= 0:
        lines.append(f"Pages is current relative to README (lag {lag_h:.1f}h).")
    else:
        lines.append(
            f"README is **{lag_h:.1f}h** newer than the last successful Pages deploy."
        )
    lines.append("")

    if COST_JSON.is_file():
        snap = json.loads(COST_JSON.read_text(encoding="utf-8"))
        lines += [
            "## Measured token bill",
            "",
            "| Field | Value |",
            "|-------|-------|",
            f"| Reports | {snap['reports']} |",
            f"| Metered LLM reports | {snap['reports_metered']} |",
            f"| Unmetered LLM reports | {snap['reports_unmetered_llm']} |",
            f"| Lexicon reports | {snap['reports_lexicon']} |",
            f"| Tokens recorded | {snap['llm_token_sum']} |",
            f"| Implied $ at GPT-4o | ${snap['implied_usd']['gpt-4o']:.4f} |",
            f"| Implied $ at GPT-4o-mini | ${snap['implied_usd']['gpt-4o-mini']:.4f} |",
            f"| Planning bound | ${snap['planning_bound_usd_per_pass']:.2f} / GPT-4-class pass |",
            "",
            snap["note"],
            "",
        ]

    text = "\n".join(lines) + "\n"
    print(text, end="")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        Path(summary).write_text(text, encoding="utf-8")
    output = os.environ.get("GITHUB_OUTPUT")
    stale = lag_h is not None and lag_h > STALE_HOURS
    if output:
        with Path(output).open("a", encoding="utf-8") as fh:
            fh.write(f"stale={'true' if stale else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
