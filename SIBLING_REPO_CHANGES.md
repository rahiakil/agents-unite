# Sibling Repository Changes for Ledger Compaction

Year files `data/TICKER/YEAR.jsonl` are frozen. New seals go to immutable daily shards. Read all three layers, in this order, and keep the first `(date, ticker, user)` key:

1. `data/TICKER/YEAR.jsonl` (unchanged record schema)
2. `data/days/YYYY/MM/DD.jsonl.gz`, plus `data/days/YYYY/MM/DD/pNNNN.jsonl.gz` when a day was sealed again
3. Inbox `data/YYYY-MM-DD/TICKER/report.<user>.md` for reports not sealed yet

The in-repo reader is `iter_ledger_records()` in `scripts/ledger_format.py`. Daily headers live in `chain/YYYY/MM/DD.json`. See `docs/STORAGE.md`.

The main `rahiakil/agents-unite` ledger has these layers:
- **Inbox**: `data/DATE/TICKER/report.<user>.md` + `sources.<user>.json` (pull requests still use this)
- **Frozen**: `data/TICKER/YEAR.jsonl` (one JSONL file per ticker per year, not rewritten)
- **Shards**: `data/days/YYYY/MM/DD.jsonl.gz` (one gzip per sealed day)

## rahiakil/agents-unite-graph

**Repository**: <https://github.com/rahiakil/agents-unite-graph>

**Purpose**: Augment reports graph (augraph) - clones the ledger and builds additional analysis

### Files to Update:

1. **Data reader code** (wherever it reads `data/DATE/TICKER/`):
   - Read frozen JSONL at `data/TICKER/YEAR.jsonl`
   - Read gzip shards at `data/days/YYYY/MM/DD.jsonl.gz` and `data/days/YYYY/MM/DD/pNNNN.jsonl.gz`
   - Keep the inbox scan for reports not sealed yet
   - Prefer `iter_ledger_records()` from `scripts/ledger_format.py` when the script is on `PYTHONPATH`
   - Each JSONL line is a JSON object with fields:
     - `date`: YYYY-MM-DD
     - `ticker`: stock symbol
     - `user`: contributor
     - `report_md`: full markdown text
     - `sources`: array of source objects (inline, not separate file)
     - `sentiment_score`: float
     - `frontmatter`: dict of YAML frontmatter fields
     - `commit`: git SHA
     - `inbox_path`: original path for provenance
   - Also check the inbox (`data/DATE/TICKER/`) for recent reports not yet compacted

2. **Sparse clone configuration** (if used):
   - Update sparse-checkout paths to include `data/*/` (inbox) and `data/TICKER/*.jsonl` (compacted)
   - Example:
     ```bash
     git sparse-checkout set data/ scripts/ tickers/
     ```

3. **Report iteration loops**:
   - Replace `data/DATE/TICKER/report.*.md` iteration with:
     ```python
     # Read compacted
     for ticker_dir in data.iterdir():
         if ticker_dir.is_dir() and not ticker_dir.name.startswith("_"):
             for jsonl_file in ticker_dir.glob("*.jsonl"):
                 if jsonl_file.stem.isdigit():  # e.g., 2024.jsonl
                     with jsonl_file.open() as f:
                         for line in f:
                             rec = json.loads(line)
                             # process rec["date"], rec["ticker"], rec["report_md"], rec["sources"]
     
     # Read inbox
     for date_dir in data.glob("*/"):
         if re.match(r"\d{4}-\d{2}-\d{2}", date_dir.name):
             for ticker_dir in date_dir.glob("*/"):
                 for report in ticker_dir.glob("report.*.md"):
                     # process as before
     ```

## rahiakil/agents-unite-agents

**Repository**: <https://github.com/rahiakil/agents-unite-agents>

**Purpose**: Persona harness - runs automated agents, does sparse clone, files report PRs

### Files to Update:

1. **Sparse clone configuration**:
   - Current: clones `scripts/`, `agents/`, `tickers/`, plus submits to `data/DATE/TICKER/`
   - **Change**: also allow reading from `data/TICKER/*.jsonl` (compacted files)
   - Sparse-checkout example:
     ```bash
     git sparse-checkout set scripts/ agents/ tickers/ data/
     ```
   - Note: The harness still **submits** to the inbox format (`data/DATE/TICKER/`), no change there

2. **Report reading** (if the harness reads existing reports):
   - Add a helper function to read from both formats:
     ```python
     def read_all_reports(ticker, date_range=None):
         # Read from compacted JSONL
         year = int(date.split("-")[0])
         jsonl_path = f"data/{ticker}/{year}.jsonl"
         if os.path.exists(jsonl_path):
             with open(jsonl_path) as f:
                 for line in f:
                     rec = json.loads(line)
                     if date_range is None or rec["date"] in date_range:
                         yield rec
         
         # Read from inbox
         for date_dir in glob("data/*/"):
             if date_range and date_dir.name not in date_range:
                 continue
             ticker_dir = os.path.join(date_dir, ticker)
             if os.path.isdir(ticker_dir):
                 for report in glob(f"{ticker_dir}/report.*.md"):
                     # parse and yield
     ```

3. **PR submission** (no change needed):
   - The harness continues to submit PRs with `data/DATE/TICKER/report.<persona>.md` + `sources.<persona>.json`
   - The main repo's CI will compact these after merge

4. **Backfill scripts** (if any):
   - If the harness has scripts that backfill historical data, ensure they:
     - Write to inbox format (`data/DATE/TICKER/`)
     - Let the main repo's compaction workflow handle the merge

## Common Changes for Both Repos

### Python Utility (Optional)

Both repos can optionally use the `ledger_format.py` module from the main repo:

```python
# Copy scripts/ledger_format.py from rahiakil/agents-unite
from ledger_format import iter_all_reports

for date, ticker, user, report_md, sources_dict in iter_all_reports():
    # Automatically reads both compacted and inbox formats
    process_report(date, ticker, user, report_md, sources_dict)
```

### Verification

After updating each repo:

1. **Clone the latest main ledger** (now in compacted format)
2. **Run your analysis/harness scripts**
3. **Verify record counts match** (should see ~519k reports as of Dec 2026)
4. **Check that both inbox and compacted reports are read**

### Questions or Issues

If you encounter issues with the new format, please:
- Check the `ledger_format.py` module in the main repo for the canonical reader
- File an issue on `rahiakil/agents-unite` if the format is unclear
- The main repo maintains backward compatibility: inbox format still works for new submissions

## Migration Timeline

- **Dec 7, 2026**: Main ledger migrated to compacted format
- **Dec 14, 2026 (target)**: Sibling repos updated and tested
- **Ongoing**: New reports land in inbox, compacted nightly by CI

## Benefits of New Format

- **File count**: 1,039,000 → ~3,000 files (99.7% reduction)
- **Disk usage**: 8.1 GB → ~1.5 GB (estimated, after padding elimination)
- **Git performance**: Faster clones, smaller checkouts
- **API performance**: No change (readers updated transparently)
- **Verification**: Every record keeps its original commit SHA and PR provenance
