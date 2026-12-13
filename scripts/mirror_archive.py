#!/usr/bin/env python3
"""Disabled-by-default mirror hook for a monthly Parquet archive.

Hugging Face and Zenodo stay off unless the operator sets
MIRROR_HUGGINGFACE=1 or MIRROR_ZENODO=1. This script never reads a token
and never opens a network connection. When a mirror is requested it prints
the operator commands and exits 0.

  python3 scripts/mirror_archive.py dist-archive/manifest.json
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _enabled(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def main() -> int:
    manifest_path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    label = ""
    parquet = ""
    if manifest_path and manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {}
        label = str(manifest.get("version") or manifest.get("month") or "")
        files = manifest.get("files") or {}
        for name in files:
            if str(name).endswith(".parquet") and "reports" in str(name):
                parquet = str(manifest_path.parent / name)
                break
    hf = _enabled("MIRROR_HUGGINGFACE")
    zenodo = _enabled("MIRROR_ZENODO")
    if not hf and not zenodo:
        print("Mirrors disabled. Set MIRROR_HUGGINGFACE=1 or MIRROR_ZENODO=1 to print upload commands.")
        print("No token is read and no upload is attempted.")
        return 0
    print("Mirror hook is on. This script does not upload and does not read tokens.")
    if hf:
        target = parquet or "<month-shards-reports.parquet>"
        dataset = os.environ.get("MIRROR_HUGGINGFACE_REPO", "<org>/<dataset>")
        print(f"Hugging Face: huggingface-cli upload {dataset} {target} --repo-type dataset")
        print(f"  Label hint: {label or '<YYYY-MM>'}")
    if zenodo:
        target = parquet or "<month-shards-reports.parquet>"
        print("Zenodo: create a deposition, then upload the Parquet with the Zenodo REST API.")
        print(f"  File: {target}")
        print("  Put the access token in the operator environment, not in this repository.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
