# How the ledger compares with Yahoo Finance and paid terminals

Short version: for **end-of-day research on US stocks** (prices, filings,
reported fundamentals, news headlines and their sentiment, all with
point-in-time history and a source link for every number) the ledger covers
most of what people open Yahoo Finance for, automatically and for free. It
does not replace real-time data, licensed news, analyst estimates, options or
deep history, and one of its inputs (Yahoo prices) has a licensing problem
that has to be fixed before anyone builds a product on it.

## What it covers automatically, for free

| Area | Ledger | Source | Notes |
| --- | --- | --- | --- |
| Universe | 1,517 US stocks nightly (S&P 500, Nasdaq-100 extras, S&P 400, S&P 600); 6,293 with the all-US tier | Wikipedia index lists, SEC company tickers | Yahoo covers everything listed |
| End-of-day prices | close, change, volume, volume vs 20-day average, 5 and 20 session returns, 52-week range | Yahoo chart API | see the licensing note below |
| Dividends and splits | last dividend, TTM dividends and yield, last split | Yahoo chart events | same licensing note |
| Fundamentals | revenue and net income (latest quarter and TTM), diluted EPS TTM, shares, cash, long-term debt | SEC XBRL companyfacts | public domain; only facts filed on or before each date |
| Valuation | market cap (close x shares), P/E (close / TTM EPS) | derived | arithmetic on the two rows above |
| Filings | 8-K, 10-Q, 10-K with links; last earnings 8-K (item 2.02) | SEC EDGAR | public domain |
| Insider trades | Form 4 counts (30 and 90 days), open-market buys and sells, net shares and value (7 days) | SEC Form 4 XML | public domain |
| Company profile | SIC industry, exchange, fiscal year end, index sector | SEC submissions, index lists | |
| News | up to 10 dated headlines per stock per day with publisher, publish time and link | Google News RSS search | headline and link only, no article text |
| Sentiment | a lexicon score per stock per day, plus persona scores | fixed word list, no model | Yahoo has no equivalent |
| Screens | movers, most bullish and bearish, unusual news and trading volume, 52-week extremes, insider buying | static API | per day, back through the whole ledger |
| History | every day is a committed file with `as_of`, `news_cutoff`, `backfill` flags | Git | **point-in-time**: you can see what was known on a date, which Yahoo and most terminals do not keep |
| Provenance | every number links to its source URL and to the commit it landed in | Git | paid vendors do not give this |
| Analysis | issue-driven differential, sentiment vs returns, event study, sector, backtrace | GitHub Actions | answers in minutes, zero tokens |
| Cost | $0: public repo Actions minutes and Pages | | |

## What it does not cover, or cannot easily

* **Real-time and intraday quotes.** The ledger is end of day. Real-time US
  quotes need exchange licensing (or a vendor that pays for it).
* **Full news text and licensed newswires.** Only headlines and links from
  Google News RSS. Dow Jones, Reuters, Bloomberg and similar wires are paid
  and their text cannot be republished.
* **Analyst estimates, ratings, price targets and earnings surprises.** These
  are proprietary (FactSet, LSEG, S&P, Zacks). We only see them when a
  headline mentions them.
* **Options chains, implied volatility, short interest, institutional
  holdings in depth.** Not collected. 13F holdings (quarterly, SEC) and FINRA
  short interest (twice a month) are free and could be added.
* **Deep historical fundamentals.** XBRL starts around 2009 to 2011 and
  quality varies by filer: some companies tag revenue under unusual concepts,
  dual-class issuers can report one class of shares (we then leave market cap
  empty rather than guess), and banks and insurers do not fit the
  revenue/EPS template well. Pre-XBRL history and restated, normalized
  financials are what paid vendors sell.
* **Non-US listings, ETFs internals, bonds, FX, crypto.** Not in scope yet.
* **Corporate actions beyond dividends and splits** (spin-offs, ticker
  changes, delistings) are not tracked, so survivorship bias applies to the
  current lists.

## Licensing: read this before building on the data

* **Yahoo Finance prices are the weak point.** The chart API the collector
  uses is unofficial, and Yahoo's terms of service do not allow
  redistributing its data. Storing closes, volumes and dividends from Yahoo in
  a public repository is redistribution. For personal research the risk is
  low; for a product, a dataset release or anything commercial, it is a real
  risk. Options, roughly in order of preference:
  1. Keep the Yahoo-derived fields out of public releases (publish returns we
     compute, or only links), and let users fetch prices themselves.
  2. Switch end-of-day prices to a source whose terms allow redistribution, or
     buy a redistribution license (Nasdaq Data Link, Polygon, Tiingo and
     similar have paid tiers that allow it; their free tiers usually do not).
  3. **Stooq** offers free end-of-day CSVs and is a common free alternative,
     but its terms are not a clear redistribution grant either, so treat it
     the same way as Yahoo.
* **SEC EDGAR** data (filings, XBRL facts, Form 4) is public and free to
  reuse. The SEC asks for a User-Agent with a contact and at most 10 requests
  a second, which the collector follows.
* **FRED** (St. Louis Fed) is a good free source for rates, inflation and
  macro series. Most series are public domain, but some are copyrighted by
  third parties and marked as such on FRED, so check the series notes.
* **News headlines** belong to their publishers. The ledger stores only the
  headline, publisher, time and link (no article text), which is the usual
  fair-use practice for aggregators, but it is not a license.
* **The ledger's own work** (scores, derived fields, screens, analyses) is
  under the repository license.

## Why it can replace most of the free-tier use of Yahoo

Most people use Yahoo Finance to look up a price history, recent headlines,
basic fundamentals, filings and a screener. The ledger does all of that on a
schedule with no human in the loop, keeps every day forever as a committed
file, shows exactly which sources produced each number, and adds two things
Yahoo does not have: a point-in-time record of what was known on each date
(no hindsight or survivorship in the headlines) and sentiment you can test.
The gaps above are where paid data still matters.
