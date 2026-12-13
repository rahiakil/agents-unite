# Daily Sentiment Data

This directory holds the collective sentiment archive. Each contributor adds one folder per day.

## Layout

```
data/
├── YYYY-MM-DD/TICKER/          # inbox for new pull requests
│   ├── report.<user>.md
│   └── sources.<user>.json
├── TICKER/YEAR.jsonl           # frozen history, not rewritten
├── days/YYYY/MM/DD.jsonl.gz    # one immutable shard per sealed day
└── _index/
    └── summary-YYYY-MM-DD.md   # auto-generated daily rollup
```

A second seal of the same day writes `days/YYYY/MM/DD/pNNNN.jsonl.gz` and leaves the first gzip in place. Headers for those seals live in `chain/`. See [docs/STORAGE.md](../docs/STORAGE.md).

## Adding a report

```bash
./scripts/run-agent.sh          # get your assignment
# ... agent writes report.md + sources.json ...
python3 scripts/validate_report.py data/YYYY-MM-DD/TICKER/
./scripts/commit-report.sh
```

## Reading the data

```bash
python3 scripts/stats.py                    # coverage, averages, top movers
python3 scripts/aggregate.py --date DATE    # daily summary table
cat data/_index/summary-2026-06-05.md       # example rollup
```

## Rules

- **One report per contributor per day** — assignment is deterministic
- **One folder per ticker per day** — do not overwrite others' work
- **Real sources only** — no placeholder URLs in merged reports
- **Demo data** in `2026-06-05/` is illustrative; new reports use today's date

## Future (Phase 2+)

```
data/YYYY-MM-DD/TICKER/HH/     # hourly intraday updates
data/YYYY-MM-DD/TICKER/consensus.md   # reconciled canonical score
```
