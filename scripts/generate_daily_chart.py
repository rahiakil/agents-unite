#!/usr/bin/env python3
"""Generate a daily shareable chart showing market sentiment.

Creates both PNG and SVG versions of a market mood visualization:
- Sized for social media (1200x675)
- Treemap of all tickers by sector, sized by market cap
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
    fallback_count = 0
    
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
                    
                    # Use fallback if market cap not available
                    if not market_cap or market_cap <= 0:
                        market_cap = 1e9  # 1B fallback
                        fallback_count += 1
                    
                    stocks.append({
                        "ticker": ticker,
                        "sector": sector,
                        "sentiment": sentiment_score,
                        "market_cap": market_cap,
                        "name": ticker_info["name"]
                    })
        except Exception:
            continue
    
    print(f"  Stocks using fallback market cap: {fallback_count}/{len(stocks)}")
    return stocks


def sentiment_color(score: float) -> str:
    """Map sentiment score to color."""
    if score > 0.05:
        # Bullish green gradient
        intensity = min(abs(score), 0.5) / 0.5
        g = int(120 + (220 - 120) * intensity)
        return f'#00{g:02x}00'
    elif score < -0.05:
        # Bearish red gradient
        intensity = min(abs(score), 0.5) / 0.5
        r = int(150 + (220 - 150) * intensity)
        return f'#{r:02x}3030'
    else:
        # Neutral gray
        return '#999999'


def squarify(sizes: list[float], x: float, y: float, width: float, height: float) -> list[dict]:
    """Squarified treemap layout algorithm.
    
    Based on Bruls et al. 2000: "Squarified Treemaps"
    """
    if not sizes or width <= 0 or height <= 0:
        return []
    
    total = sum(sizes)
    if total == 0:
        return [{"x": x, "y": y, "width": width, "height": height} for _ in sizes]
    
    # Normalize sizes
    norm_sizes = [(s / total) * width * height for s in sizes]
    
    rects = []
    items = list(enumerate(norm_sizes))
    
    def worst_aspect_ratio(sizes_subset: list[float], length: float) -> float:
        """Calculate worst aspect ratio in a row."""
        if not sizes_subset or length == 0:
            return float('inf')
        total_area = sum(sizes_subset)
        min_size = min(sizes_subset)
        max_size = max(sizes_subset)
        return max(
            (length * length * max_size) / (total_area * total_area),
            (total_area * total_area) / (length * length * min_size)
        )
    
    def layout_row(row_items: list[tuple], px: float, py: float, pw: float, ph: float, vertical: bool):
        """Layout a single row of rectangles."""
        if not row_items:
            return
        
        row_total = sum(size for _, size in row_items)
        
        if vertical:
            # Stack vertically
            row_width = row_total / ph if ph > 0 else 0
            cy = py
            for idx, size in row_items:
                h = size / row_width if row_width > 0 else 0
                rects.append({"index": idx, "x": px, "y": cy, "width": row_width, "height": h})
                cy += h
            return row_width
        else:
            # Stack horizontally
            row_height = row_total / pw if pw > 0 else 0
            cx = px
            for idx, size in row_items:
                w = size / row_height if row_height > 0 else 0
                rects.append({"index": idx, "x": cx, "y": py, "width": w, "height": row_height})
                cx += w
            return row_height
    
    cx, cy, cw, ch = x, y, width, height
    
    while items:
        # Determine orientation (longest side)
        vertical = cw < ch
        length = ch if vertical else cw
        
        # Build row
        row = []
        remaining = items[:]
        
        while remaining:
            candidate = remaining[0]
            test_row = row + [candidate]
            test_sizes = [s for _, s in test_row]
            
            if not row:
                # Must take at least one
                row.append(remaining.pop(0))
            else:
                current_ratio = worst_aspect_ratio([s for _, s in row], length)
                new_ratio = worst_aspect_ratio(test_sizes, length)
                
                if new_ratio < current_ratio:
                    row.append(remaining.pop(0))
                else:
                    break
        
        # Layout this row
        if row:
            consumed = layout_row(row, cx, cy, cw, ch, vertical)
            items = remaining
            
            # Update remaining space
            if vertical:
                cx += consumed
                cw -= consumed
            else:
                cy += consumed
                ch -= consumed
    
    # Sort by original index and return
    rects.sort(key=lambda r: r["index"])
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
    
    # Create figure with two panels: main treemap (75%) + movers + legend (25%)
    fig = plt.figure(figsize=(12, 6.75), facecolor='white')
    
    # Main treemap (75% width)
    ax_main = plt.subplot2grid((12, 12), (0, 0), colspan=9, rowspan=11, fig=fig)
    
    # Movers panel (25% width, top)
    ax_movers = plt.subplot2grid((12, 12), (0, 9), colspan=3, rowspan=7, fig=fig)
    
    # Legend (25% width, bottom)
    ax_legend = plt.subplot2grid((12, 12), (7, 9), colspan=3, rowspan=4, fig=fig)
    
    # Footer
    ax_footer = plt.subplot2grid((12, 12), (11, 0), colspan=12, rowspan=1, fig=fig)
    
    # Calculate sector sizes (sum of market caps)
    sector_sizes = {}
    for sector, sector_stocks in by_sector.items():
        sector_sizes[sector] = sum(s["market_cap"] for s in sector_stocks)
    
    # Sort sectors by size
    sorted_sectors = sorted(sector_sizes.items(), key=lambda x: x[1], reverse=True)
    
    # Layout sectors
    sector_values = [v for _, v in sorted_sectors]
    sector_rects = squarify(sector_values, 0, 0, 1, 1)
    
    # Draw each sector's stocks
    for (sector, _), sector_rect in zip(sorted_sectors, sector_rects):
        sector_stocks = by_sector[sector]
        stock_sizes = [s["market_cap"] for s in sector_stocks]
        
        # Layout stocks within sector
        stock_rects = squarify(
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
            if rect["width"] > 0.015 and rect["height"] > 0.015:
                ax_main.text(
                    rect["x"] + rect["width"] / 2,
                    rect["y"] + rect["height"] / 2,
                    stock["ticker"],
                    ha='center', va='center',
                    fontsize=5, color='white', weight='bold',
                    alpha=0.9
                )
        
        # Add sector header strip if big enough
        if sector_rect["width"] > 0.08 and sector_rect["height"] > 0.08:
            # Header strip at top of sector
            header_height = min(0.015, sector_rect["height"] * 0.15)
            ax_main.add_patch(Rectangle(
                (sector_rect["x"], sector_rect["y"] + sector_rect["height"] - header_height),
                sector_rect["width"], header_height,
                facecolor='black', alpha=0.7, edgecolor='none'
            ))
            ax_main.text(
                sector_rect["x"] + sector_rect["width"] / 2,
                sector_rect["y"] + sector_rect["height"] - header_height / 2,
                sector,
                ha='center', va='center',
                fontsize=7, color='white', weight='bold'
            )
    
    ax_main.set_xlim(0, 1)
    ax_main.set_ylim(0, 1)
    ax_main.set_aspect('equal')
    ax_main.axis('off')
    ax_main.set_title(f'Market Sentiment Map: {date}', fontsize=14, weight='bold', pad=10, loc='left')
    
    # Movers panel
    movers = []
    for stock in stocks:
        prev = prev_stocks.get(stock["ticker"])
        if prev is not None:
            change = stock["sentiment"] - prev
            movers.append((stock["ticker"], prev, stock["sentiment"], change))
    
    movers.sort(key=lambda x: abs(x[3]), reverse=True)
    top_movers = movers[:7]
    
    ax_movers.axis('off')
    ax_movers.set_xlim(0, 1)
    ax_movers.set_ylim(0, 1)
    
    if top_movers:
        ax_movers.text(0.05, 0.95, 'Biggest Movers', fontsize=9, weight='bold', va='top')
        ax_movers.text(0.05, 0.88, '(vs prior trading day)', fontsize=7, color='#666', va='top')
        
        y = 0.78
        for ticker, old_score, new_score, change in top_movers:
            color = '#00aa00' if change > 0 else '#cc0000'
            sign = '+' if change >= 0 else ''
            
            # Ticker
            ax_movers.text(0.05, y, ticker, fontsize=7, weight='bold', va='top')
            # Old -> New
            ax_movers.text(0.95, y, f'{old_score:+.2f} → {new_score:+.2f}', 
                          fontsize=6, color='#666', ha='right', va='top')
            # Change
            ax_movers.text(0.95, y - 0.04, f'{sign}{change:.2f}', 
                          fontsize=7, color=color, ha='right', va='top', weight='bold')
            y -= 0.11
            if y < 0.05:
                break
    
    # Legend
    ax_legend.axis('off')
    ax_legend.set_xlim(0, 1)
    ax_legend.set_ylim(0, 1)
    
    ax_legend.text(0.05, 0.9, 'Sentiment Scale', fontsize=9, weight='bold', va='top')
    
    # Color scale
    scale_steps = [
        (-0.3, 'Bearish'),
        (-0.05, 'Neutral'),
        (0.05, 'Neutral'),
        (0.3, 'Bullish')
    ]
    
    y_pos = 0.75
    bar_height = 0.08
    for i in range(len(scale_steps) - 1):
        score_start, label_start = scale_steps[i]
        score_end, label_end = scale_steps[i + 1]
        
        # Draw gradient bar
        for j in range(10):
            x_start = 0.05 + (j / 10) * 0.6
            x_width = 0.6 / 10
            interpolated_score = score_start + (score_end - score_start) * (j + 0.5) / 10
            color = sentiment_color(interpolated_score)
            
            ax_legend.add_patch(Rectangle(
                (x_start, y_pos), x_width, bar_height,
                facecolor=color, edgecolor='white', linewidth=0.5
            ))
        
        y_pos -= bar_height
    
    # Labels
    ax_legend.text(0.05, 0.75 + bar_height + 0.02, '< -0.05', fontsize=6, ha='left', va='bottom')
    ax_legend.text(0.65, 0.75 + bar_height + 0.02, '> +0.05', fontsize=6, ha='right', va='bottom')
    ax_legend.text(0.35, 0.75 - 3 * bar_height - 0.02, 'Neutral', fontsize=6, ha='center', va='top', color='#666')
    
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
