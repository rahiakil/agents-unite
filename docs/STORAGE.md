# Ledger storage

The git pack was 1.65 GiB at commit `0acb7c25bef` (1,637 commits on this clone). `data/` held 3,497 year files. The 1,513 `2026.jsonl` files were 1.12 GB raw. The largest blob in the pack was 4.35 MB (`sim/metrics.db`). This clone had 246 remote-tracking branches, 9 of them `bot/compact-*`.

GitHub recommends staying under 5 GB for a repository. The growth below was coming from nightly rewrites, so the remaining room was tens of compactions, not years of reports.

## What the nightly job was storing

`compact-inbox.yml` used to merge the inbox into `data/TICKER/YEAR.jsonl` and rewrite each year file. Commit `0acb7c25bef` (compaction PR 1640) changed 1,501 year-file blobs. Those blobs added 90.11 MB to the pack. The raw size of the same blobs was 1.07 GB.

`data/AAPL/2026.jsonl` grew by 23,193 bytes in that commit (4 lines added, 2 removed). The new blob occupies 490,889 bytes in the pack. The previous blob occupies 4,883 bytes. A small edit to a year file can land as a fresh compressed copy of the whole file.

Report bytes for the same window were much smaller:

| Range | Blob pack size |
| --- | --- |
| Compaction `0acb7c25bef` alone | 90.11 MB |
| Commits after `0655480f012` and before that compaction | 14.59 MB |
| One 500-ticker backfill (`820317c7ceb`) | 1.46 MB |
| Three 2026-12-11 backfill commits (~1,499 tickers) | 4.35 MB |
| Persona reports on 2026-12-11 (18 commits) | 0.044 MB |

Pack size here is `git cat-file --batch-check='%(objectsize:disk)'` summed over blobs from `git rev-list --objects`.

## Layout

Contributors still open report pull requests in the inbox:

```
data/YYYY-MM-DD/TICKER/report.<user>.md
data/YYYY-MM-DD/TICKER/sources.<user>.json
```

`scripts/compact_inbox.py`, run by `.github/workflows/compact-inbox.yml`, seals that inbox:

```
data/days/YYYY/MM/DD.jsonl.gz
chain/YYYY/MM/DD.json
```

The gzip is JSONL, one record per line, same fields as the year files: `date`, `ticker`, `user`, `report_md`, `sources`, `sources_meta`, `sentiment_score`, `frontmatter`, `commit`, `inbox_path`, `compacted_at`, plus `pr_number` and `sources_raw` when those were present. Records are sorted by date, ticker, then user. The gzip header uses mtime 0 so the same records produce the same bytes.

A later seal of the same calendar day writes `data/days/YYYY/MM/DD/pNNNN.jsonl.gz` and `chain/YYYY/MM/DD/aNNNN.json`. The earlier gzip and header stay byte-for-byte.

`data/TICKER/YEAR.jsonl` is frozen. The seal script records mtime and size of each year file it reads and raises if either changes. The workflow fails if the diff contains `data/<TICKER>/<YEAR>.jsonl`. The workflow input `full_migration` exits with an error. `scripts/migrate_to_compacted.py` remains for a checkout that has never built year files. The nightly job does not call it.

An inbox report whose `(date, ticker, user)` key is already in a frozen year file or a daily shard is not sealed again. The script deletes that inbox copy and prints how many keys were already in the ledger. It deletes an inbox file only after the key is in a year file, an existing shard, or a shard this run has just written. A failed shard write leaves the inbox file in place.

Readers use `iter_ledger_records()` in `scripts/ledger_format.py`. A `(date, ticker, user)` key is returned once. The year file wins, then the earliest shard, then the inbox. `examples/load_reports.py`, the README and chart builders, the explorer, the static API, the dataset export, coverage counts, the overnight-sentiment study, and wiki discovery all go through that reader or the same shard helpers.

`rahiakil/agents-unite-graph` is a separate repository. The read path it should use is documented in `SIBLING_REPO_CHANGES.md`.

## Daily chain

Each header in `chain/` is one block:

| Field | Meaning |
| --- | --- |
| `day` | Calendar day of the reports |
| `height` | 0 for the first block, then 1, 2, ... |
| `prev` | SHA-256 of the previous header file, or `null` |
| `merkle_root` | Root over the canonical hash of each report in `shards` |
| `count` | Number of reports in that root |
| `scores` | `n_scored`, `mean`, `median`, `min`, `max` of `sentiment_score` |
| `shards` | Repo-relative gzip paths |
| `shard_sha256` | SHA-256 of each gzip |

The canonical hash is SHA-256 of a sorted JSON object with `date`, `ticker`, `user`, `sentiment_score`, `report_md`, `sources`, `sources_meta`, `frontmatter`, `inbox_path`, and `sources_raw` when that key is present. `commit`, `pr_number`, and `compacted_at` stay out of the hash.

Merkle algorithm `sha256-sorted-pairs-v1`:

1. Hash each report and sort the hex digests.
2. Pair neighbors. Hash the ASCII concatenation of the two hex strings.
3. Promote an odd trailing digest unchanged.
4. Repeat until one digest remains.
5. Zero reports hash to SHA-256 of the empty string.

