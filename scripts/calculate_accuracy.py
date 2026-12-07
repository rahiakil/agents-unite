#!/usr/bin/env python3
"""Calculate sentiment accuracy against actual price movements.

Compares stated sentiment scores with forward price returns over 1 and 5 trading days.
Publishes results to api/v1/accuracy.json with breakdowns by:
- Sector
- Contributor persona  
- Time period
- Overall statistics

Includes clear caveats about look-ahead bias, survivorship bias, and limitations.

Accuracy calculation:
- Bullish sentiment (> +0.05): correct if forward return > 0
- Bearish sentiment (< -0.05): correct if forward return < 0
- Neutral sentiment (-0.05 to +0.05): excluded from accuracy calculation
- Only samples with valid forward returns are included
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
API_DIR = REPO_ROOT / "api" / "v1"
UNIVERSE_CSV = REPO_ROOT / "api" / "universe.csv"

# Sentiment thresholds
BULLISH_THRESHOLD = 0.05
BEARISH_THRESHOLD = -0.05


def load_universe_sectors() -> dict[str, str]:
    """Load ticker to sector mapping from CSV."""
    import csv
    sectors = {}
    with open(UNIVERSE_CSV) as f:
        reader = csv.DictReader(f)
        for row in reader:
            sectors[row["ticker"]] = row["sector"]
    return sectors


def parse_frontmatter(text: str) -> dict[str, str]:
    """Extract YAML frontmatter from markdown text."""
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    fm: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm


def build_price_history() -> dict[str, dict[str, float]]:
    """Build ticker -> date -> close_price mapping from all reports.
    
    Only extracts close prices, ignoring other data for speed.
    """
    history: dict[str, dict[str, float]] = defaultdict(dict)
    
    print("Building price history from sources.json files...")
    processed = 0
    
    for date_dir in sorted(DATA_DIR.iterdir()):
        if not date_dir.is_dir() or date_dir.name.count('-') != 2 or date_dir.name.startswith('_'):
            continue
        
        date = date_dir.name
        processed += 1
        
        if processed % 100 == 0:
            print(f"  Processed {processed} dates, {len(history)} tickers...")
        
        for ticker_dir in date_dir.iterdir():
            if not ticker_dir.is_dir():
                continue
            
            ticker = ticker_dir.name
            
            # Find any sources file for this ticker/date
            sources_files = list(ticker_dir.glob("sources.*.json"))
            if not sources_files:
                continue
            
            try:
                sources = json.load(sources_files[0].open())
                
                # Look for close price in sources array
                for source in sources.get("sources", []):
                    if "yahoo" in source.get("url", "").lower():
                        snippet = source.get("snippet", "")
                        if "close" in snippet.lower():
                            # Parse "close 233.0 on 2024-09-30" format
                            parts = snippet.split()
                            for i, part in enumerate(parts):
                                if part.lower() == "close" and i + 1 < len(parts):
                                    try:
                                        close_price = float(parts[i + 1])
                                        history[ticker][date] = close_price
                                        break
                                    except ValueError:
                                        pass
                            break
            except Exception:
                continue
    
    print(f"Built price history: {len(history)} tickers, {sum(len(dates) for dates in history.values())} data points")
    return history


def get_forward_return(ticker: str, date: str, days: int, price_history: dict) -> float | None:
    """Calculate forward return over N trading days.
    
    Returns None if data is not available (which excludes this sample from accuracy calculation).
    """
    if ticker not in price_history or date not in price_history[ticker]:
        return None
    
    start_price = price_history[ticker][date]
    
    # Find the date N trading days later
    all_dates = sorted(price_history[ticker].keys())
    if date not in all_dates:
        return None
    
    start_idx = all_dates.index(date)
    end_idx = start_idx + days
    
    if end_idx >= len(all_dates):
        return None
    
    end_date = all_dates[end_idx]
    end_price = price_history[ticker][end_date]
    
    return (end_price - start_price) / start_price


def collect_all_reports() -> list[dict]:
    """Collect all reports with sentiment scores and metadata."""
    reports = []
    
    if not DATA_DIR.is_dir():
        return reports
    
    print("Collecting all reports...")
    processed = 0
    
    for date_dir in sorted(DATA_DIR.iterdir()):
        if not date_dir.is_dir() or date_dir.name.count('-') != 2 or date_dir.name.startswith('_'):
            continue
        
        date = date_dir.name
        processed += 1
        
        if processed % 100 == 0:
            print(f"  Processed {processed} dates, found {len(reports)} reports...")
        
        for ticker_dir in date_dir.iterdir():
            if not ticker_dir.is_dir():
                continue
            
            ticker = ticker_dir.name
            
            for report_path in ticker_dir.glob("report.*.md"):
                user = report_path.name[len("report."):-len(".md")]
                
                try:
                    text = report_path.read_text(encoding="utf-8", errors="replace")
                    fm = parse_frontmatter(text)
                    
                    if "sentiment_score" not in fm:
                        continue
                    
                    sentiment_score = float(fm.get("sentiment_score", "0"))
                    
                    reports.append({
                        "date": date,
                        "ticker": ticker,
                        "user": user,
                        "sentiment_score": sentiment_score,
                        "frontmatter": fm
                    })
                
                except Exception:
                    continue
    
    print(f"Collected {len(reports)} reports")
    return reports


def calculate_accuracy_metrics(reports: list[dict], price_history: dict, sectors: dict) -> dict:
    """Calculate accuracy metrics with breakdowns.
    
    Accuracy definition:
    - Bullish (> +0.05): correct if return > 0
    - Bearish (< -0.05): correct if return < 0
    - Neutral: excluded from calculation
    - Missing returns: excluded from calculation
    """
    
    # Overall stats
    total_1d = 0
    correct_1d = 0
    total_5d = 0
    correct_5d = 0
    
    # Always-bullish baseline
    bullish_baseline_1d = 0
    bullish_baseline_5d = 0
    
    # Excluded counts
    neutral_excluded = 0
    missing_1d_return = 0
    missing_5d_return = 0
    
    # By sector
    by_sector_1d: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    by_sector_5d: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    
    # By persona
    by_persona_1d: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    by_persona_5d: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    
    # By year
    by_year_1d: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    by_year_5d: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    
    print("Calculating accuracy metrics...")
    
    for i, report in enumerate(reports):
        if i % 10000 == 0 and i > 0:
            print(f"  Processed {i}/{len(reports)} reports...")
        
        ticker = report["ticker"]
        date = report["date"]
        user = report["user"]
        sentiment = report["sentiment_score"]
        
        # Get sector
        sector = sectors.get(ticker, "Unknown")
        year = date[:4]
        
        # Classify sentiment
        if sentiment > BULLISH_THRESHOLD:
            is_bullish = True
            is_bearish = False
            is_neutral = False
        elif sentiment < BEARISH_THRESHOLD:
            is_bullish = False
            is_bearish = True
            is_neutral = False
        else:
            # Neutral: exclude from accuracy calculation
            neutral_excluded += 1
            continue
        
        # Calculate forward returns
        return_1d = get_forward_return(ticker, date, 1, price_history)
        return_5d = get_forward_return(ticker, date, 5, price_history)
        
        # Check 1-day accuracy
        if return_1d is not None:
            total_1d += 1
            by_sector_1d[sector]["total"] += 1
            by_persona_1d[user]["total"] += 1
            by_year_1d[year]["total"] += 1
            
            # Always-bullish baseline (assume all stocks go up)
            if return_1d > 0:
                bullish_baseline_1d += 1
            
            # Check if prediction was correct
            prediction_correct = False
            if is_bullish and return_1d > 0:
                prediction_correct = True
            elif is_bearish and return_1d < 0:
                prediction_correct = True
            
            if prediction_correct:
                correct_1d += 1
                by_sector_1d[sector]["correct"] += 1
                by_persona_1d[user]["correct"] += 1
                by_year_1d[year]["correct"] += 1
        else:
            missing_1d_return += 1
        
        # Check 5-day accuracy
        if return_5d is not None:
            total_5d += 1
            by_sector_5d[sector]["total"] += 1
            by_persona_5d[user]["total"] += 1
            by_year_5d[year]["total"] += 1
            
            # Always-bullish baseline
            if return_5d > 0:
                bullish_baseline_5d += 1
            
            # Check if prediction was correct
            prediction_correct = False
            if is_bullish and return_5d > 0:
                prediction_correct = True
            elif is_bearish and return_5d < 0:
                prediction_correct = True
            
            if prediction_correct:
                correct_5d += 1
                by_sector_5d[sector]["correct"] += 1
                by_persona_5d[user]["correct"] += 1
                by_year_5d[year]["correct"] += 1
        else:
            missing_5d_return += 1
    
    # Calculate rates
    overall_1d_rate = correct_1d / total_1d if total_1d > 0 else 0
    overall_5d_rate = correct_5d / total_5d if total_5d > 0 else 0
    baseline_1d_rate = bullish_baseline_1d / total_1d if total_1d > 0 else 0
    baseline_5d_rate = bullish_baseline_5d / total_5d if total_5d > 0 else 0
    
    # Build output
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "directional_accuracy",
        "description": "Percentage of non-neutral predictions where sentiment direction matches forward return direction",
        "neutral_handling": f"Sentiment between {BEARISH_THRESHOLD} and {BULLISH_THRESHOLD} excluded from accuracy calculation",
        "overall": {
            "sample_size_1d": total_1d,
            "sample_size_5d": total_5d,
            "accuracy_1d": round(overall_1d_rate, 4),
            "accuracy_5d": round(overall_5d_rate, 4),
            "always_bullish_baseline_1d": round(baseline_1d_rate, 4),
            "always_bullish_baseline_5d": round(baseline_5d_rate, 4)
        },
        "exclusions": {
            "neutral_sentiment": neutral_excluded,
            "missing_1d_return": missing_1d_return,
            "missing_5d_return": missing_5d_return,
            "explanation": "Neutral sentiment and missing price data excluded from accuracy calculation"
        },
        "by_sector_1d": {},
        "by_sector_5d": {},
        "by_persona_1d": {},
        "by_persona_5d": {},
        "by_year_1d": {},
        "by_year_5d": {},
        "caveats": [
            "LOOK-AHEAD BIAS: This analysis uses all available data including future prices. Real-world usage cannot access future data.",
            "SURVIVORSHIP BIAS: Analysis only includes tickers that have both sentiment reports and price data. Delisted or missing tickers are excluded.",
            "SAMPLE SELECTION: Accuracy measured only on dates where both sentiment and forward price data exist.",
            "NEUTRAL EXCLUDED: Sentiment scores between -0.05 and +0.05 are excluded from accuracy calculation.",
            "CORRELATION NOT CAUSATION: Any observed accuracy does not imply that sentiment causes price movements.",
            "NO TRADING ADVICE: These statistics are for research purposes only and do not constitute investment advice.",
            "BASELINE: Always-bullish strategy (predict all stocks go up) is included for comparison.",
            "TIMING: Sentiment reports are collected after market close. 1-day forward return uses next trading day's close.",
            "LIMITATIONS: Does not account for transaction costs, slippage, market impact, or feasibility of execution."
        ]
    }
    
    # Sector breakdown (1-day)
    for sector, stats in by_sector_1d.items():
        if stats["total"] >= 10:  # Minimum sample size
            result["by_sector_1d"][sector] = {
                "sample_size": stats["total"],
                "accuracy": round(stats["correct"] / stats["total"], 4)
            }
    
    # Sector breakdown (5-day)
    for sector, stats in by_sector_5d.items():
        if stats["total"] >= 10:
            result["by_sector_5d"][sector] = {
                "sample_size": stats["total"],
                "accuracy": round(stats["correct"] / stats["total"], 4)
            }
    
    # Persona breakdown (1-day, only >= 100 predictions)
    for persona, stats in by_persona_1d.items():
        if stats["total"] >= 100:
            result["by_persona_1d"][persona] = {
                "sample_size": stats["total"],
                "accuracy": round(stats["correct"] / stats["total"], 4)
            }
    
    # Persona breakdown (5-day)
    for persona, stats in by_persona_5d.items():
        if stats["total"] >= 100:
            result["by_persona_5d"][persona] = {
                "sample_size": stats["total"],
                "accuracy": round(stats["correct"] / stats["total"], 4)
            }
    
    # Year breakdown (1-day)
    for year, stats in by_year_1d.items():
        if stats["total"] > 0:
            result["by_year_1d"][year] = {
                "sample_size": stats["total"],
                "accuracy": round(stats["correct"] / stats["total"], 4)
            }
    
    # Year breakdown (5-day)
    for year, stats in by_year_5d.items():
        if stats["total"] > 0:
            result["by_year_5d"][year] = {
                "sample_size": stats["total"],
                "accuracy": round(stats["correct"] / stats["total"], 4)
            }
    
    return result


def generate_html_report(accuracy_data: dict) -> str:
    """Generate an HTML report page."""
    
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Agents Unite Accuracy Scorecard</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            max-width: 1200px;
            margin: 0 auto;
            padding: 20px;
            background: #f8f9fa;
            color: #212529;
        }}
        h1, h2 {{
            color: #1a1a1a;
        }}
        .header {{
            background: white;
            padding: 30px;
            border-radius: 8px;
            margin-bottom: 20px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .metric-box {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .stat-row {{
            display: flex;
            justify-content: space-between;
            padding: 10px 0;
            border-bottom: 1px solid #e9ecef;
        }}
        .stat-label {{
            font-weight: 500;
        }}
        .stat-value {{
            font-weight: 600;
            color: #0066cc;
        }}
        .baseline {{
            color: #999;
            font-size: 0.9em;
        }}
        .caveats {{
            background: #fff3cd;
            border-left: 4px solid #ffc107;
            padding: 20px;
            margin: 20px 0;
            border-radius: 4px;
        }}
        .caveats h3 {{
            margin-top: 0;
            color: #856404;
        }}
        .caveats ul {{
            margin: 10px 0;
            padding-left: 20px;
        }}
        .caveats li {{
            margin: 8px 0;
            color: #856404;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            background: white;
            margin: 10px 0;
        }}
        th, td {{
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid #e9ecef;
        }}
        th {{
            background: #f8f9fa;
            font-weight: 600;
        }}
        .footer {{
            margin-top: 40px;
            padding: 20px;
            text-align: center;
            color: #6c757d;
            font-size: 14px;
        }}
        .excluded {{
            background: #e9ecef;
            padding: 15px;
            border-radius: 4px;
            margin: 15px 0;
            font-size: 0.9em;
        }}
    </style>
</head>
<body>
    <div class="header">
        <h1>Agents Unite Accuracy Scorecard</h1>
        <p>Comparison of sentiment predictions vs. actual price movements</p>
        <p><small>Generated: {accuracy_data['generated_at']}</small></p>
        <p><small>{accuracy_data['neutral_handling']}</small></p>
    </div>
    
    <div class="caveats">
        <h3>⚠️ Important Limitations and Caveats</h3>
        <ul>
"""
    
    for caveat in accuracy_data["caveats"]:
        html += f"            <li>{caveat}</li>\n"
    
    overall = accuracy_data["overall"]
    exclusions = accuracy_data["exclusions"]
    
    html += f"""        </ul>
    </div>
    
    <div class="metric-box">
        <h2>Overall Performance</h2>
        <div class="stat-row">
            <span class="stat-label">Sample Size (1-day)</span>
            <span class="stat-value">{overall['sample_size_1d']:,}</span>
        </div>
        <div class="stat-row">
            <span class="stat-label">1-Day Directional Accuracy</span>
            <span class="stat-value">{overall['accuracy_1d']:.1%}</span>
        </div>
        <div class="stat-row baseline">
            <span class="stat-label">Always-Bullish Baseline (1-day)</span>
            <span class="stat-value">{overall['always_bullish_baseline_1d']:.1%}</span>
        </div>
        <div class="stat-row">
            <span class="stat-label">Sample Size (5-day)</span>
            <span class="stat-value">{overall['sample_size_5d']:,}</span>
        </div>
        <div class="stat-row">
            <span class="stat-label">5-Day Directional Accuracy</span>
            <span class="stat-value">{overall['accuracy_5d']:.1%}</span>
        </div>
        <div class="stat-row baseline">
            <span class="stat-label">Always-Bullish Baseline (5-day)</span>
            <span class="stat-value">{overall['always_bullish_baseline_5d']:.1%}</span>
        </div>
    </div>
    
    <div class="metric-box excluded">
        <h3>Exclusions</h3>
        <p><strong>Neutral sentiment:</strong> {exclusions['neutral_sentiment']:,} reports excluded (sentiment between -0.05 and +0.05)</p>
        <p><strong>Missing 1-day return:</strong> {exclusions['missing_1d_return']:,} reports excluded (no price data available)</p>
        <p><strong>Missing 5-day return:</strong> {exclusions['missing_5d_return']:,} reports excluded (no price data available)</p>
        <p><em>{exclusions['explanation']}</em></p>
    </div>
"""
    
    # By sector (1-day)
    if accuracy_data["by_sector_1d"]:
        html += """
    <div class="metric-box">
        <h2>Accuracy by Sector (1-Day)</h2>
        <table>
            <thead>
                <tr>
                    <th>Sector</th>
                    <th>Sample Size</th>
                    <th>Accuracy</th>
                </tr>
            </thead>
            <tbody>
"""
        
        for sector, stats in sorted(accuracy_data["by_sector_1d"].items(), key=lambda x: x[1]['accuracy'], reverse=True):
            html += f"""                <tr>
                    <td>{sector}</td>
                    <td>{stats['sample_size']:,}</td>
                    <td>{stats['accuracy']:.1%}</td>
                </tr>
"""
        
        html += """            </tbody>
        </table>
    </div>
"""
    
    # By year (1-day)
    if accuracy_data["by_year_1d"]:
        html += """
    <div class="metric-box">
        <h2>Accuracy Over Time (1-Day)</h2>
        <table>
            <thead>
                <tr>
                    <th>Year</th>
                    <th>Sample Size</th>
                    <th>Accuracy</th>
                </tr>
            </thead>
            <tbody>
"""
        
        for year, stats in sorted(accuracy_data["by_year_1d"].items()):
            html += f"""                <tr>
                    <td>{year}</td>
                    <td>{stats['sample_size']:,}</td>
                    <td>{stats['accuracy']:.1%}</td>
                </tr>
"""
        
        html += """            </tbody>
        </table>
    </div>
"""
    
    html += """
    <div class="footer">
        <p>Full data available at <a href="https://github.com/rahiakil/agents-unite">github.com/rahiakil/agents-unite</a></p>
        <p>JSON API: <a href="accuracy.json">accuracy.json</a></p>
    </div>
</body>
</html>
"""
    
    return html


