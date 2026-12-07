#!/usr/bin/env python3
"""Measure the ledger's LLM bill from report YAML.

~25¢ per ticker is a *planning bound* for a GPT-4-class thorough research
pass, not a measured mean. Nightly lexicon reports record ``llm_tokens: 0``.
LLM-tagged reports that omit a token count are counted as unmetered.

Blended $/M uses 3 input : 1 output, same mix as the Token-Economics snapshot.

Usage:
  python3 scripts/measure_cost.py
  python3 scripts/measure_cost.py --write data/_index/cost.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from validate_report import DATA_DIR, parse_frontmatter  # noqa: E402

# Published list prices, USD per million tokens.
PRICE_TABLE = {
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
}
INPUT_SHARE = 0.75
OUTPUT_SHARE = 0.25
PLANNING_USD = 0.25
LLM_SCORE_SOURCES = {"llm-review", "agent-review", "llm"}
COST_JSON = DATA_DIR / "_index" / "cost.json"


def blended_usd_per_million(input_price: float, output_price: float) -> float:
    return INPUT_SHARE * input_price + OUTPUT_SHARE * output_price


def tokens_for_planning_bound(input_price: float, output_price: float) -> int:
    per_token = blended_usd_per_million(input_price, output_price) / 1_000_000
    return round(PLANNING_USD / per_token)


def estimate_usd(token_sum: int, input_price: float, output_price: float) -> float:
    return token_sum * blended_usd_per_million(input_price, output_price) / 1_000_000


def _int_field(fm: dict[str, str], key: str) -> int | None:
    raw = fm.get(key, "").strip()
    if not raw:
        return None
    try:
        return int(float(raw))
    except ValueError:
        return None


def _float_field(fm: dict[str, str], key: str) -> float | None:
    raw = fm.get(key, "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def iter_report_paths(data_dir: Path = DATA_DIR) -> list[Path]:
    if not data_dir.is_dir():
        return []
    paths: list[Path] = []
    for report_path in sorted(data_dir.glob("*/*/report*.md")):
        if report_path.parent.parent.name.startswith("_"):
            continue
        if not (report_path.name == "report.md" or report_path.name.startswith("report.")):
            continue
        paths.append(report_path)
    return paths


def snapshot(data_dir: Path = DATA_DIR) -> dict:
    score_source = Counter()
    methods = Counter()
    models = Counter()
    reports = 0
    with_field = 0
    token_sum = 0
    metered = 0
    unmetered_llm = 0
    lexicon = 0
    recorded_cost = 0.0
    recorded_cost_n = 0

    from ledger_format import iter_report_texts

    # Both layouts: compacted data/TICKER/YEAR.jsonl and the daily inbox.
    for _date, _ticker, _user, text, _path in iter_report_texts(data_dir):
        reports += 1
        fm = parse_frontmatter(text[:4000] if text.startswith("---") else text[:4000])
        src = (fm.get("score_source") or "").strip() or "unspecified"
        method = (fm.get("method") or "").strip() or "unspecified"
        model = (fm.get("llm_model") or "").strip()
        score_source[src] += 1
        methods[method] += 1
        if model:
            models[model] += 1

        tokens = _int_field(fm, "llm_tokens")
        if tokens is not None:
            with_field += 1
            token_sum += max(tokens, 0)
            if tokens > 0:
                metered += 1

        cost = _float_field(fm, "llm_cost_usd")
        if cost is not None:
            recorded_cost += cost
            recorded_cost_n += 1

        is_lexicon = src == "lexicon" or method.startswith("lexicon")
        is_llm_tagged = src in LLM_SCORE_SOURCES or bool(model)
        if is_lexicon and not is_llm_tagged:
            lexicon += 1
        elif is_llm_tagged and (tokens or 0) == 0:
            unmetered_llm += 1

    gpt4o = PRICE_TABLE["gpt-4o"]
    mini = PRICE_TABLE["gpt-4o-mini"]
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "planning_bound_usd_per_pass": PLANNING_USD,
        "blend": "3 input : 1 output",
        "price_table_usd_per_million": PRICE_TABLE,
        "planning_tokens": {
            "gpt-4o": tokens_for_planning_bound(gpt4o["input"], gpt4o["output"]),
            "gpt-4o-mini": tokens_for_planning_bound(mini["input"], mini["output"]),
        },
        "reports": reports,
        "with_llm_tokens_field": with_field,
        "llm_token_sum": token_sum,
        "reports_metered": metered,
        "reports_unmetered_llm": unmetered_llm,
        "reports_lexicon": lexicon,
        "recorded_llm_cost_usd_sum": round(recorded_cost, 6),
        "recorded_llm_cost_reports": recorded_cost_n,
        "implied_usd": {
            "gpt-4o": round(estimate_usd(token_sum, gpt4o["input"], gpt4o["output"]), 6),
            "gpt-4o-mini": round(estimate_usd(token_sum, mini["input"], mini["output"]), 6),
        },
        "score_source": dict(score_source.most_common()),
        "methods": dict(methods.most_common(12)),
        "llm_models": dict(models.most_common(12)),
        "note": (
            "25¢ is a planning bound for a GPT-4-class thorough pass "
            f"(~{tokens_for_planning_bound(gpt4o['input'], gpt4o['output']):,} tokens "
            "at $2.50/$10, 3:1 blend). Measured cost is the sum of llm_tokens "
            "in report YAML, priced at the table above. Lexicon nightly is $0. "
            "LLM-tagged reports with llm_tokens: 0 are unmetered, not free."
        ),
    }


def format_readme(snap: dict) -> str:
    gpt4o_tokens = snap["planning_tokens"]["gpt-4o"]
    return "\n".join(
        [
            "**Measured token bill** — summed from `llm_tokens` in report YAML. "
            f"The ~25¢/ticker line is a planning bound (~{gpt4o_tokens:,} tokens "
            "at GPT-4o $2.50/$10, 3 input : 1 output), not the current mean.",
            "",
            "| Reports | Metered LLM | Unmetered LLM | Lexicon | Tokens recorded | Implied $ at GPT-4o | Implied $ at GPT-4o-mini |",
            "|---------|-------------|---------------|---------|-----------------|---------------------|--------------------------|",
            f"| **{snap['reports']}** | **{snap['reports_metered']}** | "
            f"**{snap['reports_unmetered_llm']}** | **{snap['reports_lexicon']}** | "
            f"**{snap['llm_token_sum']}** | **${snap['implied_usd']['gpt-4o']:.4f}** | "
            f"**${snap['implied_usd']['gpt-4o-mini']:.4f}** |",
            "",
            f"Recompute: [`scripts/measure_cost.py`](scripts/measure_cost.py) · snapshot: [`data/_index/cost.json`](data/_index/cost.json)",
        ]
    )


def format_site_line(snap: dict) -> str:
    implied = snap["implied_usd"]["gpt-4o"]
    return (
        f"planning bound ~25¢ per GPT-4-class pass. "
        f"measured ledger: ${implied:.2f} from {snap['llm_token_sum']} recorded tokens "
        f"({snap['reports_lexicon']} lexicon, {snap['reports_unmetered_llm']} unmetered LLM)."
    )


def load_or_compute(path: Path = COST_JSON, data_dir: Path = DATA_DIR) -> dict:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return snapshot(data_dir)


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure ledger LLM cost from report YAML.")
    parser.add_argument("--write", type=Path, help="Write JSON snapshot (default: print only)")
    parser.add_argument("--readme", action="store_true", help="Print the README COST section")
    args = parser.parse_args()

    snap = snapshot()
    if args.write:
        args.write.parent.mkdir(parents=True, exist_ok=True)
        args.write.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {args.write}")
    if args.readme:
        print(format_readme(snap))
    if not args.write and not args.readme:
        print(json.dumps(snap, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
