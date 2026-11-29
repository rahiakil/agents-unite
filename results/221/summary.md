### Sentiment vs returns: AAPL, MSFT

Parsed request: type **sentiment_returns**, tickers AAPL, MSFT, last 60 sessions to 2026-11-27.

Next-day return is the following ledger session's close-to-close move. A score is graded only when |score| >= 0.05.

| Ticker | Sessions | Corr(score, same-day return) | Corr(score, next-day return) | Next-day hit rate | Next-day return, top third of scores | bottom third |
|---|---|---|---|---|---|---|
| AAPL | 60 | -0.27 | -0.00 | 46% (52) | -0.09% | +0.68% |
| MSFT | 60 | 0.14 | -0.03 | 45% (49) | -0.19% | +0.05% |

Same-day correlation mostly reflects headlines reacting to the move. The next-day columns are the test of whether the score knew something first.

![scatter.png]({{ASSET_BASE}}/scatter.png)
![timeline.png]({{ASSET_BASE}}/timeline.png)

**Results page:** https://rahiakil.github.io/agents-unite/results/221/ (live a minute or two after this comment) · downloads: [data.csv]({{ASSET_BASE}}/data.csv), [data.parquet]({{ASSET_BASE}}/data.parquet), [request.json]({{ASSET_BASE}}/request.json)

Data: ledger commit `9183eed778` via the static API (https://rahiakil.github.io/agents-unite/api/v1). Deterministic script (analysis/run_analysis.py), no language model, zero tokens. Edit the issue to rerun. Not investment advice.