def run_tests():
    """Run tests with hand-computed fixtures."""
    print("\nRunning accuracy calculation tests...")
    
    # Test fixture: 3 predictions
    test_reports = [
        {"date": "2024-01-01", "ticker": "TEST1", "user": "test", "sentiment_score": 0.3, "frontmatter": {}},  # Bullish
        {"date": "2024-01-01", "ticker": "TEST2", "user": "test", "sentiment_score": -0.2, "frontmatter": {}},  # Bearish
        {"date": "2024-01-01", "ticker": "TEST3", "user": "test", "sentiment_score": 0.02, "frontmatter": {}},  # Neutral (excluded)
    ]
    
    test_price_history = {
        "TEST1": {
            "2024-01-01": 100.0, "2024-01-02": 105.0, "2024-01-03": 106.0,
            "2024-01-04": 107.0, "2024-01-05": 108.0, "2024-01-08": 110.0
        },  # Up 5% 1-day, 10% 5-day
        "TEST2": {
            "2024-01-01": 100.0, "2024-01-02": 95.0, "2024-01-03": 94.0,
            "2024-01-04": 93.0, "2024-01-05": 92.0, "2024-01-08": 90.0
        },  # Down 5% 1-day, 10% 5-day
        "TEST3": {
            "2024-01-01": 100.0, "2024-01-02": 102.0, "2024-01-03": 101.5,
            "2024-01-04": 101.0, "2024-01-05": 100.5, "2024-01-08": 101.0
        },  # Up but neutral excluded
    }
    
    test_sectors = {"TEST1": "Technology", "TEST2": "Energy", "TEST3": "Utilities"}
    
    # Expected results:
    # TEST1: Bullish (0.3 > 0.05), return_1d = +5%, return_5d = +10% -> Correct on both
    # TEST2: Bearish (-0.2 < -0.05), return_1d = -5%, return_5d = -10% -> Correct on both
    # TEST3: Neutral (excluded from calculation)
    # Expected: 2/2 = 100% accuracy on 1-day and 5-day
    # Always-bullish baseline: 1/2 = 50% (TEST1 correct, TEST2 wrong)
    
    result = calculate_accuracy_metrics(test_reports, test_price_history, test_sectors)
    
    assert result["overall"]["sample_size_1d"] == 2, f"Expected 2 samples (1d), got {result['overall']['sample_size_1d']}"
    assert result["overall"]["sample_size_5d"] == 2, f"Expected 2 samples (5d), got {result['overall']['sample_size_5d']}"
    assert result["overall"]["accuracy_1d"] == 1.0, f"Expected 100% accuracy (1d), got {result['overall']['accuracy_1d']}"
    assert result["overall"]["accuracy_5d"] == 1.0, f"Expected 100% accuracy (5d), got {result['overall']['accuracy_5d']}"
    assert result["overall"]["always_bullish_baseline_1d"] == 0.5, f"Expected 50% baseline (1d), got {result['overall']['always_bullish_baseline_1d']}"
    assert result["exclusions"]["neutral_sentiment"] == 1, f"Expected 1 neutral exclusion, got {result['exclusions']['neutral_sentiment']}"
    
    print("✓ All tests passed!")


