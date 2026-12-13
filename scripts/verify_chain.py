#!/usr/bin/env python3
"""Recompute daily block headers and exit non-zero when they do not match.

  python3 scripts/verify_chain.py
  python3 scripts/verify_chain.py --root /path/to/repo
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from chain import verify_chain  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Recompute the daily ledger chain.")
    parser.add_argument("--root", type=Path, help="Repository root (default: this repo)")
    args = parser.parse_args()
    root = args.root or REPO_ROOT
    errors = verify_chain(root, root / "data")
    if errors:
        print(f"Chain check failed ({len(errors)}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("Chain OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
