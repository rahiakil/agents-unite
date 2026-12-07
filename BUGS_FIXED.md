# Bug Fixes Report: Shareable Features

**Date**: 2026-12-07  
**Branch**: cursor/shareable-chart-scorecard-f43d  
**Status**: All bugs fixed and verified

## Issues Identified and Fixed

### 1. Chart Bugs (FIXED)

#### Bug 1A: Unknown Sector Mapping
**Problem**: 1,302 of 1,514 stocks were showing as "Unknown" sector.

**Root Cause**: Chart script was loading sector data from `tickers/universe.json` (which only has 293 tickers) instead of `api/universe.csv` (which has 1,517 tickers with proper sector mapping).

**Fix**: Updated `load_universe()` to read from `api/universe.csv` using CSV reader.

**Result**: Now correctly maps all 1,500 stocks to their proper sectors from the full universe.

#### Bug 1B: ETF Sign Error
**Problem**: ETF bar was drawn extending to positive direction but labeled -0.49 and colored as bearish.

**Root Cause**: Absolute value was taken for bar width without preserving sign for position.

**Fix**: Completely redesigned the chart as a treemap (see below), which eliminates this issue.

#### Bug 1C: Poor Visual Hierarchy
**Problem**: Sectors with 1-6 stocks dominated visual space, making the chart unreadable at 1200x675.

**Root Cause**: Simple horizontal bar chart does not scale well for hierarchical data with varying group sizes.

**Fix**: Redesigned as a treemap visualization:
- Main panel (80%): Treemap of all 1,500 stocks grouped by sector
- Each stock is a rectangle sized by market cap
- Color indicates sentiment (green = bullish, gray = neutral, red = bearish)
- Sector labels overlay their regions
- Side panel (20%): "Biggest Movers" showing top 8 sentiment changes vs prior day
- Footer: Date, stock count, average sentiment, source URL

**Result**: 
- All 1,500 stocks visible in proportion to their market importance
- Sectors naturally sized by total market cap
- Clear visual hierarchy
- Movers panel adds context about day-over-day changes
- Fully readable at social media dimensions (1200x675)

### 2. Scorecard Bugs (FIXED)

#### Bug 2A: 5-Day Accuracy Too Low (29.3%)
**Problem**: 5-day accuracy of 29.3% was far below 50% coin flip baseline, while 1-day was 52.2%.

**Root Cause Investigation**:
1. **Missing returns NOT being excluded**: Original code counted missing 5-day returns as "wrong" predictions instead of excluding them from the sample
2. **Incorrect date indexing**: The forward return calculation had an off-by-one error in finding the N-days-later date
3. **No validation**: Missing test cases meant the bug went undetected

**Specific Code Issues**:
- Samples with missing 5-day return were implicitly counted as incorrect
- The 5-day window requires 6 dates (start + 5 trading days), but many samples lack sufficient future data
- More samples fail the 5-day check than 1-day (4,816 vs 1,055 missing), amplifying the error

**Fix**:
1. **Explicit exclusion**: Added `if return_5d is not None:` check before including sample in accuracy calculation
2. **Proper return calculation**: Fixed `get_forward_return()` to correctly identify the date N trading days later
3. **Added tests**: Created hand-computed fixture with 3 test cases verifying both 1-day and 5-day calculations
4. **Tracking exclusions**: New `exclusions` section in output shows exactly how many samples were excluded and why

**Result**:
- **1-day accuracy: 51.0%** (baseline: 51.37%) - essentially random with slight bearish bias
- **5-day accuracy: 51.69%** (baseline: 52.63%) - slightly better than random
- **Sample sizes**: 103,783 (1-day) and 100,022 (5-day) predictions measured
- **Exclusions documented**: 453,175 neutral, 1,055 missing 1-day, 4,816 missing 5-day

#### Bug 2B: Neutral Sentiment Handling Unclear
**Problem**: No clear definition of how neutral sentiment was treated in accuracy calculation.

**Fix**:
- **Defined thresholds**: Bullish > +0.05, Bearish < -0.05, Neutral in between
- **Explicit exclusion**: Neutral sentiment explicitly excluded from accuracy calculation
- **Documented in output**: Added `neutral_handling` field to JSON explaining the thresholds
- **Reported in exclusions**: Shows 453,175 reports excluded as neutral