def main():
    # Run tests first
    run_tests()
    
    print("\nLoading sector mapping...")
    sectors = load_universe_sectors()
    print(f"Loaded {len(sectors)} ticker sectors")
    
    print("\nCollecting all reports...")
    reports = collect_all_reports()
    
    if not reports:
        print("No reports found", file=sys.stderr)
        sys.exit(1)
    
    print("\nBuilding price history...")
    price_history = build_price_history()
    
    print("\nCalculating accuracy metrics...")
    accuracy_data = calculate_accuracy_metrics(reports, price_history, sectors)
    
    # Ensure output directory exists
    API_DIR.mkdir(parents=True, exist_ok=True)
    
    # Write JSON
    json_path = API_DIR / "accuracy.json"
    with open(json_path, "w") as f:
        json.dump(accuracy_data, f, indent=2)
    print(f"\nWrote {json_path}")
    
    # Write HTML
    html_path = API_DIR / "accuracy.html"
    html_content = generate_html_report(accuracy_data)
    html_path.write_text(html_content, encoding="utf-8")
    print(f"Wrote {html_path}")
    
    # Print summary
    print("\n" + "=" * 60)
    print("ACCURACY SCORECARD SUMMARY")
    print("=" * 60)
    overall = accuracy_data['overall']
    print(f"Sample size (1-day): {overall['sample_size_1d']:,} predictions")
    print(f"Sample size (5-day): {overall['sample_size_5d']:,} predictions")
    print(f"1-day directional accuracy: {overall['accuracy_1d']:.1%}")
    print(f"5-day directional accuracy: {overall['accuracy_5d']:.1%}")
    print(f"\nBaseline (always-bullish):")
    print(f"  1-day: {overall['always_bullish_baseline_1d']:.1%}")
    print(f"  5-day: {overall['always_bullish_baseline_5d']:.1%}")
    
    exclusions = accuracy_data['exclusions']
    print(f"\nExclusions:")
    print(f"  Neutral sentiment: {exclusions['neutral_sentiment']:,}")
    print(f"  Missing 1-day return: {exclusions['missing_1d_return']:,}")
    print(f"  Missing 5-day return: {exclusions['missing_5d_return']:,}")
    
    print(f"\nFull report: {html_path}")
    print(f"JSON API: {json_path}")


if __name__ == "__main__":
    main()
