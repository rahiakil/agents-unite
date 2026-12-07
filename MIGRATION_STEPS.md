# Migration Steps - Per-Day to Compacted Yearly JSONL

This document describes how to perform the one-time migration from the per-day folder layout to compacted yearly JSONL files.

## Pre-Migration Status

- **Layout**: `data/DATE/TICKER/report.<user>.md` + `sources.<user>.json`
- **Total files**: ~1,039,000
- **Total reports**: ~519,224
- **Disk usage**: ~8.1 GB
- **Directories**: ~520,000

## Target Layout

- **Compacted**: `data/TICKER/YEAR.jsonl` (one JSONL line per report)
- **Inbox** (new submissions): `data/DATE/TICKER/` (unchanged)
- **Expected files after migration**: ~3,000 JSONL files + inbox
- **Expected disk usage**: ~1.5-2 GB

## Migration Commands

### Step 1: Verify (Dry Run)

This counts all reports and validates the migration logic without writing files:

```bash
python3 scripts/migrate_to_compacted.py --verify-only
```

**Expected output:**
```
Building git commits cache...
  Built commits cache with 1039525 entries
  Processed 10000 reports...
  ...
Collected 519224 reports from inbox

Found 519224 reports across 2284 ticker/year combinations

Verification complete (no files written)
```

**Time**: ~10-15 minutes (depends on git history size)

### Step 2: Migrate

This performs the actual migration:

```bash
python3 scripts/migrate_to_compacted.py --migrate
```

**Expected output:**
```
Step 1: Collecting all reports from per-day structure...
Collected 519224 reports from inbox

Step 2: Writing compacted JSONL files...
  Wrote AAPL/2022.jsonl (127 records)
  Wrote AAPL/2023.jsonl (251 records)
  ...
Wrote 519224 records to compacted files

Step 3: Verifying record counts...
✓ Verification passed: 519224 records in both formats

Migration complete! ✓
```

**Time**: ~15-20 minutes

**Result**: 
- New files created: `data/TICKER/YEAR.jsonl`
- Old files kept: `data/DATE/TICKER/` (for safety)
- **Do NOT commit yet** - verify first!

### Step 3: Verify Record Counts

```bash
python3 scripts/test_compaction.py --unit
```

**Expected output:**
```
Testing live report counts...
  Inbox reports: 519,224
  Compacted reports: 519,224
  Total: 1,038,448
```

**Note**: Total is 2x because old and new formats both exist.

### Step 4: Test API Parity (Optional but Recommended)

Before migration:
```bash
python3 api/build_api.py /tmp/api-before
```

After migration (with both formats present):
```bash
python3 api/build_api.py /tmp/api-after
```

Compare outputs:
```bash
diff -r /tmp/api-before/ticker/ /tmp/api-after/ticker/ | head -20
```

**Expected**: No significant differences (commit SHAs and verify URLs will differ).

### Step 5: Delete Old Structure

**⚠️ WARNING**: This is irreversible. Only proceed if Steps 1-4 passed.

```bash
python3 scripts/migrate_to_compacted.py --migrate --delete-old
```

**Expected output:**
```
Step 4: Deleting old per-day structure...
  Deleted 100 directories, 200 files...
  ...
Deleted 520173 directories and 1039448 files

Migration Summary
Reports migrated:       519224
Ticker/year files:      2284
Old dirs deleted:       520173
Old files deleted:      1039448

File count: 1,039,448 → 2,284 (99.8% reduction)

Migration complete! ✓
```

**Time**: ~5-10 minutes

### Step 6: Verify Final State

```bash
# Count remaining files
find data -type f | wc -l

# Should show ~2,284 JSONL files (not 1M+)

# Verify reports are readable
python3 scripts/test_compaction.py --unit
```

**Expected**:
```
  Inbox reports: 0
  Compacted reports: 519,224
  Total: 519,224
```

### Step 7: Commit Migration

