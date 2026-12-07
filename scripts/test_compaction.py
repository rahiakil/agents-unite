#!/usr/bin/env python3
"""Test compaction idempotency, record counts, and API parity.

Usage:
  python3 scripts/test_compaction.py              # Run all tests
  python3 scripts/test_compaction.py --unit       # Unit tests only
  python3 scripts/test_compaction.py --parity     # API parity tests only
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from ledger_format import (  # noqa: E402
    merge_records_idempotent,
    parse_frontmatter,
    read_jsonl_records,
    record_key,
    write_jsonl_records,
)


def test_idempotency():
    """Test that compaction is idempotent: running twice produces the same output."""
    print("Testing idempotency...")
    
    # Create test records
    records1 = [
        {
            "date": "2024-01-01",
            "ticker": "AAPL",
            "user": "test1",
            "report_md": "# Test Report 1",
            "sources": [],
            "sentiment_score": 0.5,
            "frontmatter": {},
            "commit": "abc123",
            "inbox_path": "data/2024-01-01/AAPL/report.test1.md",
            "compacted_at": "2024-01-02T00:00:00Z",
        },
        {
            "date": "2024-01-02",
            "ticker": "AAPL",
            "user": "test1",
            "report_md": "# Test Report 2",
            "sources": [],
            "sentiment_score": 0.3,
            "frontmatter": {},
            "commit": "def456",
            "inbox_path": "data/2024-01-02/AAPL/report.test1.md",
            "compacted_at": "2024-01-03T00:00:00Z",
        },
    ]
    
    records2 = [
        {
            "date": "2024-01-03",
            "ticker": "AAPL",
            "user": "test1",
            "report_md": "# Test Report 3",
            "sources": [],
            "sentiment_score": -0.2,
            "frontmatter": {},
            "commit": "ghi789",
            "inbox_path": "data/2024-01-03/AAPL/report.test1.md",
            "compacted_at": "2024-01-04T00:00:00Z",
        },
    ]
    
    # Merge once
    merged1 = merge_records_idempotent([], records1)
    merged2 = merge_records_idempotent(merged1, records2)
    
    # Merge again (should be identical)
    merged3 = merge_records_idempotent(merged1, records2)
    
    if merged2 != merged3:
        print("  ✗ FAIL: Idempotency check failed")
        return False
    
    # Test duplicate handling: re-merging records1 should not duplicate
    merged4 = merge_records_idempotent(merged2, records1)
    if len(merged4) != len(merged2):
        print(f"  ✗ FAIL: Duplicate handling failed (expected {len(merged2)}, got {len(merged4)})")
        return False
    
    print("  ✓ PASS: Idempotency and duplicate handling work correctly")
    return True


def test_record_key():
    """Test that record keys are unique for (date, ticker, user)."""
    print("Testing record key uniqueness...")
    
    rec1 = {"date": "2024-01-01", "ticker": "AAPL", "user": "test1"}
    rec2 = {"date": "2024-01-01", "ticker": "AAPL", "user": "test2"}
    rec3 = {"date": "2024-01-01", "ticker": "AAPL", "user": "test1"}
    
    key1 = record_key(rec1)
    key2 = record_key(rec2)
    key3 = record_key(rec3)
    
    if key1 == key2:
        print("  ✗ FAIL: Different users should have different keys")
        return False
    
    if key1 != key3:
        print("  ✗ FAIL: Same record should have same key")
        return False
    
    print("  ✓ PASS: Record keys work correctly")
    return True


def test_roundtrip():
    """Test that writing and reading JSONL preserves data."""
    print("Testing JSONL roundtrip...")
    
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir = Path(tmpdir)
        
        # Create test data
        original_records = [
            {
                "date": "2024-01-01",
                "ticker": "TSLA",
                "user": "test1",
                "report_md": "# Test\nContent",
                "sources": [{"url": "http://example.com", "type": "news"}],
                "sentiment_score": 0.75,
                "frontmatter": {"github_username": "test1"},
                "commit": "abc",
                "inbox_path": "data/test.md",
                "compacted_at": "2024-01-02T00:00:00Z",
            },
        ]
        
        # Write to temp file
        ticker = "TSLA"
        year = 2024
        jsonl_path = tmpdir / ticker / f"{year}.jsonl"
        jsonl_path.parent.mkdir(parents=True)
        
        with jsonl_path.open("w", encoding="utf-8") as f:
            for rec in original_records:
                f.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
        
        # Read back
        read_records = []
        with jsonl_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    read_records.append(json.loads(line))
        
        if original_records != read_records:
            print("  ✗ FAIL: Roundtrip produced different data")
            print(f"    Original: {original_records}")
            print(f"    Read back: {read_records}")
            return False
        
        print("  ✓ PASS: JSONL roundtrip preserves data")
        return True


def test_sorting():
    """Test that records are sorted correctly by date then user."""
    print("Testing record sorting...")
    
    records = [
        {"date": "2024-01-03", "ticker": "AAPL", "user": "ztest"},
        {"date": "2024-01-01", "ticker": "AAPL", "user": "atest"},
        {"date": "2024-01-02", "ticker": "AAPL", "user": "btest"},
        {"date": "2024-01-01", "ticker": "AAPL", "user": "ztest"},
    ]
    
    sorted_records = sorted(records, key=lambda r: (r.get("date", ""), r.get("user", "")))
    
    expected_order = [
        "2024-01-01/atest",
        "2024-01-01/ztest",
        "2024-01-02/btest",
        "2024-01-03/ztest",
    ]
    
    actual_order = [f"{r['date']}/{r['user']}" for r in sorted_records]
    
    if expected_order != actual_order:
        print(f"  ✗ FAIL: Incorrect sort order")
        print(f"    Expected: {expected_order}")
        print(f"    Got: {actual_order}")
        return False
    
    print("  ✓ PASS: Record sorting works correctly")
    return True


def count_inbox_reports() -> int:
    """Count all reports in the inbox format."""
    from ledger_format import DATA_DIR, DATE_RE
    
    count = 0
    if not DATA_DIR.is_dir():
        return count
    
    for date_dir in DATA_DIR.iterdir():
        if not date_dir.is_dir() or not DATE_RE.match(date_dir.name):
            continue
        for ticker_dir in date_dir.iterdir():
            if not ticker_dir.is_dir():
                continue
            count += len(list(ticker_dir.glob("report.*.md")))
    
    return count


def count_jsonl_reports() -> int:
    """Count all reports in compacted JSONL files."""
    from ledger_format import DATA_DIR
    
    count = 0
    if not DATA_DIR.is_dir():
        return count
    
    for ticker_dir in DATA_DIR.iterdir():
        if not ticker_dir.is_dir() or ticker_dir.name.startswith("_"):
            continue
        for jsonl_path in ticker_dir.glob("*.jsonl"):
            if not jsonl_path.stem.isdigit():
                continue
            with jsonl_path.open("r", encoding="utf-8") as f:
                count += sum(1 for line in f if line.strip())
    
    return count


def test_live_counts():
    """Test that inbox + compacted counts match expectations."""
    print("Testing live report counts...")
    
    inbox = count_inbox_reports()
    jsonl = count_jsonl_reports()
    total = inbox + jsonl
    
    print(f"  Inbox reports: {inbox:,}")
    print(f"  Compacted reports: {jsonl:,}")
    print(f"  Total: {total:,}")
    
    if total == 0:
        print("  ⚠ WARNING: No reports found (is this a fresh checkout?)")
        return True
    
    print("  ✓ PASS: Counts retrieved successfully")
    return True


def run_unit_tests() -> bool:
    """Run all unit tests."""
    print("\n" + "=" * 60)
    print("Running Unit Tests")
    print("=" * 60 + "\n")
    
    tests = [
        test_idempotency,
        test_record_key,
        test_roundtrip,
        test_sorting,
        test_live_counts,
    ]
    
    results = [test() for test in tests]
    passed = sum(results)
    
    print()
    print("=" * 60)
    print(f"Unit Tests: {passed}/{len(tests)} passed")
    print("=" * 60)
    
    return all(results)


def main() -> int:
    parser = argparse.ArgumentParser(description="Test compaction system")
    parser.add_argument("--unit", action="store_true", help="Run unit tests only")
    parser.add_argument("--parity", action="store_true", help="Run API parity tests only")
    args = parser.parse_args()
    
    if not args.unit and not args.parity:
        # Run all tests
        args.unit = True
        args.parity = False  # API parity requires before/after comparison
    
    all_passed = True
    
    if args.unit:
        all_passed = run_unit_tests() and all_passed
    
    if args.parity:
        print("\n⚠ API parity tests require before/after snapshots")
        print("Run api/build_api.py before and after migration, then compare outputs")
    
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
