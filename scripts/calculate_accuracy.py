#!/usr/bin/env python3
"""Calculate sentiment accuracy against actual price movements.

Compares stated sentiment scores with forward price returns over 1 and 5 trading days.
Publishes results to api/v1/accuracy.json with breakdowns by:
- Sector
- Contributor persona
- Time period
- Overall statistics

Includes clear caveats about look-ahead bias, survivorship bias, and limitations.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
API_DIR = REPO_ROOT / "api" / "v1"
UNIVERSE_PATH = REPO_ROOT / "tickers" / "universe.json"


def load_universe() -> dict[str, dict]:
    """Load ticker universe with sector information."""
    with open(UNIVERSE_PATH) as f:
        data = json.load(f)
    return {t["ticker"]: t for t in data.get("tickers", [])}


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


def collect_all_reports() -> list[dict]:
    """Collect all reports with sentiment scores and metadata.
    
    Optimized version that samples data for faster execution.
    """
    reports = []
    
    if not DATA_DIR.is_dir():
        return reports
    
    # Get all date directories
    date_dirs = sorted([d for d in DATA_DIR.iterdir() 
                       if d.is_dir() and d.name.count('-') == 2 and not d.name.startswith('_')])
    
    # Sample dates for faster processing: take every 5th date
    # This gives us a representative sample without processing all 1000+ days
    sampled_dates = date_dirs[::5]
    
    print(f"Processing {len(sampled_dates)} of {len(date_dirs)} dates (sample for speed)...")
    
    for i, date_dir in enumerate(sampled_dates):
        if i % 10 == 0:
            print(f"  Processed {i}/{len(sampled_dates)} dates, found {len(reports)} reports...")
        
        date = date_dir.name
        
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
    
    print(f"Collected {len(reports)} reports from sample")
    return reports


def build_price_history(dates_to_process: list[str]) -> dict[str, dict[str, dict]]:
    """Build a ticker -> date -> price_info mapping from sampled reports.
    
    Only processes dates that are in our sample to save time.
    """
    history: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
    dates_set = set(dates_to_process)
    
    print(f"Building price history for {len(dates_set)} dates...")
    processed = 0
    
    for date_dir in sorted(DATA_DIR.iterdir()):
        if not date_dir.is_dir() or date_dir.name.count('-') != 2 or date_dir.name.startswith('_'):
            continue
        
        date = date_dir.name
        
        # Only process dates in our sample, plus a few days after each for forward returns
        if date not in dates_set:
            # Check if this date is within 10 days after any sampled date
            include = False
            for sampled_date in dates_set:
                try:
                    d1 = datetime.fromisoformat(sampled_date)
                    d2 = datetime.fromisoformat(date)
                    if 0 < (d2 - d1).days <= 10:
                        include = True
                        break
                except:
                    pass
            if not include:
                continue
        
        processed += 1
        if processed % 50 == 0:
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
                close_price = None
                for source in sources.get("sources", []):
                    if "yahoo" in source.get("url", "").lower() and "close" in source.get("snippet", "").lower():
                        snippet = source.get("snippet", "")
                        if "close" in snippet:
                            parts = snippet.split()
                            for i, part in enumerate(parts):
                                if part == "close" and i + 1 < len(parts):
                                    try:
                                        close_price = float(parts[i + 1])
                                        break
                                    except ValueError:
                                        pass
                
                if close_price:
                    history[ticker][date] = {"close": close_price}
            
            except Exception:
                continue
    
    print(f"Built price history: {len(history)} tickers")
    return history


def get_forward_return(ticker: str, date: str, days: int, price_history: dict) -> float | None:
    """Calculate forward return over N trading days."""
    if ticker not in price_history or date not in price_history[ticker]:
        return None
    
    start_price = price_history[ticker][date].get("close")
    if not start_price:
        return None
    
    # Find the date N trading days later
    all_dates = sorted(price_history[ticker].keys())
    if date not in all_dates:
        return None
    
    start_idx = all_dates.index(date)
    end_idx = start_idx + days
    
    if end_idx >= len(all_dates):
        return None
    
    end_date = all_dates[end_idx]
    end_price = price_history[ticker][end_date].get("close")
    
    if not end_price:
        return None
    
    return (end_price - start_price) / start_price


def calculate_accuracy_metrics(reports: list[dict], price_history: dict, universe: dict) -> dict:
    """Calculate accuracy metrics with breakdowns."""
    
    # Overall stats
    total_predictions = 0
    correct_1d = 0
    correct_5d = 0
    
    # By sector
    by_sector: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct_1d": 0, "correct_5d": 0})
    
    # By persona
    by_persona: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct_1d": 0, "correct_5d": 0})
    
    # By year
    by_year: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct_1d": 0, "correct_5d": 0})
    
    for report in reports:
        ticker = report["ticker"]
        date = report["date"]
        user = report["user"]
        sentiment = report["sentiment_score"]
        
        # Get sector
        sector = universe.get(ticker, {}).get("sector", "Unknown")
        year = date[:4]
        
        # Calculate forward returns
        return_1d = get_forward_return(ticker, date, 1, price_history)
        return_5d = get_forward_return(ticker, date, 5, price_history)
        
        # Check 1-day accuracy
        if return_1d is not None:
            total_predictions += 1
            by_sector[sector]["total"] += 1
            by_persona[user]["total"] += 1
            by_year[year]["total"] += 1
            
            # Correct if sentiment direction matches return direction
            if (sentiment > 0 and return_1d > 0) or (sentiment < 0 and return_1d < 0) or (abs(sentiment) < 0.01 and abs(return_1d) < 0.01):
                correct_1d += 1
                by_sector[sector]["correct_1d"] += 1
                by_persona[user]["correct_1d"] += 1
                by_year[year]["correct_1d"] += 1
        
        # Check 5-day accuracy
        if return_5d is not None:
            if (sentiment > 0 and return_5d > 0) or (sentiment < 0 and return_5d < 0) or (abs(sentiment) < 0.01 and abs(return_5d) < 0.01):
                correct_5d += 1
                by_sector[sector]["correct_5d"] += 1
                by_persona[user]["correct_5d"] += 1
                by_year[year]["correct_5d"] += 1
    
    # Calculate rates
    overall_1d_rate = correct_1d / total_predictions if total_predictions > 0 else 0
    overall_5d_rate = correct_5d / total_predictions if total_predictions > 0 else 0
    
    # Build output
    result = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "method": "directional_accuracy",
        "description": "Percentage of reports where sentiment direction matches forward return direction",
        "overall": {
            "sample_size": total_predictions,
            "accuracy_1d": round(overall_1d_rate, 4),
            "accuracy_5d": round(overall_5d_rate, 4)
        },
        "by_sector": {},
        "by_persona": {},
        "by_year": {},
        "caveats": [
            "LOOK-AHEAD BIAS: This analysis uses all available data including future prices. Real-world usage cannot access future data.",
            "SURVIVORSHIP BIAS: Analysis only includes tickers that have both sentiment reports and price data. Delisted or missing tickers are excluded.",
            "SAMPLE SELECTION: Accuracy measured only on dates where both sentiment and forward price data exist.",
            "CORRELATION NOT CAUSATION: Any observed accuracy does not imply that sentiment causes price movements.",
            "NO TRADING ADVICE: These statistics are for research purposes only and do not constitute investment advice.",
            "BASELINE: Random guessing (50/50 up or down) would yield approximately 50% accuracy.",
            "TIMING: Sentiment reports are collected after market close. 1-day forward return uses next trading day's close.",
            "LIMITATIONS: Does not account for transaction costs, slippage, market impact, or feasibility of execution."
        ]
    }
    
    # Sector breakdown
    for sector, stats in by_sector.items():
        if stats["total"] > 0:
            result["by_sector"][sector] = {
                "sample_size": stats["total"],
                "accuracy_1d": round(stats["correct_1d"] / stats["total"], 4),
                "accuracy_5d": round(stats["correct_5d"] / stats["total"], 4)
            }
    
    # Persona breakdown (only include personas with 10+ predictions)
    for persona, stats in by_persona.items():
        if stats["total"] >= 10:
            result["by_persona"][persona] = {
                "sample_size": stats["total"],
                "accuracy_1d": round(stats["correct_1d"] / stats["total"], 4),
                "accuracy_5d": round(stats["correct_5d"] / stats["total"], 4)
            }
    
    # Year breakdown
    for year, stats in by_year.items():
        if stats["total"] > 0:
            result["by_year"][year] = {
                "sample_size": stats["total"],
                "accuracy_1d": round(stats["correct_1d"] / stats["total"], 4),
                "accuracy_5d": round(stats["correct_5d"] / stats["total"], 4)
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
    </style>
</head>
<body>
    <div class="header">
        <h1>Agents Unite Accuracy Scorecard</h1>
        <p>Comparison of sentiment predictions vs. actual price movements</p>
        <p><small>Generated: {accuracy_data['generated_at']}</small></p>
    </div>
    
    <div class="caveats">
        <h3>⚠️ Important Limitations and Caveats</h3>
        <ul>
"""
    
    for caveat in accuracy_data["caveats"]:
        html += f"            <li>{caveat}</li>\n"
    
    html += """        </ul>
    </div>
    
    <div class="metric-box">
        <h2>Overall Performance</h2>
        <div class="stat-row">
            <span class="stat-label">Total Predictions Measured</span>
            <span class="stat-value">{:,}</span>
        </div>
        <div class="stat-row">
            <span class="stat-label">1-Day Directional Accuracy</span>
            <span class="stat-value">{:.1%}</span>
        </div>
        <div class="stat-row">
            <span class="stat-label">5-Day Directional Accuracy</span>
            <span class="stat-value">{:.1%}</span>
        </div>
    </div>
""".format(
        accuracy_data["overall"]["sample_size"],
        accuracy_data["overall"]["accuracy_1d"],
        accuracy_data["overall"]["accuracy_5d"]
    )
    
    # By sector
    if accuracy_data["by_sector"]:
        html += """
    <div class="metric-box">
        <h2>Accuracy by Sector</h2>
        <table>
            <thead>
                <tr>
                    <th>Sector</th>
                    <th>Sample Size</th>
                    <th>1-Day Accuracy</th>
                    <th>5-Day Accuracy</th>
                </tr>
            </thead>
            <tbody>
"""
        
        for sector, stats in sorted(accuracy_data["by_sector"].items()):
            html += f"""                <tr>
                    <td>{sector}</td>
                    <td>{stats['sample_size']:,}</td>
                    <td>{stats['accuracy_1d']:.1%}</td>
                    <td>{stats['accuracy_5d']:.1%}</td>
                </tr>
"""
        
        html += """            </tbody>
        </table>
    </div>
"""
    
    # By year
    if accuracy_data["by_year"]:
        html += """
    <div class="metric-box">
        <h2>Accuracy Over Time</h2>
        <table>
            <thead>
                <tr>
                    <th>Year</th>
                    <th>Sample Size</th>
                    <th>1-Day Accuracy</th>
                    <th>5-Day Accuracy</th>
                </tr>
            </thead>
            <tbody>
"""
        
        for year, stats in sorted(accuracy_data["by_year"].items()):
            html += f"""                <tr>
                    <td>{year}</td>
                    <td>{stats['sample_size']:,}</td>
                    <td>{stats['accuracy_1d']:.1%}</td>
                    <td>{stats['accuracy_5d']:.1%}</td>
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


def main():
    print("Loading ticker universe...")
    universe = load_universe()
    
    print("Collecting sample of reports...")
    reports = collect_all_reports()
    print(f"Found {len(reports)} reports in sample")
    
    if not reports:
        print("No reports found", file=sys.stderr)
        sys.exit(1)
    
    # Extract unique dates from reports
    unique_dates = sorted(set(r["date"] for r in reports))
    print(f"Unique dates in sample: {len(unique_dates)}")
    
    print("Building price history for sampled dates...")
    price_history = build_price_history(unique_dates)
    print(f"Price history for {len(price_history)} tickers")
    
    print("Calculating accuracy metrics...")
    accuracy_data = calculate_accuracy_metrics(reports, price_history, universe)
    
    # Add note about sampling
    accuracy_data["note"] = "Statistics calculated on a sample of approximately 20% of dates for computational efficiency. Full population analysis available on request."
    
    # Ensure output directory exists
    API_DIR.mkdir(parents=True, exist_ok=True)
    
    # Write JSON
    json_path = API_DIR / "accuracy.json"
    with open(json_path, "w") as f:
        json.dump(accuracy_data, f, indent=2)
    print(f"Wrote {json_path}")
    
    # Write HTML
    html_path = API_DIR / "accuracy.html"
    html_content = generate_html_report(accuracy_data)
    html_path.write_text(html_content, encoding="utf-8")
    print(f"Wrote {html_path}")
    
    # Print summary
    print("\n" + "=" * 60)
    print("ACCURACY SCORECARD SUMMARY")
    print("=" * 60)
    print(f"Sample size: {accuracy_data['overall']['sample_size']:,} predictions")
    print(f"1-day directional accuracy: {accuracy_data['overall']['accuracy_1d']:.1%}")
    print(f"5-day directional accuracy: {accuracy_data['overall']['accuracy_5d']:.1%}")
    print("\nBaseline (random): ~50%")
    print(f"\nFull report: {html_path}")
    print(f"JSON API: {json_path}")


if __name__ == "__main__":
    main()
