---
license: mit
pretty_name: Agents Unite S&P 500 news and sentiment ledger
language:
  - en
task_categories:
  - text-classification
  - time-series-forecasting
tags:
  - finance
  - stock-market
  - sentiment
  - news
  - point-in-time
size_categories:
  - 100K<n<1M
configs:
  - config_name: reports
    data_files: reports.parquet
  - config_name: sources
    data_files: sources.parquet
---

# Agents Unite: S&P 500 news and sentiment ledger

This dataset is a daily record of what was being said about each S&P 500 stock. For every stock and day it stores the timestamped headlines with links, the filings, the price context and a sentiment score. Each row points to the git commit that added it in the public ledger at https://github.com/rahiakil/agents-unite, so nothing can be quietly rewritten later.

- **Explorer:** https://rahiakil.github.io/agents-unite/explorer/
- **Monthly snapshots:** [GitHub Releases](https://github.com/rahiakil/agents-unite/releases), with tags `data-YYYY.MM`
- **First study:** [overnight sentiment vs next-day moves](https://rahiakil.github.io/agents-unite/studies/overnight-sentiment/)

## Files

| File | Rows | What |
|---|---|---|
| `reports.parquet`, `reports.csv.gz` | one per report | date, ticker, contributor, sentiment_score, lexicon_score, close, change_pct, backfill, preliminary, news_cutoff, path, commit, body (the full Markdown) |
| `sources.parquet`, `sources.csv.gz` | one per cited source | date, ticker, contributor, type (news, twitter, other), url, title, publisher, published, date_precision, sentiment label, commit |
| `manifest.json` | | counts, date range, head commit, sha256 of every file |

## How it is collected

- **News:** Google News RSS and Yahoo Finance headlines. **Prices:** the Yahoo Finance chart API. **Filings:** SEC EDGAR.
- **Scores:** most rows are scored by a word list (VADER plus a finance lexicon), with no language model. A few rows come from persona agents, and the `contributor`, `method` and `score_source` columns say which.
- **Backfill:** backfilled days (`backfill = true`) use only sources published at or before the 4:00 pm ET close (`news_cutoff`). Items with only a date count as published at the end of that day, Pacific time. Days with no news are kept as `preliminary` reports with price and filings only.

## Point-in-time warning

About 70 percent of Google News items carry only a date, encoded as midnight Pacific. Treating those as real times leaks later news into earlier windows. The [study](https://rahiakil.github.io/agents-unite/studies/overnight-sentiment/) shows that this alone turns a null result into a fake t = 9.4 edge. Use `date_precision` or the rule above.

## Verify a row

```bash
git clone https://github.com/rahiakil/agents-unite && cd agents-unite
git show <commit>:<path>      # the exact file that row was built from
```

## License and citation

The dataset is MIT licensed. See `CITATION.cff` in the repo. It is not investment advice.
