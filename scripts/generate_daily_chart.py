#!/usr/bin/env python3
"""Generate a daily shareable chart showing market sentiment.

Creates both PNG and SVG versions of a market mood visualization:
- Sized for social media (1200x675)
- Shows sentiment by sector for the most recent trading day
- Includes a text caption file for social sharing

Outputs:
- docs/charts/latest.png (stable link)
- docs/charts/latest.svg (stable link)
- docs/charts/YYYY-MM-DD.png (dated archive)
- docs/charts/YYYY-MM-DD.svg (dated archive)
- docs/charts/YYYY-MM-DD-caption.txt (social post text)
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.patches as patches
except ImportError:
    print("Error: matplotlib required. Install with: pip install matplotlib", file=sys.stderr)
    sys.exit(1)

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CHART_DIR = REPO_ROOT / "docs" / "charts"
UNIVERSE_PATH = REPO_ROOT / "tickers" / "universe.json"


def load_universe() -> dict[str, dict]:
    """Load ticker universe with sector information."""
    with open(UNIVERSE_PATH) as f:
        data = json.load(f)
    return {t["ticker"]: t for t in data.get("tickers", [])}


def find_latest_date() -> str | None:
    """Find the most recent date in data/ with reports."""
    if not DATA_DIR.is_dir():
        return None
    
    dates = sorted([d.name for d in DATA_DIR.iterdir() 
                   if d.is_dir() and d.name.count('-') == 2 and not d.name.startswith('_')])
    return dates[-1] if dates else None


def collect_sentiment_by_sector(date: str, universe: dict) -> dict[str, list[float]]:
    """Collect sentiment scores grouped by sector for a given date."""
    date_dir = DATA_DIR / date
    if not date_dir.is_dir():
        return {}
    
    by_sector: dict[str, list[float]] = defaultdict(list)
    
    for ticker_dir in date_dir.iterdir():
        if not ticker_dir.is_dir():
            continue
        ticker = ticker_dir.name
        
        # Get sector from universe
        ticker_info = universe.get(ticker, {})
        sector = ticker_info.get("sector", "Unknown")
        
        # Find all report files
        for report_path in ticker_dir.glob("report.*.md"):
            try:
                text = report_path.read_text(encoding="utf-8")
                # Extract sentiment_score from frontmatter
                if text.startswith("---"):
                    end = text.find("\n---", 3)
                    if end > 0:
                        fm = text[3:end]
                        for line in fm.splitlines():
                            if line.startswith("sentiment_score:"):
                                score_str = line.split(":", 1)[1].strip()
                                try:
                                    score = float(score_str)
                                    by_sector[sector].append(score)
                                except ValueError:
                                    pass
            except Exception:
                continue
    
    return by_sector


def generate_sector_mood_chart(sector_data: dict[str, list[float]], date: str, output_path: Path) -> None:
    """Generate a market mood map showing average sentiment by sector."""
    
    if not sector_data:
        # Create a placeholder chart
        fig, ax = plt.subplots(figsize=(12, 6.75), facecolor='#f8f9fa')
        ax.text(0.5, 0.5, f'No sentiment data for {date}', 
                ha='center', va='center', fontsize=20, color='#6c757d')
        ax.axis('off')
        plt.savefig(output_path, dpi=100, bbox_inches='tight', facecolor='#f8f9fa')
        plt.close()
        return
    
    # Calculate average sentiment per sector
    sectors = []
    avg_sentiments = []
    counts = []
    
    for sector, scores in sorted(sector_data.items()):
        if not scores:
            continue
        sectors.append(sector)
        avg_sentiments.append(sum(scores) / len(scores))
        counts.append(len(scores))
    
    if not sectors:
        return
    
    # Create figure
    fig, ax = plt.subplots(figsize=(12, 6.75), facecolor='#f8f9fa')
    
    # Color mapping: red (bearish) to gray (neutral) to green (bullish)
    def sentiment_color(score: float) -> str:
        if score > 0.1:
            intensity = min(abs(score), 0.5) / 0.5
            return f'#{int(22 + (101 - 22) * (1 - intensity)):02x}{int(163 + (181 - 163) * (1 - intensity)):02x}{int(52 + (140 - 52) * (1 - intensity)):02x}'
        elif score < -0.1:
            intensity = min(abs(score), 0.5) / 0.5
            return f'#{int(185 + (153 - 185) * (1 - intensity)):02x}{int(28 + (27 - 28) * (1 - intensity)):02x}{int(28 + (27 - 28) * (1 - intensity)):02x}'
        else:
            return '#9ca3af'
    
    # Create horizontal bar chart
    y_pos = range(len(sectors))
    colors = [sentiment_color(s) for s in avg_sentiments]
    
    bars = ax.barh(y_pos, [abs(s) if s < 0 else s for s in avg_sentiments], 
                   color=colors, height=0.7, edgecolor='white', linewidth=2)
    
    # Add sector labels with count
    ax.set_yticks(y_pos)
    ax.set_yticklabels([f"{sector} ({count})" for sector, count in zip(sectors, counts)], 
                       fontsize=11, fontweight='500')
    
    # Style the chart
    ax.set_xlabel('Average Sentiment Score', fontsize=11, fontweight='500')
    ax.set_xlim(-0.6, 0.6)
    ax.axvline(0, color='#374151', linewidth=1.5, linestyle='-', alpha=0.3)
    ax.grid(axis='x', alpha=0.2, linestyle='--')
    ax.set_axisbelow(True)
    
    # Title
    ax.set_title(f'Market Mood Map: {date}', fontsize=16, fontweight='bold', pad=20)
    
    # Add legend
    legend_elements = [
        patches.Patch(color='#16a34a', label='Bullish (> +0.1)'),
        patches.Patch(color='#9ca3af', label='Neutral (-0.1 to +0.1)'),
        patches.Patch(color='#b91c1c', label='Bearish (< -0.1)')
    ]
    ax.legend(handles=legend_elements, loc='lower right', frameon=True, 
             fancybox=True, shadow=True, fontsize=9)
    
    # Clean up
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['bottom'].set_color('#d1d5db')
    ax.spines['left'].set_color('#d1d5db')
    
    plt.tight_layout()
    
    # Save
    if output_path.suffix == '.png':
        plt.savefig(output_path, dpi=100, bbox_inches='tight', facecolor='#f8f9fa')
    else:
        plt.savefig(output_path, format='svg', bbox_inches='tight', facecolor='#f8f9fa')
    
    plt.close()


def generate_caption(date: str, sector_data: dict[str, list[float]]) -> str:
    """Generate a factual caption for social sharing."""
    
    if not sector_data:
        return f"Agents Unite market sentiment for {date}: No data available."
    
    # Calculate overall stats
    all_scores = [score for scores in sector_data.values() for score in scores]
    if not all_scores:
        return f"Agents Unite market sentiment for {date}: No sentiment scores available."
    
    avg_sentiment = sum(all_scores) / len(all_scores)
    bullish_count = sum(1 for s in all_scores if s > 0.25)
    bearish_count = sum(1 for s in all_scores if s < -0.25)
    neutral_count = len(all_scores) - bullish_count - bearish_count
    
    # Find most bullish and bearish sectors
    sector_avgs = [(sector, sum(scores) / len(scores)) 
                   for sector, scores in sector_data.items() if scores]
    sector_avgs.sort(key=lambda x: x[1])
    
    bearish_sector = sector_avgs[0] if sector_avgs else ("Unknown", 0.0)
    bullish_sector = sector_avgs[-1] if sector_avgs else ("Unknown", 0.0)
    
    # Build caption
    mood = "neutral"
    if avg_sentiment > 0.1:
        mood = "slightly positive"
    elif avg_sentiment < -0.1:
        mood = "slightly negative"
    
    caption_lines = [
        f"Agents Unite market sentiment for {date}:",
        f"",
        f"Overall mood: {mood} (avg score: {avg_sentiment:+.2f})",
        f"Stocks tracked: {len(all_scores)} across {len(sector_data)} sectors",
        f"Breakdown: {bullish_count} bullish, {neutral_count} neutral, {bearish_count} bearish",
        f"",
        f"Most positive sector: {bullish_sector[0]} ({bullish_sector[1]:+.2f})",
        f"Most negative sector: {bearish_sector[0]} ({bearish_sector[1]:+.2f})",
        f"",
        f"Data collected from social media, news, and filings by AI agents.",
        f"Full data at github.com/rahiakil/agents-unite"
    ]
    
    return "\n".join(caption_lines)


def main():
    # Find latest date
    latest_date = find_latest_date()
    if not latest_date:
        print("No dates found in data/", file=sys.stderr)
        sys.exit(1)
    
    print(f"Generating chart for {latest_date}...")
    
    # Load universe
    universe = load_universe()
    
    # Collect sentiment data
    sector_data = collect_sentiment_by_sector(latest_date, universe)
    
    if not sector_data:
        print(f"No sentiment data found for {latest_date}", file=sys.stderr)
        sys.exit(1)
    
    # Ensure output directory exists
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    
    # Generate charts
    generate_sector_mood_chart(sector_data, latest_date, CHART_DIR / "latest.png")
    generate_sector_mood_chart(sector_data, latest_date, CHART_DIR / "latest.svg")
    generate_sector_mood_chart(sector_data, latest_date, CHART_DIR / f"{latest_date}.png")
    generate_sector_mood_chart(sector_data, latest_date, CHART_DIR / f"{latest_date}.svg")
    
    # Generate caption
    caption = generate_caption(latest_date, sector_data)
    caption_path = CHART_DIR / f"{latest_date}-caption.txt"
    caption_path.write_text(caption, encoding="utf-8")
    
    print(f"Charts saved to {CHART_DIR}/")
    print(f"  - latest.png (1200x675)")
    print(f"  - latest.svg")
    print(f"  - {latest_date}.png")
    print(f"  - {latest_date}.svg")
    print(f"  - {latest_date}-caption.txt")
    print(f"\nCaption preview:")
    print(caption)


if __name__ == "__main__":
    main()