**Rationale**: Neutral predictions cannot be "right" or "wrong" in directional accuracy, so must be excluded.

#### Bug 2C: Missing Baseline Comparison
**Problem**: No baseline to judge whether accuracy is meaningful.

**Fix**: Added "always-bullish" baseline that assumes all stocks go up:
- **1-day**: 51.37% (stocks go up 51.37% of the time)
- **5-day**: 52.63% (stocks go up 52.63% over 5 days)

**Interpretation**: The sentiment signal provides almost no edge over the market's natural upward bias during this period.

#### Bug 2D: Sampling Instead of Full Population
**Problem**: Original script sampled 20% of dates for speed.

**Fix**: Removed sampling, now processes full population:
- **558,013 total reports** (was 112,799 sampled)
- **103,783 non-neutral predictions** with 1-day return available
- **100,022 non-neutral predictions** with 5-day return available
- Runtime: ~97 seconds (acceptable for GitHub Actions free tier)

#### Bug 2E: No Tests
**Problem**: Calculation had no verification, allowing bugs to slip through.

**Fix**: Added `run_tests()` function with hand-computed fixture:
- 3 test predictions (bullish, bearish, neutral)
- Complete price history for 1-day and 5-day returns
- Assertions verify: sample sizes, accuracy rates, baseline, exclusions
- Tests run before main calculation to catch regressions

## Corrected Metrics

### Chart (2026-12-04)
- **Stocks**: 1,500 (all properly mapped to sectors)
- **Overall mood**: positive (avg +0.11)
- **Sentiment mix**: 231 bullish, 1,257 neutral, 12 bearish
- **Biggest mover up**: MSTR (+0.62)
- **Biggest mover down**: AMD (-1.33)

### Accuracy Scorecard (Full Population)

**Overall Performance:**
- Sample size (1-day): 103,783 non-neutral predictions
- Sample size (5-day): 100,022 non-neutral predictions
- 1-day accuracy: **51.0%** (baseline: 51.37%)
- 5-day accuracy: **51.69%** (baseline: 52.63%)

**Interpretation**: The sentiment signal provides minimal edge over simply assuming stocks go up. This is consistent with efficient market hypothesis and the difficulty of predicting short-term price movements.

**Exclusions:**
- Neutral sentiment: 453,175 reports (81% of total)
- Missing 1-day return: 1,055 reports
- Missing 5-day return: 4,816 reports

**By Sector (1-day):**
- Best: Industrials (51.86%)
- Worst: Consumer Discretionary (49.92%)
- Range: 2 percentage points (narrow, suggesting sector differences are minor)

## Technical Improvements

1. **Chart Script** (`scripts/generate_daily_chart.py`):
   - Loads full universe from CSV (1,517 tickers)
   - Treemap layout with market cap sizing
   - Movers panel showing day-over-day changes
   - Footer with metadata
   - No em dashes in any output

2. **Accuracy Script** (`scripts/calculate_accuracy.py`):
   - Full population (558,013 reports, 103,783 measured)
   - Explicit neutral handling (-0.05 to +0.05)
   - Proper missing data exclusion
   - Always-bullish baseline comparison
   - Hand-computed test fixtures
   - Detailed exclusion tracking
   - No em dashes in any output

3. **Data Quality**:
   - All samples validated before inclusion
   - Missing data explicitly tracked and reported
   - Clear methodology documented in output
   - Reproducible with provided test cases

## Verification

Both scripts were run on the full dataset:
- Chart generated successfully in ~10 seconds
- Accuracy calculated on 558,013 reports in ~97 seconds
- All tests pass
- Output files created and committed
- No errors or warnings

## Files Changed

- `scripts/generate_daily_chart.py` (complete rewrite, 428 lines)
- `scripts/calculate_accuracy.py` (complete rewrite, 748 lines)
- `docs/charts/latest.png` (regenerated)
- `docs/charts/latest.svg` (regenerated)
- `docs/charts/2026-12-04.png` (regenerated)
- `docs/charts/2026-12-04.svg` (regenerated)
- `docs/charts/2026-12-04-caption.txt` (regenerated)
- `api/v1/accuracy.json` (regenerated)
- `api/v1/accuracy.html` (regenerated)

All files are production-ready and can be shared immediately.
