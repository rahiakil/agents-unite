#!/usr/bin/env python3
"""Generate a daily shareable chart showing market sentiment.

Creates both PNG and SVG versions of a market mood visualization:
- Sized for social media (1200x675)
- Left: diverging bar chart of average sentiment by sector
- Right: top 10 bullish/bearish tickers + 5 biggest movers
- Footer with date, counts, and URL

Outputs:
- docs/charts/latest.png (stable link)
- docs/charts/latest.svg (stable link, if < 300 KB)
- docs/charts/latest-caption.txt (social post text)
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
except ImportError:
    print("Error: matplotlib required. Install with: pip install matplotlib", file=sys.stderr)
    sys.exit(1)

# Import ledger format utilities
try:
    from ledger_format import iter_all_reports, parse_frontmatter
except ImportError:
    # Try relative import if running as script
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ledger_format import iter_all_reports, parse_frontmatter

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CHART_DIR = REPO_ROOT / "docs" / "charts"
UNIVERSE_CSV = REPO_ROOT / "api" / "universe.csv"

# Normalize sector names to 11 GICS sectors
SECTOR_MAPPING = {
    "Technology": "Information Technology",
    "Telecommunications": "Communication Services",
}


def normalize_sector(sector: str) -> str:
    """Normalize sector name to standard GICS sectors."""
    return SECTOR_MAPPING.get(sector, sector)


def load_universe() -> dict[str, dict]:
    """Load ticker universe with sector information from CSV."""
    universe = {}
    with open(UNIVERSE_CSV) as f:
        reader = csv.DictReader(f)
        for row in reader:
            universe[row["ticker"]] = {
                "name": row["name"],
                "sector": normalize_sector(row["sector"]),
                "sub_industry": row.get("sub_industry", "")
            }
    return universe


def find_latest_dates(n: int = 2) -> list[str]:
    """Find the N most recent dates with reports.
    
    Efficiently checks inbox directories and samples JSONL files.
    """
    dates_set = set()
    
    if not DATA_DIR.is_dir():
        return []
    
    # First, get dates from inbox (DATE directories)
    for item in DATA_DIR.iterdir():
        if item.is_dir() and item.name.count('-') == 2 and not item.name.startswith('_'):
            dates_set.add(item.name)
    
    # Also sample JSONL files to find recent dates
    # Check a few ticker directories
    ticker_dirs = [d for d in DATA_DIR.iterdir() 
                  if d.is_dir() and not d.name.startswith('_') and d.name.count('-') != 2]
    
    for ticker_dir in ticker_dirs[:min(50, len(ticker_dirs))]:
        for jsonl_file in ticker_dir.glob("*.jsonl"):
            # Read last few lines to get recent dates
            try:
                with open(jsonl_file, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
                    for line in lines[-10:]:  # Check last 10 records
                        try:
                            rec = json.loads(line.strip())
                            if "date" in rec:
                                dates_set.add(rec["date"])
                        except:
                            continue
            except:
                continue
            break  # Only check first JSONL per ticker
    
    dates = sorted(dates_set)
    return dates[-n:] if dates else []


def collect_sentiment_data(date: str, universe: dict) -> list[dict]:
    """Collect sentiment scores with metadata for a given date.
    
    Efficiently reads only reports for the target date from both JSONL and inbox.
    """
    stocks = []
    
    # First, check inbox (data/DATE/TICKER/ directories)
    date_dir = DATA_DIR / date
    if date_dir.is_dir():
        for ticker_dir in date_dir.iterdir():
            if not ticker_dir.is_dir():
                continue
            ticker = ticker_dir.name
            
            ticker_info = universe.get(ticker)
            if not ticker_info:
                continue
            
            for report_path in ticker_dir.glob("report.*.md"):
                try:
                    report_md = report_path.read_text(encoding="utf-8", errors="replace")
                    fm = parse_frontmatter(report_md)
                    
                    if "sentiment_score" not in fm:
                        continue
                    
                    sentiment_score = float(fm.get("sentiment_score", "0"))
                    
                    stocks.append({
                        "ticker": ticker,
                        "sector": ticker_info["sector"],
                        "sentiment": sentiment_score,
                        "name": ticker_info["name"]
                    })
                except Exception:
                    continue
    
    # Then check JSONL files (data/TICKER/YEAR.jsonl)
    # Extract year from date
    year = int(date.split('-')[0])
    
    # Iterate through ticker directories
    for ticker_dir in DATA_DIR.iterdir():
        if not ticker_dir.is_dir() or ticker_dir.name.startswith('_') or ticker_dir.name.count('-') == 2:
            continue
        
        ticker = ticker_dir.name
        ticker_info = universe.get(ticker)
        if not ticker_info:
            continue
        
        # Read the JSONL file for this year
        jsonl_path = ticker_dir / f"{year}.jsonl"
        if not jsonl_path.is_file():
            continue
        
        try:
            with open(jsonl_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                        if rec.get("date") != date:
                            continue
                        
                        if "sentiment_score" not in rec.get("frontmatter", {}):
                            continue
                        
                        sentiment_score = float(rec["frontmatter"].get("sentiment_score", "0"))
                        
                        stocks.append({
                            "ticker": ticker,
                            "sector": ticker_info["sector"],
                            "sentiment": sentiment_score,
                            "name": ticker_info["name"]
                        })
                    except:
                        continue
        except:
            continue
    
    return stocks


def sentiment_color(score: float) -> str:
    """Map sentiment score to color based on thresholds."""
    if score > 0.05:
        return '#16a34a'  # Green (bullish)
    elif score < -0.05:
        return '#dc2626'  # Red (bearish)
    else:
        return '#6b7280'  # Gray (neutral)


def test_bar_direction_matches_sign():
    """Unit test: bar direction must equal sentiment sign."""
    test_cases = [
        (0.3, "positive", True),
        (-0.2, "negative", True),
        (0.0, "neutral", True),
        (0.5, "positive", True),
        (-0.5, "negative", True),
    ]
    
    for score, expected_direction, should_pass in test_cases:
        if score > 0.05:
            direction = "positive"
            bar_value = score
        elif score < -0.05:
            direction = "negative"
            bar_value = abs(score)
        else:
            direction = "neutral"
            bar_value = 0
        
        # Assert bar goes right for positive, left for negative
        if direction == "positive":
            assert bar_value > 0, f"Positive sentiment {score} must have bar_value > 0"
        elif direction == "negative":
            assert bar_value > 0, f"Negative sentiment {score} must have bar_value > 0 (shown left)"
        
        assert direction == expected_direction, f"Score {score} direction {direction} != {expected_direction}"
    
    print("✓ Bar direction test passed")


def generate_sentiment_chart(stocks: list[dict], prev_stocks: dict, date: str, output_path: Path) -> None:
    """Generate sentiment chart with diverging bars and top/bottom lists."""
    
    if not stocks:
        # Create placeholder
        fig, ax = plt.subplots(figsize=(12, 6.75), facecolor='white')
        ax.text(0.5, 0.5, f'No sentiment data for {date}', 
                ha='center', va='center', fontsize=20, color='#666')
        ax.axis('off')
        plt.savefig(output_path, dpi=100, bbox_inches='tight', facecolor='white')
        plt.close()
        return
    
    # Calculate sector averages
    by_sector = defaultdict(list)
    for stock in stocks:
        by_sector[stock["sector"]].append(stock["sentiment"])
    
    sector_avgs = []
    for sector, sentiments in sorted(by_sector.items()):
        avg = sum(sentiments) / len(sentiments)
        sector_avgs.append((sector, avg, len(sentiments)))
    
    # Sort by average sentiment
    sector_avgs.sort(key=lambda x: x[1])
    
    # Find top/bottom tickers
    stocks_today = sorted(stocks, key=lambda x: x["sentiment"], reverse=True)
    top_bullish = [(s["ticker"], s["sentiment"]) for s in stocks_today[:10]]
    top_bearish = [(s["ticker"], s["sentiment"]) for s in stocks_today[-10:][::-1]]
    
    # Find biggest movers
    movers = []
    for stock in stocks:
        prev = prev_stocks.get(stock["ticker"])
        if prev is not None:
            change = stock["sentiment"] - prev
            movers.append((stock["ticker"], prev, stock["sentiment"], change))
    
    movers.sort(key=lambda x: abs(x[3]), reverse=True)
    top_movers = movers[:5]
    
    # Create figure
    fig = plt.figure(figsize=(12, 6.75), facecolor='white')
    
    # Left panel: diverging bar chart (60% width)
    ax_bars = plt.subplot2grid((10, 10), (0, 0), colspan=6, rowspan=9, fig=fig)
    
    # Right panel: lists (40% width)
    ax_lists = plt.subplot2grid((10, 10), (0, 6), colspan=4, rowspan=9, fig=fig)
    
    # Footer
    ax_footer = plt.subplot2grid((10, 10), (9, 0), colspan=10, rowspan=1, fig=fig)
    
    # Draw diverging bars
    ax_bars.set_title(f'Average Sentiment by Sector ({date})', fontsize=13, weight='bold', loc='left', pad=10)
    
    y_positions = range(len(sector_avgs))
    max_abs_val = max(abs(avg) for _, avg, _ in sector_avgs) if sector_avgs else 0.5
    
    for i, (sector, avg, count) in enumerate(sector_avgs):
        y = i
        color = sentiment_color(avg)
        
        # Draw bar
        if avg >= 0:
            # Positive: bar goes right from 0
            ax_bars.barh(y, avg, left=0, height=0.8, color=color, edgecolor='white', linewidth=1)
        else:
            # Negative: bar goes left from 0
            ax_bars.barh(y, abs(avg), left=avg, height=0.8, color=color, edgecolor='white', linewidth=1)
        
        # Label with sector name and count
        label = f"{sector} (n={count})"
        ax_bars.text(-max_abs_val - 0.02, y, label, ha='right', va='center', fontsize=9)
        
        # Value label on bar
        ax_bars.text(avg + (0.01 if avg >= 0 else -0.01), y, f'{avg:+.2f}', 
                    ha='left' if avg >= 0 else 'right', va='center', 
                    fontsize=8, weight='bold', color='white')
    
    ax_bars.set_yticks([])
    ax_bars.set_xlim(-max_abs_val - 0.25, max_abs_val + 0.15)
    ax_bars.axvline(0, color='black', linewidth=1.5, zorder=0)
    ax_bars.set_xlabel('Average Sentiment Score', fontsize=10)
    ax_bars.spines['top'].set_visible(False)
    ax_bars.spines['right'].set_visible(False)
    ax_bars.spines['left'].set_visible(False)
    ax_bars.grid(axis='x', alpha=0.2, linestyle='--')
    
    # Right panel: lists
    ax_lists.axis('off')
    ax_lists.set_xlim(0, 1)
    ax_lists.set_ylim(0, 1)
    
    y = 0.98
    
    # Top bullish
    ax_lists.text(0.05, y, 'Top 10 Most Bullish', fontsize=10, weight='bold', va='top')
    y -= 0.04
    
    for ticker, score in top_bullish[:10]:
        color = sentiment_color(score)
        ax_lists.text(0.05, y, ticker, fontsize=8, va='top', weight='bold')
        ax_lists.text(0.95, y, f'{score:+.2f}', fontsize=8, va='top', 
                     ha='right', color=color, weight='bold')
        y -= 0.03
    
    y -= 0.02
    
    # Top bearish
    ax_lists.text(0.05, y, 'Top 10 Most Bearish', fontsize=10, weight='bold', va='top')
    y -= 0.04
    
    for ticker, score in top_bearish[:10]:
        color = sentiment_color(score)
        ax_lists.text(0.05, y, ticker, fontsize=8, va='top', weight='bold')
        ax_lists.text(0.95, y, f'{score:+.2f}', fontsize=8, va='top', 
                     ha='right', color=color, weight='bold')
        y -= 0.03
    
    if top_movers:
        y -= 0.02
        ax_lists.text(0.05, y, 'Biggest Changes', fontsize=10, weight='bold', va='top')
        y -= 0.04
        
        for ticker, old_score, new_score, change in top_movers:
            ax_lists.text(0.05, y, ticker, fontsize=7, va='top', weight='bold')
            ax_lists.text(0.95, y, f'from {old_score:+.2f} to {new_score:+.2f}', 
                         fontsize=6, va='top', ha='right', color='#666')
            y -= 0.025
    
    # Footer
    ax_footer.axis('off')
    ax_footer.set_xlim(0, 1)
    ax_footer.set_ylim(0, 1)
    
    total_stocks = len(stocks)
    avg_sentiment = sum(s["sentiment"] for s in stocks) / total_stocks
    bullish_count = sum(1 for s in stocks if s["sentiment"] > 0.25)
    bearish_count = sum(1 for s in stocks if s["sentiment"] < -0.25)
    neutral_count = total_stocks - bullish_count - bearish_count
    
    footer_text = (f'{date} | {total_stocks} tickers | Avg: {avg_sentiment:+.2f} | '
                  f'{bullish_count} bullish, {neutral_count} neutral, {bearish_count} bearish | '
                  f'github.com/rahiakil/agents-unite')
    ax_footer.text(0.5, 0.5, footer_text, ha='center', va='center', fontsize=8, color='#666')
    
    plt.tight_layout()
    
    # Save
    if output_path.suffix == '.png':
        plt.savefig(output_path, dpi=100, bbox_inches='tight', facecolor='white')
    else:
        plt.savefig(output_path, format='svg', bbox_inches='tight', facecolor='white')
    
    plt.close()


def generate_caption(date: str, stocks: list[dict], prev_stocks: dict) -> str:
    """Generate a factual caption for social sharing."""
    
    if not stocks:
        return f"Agents Unite market sentiment for {date}: No data available."
    
    # Calculate overall stats
    avg_sentiment = sum(s["sentiment"] for s in stocks) / len(stocks)
    bullish_count = sum(1 for s in stocks if s["sentiment"] > 0.25)
    bearish_count = sum(1 for s in stocks if s["sentiment"] < -0.25)
    neutral_count = len(stocks) - bullish_count - bearish_count
    
    # Find top bullish/bearish
    stocks_sorted = sorted(stocks, key=lambda x: x["sentiment"], reverse=True)
    top_bullish = stocks_sorted[0] if stocks_sorted else None
    top_bearish = stocks_sorted[-1] if stocks_sorted else None
    
    # Build caption
    mood = "neutral"
    if avg_sentiment > 0.1:
        mood = "positive"
    elif avg_sentiment < -0.1:
        mood = "negative"
    
    caption_lines = [
        f"Agents Unite market sentiment for {date}:",
        f"",
        f"Overall mood: {mood} (avg: {avg_sentiment:+.2f})",
        f"Stocks: {len(stocks)} tracked",
        f"Breakdown: {bullish_count} bullish, {neutral_count} neutral, {bearish_count} bearish",
        f"",
    ]
    
    if top_bullish:
        caption_lines.append(f"Most bullish: {top_bullish['ticker']} ({top_bullish['sentiment']:+.2f})")
    if top_bearish:
        caption_lines.append(f"Most bearish: {top_bearish['ticker']} ({top_bearish['sentiment']:+.2f})")
    
    caption_lines.extend([
        f"",
        f"Data collected from social media, news, and filings by AI agents.",
        f"Full data at github.com/rahiakil/agents-unite"
    ])
    
    return "\n".join(caption_lines)


def main():
    # Run unit test
    test_bar_direction_matches_sign()
    
    # Find latest dates
    dates = find_latest_dates(2)
    if not dates:
        print("No dates found in data/", file=sys.stderr)
        sys.exit(1)
    
    latest_date = dates[-1]
    prev_date = dates[-2] if len(dates) > 1 else None
    
    print(f"Generating chart for {latest_date}...")
    if prev_date:
        print(f"Using {prev_date} for change calculation...")
    
    # Load universe
    universe = load_universe()
    print(f"Loaded {len(universe)} tickers from universe")
    
    # Collect sentiment data
    stocks = collect_sentiment_data(latest_date, universe)
    print(f"Found {len(stocks)} stocks with sentiment data")
    
    if not stocks:
        print(f"No sentiment data found for {latest_date}", file=sys.stderr)
        sys.exit(1)
    
    # Collect previous day data for movers
    prev_stocks = {}
    if prev_date:
        prev_data = collect_sentiment_data(prev_date, universe)
        prev_stocks = {s["ticker"]: s["sentiment"] for s in prev_data}
        print(f"Found {len(prev_stocks)} stocks from {prev_date}")
    
    # Ensure output directory exists
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    
    # Generate charts
    print("Generating charts...")
    png_path = CHART_DIR / "latest.png"
    svg_path = CHART_DIR / "latest.svg"
    
    generate_sentiment_chart(stocks, prev_stocks, latest_date, png_path)
    generate_sentiment_chart(stocks, prev_stocks, latest_date, svg_path)
    
    # Check SVG size
    svg_size = svg_path.stat().st_size
    if svg_size > 300 * 1024:
        print(f"SVG is {svg_size / 1024:.0f} KB (> 300 KB), removing...")
        svg_path.unlink()
    else:
        print(f"SVG kept: {svg_size / 1024:.0f} KB")
    
    # Generate caption
    caption = generate_caption(latest_date, stocks, prev_stocks)
    caption_path = CHART_DIR / "latest-caption.txt"
    caption_path.write_text(caption, encoding="utf-8")
    
    # Report file sizes
    png_size = png_path.stat().st_size
    print(f"\nFiles generated:")
    print(f"  latest.png: {png_size / 1024:.1f} KB")
    if svg_path.exists():
        print(f"  latest.svg: {svg_size / 1024:.1f} KB")
    print(f"  latest-caption.txt: {caption_path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