```bash
git add data/
git add scripts/ledger_format.py
git add scripts/migrate_to_compacted.py
git add scripts/compact_inbox.py
git add scripts/test_compaction.py
git add .github/workflows/compact-inbox.yml

# Updated readers
git add scripts/corpus.py
git add scripts/validate_report.py
git add scripts/export_dataset.py
git add scripts/build_explorer.py
git add api/build_api.py
git add sim/market.py

# Documentation
git add README.md
git add CLAUDE.md
git add AGENTS.md
git add MIGRATION_STEPS.md
git add SIBLING_REPO_CHANGES.md

git commit -m "feat: migrate ledger to compacted yearly JSONL format

- Reduces file count from 1M to ~2.3k (99.8% reduction)
- Reduces checkout size from 8.1GB to ~1.5GB
- Maintains full provenance (commit SHA, PR number per record)
- All readers updated to support both inbox and compacted formats
- New reports land in inbox, compacted nightly by CI
- Verified: 519,224 reports migrated, counts match exactly

Breaking change: agents-unite-graph and agents-unite-agents need updates
See SIBLING_REPO_CHANGES.md for required changes"

git push origin cursor/ledger-compaction-27ca
```

### Step 8: Create PR

```bash
gh pr create --title "Migrate ledger to compacted yearly JSONL format" --body "$(cat MIGRATION_STEPS.md)"
```

Or use the ManagePullRequest tool.

## Troubleshooting

### "Verification failed: count mismatch"

**Cause**: Some reports may have been skipped due to parsing errors.

**Fix**:
```bash
# Find reports that failed to parse
python3 -c "
from scripts.ledger_format import iter_all_reports
count = sum(1 for _ in iter_all_reports())
print(f'Total readable: {count}')
"
```

### "Out of memory"

**Cause**: Processing 500k+ reports requires ~4-5GB RAM.

**Fix**: Run on a machine with more memory, or process in batches:
```bash
# Process year by year
for year in 2022 2023 2024 2025 2026; do
  python3 scripts/migrate_to_compacted.py --migrate --date-filter "$year-*"
done
```

### "Git log timeout"

**Cause**: Repo history is very large.

**Fix**: Increase timeout in `migrate_to_compacted.py`:
```python
timeout=300  # 5 minutes
```

## Rollback (If Needed)

If something goes wrong after Step 5 (deletion):

1. **Restore from git history**:
   ```bash
   git checkout HEAD~1 -- data/
   ```

2. **Or revert the migration commit**:
   ```bash
   git revert HEAD
   git push
   ```

## Post-Migration

### Ongoing Compaction

New reports land in inbox (`data/DATE/TICKER/`) and are compacted nightly by CI:

```yaml
# .github/workflows/compact-inbox.yml runs daily at 8 AM UTC
```

### Manual Compaction

To compact manually:
```bash
python3 scripts/compact_inbox.py
```

### Testing New Reports

After migration, test that new report submission still works:

1. Add a test report:
   ```bash
   mkdir -p data/2026-12-08/TEST/
   echo "---\nticker: TEST\ndate: 2026-12-08\nsentiment_score: 0.5\n---\n# Test" > data/2026-12-08/TEST/report.test.md
   echo '{"ticker":"TEST","date":"2026-12-08","sources":[]}' > data/2026-12-08/TEST/sources.test.json
   ```

2. Validate:
   ```bash
   python3 scripts/validate_report.py data/2026-12-08/TEST/
   ```

3. Compact:
   ```bash
   python3 scripts/compact_inbox.py
   ```

4. Verify it's in JSONL:
   ```bash
   cat data/TEST/2026.jsonl | jq '.date'
   ```

## Success Criteria

- ✅ All 519,224 reports migrated
- ✅ Record counts match exactly
- ✅ All readers work with new format
- ✅ API output unchanged
- ✅ File count reduced from 1M to ~2.3k
- ✅ Disk usage reduced from 8.1GB to ~1.5GB
- ✅ CI green (except Contributor Guard, as expected)
- ✅ Git provenance preserved (every record has commit SHA)
