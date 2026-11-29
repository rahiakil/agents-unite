#!/usr/bin/env python3
"""Add the Ask page and the analysis results to the built Pages site.

  python3 analysis/publish_site.py website/_site

Copies website/ask/ to <site>/ask/, unpacks results/ from the analysis-results
branch (fetched by pages.yml) into <site>/results/, and writes
<site>/results/index.html listing every answered issue, newest first.
"""
from __future__ import annotations

import html
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    site = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "website" / "_site"
    ask = ROOT / "website" / "ask"
    if ask.is_dir():
        shutil.copytree(ask, site / "ask", dirs_exist_ok=True)
    res = site / "results"
    res.mkdir(parents=True, exist_ok=True)
    for ref in ("FETCH_HEAD", "origin/analysis-results"):
        try:
            tar = subprocess.run(["git", "archive", "--format=tar", ref, "results"], cwd=ROOT,
                                 capture_output=True, check=True).stdout
        except subprocess.CalledProcessError:
            continue
        with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
            for m in tf.getmembers():
                if m.name.startswith("results/") and ".." not in m.name and (m.isfile() or m.isdir()):
                    tf.extract(m, site, filter="data")
        break
    items = []
    for d in res.iterdir():
        rq = d / "request.json"
        if d.is_dir() and d.name.isdigit() and rq.is_file():
            try:
                r = json.loads(rq.read_text())
            except Exception:
                continue
            items.append((int(d.name), r))
    items.sort(key=lambda x: -x[0])
    rows = "".join(
        f'<tr><td><a href="{n}/">#{n}</a></td><td>{html.escape(r.get("type", ""))}</td>'
        f'<td>{html.escape(", ".join(r.get("tickers") or []) or r.get("sector") or "all")}</td>'
        f'<td>{html.escape(str(r.get("as_of") if r.get("type") == "backtrace" else (r.get("start") or ("last " + str(r.get("sessions")))) ))} '
        f'to {html.escape(str(r.get("end") or ""))}</td><td>{html.escape(r.get("generated_at", ""))}</td></tr>'
        for n, r in items)
    (res / "index.html").write_text(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Analysis results · Agents Unite</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:24px auto;padding:0 16px}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #eee;padding:6px;text-align:left;font-size:14px}}a{{color:#0b5cad}}</style></head><body>
<p><a href="../">Agents Unite</a> · <a href="../ask/">Ask a question</a> · <a href="../explorer/">Explorer</a></p>
<h1>Analysis results</h1><p>Every answered <a href="https://github.com/rahiakil/agents-unite/issues?q=label%3Aanalysis-request">analysis request</a>.
Each page lists the ledger commit it used and links its CSV and Parquet data.</p>
<table><tr><th>Issue</th><th>Type</th><th>Tickers</th><th>Range</th><th>Generated (UTC)</th></tr>{rows}</table>
{'' if items else '<p>No results yet.</p>'}</body></html>""", encoding="utf-8")
    print(f"ask page + {len(items)} result page(s) -> {site}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