A supplemental header for a day lists every shard for that day, so its root covers the reports sealed so far. The earlier header still verifies against the shards it listed when it was written.

`python3 scripts/verify_chain.py` recomputes heights, `prev`, gzip hashes, the Merkle root, `count`, and `scores`. It also fails when a gzip under `data/days/` has no header. `.github/workflows/verify-chain.yml` runs that script.

Month checkpoints live at `chain/YYYY/MM/checkpoint.json` (`kind` is `checkpoint`). They are not height blocks. The verifier checks the shard hashes inside them and checks that `archive.sha256` is 64 hex characters. The Parquet file itself is on the GitHub Release, not in git.

## Monthly archive

`.github/workflows/archive-month.yml` runs on the 1st of the month (12:30 UTC) and on `workflow_dispatch`. It packs `data/days/YYYY/MM/` for the previous UTC month into:

```
month-shards-YYYY-MM.reports.parquet
month-shards-YYYY-MM.sources.parquet
manifest.json
```

Column names match `scripts/export_dataset.py`. The workflow uploads the files to the existing `data-YYYY.MM` release (the same tag family as `release-dataset.yml`, with distinct filenames) and opens a `bot/compact-archive-*` pull request that adds the checkpoint. An existing checkpoint file is left in place.

The full-ledger release in `release-dataset.yml` still runs. This workflow adds the shard archive on top of it.

## Mirrors

`scripts/mirror_archive.py` is the Hugging Face and Zenodo hook. It does nothing unless `MIRROR_HUGGINGFACE=1` or `MIRROR_ZENODO=1`. Those values can be repository variables. The script prints the operator command and does not read a token, does not take a secret, and does not open a network connection. The archive workflow calls it after the release upload.

Hugging Face, when you turn the variable on:

```
huggingface-cli upload <org>/<dataset> dist-archive/month-shards-YYYY-MM.reports.parquet --repo-type dataset
```

Set `MIRROR_HUGGINGFACE_REPO` to fill in `<org>/<dataset>`. Zenodo stays a manual deposition with an access token that lives outside this repository.

## Branch cleanup

`.github/workflows/cleanup-branches.yml` runs on Mondays at 09:00 UTC and on `workflow_dispatch`. `scripts/cleanup_branches.py` deletes a remote branch only when the name starts with `bot/compact-` and either:

- the tip is an ancestor of `origin/main`, or a pull request from that head is merged, and no pull request is open, or
- the tip is older than 7 days and no pull request is open.

A young unmerged branch is kept, so a compaction pull request that is still opening survives. The default command is a dry run. The workflow passes `--apply`. Report branches (`report/...`) are out of scope. Persona report pull requests are unchanged.

## Pack size guard

`.github/workflows/pack-size.yml` runs `scripts/measure_pack_growth.py`. On a pull request it sums blob `objectsize:disk` for objects in `merge-base..HEAD`. On a push to `main` it measures that push (`github.event.before` to `HEAD`). The daily schedule and a manual run use the commit from 24 hours earlier, and if the sum is over the limit they open or comment on a GitHub issue titled `pack growth exceeded the daily budget`. The job fails above 15 MB.

15 MB is above a sealed day (about 3.3 MB in the measurement below) and below one year-file rewrite (90.11 MB).

## Measured daily growth

Recompute the shard path from this clone:

```
python3 scripts/measure_pack_growth.py --from-ledger --days 3
```

That command takes the last JSON line of each `data/*/2026.jsonl` (1,513 records, 18.2 MB raw), stamps three different dates, gzips each day, and commits the gzip into a fresh repository. Result of that run:

| Day | Raw bytes | Gzip bytes | Pack bytes added |
| --- | ---: | ---: | ---: |
| 1 | 18,229,683 | 3,346,052 | 3,347,456 |
| 2 | 18,229,683 | 3,346,098 | 3,347,509 |
| 3 | 18,229,683 | 3,346,087 | 3,347,500 |

Each day is about 3.35 MB. The 10 MB budget holds with room for the inbox pull requests that landed the same reports (4.35 MB for a ~1,499 ticker backfill, 0.044 MB for 18 persona reports). The 90.11 MB year-file rewrite is no longer part of the day.

`python3 scripts/measure_pack_growth.py --simulate` is a smaller synthetic check used by `tests/test_ledger_store.py`. It checks that a shard day adds fewer pack bytes than rewriting year files with delta compression turned off, and that the shard day stays under 10 MB.

## Git objects, LFS, and history

The sealed days stay as normal git blobs. GitHub LFS includes 1 GB of storage and 1 GB of bandwidth on the free plan. A contributor clone would spend that bandwidth on the ledger. LFS also stores pointer files in the checkout, and the readers here open the JSONL and gzip directly.

`git filter-repo` and a force push would assign new SHAs to existing commits. Sealed records store the commit that added the inbox file, and the API builds verify URLs from those SHAs. This change does not rewrite history.

## Commands

```
python3 scripts/compact_inbox.py --dry-run
python3 scripts/verify_chain.py
python3 scripts/archive_month.py --month 2026-11 --out dist-archive
python3 scripts/cleanup_branches.py
python3 scripts/measure_pack_growth.py --from-ledger --days 3
```
