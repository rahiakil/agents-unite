#!/usr/bin/env python3
"""Measure git pack growth, and simulate rewrite vs daily-shard writes.

  python3 scripts/measure_pack_growth.py --base <rev> --head HEAD --limit-mb 15
  python3 scripts/measure_pack_growth.py --since-hours 24 --limit-mb 15
  python3 scripts/measure_pack_growth.py --simulate

The limit check sums objectsize:disk for blobs reachable from head and not
from base. That is the packed size git stored for those objects. Exit 1 when
the sum exceeds the limit. --open-issue files a GitHub issue when over the
limit and gh is available.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=check,
    )


def blob_disk_bytes(repo: Path, base: str | None, head: str) -> tuple[int, int]:
    """Return (blob_disk_bytes, object_count) for objects in base..head."""
    rev = f"{base}..{head}" if base else head
    proc = _git(repo, "rev-list", "--objects", rev)
    oids = [line.split()[0] for line in proc.stdout.splitlines() if line.strip()]
    if not oids:
        return 0, 0
    listed = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch-check=%(objecttype) %(objectsize:disk)"],
        input="\n".join(oids) + "\n",
        capture_output=True, text=True, check=True,
    )
    blobs = 0
    for line in listed.stdout.splitlines():
        typ, size = line.split()
        if typ == "blob":
            blobs += int(size)
    return blobs, len(oids)


def resolve_since(repo: Path, hours: int) -> str | None:
    proc = _git(repo, "rev-list", "-1", f"--before={hours} hours ago", "HEAD")
    sha = proc.stdout.strip()
    if not sha:
        return None
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    if sha == head:
        return None
    return sha


def pack_bytes(repo: Path) -> int:
    _git(repo, "gc", "--quiet")
    total = 0
    pack_dir = repo / ".git" / "objects" / "pack"
    if pack_dir.is_dir():
        for path in pack_dir.glob("*.pack"):
            total += path.stat().st_size
    return total


def _init_repo(repo: Path, *, deltas: bool) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "sim@example.com")
    _git(repo, "config", "user.name", "pack-sim")
    if not deltas:
        _git(repo, "config", "pack.window", "0")
        _git(repo, "config", "pack.depth", "0")
    (repo / "README.md").write_text("sim\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")


def _commit_all(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


def _gzip(raw: bytes) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as handle:
        handle.write(raw)
    return buf.getvalue()


def _day_payload(day: int, records: int, body: int) -> bytes:
    lines = []
    for i in range(records):
        text = f"Sentiment day {day} ticker {i}. " + ("detail " * body)
        rec = {
            "date": f"2026-12-{day:02d}",
            "ticker": f"T{i:04d}",
            "user": "sim",
            "sentiment_score": round(((i % 20) - 10) / 10, 1),
            "report_md": text,
            "sources": [{"type": "news", "url": f"https://example.com/{day}/{i}"}],
        }
        lines.append(json.dumps(rec, separators=(",", ":")))
    return ("\n".join(lines) + "\n").encode("utf-8")


def simulate_rewrite(root: Path, *, days: int, files: int, file_bytes: int, deltas: bool) -> list[dict]:
    repo = root / ("rewrite-delta" if deltas else "rewrite-nodelta")
    _init_repo(repo, deltas=deltas)
    data = repo / "data"
    chunk = (b'{"date":"2026-01-01","ticker":"T","user":"u","report_md":"x"}\n')
    for i in range(files):
        path = data / f"T{i:04d}" / "2026.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        repeats = max(1, file_bytes // len(chunk))
        path.write_bytes(chunk * repeats)
    _commit_all(repo, "base year files")
    base_pack = pack_bytes(repo)
    rows = []
    for day in range(1, days + 1):
        for i in range(files):
            path = data / f"T{i:04d}" / "2026.jsonl"
            with path.open("ab") as handle:
                line = json.dumps({
                    "date": f"2026-12-{day:02d}",
                    "ticker": f"T{i:04d}",
                    "user": "sim",
                    "report_md": f"added {day}",
                }, separators=(",", ":")) + "\n"
                handle.write(line.encode("utf-8"))
        _commit_all(repo, f"rewrite day {day}")
        size = pack_bytes(repo)
        rows.append({"day": day, "pack_bytes": size - base_pack, "pack_total": size})
        base_pack = size
    return rows


def simulate_shards(root: Path, *, days: int, records: int, body: int) -> list[dict]:
    repo = root / "shards"
    _init_repo(repo, deltas=True)
    base_pack = pack_bytes(repo)
    rows = []
    for day in range(1, days + 1):
        raw = _day_payload(day, records, body)
        gz = _gzip(raw)
        path = repo / "data" / "days" / "2026" / "12" / f"{day:02d}.jsonl.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gz)
        _commit_all(repo, f"shard day {day}")
        size = pack_bytes(repo)
        rows.append({
            "day": day,
            "raw_bytes": len(raw),
            "gzip_bytes": len(gz),
            "pack_bytes": size - base_pack,
            "pack_total": size,
        })
        base_pack = size
    return rows


def simulate_from_ledger(data_dir: Path, days: int = 3) -> list[dict]:
    """Commit one gzip per day built from the last line of each year file.

    The lines are real report records. Each day stamps a different date so the
    gzip bytes differ. Pack growth is measured after git gc.
    """
    lines: list[str] = []
    for path in sorted(data_dir.glob("*/2026.jsonl")):
        if not path.is_file():
            continue
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 30000))
            chunk = handle.read().decode("utf-8", "replace")
        parts = [part for part in chunk.splitlines() if part.strip().startswith("{")]
        if parts:
            lines.append(parts[-1])
    if not lines:
        raise SystemExit(f"No year files under {data_dir}")
    tmp = Path(tempfile.mkdtemp(prefix="pack-ledger-"))
    rows = []
    try:
        _init_repo(tmp, deltas=True)
        base_pack = pack_bytes(tmp)
        for offset, _day in enumerate(range(1, days + 1), start=1):
            stamped = []
            for line in lines:
                rec = json.loads(line)
                rec["date"] = f"2026-12-{offset:02d}"
                stamped.append(json.dumps(rec, separators=(",", ":")))
            raw = ("\n".join(stamped) + "\n").encode("utf-8")
            gz = _gzip(raw)
            path = tmp / "data" / "days" / "2026" / "12" / f"{offset:02d}.jsonl.gz"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gz)
            _commit_all(tmp, f"shard day {offset}")
            size = pack_bytes(tmp)
            rows.append({
                "day": offset,
                "records": len(lines),
                "raw_bytes": len(raw),
                "gzip_bytes": len(gz),
                "pack_bytes": size - base_pack,
            })
            base_pack = size
        return rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def simulate(days: int, files: int, file_bytes: int, records: int, body: int) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="pack-sim-"))
    try:
        return {
            "rewrite_no_delta": simulate_rewrite(
                tmp, days=days, files=files, file_bytes=file_bytes, deltas=False,
            ),
            "rewrite_with_delta": simulate_rewrite(
                tmp, days=days, files=files, file_bytes=file_bytes, deltas=True,
            ),
            "shards": simulate_shards(tmp, days=days, records=records, body=body),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _print_rows(title: str, rows: list[dict]) -> None:
    print(title)
    for row in rows:
        extra = ""
        if "gzip_bytes" in row:
            extra = f" raw={row['raw_bytes']} gzip={row['gzip_bytes']}"
        print(f"  day {row['day']}: pack_added={row['pack_bytes']}{extra}")


def maybe_open_issue(blob_bytes: int, limit: int) -> None:
    title = "pack growth exceeded the daily budget"
    existing = subprocess.run(
        ["gh", "issue", "list", "--state", "open", "--search", title, "--json", "number", "--limit", "5"],
        capture_output=True, text=True, check=False,
    )
    mb = blob_bytes / (1024 * 1024)
    body = (
        f"Added blob pack size is {blob_bytes} bytes ({mb:.2f} MB). "
        f"The daily budget is {limit} bytes.\n\n"
        "See docs/STORAGE.md.\n"
    )
    if existing.returncode == 0 and existing.stdout.strip() not in ("", "[]"):
        try:
            number = json.loads(existing.stdout)[0]["number"]
        except (json.JSONDecodeError, IndexError, KeyError):
            number = None
        if number:
            subprocess.run(
                ["gh", "issue", "comment", str(number), "--body", body],
                check=False,
            )
            print(f"Commented on issue #{number}")
            return
    subprocess.run(
        ["gh", "issue", "create", "--title", title, "--body", body],
        check=False,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure or simulate git pack growth.")
    parser.add_argument("--base", help="Exclusive start revision")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--since-hours", type=int, help="Compare HEAD to the commit before this many hours")
    parser.add_argument("--limit-mb", type=float, default=15.0)
    parser.add_argument("--open-issue", action="store_true")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--from-ledger", action="store_true",
                        help="Seal real year-file records into 3 daily gzips and measure pack growth")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--files", type=int, default=40)
    parser.add_argument("--file-bytes", type=int, default=200_000)
    parser.add_argument("--records", type=int, default=400)
    parser.add_argument("--body", type=int, default=80)
    args = parser.parse_args()

    if args.from_ledger:
        rows = simulate_from_ledger(args.repo / "data", days=args.days)
        _print_rows("Daily shards from real year-file records:", rows)
        worst = max(row["pack_bytes"] for row in rows)
        print(f"shard_max_pack_bytes={worst}")
        return 0 if worst < 10 * 1024 * 1024 else 1

    if args.simulate:
        result = simulate(args.days, args.files, args.file_bytes, args.records, args.body)
        _print_rows("Rewrite, delta window 0 (fresh compressed copy each day):", result["rewrite_no_delta"])
        _print_rows("Rewrite, normal delta compression:", result["rewrite_with_delta"])
        _print_rows("Daily shards (normal delta compression):", result["shards"])
        worst = max(row["pack_bytes"] for row in result["shards"])
        print(f"shard_max_pack_bytes={worst}")
        return 0 if worst < 10 * 1024 * 1024 else 1

    repo = args.repo
    base = args.base
    if args.since_hours is not None:
        base = resolve_since(repo, args.since_hours)
        if base is None:
            print(f"No commit older than {args.since_hours} hours. Added blob bytes: 0")
            return 0
    head = _git(repo, "rev-parse", args.head).stdout.strip()
    if base:
        base = _git(repo, "rev-parse", base).stdout.strip()
    blobs, count = blob_disk_bytes(repo, base, head)
    limit = int(args.limit_mb * 1024 * 1024)
    print(f"blob_disk_bytes={blobs}")
    print(f"blob_disk_mb={blobs / (1024 * 1024):.3f}")
    print(f"objects={count}")
    print(f"limit_bytes={limit}")
    print(f"base={base or '(none)'}")
    print(f"head={head}")
    if blobs > limit:
        print("status=over")
        if args.open_issue:
            maybe_open_issue(blobs, limit)
        return 1
    print("status=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
