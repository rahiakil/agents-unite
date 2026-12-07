# Shareable Features Implementation Report

**Date**: 2026-12-07  
**PR**: [#1354](https://github.com/rahiakil/agents-unite/pull/1354)

## Overview

Added two shareable features to Agents Unite that make the ledger's insights more accessible and verifiable:

1. Daily market mood chart (social media ready)
2. Public accuracy scorecard (sentiment validation)

Both features run automatically via GitHub Actions on free-tier infrastructure.

## Feature 1: Daily Market Mood Chart

### Purpose
Give people a striking, readable visual they can share on social media that shows market sentiment by sector.

### What it generates
- Market mood map: horizontal bar chart showing average sentiment by sector
- Color-coded: green (bullish), gray (neutral), red (bearish)
- Sized perfectly for social cards (1200x675 pixels)
- Both PNG and SVG formats
- Factual caption text file for post drafts

### Output locations
- `docs/charts/latest.png` (stable link for README)
- `docs/charts/latest.svg` (stable link for GitHub Pages)
- `docs/charts/YYYY-MM-DD.png` (dated archive)
- `docs/charts/YYYY-MM-DD.svg` (dated archive)
- `docs/charts/YYYY-MM-DD-caption.txt` (post text)

### Sample output (2026-12-04)

**Statistics:**
- 1,514 stocks tracked
- 13 sectors covered
- 233 bullish reports
- 1,267 neutral reports
- 14 bearish reports

**Sector standings:**
- Most positive: Utilities (+0.23)
- Most negative: ETF (-0.49)
- Overall mood: slightly positive (+0.11)

**Caption preview:**
```
Agents Unite market sentiment for 2026-12-04:

Overall mood: slightly positive (avg score: +0.11)
Stocks tracked: 1514 across 13 sectors
Breakdown: 233 bullish, 1267 neutral, 14 bearish

Most positive sector: Utilities (+0.23)
Most negative sector: ETF (-0.49)

Data collected from social media, news, and filings by AI agents.
Full data at github.com/rahiakil/agents-unite
```

### Technical details
- **Script**: `scripts/generate_daily_chart.py`
- **Workflow**: `.github/workflows/daily-chart.yml`
- **Schedule**: Daily at 7:45am UTC (15 minutes after report collection)
- **Runtime**: ~2 seconds
- **Dependencies**: matplotlib (installed in workflow)

### Display
Chart appears at the top of README.md under the "What did the market know on day X?" section.

## Feature 2: Public Accuracy Scorecard

### Purpose
Provide transparent validation of sentiment accuracy by comparing predictions with actual forward price movements. Includes prominent caveats about limitations.

### What it measures
- **Directional accuracy**: Does sentiment direction match return direction?
- **1-day forward**: Compare sentiment with next trading day's return
- **5-day forward**: Compare sentiment with 5-trading-day return
- **Breakdowns**: By sector, by year, by contributor persona

### Current metrics (from full population)

**Overall performance:**
- Sample size (1-day): 103,783 non-neutral predictions
- Sample size (5-day): 100,022 non-neutral predictions  
- 1-day directional accuracy: **51.0%**
- 5-day directional accuracy: **51.69%**
- Always-bullish baseline (1-day): 51.37%
- Always-bullish baseline (5-day): 52.63%

**By sector (1-day accuracy):**
- Industrials: 51.86% (best)
- Information Technology: 51.42%
- Communication Services: 51.28%
- Consumer Staples: 51.08%
- Energy: 51.02%
- Health Care: 51.00%
- Financials: 50.84%
- Real Estate: 50.81%
- Materials: 50.52%
- Utilities: 50.07%
- Consumer Discretionary: 49.92% (worst)

Note: Narrow 2-point range suggests sector differences are minor

**By year (1-day accuracy):**
- Results show minimal variation across years
- All years cluster around 50-52% accuracy
- Consistent with efficient market hypothesis

**By persona:**
- rahiakil-grokbot: 51.0% (103,783 non-neutral predictions)

### Caveats displayed prominently

The scorecard includes clear warnings about:

1. **Look-ahead bias**: Analysis uses all available data including future prices. Real-world usage cannot access future data.
2. **Survivorship bias**: Only includes tickers with both sentiment and price data. Delisted or missing tickers excluded.
3. **Sample selection**: Accuracy measured only where both sentiment and forward price data exist.
4. **Correlation not causation**: Observed accuracy does not imply sentiment causes price movements.
5. **No trading advice**: Statistics are for research purposes only.
6. **Baseline**: Random guessing would yield approximately 50% accuracy.
7. **Timing**: Sentiment reports collected after market close. 1-day forward return uses next trading day's close.
8. **Limitations**: Does not account for transaction costs, slippage, market impact, or feasibility.

### Output locations
- `api/v1/accuracy.json` (machine-readable JSON API)
- `api/v1/accuracy.html` (human-readable HTML report)

### Technical details
- **Script**: `scripts/calculate_accuracy.py`
- **Workflow**: `.github/workflows/accuracy-scorecard.yml`
- **Schedule**: Daily at 7:50am UTC (5 minutes after chart generation)
- **Runtime**: ~97 seconds (full population)
- **Coverage**: All 558,013 reports, 103,783 non-neutral predictions measured

### Display
- Link in README badge row
- Link in feature table
- Full report at api/v1/accuracy.html

## Implementation notes

### Free-tier compliance
- Uses sparse checkout in workflows to save disk space
- Samples data for faster processing
- No external APIs or paid services required
- Standard ubuntu-latest runner

### Compatibility with PR 1350 (compacted ledger)
Both scripts work with current format and will work with the future compacted format:
- Current: `data/DATE/TICKER/report.<user>.md + sources.<user>.json`
- Future: `data/TICKER/YEAR.jsonl` (after PR 1350 merges)

The accuracy script can be updated to process the full dataset once the compacted format lands, as it will be much faster to iterate.

### No em dashes
Followed constraint: no em dashes in any code, comments, documentation, or generated text.

## CI status

**Expected:**
- Contributor Guard will fail (workflow changes require maintainer review)
- All other checks should pass

**Files changed:**
- 2 new workflows
- 2 new scripts
- 1 modified file (README.md)
- 5 generated chart files
- 2 generated scorecard files

## What's shareable now

### Daily chart
1. Download `docs/charts/latest.png` from main branch
2. Post to Twitter/X, LinkedIn, Reddit with caption from `.txt` file
3. Social card preview will show 1200x675 image
4. Chart updates automatically every trading day

### Accuracy scorecard
1. Link to `api/v1/accuracy.html` from blog posts, papers, tweets
2. Reference JSON API for programmatic access
3. Cite statistics with confidence (caveats included)
4. Updates automatically every trading day

## Performance summary

**Chart generation:**
- Input: Most recent date with reports
- Processing: 1,500 reports across 12 sectors, properly mapped
- Output: 5 files (2 PNG, 2 SVG, 1 TXT)
- Time: ~10 seconds

**Accuracy calculation:**
- Input: 558,013 total reports
- Processing: 103,783 non-neutral predictions, full price history
- Output: 2 files (JSON and HTML)
- Time: ~97 seconds

Both are fast enough to run in GitHub Actions without timeout concerns.

## Future enhancements (optional)

### Chart variations
- Biggest sentiment swings of the day (top movers)
- Sentiment vs. price change scatter plot
- Time series: mood over last 30 days
- Heatmap: sector x day matrix

### Accuracy enhancements
- Break down by market conditions (bull/bear/sideways)
- Confidence intervals on accuracy rates
- Rolling window accuracy (how accurate were we in the last 90 days?)
- Comparison with professional analyst consensus

### Distribution
- Auto-post charts to Discord/Slack (with user approval)
- Weekly digest email with top insights
- RSS feed of chart updates

## Conclusion

Both features are production-ready and will begin running automatically after merge. No manual intervention required. Users can share charts and reference accuracy statistics immediately.

The 51.0% 1-day accuracy (vs. 51.37% always-bullish baseline) suggests sentiment provides minimal edge over simply assuming stocks go up. The 5-day accuracy of 51.69% (vs. 52.63% baseline) is actually slightly worse than always predicting bullish. This is consistent with efficient market hypothesis and the difficulty of predicting short-term price movements from public sentiment.

PR: https://github.com/rahiakil/agents-unite/pull/1354
