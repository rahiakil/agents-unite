#!/usr/bin/env python3
"""Generate a daily shareable chart showing market sentiment.

Creates both PNG and SVG versions of a market mood visualization:
- Sized for social media (1200x675)
- Treemap/heatmap of all tickers by sector, sized by market cap
- Shows biggest sentiment movers vs. prior day
- Includes footer with date, ticker count, and source URL

Outputs:
- docs/charts/latest.png (stable link)
- docs/charts/latest.svg (stable link)
- docs/charts/YYYY-MM-DD.png (dated archive)
- docs/charts/YYYY-MM-DD.svg (dated archive)
- docs/charts/YYYY-MM-DD-caption.txt (social post text)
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
    import matplotlib.patches as mpatches
    from matplotlib.patches import Rectangle
except ImportError:
    print("Error: matplotlib required. Install with: pip install matplotlib", file=sys.stderr)
    sys.exit(1)

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CHART_DIR = REPO_ROOT / "docs" / "charts"
UNIVERSE_CSV = REPO_ROOT / "api" / "universe.csv"


def load_universe() -> dict[str, dict]:
    """Load ticker universe with sector information from CSV."""
    universe = {}
    with open(UNIVERSE_CSV) as f:
        reader = csv.DictReader(f)
        for row in reader:
            universe[row["ticker"]] = {
                "name": row["name"],
                "sector": row["sector"],
                "sub_industry": row.get("sub_industry", "")
            }
    return universe


def find_latest_dates(n: int = 2) -> list[str]:
    """Find the N most recent dates in data/ with reports."""
    if not DATA_DIR.is_dir():
        return []
    
    dates = sorted([d.name for d in DATA_DIR.iterdir() 
                   if d.is_dir() and d.name.count('-') == 2 and not d.name.startswith('_')])
    return dates[-n:] if dates else []


def collect_sentiment_data(date: str, universe: dict) -> list[dict]:
    """Collect sentiment scores with metadata for a given date."""
    date_dir = DATA_DIR / date
    if not date_dir.is_dir():
        return []
    
    stocks = []
    
    for ticker_dir in date_dir.iterdir():
        if not ticker_dir.is_dir():
            continue
        ticker = ticker_dir.name
        
        # Get sector from universe
        ticker_info = universe.get(ticker)
        if not ticker_info:
            continue
        
        sector = ticker_info["sector"]
        
        # Find report file
        report_files = list(ticker_dir.glob("report.*.md"))
        if not report_files:
            continue
        
        report_path = report_files[0]
        
        try:
            text = report_path.read_text(encoding="utf-8")
            # Extract sentiment_score from frontmatter
            if text.startswith("---"):
                end = text.find("\n---", 3)
                if end > 0:
                    fm = text[3:end]
                    sentiment_score = None
                    for line in fm.splitlines():
                        if line.startswith("sentiment_score:"):
                            score_str = line.split(":", 1)[1].strip()
                            try:
                                sentiment_score = float(score_str)
                            except ValueError:
                                pass
                            break
                    
                    if sentiment_score is None:
                        continue
                    
                    # Try to load market cap from sources file
                    user = report_path.name[len("report."):-len(".md")]
                    sources_path = ticker_dir / f"sources.{user}.json"
                    market_cap = None
                    if sources_path.is_file():
                        try:
                            sources = json.load(sources_path.open())
                            if "market_data" in sources and "fundamentals" in sources["market_data"]:
                                market_cap = sources["market_data"]["fundamentals"].get("market_cap")
                        except Exception:
                            pass
                    
                    stocks.append({
                        "ticker": ticker,
                        "sector": sector,
                        "sentiment": sentiment_score,
                        "market_cap": market_cap or 1e9,  # Default 1B for sizing
                        "name": ticker_info["name"]
                    })
        except Exception:
            continue
    
    return stocks


def sentiment_color(score: float) -> str:
    """Map sentiment score to color."""
    if score > 0.1:
        intensity = min(abs(score), 0.5) / 0.5
        # Green gradient
        g = int(100 + (200 - 100) * intensity)
        return f'#00{g:02x}00'
    elif score < -0.1:
        intensity = min(abs(score), 0.5) / 0.5
        # Red gradient
        r = int(150 + (255 - 150) * intensity)
        return f'#{r:02x}3030'
    else:
        # Neutral gray
        return '#808080'


def squarify_layout(sizes: list[float], x: float, y: float, width: float, height: float) -> list[dict]:
    """Simple squarified treemap layout algorithm."""
    if not sizes:
        return []
    
    total = sum(sizes)
    if total == 0:
        return []
    
    rects = []
    remaining = list(sizes)
    rx, ry, rw, rh = x, y, width, height
    
    while remaining:
        if rw > rh:
            # Horizontal split
            aspect_w = rw
            aspect_h = rh
            vertical = False
        else:
            # Vertical split
            aspect_w = rh
            aspect_h = rw
            vertical = True
        
        # Take first item
        size = remaining.pop(0)
        norm_size = size / sum([size] + remaining) if remaining else 1.0
        
        if vertical:
            h = aspect_w * norm_size
            rects.append({"x": rx, "y": ry, "width": rw, "height": h})
            ry += h
            rh -= h
        else:
            w = aspect_w * norm_size
            rects.append({"x": rx, "y": ry, "width": w, "height": rh})
            rx += w
            rw -= w
    
    return rects


def generate_treemap_chart(stocks: list[dict], prev_stocks: dict, date: str, output_path: Path) -> None:
    """Generate a treemap showing all stocks by sector, colored by sentiment."""
    
    if not stocks:
        # Create placeholder
        fig, ax = plt.subplots(figsize=(12, 6.75), facecolor='white')
        ax.text(0.5, 0.5, f'No sentiment data for {date}', 
                ha='center', va='center', fontsize=20, color='#666')
        ax.axis('off')
        plt.savefig(output_path, dpi=100, bbox_inches='tight', facecolor='white')
        plt.close()
        return
    
    # Group by sector
    by_sector = defaultdict(list)
    for stock in stocks:
        by_sector[stock["sector"]].append(stock)
    
    # Create figure with two panels: main treemap + movers
    fig = plt.figure(figsize=(12, 6.75), facecolor='white')
    
    # Main treemap (80% width)
    ax_main = plt.subplot2grid((10, 10), (0, 0), colspan=7, rowspan=9, fig=fig)
    
    # Movers panel (20% width)
    ax_movers = plt.subplot2grid((10, 10), (0, 7), colspan=3, rowspan=9, fig=fig)
    
    # Footer
    ax_footer = plt.subplot2grid((10, 10), (9, 0), colspan=10, rowspan=1, fig=fig)
    
    # Calculate sector sizes (sum of market caps)
    sector_sizes = {}
    for sector, sector_stocks in by_sector.items():
        sector_sizes[sector] = sum(s["market_cap"] for s in sector_stocks)
    
    # Sort sectors by size
    sorted_sectors = sorted(sector_sizes.items(), key=lambda x: x[1], reverse=True)
    
    # Layout sectors
    sector_values = [v for _, v in sorted_sectors]
    sector_rects = squarify_layout(sector_values, 0, 0, 1, 1)
    
    # Draw each sector's stocks
    for (sector, _), sector_rect in zip(sorted_sectors, sector_rects):
        sector_stocks = by_sector[sector]
        stock_sizes = [s["market_cap"] for s in sector_stocks]
        
        # Layout stocks within sector
        stock_rects = squarify_layout(
            stock_sizes,
            sector_rect["x"], sector_rect["y"],
            sector_rect["width"], sector_rect["height"]
        )
        
        # Draw each stock
        for stock, rect in zip(sector_stocks, stock_rects):
            color = sentiment_color(stock["sentiment"])
            ax_main.add_patch(Rectangle(
                (rect["x"], rect["y"]), rect["width"], rect["height"],
                facecolor=color, edgecolor='white', linewidth=0.5
            ))
            
            # Add ticker label if rect is big enough
            if rect["width"] * rect["height"] > 0.001:
                ax_main.text(
                    rect["x"] + rect["width"] / 2,
                    rect["y"] + rect["height"] / 2,
                    stock["ticker"],
                    ha='center', va='center',
                    fontsize=6, color='white', weight='bold'
                )
        
        # Add sector label
        if sector_rect["width"] * sector_rect["height"] > 0.02:
            ax_main.text(
                sector_rect["x"] + 0.005,
                sector_rect["y"] + sector_rect["height"] - 0.01,
                sector,
                ha='left', va='top',
                fontsize=8, color='white', weight='bold',
                bbox=dict(boxstyle='round,pad=0.3', facecolor='black', alpha=0.6, edgecolor='none')
            )
    
    ax_main.set_xlim(0, 1)
    ax_main.set_ylim(0, 1)
    ax_main.set_aspect('equal')
    ax_main.axis('off')
    ax_main.set_title(f'Market Sentiment Map: {date}', fontsize=14, weight='bold', pad=10)
    
    # Movers panel
    movers = []
    for stock in stocks:
        prev = prev_stocks.get(stock["ticker"])
        if prev:
            change = stock["sentiment"] - prev
            movers.append((stock["ticker"], change, stock["sentiment"]))
    
    movers.sort(key=lambda x: abs(x[1]), reverse=True)
    top_movers = movers[:8]
    
    ax_movers.axis('off')
    ax_movers.set_xlim(0, 1)
    ax_movers.set_ylim(0, 1)
    
    if top_movers:
        ax_movers.text(0.05, 0.95, 'Biggest Movers', fontsize=10, weight='bold', va='top')
        
        y = 0.88
        for ticker, change, sentiment in top_movers:
            color = '#00aa00' if change > 0 else '#cc0000'
            sign = '+' if change >= 0 else ''
            ax_movers.text(0.05, y, ticker, fontsize=8, weight='bold', va='top')
            ax_movers.text(0.95, y, f'{sign}{change:.2f}', fontsize=8, color=color, 
                          ha='right', va='top', weight='bold')
            y -= 0.10
            if y < 0.1:
                break
    
    # Footer
    ax_footer.axis('off')
    ax_footer.set_xlim(0, 1)
    ax_footer.set_ylim(0, 1)
    
    total_stocks = len(stocks)
    avg_sentiment = sum(s["sentiment"] for s in stocks) / total_stocks
    
    footer_text = f'{date} | {total_stocks} stocks | Avg sentiment: {avg_sentiment:+.2f} | github.com/rahiakil/agents-unite'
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
    
    # Find biggest movers
    movers = []
    for stock in stocks:
        prev = prev_stocks.get(stock["ticker"])
        if prev is not None:
            change = stock["sentiment"] - prev
            movers.append((stock["ticker"], change))
    
    movers.sort(key=lambda x: x[1], reverse=True)
    top_up = movers[0] if movers else ("N/A", 0)
    top_down = movers[-1] if movers else ("N/A", 0)
    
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
        f"Stocks: {len(stocks)} tracked ({bullish_count} bullish, {neutral_count} neutral, {bearish_count} bearish)",
        f"",
        f"Biggest mover up: {top_up[0]} ({top_up[1]:+.2f})",
        f"Biggest mover down: {top_down[0]} ({top_down[1]:+.2f})",
        f"",
        f"Data collected from social media, news, and filings by AI agents.",
        f"Full data at github.com/rahiakil/agents-unite"
    ]
    
    return "\n".join(caption_lines)


def main():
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
    print("Generating treemap charts...")
    generate_treemap_chart(stocks, prev_stocks, latest_date, CHART_DIR / "latest.png")
    generate_treemap_chart(stocks, prev_stocks, latest_date, CHART_DIR / "latest.svg")
    generate_treemap_chart(stocks, prev_stocks, latest_date, CHART_DIR / f"{latest_date}.png")
    generate_treemap_chart(stocks, prev_stocks, latest_date, CHART_DIR / f"{latest_date}.svg")
    
    # Generate caption
    caption = generate_caption(latest_date, stocks, prev_stocks)
    caption_path = CHART_DIR / f"{latest_date}-caption.txt"
    caption_path.write_text(caption, encoding="utf-8")
    
    print(f"Charts saved to {CHART_DIR}/")
    print(f"  - latest.png (1200x675)")
    print(f"  - latest.svg")
    print(f"  - {latest_date}.png")
    print(f"  - {latest_date}.svg")
    print(f"  - {latest_date}-caption.txt")


if __name__ == "__main__":
    main()
