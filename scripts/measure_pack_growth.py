#!/usr/bin/env python3
"""Measure git pack growth, and simulate rewrite vs daily-shard writes.

  python3 scripts/measure_pack_growth.py --base <rev> --head HEAD --limit-mb 15
  python3 scripts/measure_pack_growth.py --since-hours 24 --limit-mb 15
  python3 scripts/measure_pack_growth.py --simulate

The check sums objectsize:disk for blobs reachable from head and not from
base. That is the packed size git stored for those objects.

Two budgets apply. --limit-mb (default 15) caps operating blobs: index,
README, charts, API files, sim outputs, and data/<TICKER>/<YEAR>.jsonl.
--ledger-day-mb (default 13) caps inbox, day shards, and chain headers
grouped by calendar day. A catch-up of several backfill days does not add
those days into the 15 MB cap. Exit 1 when either budget fails.
--open-issue files a GitHub issue when over the limit and gh is available.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=check,
    )


# One ~1,500 ticker inbox is about 4.35 MB, one seal is about 3.35 MB, and a
# second pass of the same inbox is about 4.2 MB because backfill stamps
# generated_at. 13 MB covers that day. Year-file rewrites stay on the 15 MB
# operating budget.
DEFAULT_OPERATING_LIMIT_MB = 15.0
DEFAULT_LEDGER_DAY_MB = 13.0

_INBOX_RE = re.compile(r"^data/(\d{4}-\d{2}-\d{2})(?:/|$)")
_SHARD_RE = re.compile(r"^data/days/(\d{4})/(\d{2})/(\d{2})(?:\.|/|$)")
_CHAIN_RE = re.compile(r"^chain/(\d{4})/(\d{2})/(\d{2})(?:\.json|/|$)")
_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


@dataclass(frozen=True)
class AddedBlob:
    oid: str
    disk: int
    path: str
    commit: str
    subject: str
    bucket: str
    day: str | None
    kind: str


def blob_disk_map(repo: Path, base: str | None, head: str) -> tuple[dict[str, int], int]:
    """Return ({oid: disk_bytes} for blobs, object_count) in base..head."""
    rev = f"{base}..{head}" if base else head
    proc = _git(repo, "rev-list", "--objects", rev)
    oids = [line.split()[0] for line in proc.stdout.splitlines() if line.strip()]
    if not oids:
        return {}, 0
    listed = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize:disk)"],
        input="\n".join(oids) + "\n",
        capture_output=True, text=True, check=True,
    )
    blobs: dict[str, int] = {}
    for line in listed.stdout.splitlines():
        name, typ, size = line.split()
        if typ == "blob":
            blobs[name] = int(size)
    return blobs, len(oids)


def blob_disk_bytes(repo: Path, base: str | None, head: str) -> tuple[int, int]:
    """Return (blob_disk_bytes, object_count) for objects in base..head."""
    blobs, count = blob_disk_map(repo, base, head)
    return sum(blobs.values()), count


def classify_path(path: str) -> tuple[str, str | None, str]:
    """Return (bucket, calendar day, kind) for one repo path.

    bucket is ``ledger`` or ``operating``. kind is ``inbox``, ``shard``,
    ``chain``, or ``operating``.
    """
    shard = _SHARD_RE.match(path)
    if shard:
        year, month, day = shard.groups()
        return "ledger", f"{year}-{month}-{day}", "shard"
    chain = _CHAIN_RE.match(path)
    if chain:
        year, month, day = chain.groups()
        return "ledger", f"{year}-{month}-{day}", "chain"
    inbox = _INBOX_RE.match(path)
    if inbox:
        return "ledger", inbox.group(1), "inbox"
    return "operating", None, "operating"


def operating_prefix(path: str) -> str:
    if not path:
        return "(no path)"
    parts = path.split("/")
    if parts[0] == "data" and len(parts) > 1:
        if parts[1] == "_index":
            return "data/_index"
        if len(parts) >= 3 and re.fullmatch(r"\d{4}\.jsonl", parts[2]):
            return "data/TICKER/YEAR.jsonl"
        return "data/" + parts[1]
    if len(parts) > 1 and parts[0] in ("docs", "api", "sim", "research"):
        return parts[0] + "/" + parts[1]
    return parts[0]


def _rev_list_paths(repo: Path, base: str | None, head: str) -> dict[str, str]:
    rev = f"{base}..{head}" if base else head
    proc = _git(repo, "rev-list", "--objects", rev)
    paths: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        oid, _, path = line.partition(" ")
        if path and oid not in paths:
            paths[oid] = path
    return paths


def _parse_raw_log(text: str) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """Parse `git log -m --raw` into (sha, subject, [(new_oid, path)])."""
    commits: list[tuple[str, str, list[tuple[str, str]]]] = []
    current: tuple[str, str, list[tuple[str, str]]] | None = None
    for line in text.splitlines():
        if not line:
            continue
        if line.startswith(":"):
            if current is None:
                continue
            meta, _, rest = line.partition("\t")
            parts = meta.split()
            if len(parts) < 5 or not rest:
                continue
            new_oid = parts[3]
            status = parts[4]
            if status.startswith(("R", "C")) and "\t" in rest:
                path = rest.split("\t", 1)[1]
            else:
                path = rest
            current[2].append((new_oid, path))
            continue
        sha, sep, subject = line.partition("\t")
        sha = sha.split(" ", 1)[0]
        if sep and _COMMIT_RE.fullmatch(sha):
            current = (sha, subject, [])
            commits.append(current)
    return commits


def _raw_log(repo: Path, base: str | None, head: str) -> str:
    rev = f"{base}..{head}" if base else head
    proc = _git(
        repo,
        "log",
        "--reverse",
        "-m",
        "--raw",
        "--no-abbrev",
        "--format=format:%H%x09%s",
        rev,
    )
    return proc.stdout


def attribute_blobs(repo: Path, base: str | None, head: str) -> tuple[list[AddedBlob], int]:
    """New blobs in base..head, each tagged with path, commit, and budget bucket.

    The disk-byte sum matches ``blob_disk_bytes``. A blob is counted once, on
    the oldest commit in the range that introduces it.
    """
    disk_map, object_count = blob_disk_map(repo, base, head)
    if not disk_map:
        return [], object_count
    fallback_paths = _rev_list_paths(repo, base, head)
    seen: set[str] = set()
    added: list[AddedBlob] = []
    for sha, subject, entries in _parse_raw_log(_raw_log(repo, base, head)):
        for oid, path in entries:
            if oid not in disk_map or oid in seen:
                continue
            seen.add(oid)
            bucket, day, kind = classify_path(path)
            added.append(AddedBlob(oid, disk_map[oid], path, sha, subject, bucket, day, kind))
    for oid, disk in disk_map.items():
        if oid in seen:
            continue
        path = fallback_paths.get(oid, "")
        bucket, day, kind = classify_path(path)
        added.append(AddedBlob(oid, disk, path, "", "", bucket, day, kind))
    return added, object_count


def ledger_by_day(blobs: list[AddedBlob]) -> dict[str, dict[str, int]]:
    """day -> inbox, shard, chain, and total disk bytes."""
    rows: dict[str, dict[str, int]] = {}
    for blob in blobs:
        if blob.bucket != "ledger" or not blob.day:
            continue
        row = rows.setdefault(blob.day, {"inbox": 0, "shard": 0, "chain": 0, "total": 0})
        if blob.kind in ("inbox", "shard", "chain"):
            row[blob.kind] += blob.disk
        row["total"] += blob.disk
    return rows


def operating_bytes(blobs: list[AddedBlob]) -> int:
    return sum(blob.disk for blob in blobs if blob.bucket == "operating")


def operating_by_prefix(blobs: list[AddedBlob]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for blob in blobs:
        if blob.bucket != "operating":
            continue
        key = operating_prefix(blob.path)
        totals[key] = totals.get(key, 0) + blob.disk
    return totals


def commit_bytes(blobs: list[AddedBlob]) -> list[tuple[str, str, int]]:
    totals: dict[str, list] = {}
    for blob in blobs:
        if not blob.commit:
            continue
        row = totals.setdefault(blob.commit, [blob.subject, 0])
        row[1] += blob.disk
    ranked = sorted(totals.items(), key=lambda item: item[1][1], reverse=True)
    return [(sha, subject, disk) for sha, (subject, disk) in ranked]


def budget_failures(
    blobs: list[AddedBlob],
    *,
    operating_limit: int,
    ledger_day_limit: int,
) -> list[str]:
    """Names of budgets that failed. Empty when the range fits."""
    reasons: list[str] = []
    if operating_bytes(blobs) > operating_limit:
        reasons.append("operating")
    for day, row in sorted(ledger_by_day(blobs).items()):
        if row["total"] > ledger_day_limit:
            reasons.append(f"ledger:{day}")
    return reasons


def format_growth(
    blobs: list[AddedBlob],
    *,
    object_count: int,
    base: str | None,
    head: str,
    operating_limit: int,
    ledger_day_limit: int,
) -> str:
    total = sum(blob.disk for blob in blobs)
    lines = [
        f"blob_disk_bytes={total}",
        f"blob_disk_mb={total / (1024 * 1024):.3f}",
        f"objects={object_count}",
        f"operating_bytes={operating_bytes(blobs)}",
        f"operating_mb={operating_bytes(blobs) / (1024 * 1024):.3f}",
        f"operating_limit_bytes={operating_limit}",
        f"ledger_day_limit_bytes={ledger_day_limit}",
        f"limit_bytes={operating_limit}",
    ]
    for day, row in sorted(ledger_by_day(blobs).items()):
        lines.append(
            f"ledger_day={day} inbox={row['inbox']} shard={row['shard']} "
            f"chain={row['chain']} total={row['total']}"
        )
    for prefix, disk in sorted(operating_by_prefix(blobs).items(), key=lambda item: -item[1]):
        lines.append(f"operating_prefix={prefix} bytes={disk}")
    for sha, subject, disk in commit_bytes(blobs):
        if disk <= 0:
            continue
        lines.append(f"commit={sha[:12]} bytes={disk} subject={subject}")
    lines.append(f"base={base or '(none)'}")
    lines.append(f"head={head}")
    return "\n".join(lines) + "\n"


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


def maybe_open_issue(blob_bytes: int, limit: int, report: str) -> None:
    title = "pack growth exceeded the daily budget"
    existing = subprocess.run(
        ["gh", "issue", "list", "--state", "open", "--search", title, "--json", "number", "--limit", "5"],
        capture_output=True, text=True, check=False,
    )
    mb = blob_bytes / (1024 * 1024)
    body = (
        f"Added blob pack size is {blob_bytes} bytes ({mb:.2f} MB). "
        f"The operating budget is {limit} bytes. "
        f"Ledger intake is budgeted per calendar day.\n\n"
        f"{report}\n"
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
    parser.add_argument("--limit-mb", type=float, default=DEFAULT_OPERATING_LIMIT_MB,
                        help="Operating blob budget in MB (index, charts, year files). Default 15.")
    parser.add_argument("--ledger-day-mb", type=float, default=DEFAULT_LEDGER_DAY_MB,
                        help="Per-calendar-day budget for inbox, shards, and chain headers. Default 13.")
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
    blobs, count = attribute_blobs(repo, base, head)
    limit = int(args.limit_mb * 1024 * 1024)
    day_limit = int(args.ledger_day_mb * 1024 * 1024)
    report = format_growth(
        blobs,
        object_count=count,
        base=base,
        head=head,
        operating_limit=limit,
        ledger_day_limit=day_limit,
    )
    print(report, end="")
    failures = budget_failures(blobs, operating_limit=limit, ledger_day_limit=day_limit)
    if failures:
        print("status=over")
        for reason in failures:
            print(f"over={reason}")
        if args.open_issue:
            maybe_open_issue(sum(blob.disk for blob in blobs), limit, report)
        return 1
    print("status=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
