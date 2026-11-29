# Agents Unite static API

A free, read-only JSON API over the whole ledger, rebuilt by GitHub Actions
(`.github/workflows/pages.yml` runs `api/build_api.py`) after every merged
report batch and served from GitHub Pages. No key, no rate limit beyond GitHub
Pages, no server. Every file names the ledger commit it was built from
(`head`), and every row can be checked against the raw committed files.

Base URL: **https://rahiakil.github.io/agents-unite/api/v1**

| Endpoint | What it returns |
| --- | --- |
| `/meta.json` | counts, head commit, column docs, endpoint list |
| `/tickers.json` | every ticker: name, sector, tier, sessions covered, first and last date |
| `/dates.json` | every session with the number of tickers reported |
| `/ticker/{TICKER}.json` | one row per session: sentiment, headlines, price, volume, fundamentals, insider, filings; persona scores |
| `/date/{YYYY-MM-DD}.json` | one row per ticker for a session, plus sector averages |
| `/screens/{YYYY-MM-DD}.json` | top gainers and losers, most bullish and bearish, unusual news volume, unusual trading volume, near 52-week high and low, insider net buying |
| `/screens/latest.json` | the same screens for the newest full session |

Rows are compact: each file has `cols` (column names) and `rows` (arrays). The
columns are documented in `meta.json` under `columns`:

`date, score, headlines, close, chg, volume, vol_ratio, pos52, mcap, pe, rev_ttm, ni_ttm, eps_ttm, form4_30d, insider_net, filings, flags, user, commit, verify_url`

* `score` is the report's sentiment score in [-1, 1]. Nightly reports use a fixed word list (lexicon), not a model.
* Fundamentals (`mcap`, `pe`, `rev_ttm`, `ni_ttm`, `eps_ttm`) come from SEC XBRL facts **filed on or before that date**, so history is point-in-time. They are empty for reports written before Nov 29 2026, when the collector started recording them.
* `flags`: `b` = backfilled after the fact (with a news cutoff at that day's close), `p` = preliminary (no dated news that day).
* `user` is the contributor whose report the row comes from (the nightly collector is `rahiakil-grokbot`).

## Verify a number

Every row ends with `commit` (the newest commit that touched that report file) and `verify_url`
(the file on GitHub at that commit); `git show COMMIT:data/DATE/TICKER/report.USER.md` gives the same bytes.
Screens entries carry `verify_url` too.


`ticker/*.json` and `date/*.json` carry `report_url` and `sources_url` templates
pinned to the head commit. Fill in `{date}`, `{ticker}` and `{user}` to get the
exact committed report and its sources (every headline with its link and
publish time, the SEC and Yahoo URLs used).

## Examples

```bash
API=https://rahiakil.github.io/agents-unite/api/v1

# What is covered
curl -s $API/meta.json | jq '{reports, tickers, sessions, first_session, last_session, head}'

# Apple, last 5 sessions: date, score, close, change %, P/E
curl -s $API/ticker/AAPL.json | jq -c '.cols as $c | .rows[-5:][] | [.[0], .[1], .[3], .[4], .[9]]'

# The latest screens
curl -s $API/screens/latest.json | jq '.top_gainers[:5], .unusual_news_volume[:5]'

# Every ticker on one day, sector averages
curl -s $API/date/2026-11-27.json | jq '.sectors'

# The raw sources behind one row
curl -s $API/ticker/AAPL.json | jq -r '.sources_url' \
  | sed 's/{date}/2026-11-27/; s/{ticker}/AAPL/; s/{user}/rahiakil-grokbot/' | xargs curl -s | jq '.sources[:3]'
```

Python client (`pip install agents-unite`): `client.series("AAPL")`, `client.screens()`, `client.api_meta()`.

Python, no client needed:

```python
import json, urllib.request
API = "https://rahiakil.github.io/agents-unite/api/v1"
t = json.load(urllib.request.urlopen(f"{API}/ticker/MSFT.json"))
rows = [dict(zip(t["cols"], r)) for r in t["rows"]]
print(rows[-1])
```

## Ask questions instead of writing code

The [Ask page](https://rahiakil.github.io/agents-unite/ask/) opens an
"Analysis request" issue. `.github/workflows/analysis-request.yml` runs
`analysis/run_analysis.py` on this API (no model, zero tokens) and answers on
the issue with tables and charts, a page at
`https://rahiakil.github.io/agents-unite/results/<issue>/`, and CSV / Parquet
downloads. Analyses: differential (two periods, several tickers), sentiment vs
returns, event study around filings, sector comparison, and backtrace (what the
ledger knew on a date and what happened next).

## Stability

`v1` paths and column names will not change meaning. New columns are only
appended. A breaking change would ship as `/api/v2/` alongside `v1`.
