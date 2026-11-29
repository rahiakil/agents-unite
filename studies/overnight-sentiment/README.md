# Does overnight headline sentiment predict next-day moves for S&P 500 stocks?

**Short answer: not in this data.** Once timestamps are handled point in time, headline sentiment published between one close and the next open has no measurable link to the next session's return. A naive version of the same test shows a strong, highly "significant" edge, and that edge is entirely look-ahead leakage. This is the main reason the ledger stores every headline with its timestamp and every report with its news cutoff.

Study run 2026-11-29 on ledger data from the 2025-08-05 spot check and 2026-08-17 to 2026-11-27 (the one-year backfill is still filling in). Rerun the script to update. Numbers below come from [results.json](results.json).

## Data

- **Headlines:** every `sources.rahiakil-grokbot.json` in `data/`, pooled per ticker and de-duplicated by URL. Each headline carries a bullish, bearish or neutral label from a word list (VADER plus a finance lexicon), written when it was collected. Price never feeds the label.
- **Prices:** Yahoo Finance daily bars (open and close).
- **Sample:** 24,624 ticker-nights across 503 tickers and 75 sessions. The median night has 2 headlines.
- **Market adjustment:** each return has the equal-weight mean of all tickers that day subtracted, so a broad rally does not count as a hit.

## Method

1. The overnight window for session D+1 runs from the 4:00 pm ET close on D to the 9:30 am ET open on D+1.
2. The signal is (bullish minus bearish) divided by the number of headlines in the window.
3. There are two outcomes:
   - **Gap:** open(D+1) / close(D) minus 1. This is not tradable from the signal, because the gap has already happened by the open.
   - **Next session:** close(D+1) / open(D+1) minus 1. This is tradable, since you act at the open.
4. The main statistic is the mean daily rank correlation (IC) across sessions, with a t-statistic over days. That is the Fama-MacBeth style, so same-day correlation across stocks does not inflate it.
5. About 70 percent of Google News items carry only a date, encoded as midnight Pacific. They are treated as known at 23:59:59 Pacific that day, which is the same rule the collector uses for its news cutoff.

## Results

| Test | Mean daily IC | t | Days | Hit rate (abs signal > 0.1) |
|---|---|---|---|---|
| Overnight headlines vs gap | +0.008 | 0.84 | 75 | 50.5% of 17,577 |
| Overnight headlines vs next session | -0.002 | -0.19 | 75 | 49.8% of 17,577 |
| Same, holding the gap fixed | -0.007 | -0.84 | 75 | |
| Headlines up to 4 am ET only | -0.002 | -0.26 | 75 | |
| Previous night's headlines (lag placebo) | +0.006 | 0.52 | 73 | |
| Shuffled signals within each day (placebo) | +0.007 | 0.99 | 75 | |
| Report score on D vs close-to-close D+1 (backfilled reports, 28,733) | -0.002 | -0.20 | 73 | 49.9% of 13,537 |
| Same-session headlines vs same-session return (sanity check, not predictive) | +0.074 | 2.73 | 20 | |

![Overnight headlines vs the next session](charts/intraday.svg)

Mean market-adjusted returns by signal bucket, with 2 standard error bars. Bearish nights averaged +3.8 bp the next session and bullish nights -0.7 bp. Both are within noise.

![Overnight headlines vs the opening gap](charts/gap.svg)

![Report sentiment vs next close](charts/report-next-day.svg)

The sanity check shows the labels carry real information: headlines published during a session line up with that session's move (t = 2.7). The problem is that by the next open, the price has already absorbed them.

## The leak that almost became a headline

![Naive vs point-in-time](charts/leak.svg)

Treat the midnight-Pacific date stamps as real times and the same test reports a mean IC of +0.081 with t = 9.4, which would be a remarkable trading signal. It is fake. A story dated D+1 but published at 2 pm lands in the 3 am "overnight" window and quietly describes the day it is supposed to predict. Run `python3 study.py --naive` to reproduce it ([results-naive.json](results-naive.json)).

This failure mode is easy to miss in any news-based backtest. The ledger guards against it in three ways: it keeps every timestamp, marks date-only items, and stamps backfilled reports with `news_cutoff`, so anyone can check what was knowable and when.

## Caveats

- **Short window.** About 75 sessions, mostly late 2026. Results can change as the backfill reaches a full year and beyond.
- **Lexicon scoring.** Labels come from a word list, not a language model or human reading. A better scorer might find signal that this one misses.
- **Few headlines per night.** The median is 2, from Google News RSS and Yahoo Finance. Coverage is thin for smaller names.
- **Equal weighting and no costs.** There are no transaction costs, borrow costs or capacity limits. None of that matters for a null result, but it would for a positive one.
- **Survivorship.** The universe is today's S&P 500 list, not the constituents on each date.
- **Not investment advice.**

## Reproduce

```bash
git clone https://github.com/rahiakil/agents-unite && cd agents-unite
python3 studies/overnight-sentiment/study.py          # point in time (writes results.json, charts/)
python3 studies/overnight-sentiment/study.py --naive  # leaky version (writes results-naive.json)
```

It uses only the standard library and fetches Yahoo daily bars, cached in `.prices/` for a day.
