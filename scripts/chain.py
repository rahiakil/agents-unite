#!/usr/bin/env python3
"""Daily block headers for the sentiment ledger.

Each seal writes chain/YYYY/MM/DD.json. A later seal of the same calendar
day writes chain/YYYY/MM/DD/aNNNN.json and leaves the earlier header in
place. Headers form one hash chain ordered by the height field.

A header stores:

  day            calendar day the reports belong to
  prev           sha256 of the previous header file bytes, or null
  merkle_root    sha256-sorted-pairs-v1 over canonical report hashes
  count          reports covered by this header
  scores         mean, median, min, max of sentiment_score
  shards         repo-relative gzip paths this header commits to
  shard_sha256   sha256 of each of those files

The canonical report hash covers date, ticker, user, sentiment_score,
report_md, sources, sources_meta, frontmatter, inbox_path, and sources_raw
when that key is present. commit, pr_number, and compacted_at stay out of
the hash so a provenance field can differ without looking like a new report.

Merkle algorithm sha256-sorted-pairs-v1:
  1. Hash each report, then sort those hex digests.
  2. Pair neighbors. Hash the concatenation of the two hex strings (ASCII).
  3. An odd trailing digest is promoted unchanged.
  4. Repeat until one digest remains.
  5. Zero reports hash to sha256 of the empty byte string.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path
from typing import Iterable

from ledger_format import (
    REPO_ROOT,
    iter_shard_files,
    record_key,
    repo_relative,
    shard_paths_for_day,
    _read_jsonl_lines,
)

CHAIN_DIR = REPO_ROOT / "chain"
MERKLE_ALG = "sha256-sorted-pairs-v1"


def canonical_payload(rec: dict) -> dict:
    payload = {
        "date": rec.get("date") or "",
        "ticker": rec.get("ticker") or "",
        "user": rec.get("user") or "",
        "sentiment_score": rec.get("sentiment_score"),
        "report_md": rec.get("report_md") or "",
        "sources": rec.get("sources") or [],
        "sources_meta": rec.get("sources_meta") or {},
        "frontmatter": rec.get("frontmatter") or {},
        "inbox_path": rec.get("inbox_path") or "",
    }
    if "sources_raw" in rec:
        payload["sources_raw"] = rec.get("sources_raw")
    return payload


def canonical_report_hash(rec: dict) -> str:
    blob = json.dumps(canonical_payload(rec), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def merkle_root(hex_hashes: Iterable[str]) -> str:
    level = sorted(hex_hashes)
    if not level:
        return hashlib.sha256(b"").hexdigest()
    while len(level) > 1:
        nxt: list[str] = []
        for i in range(0, len(level), 2):
            if i + 1 < len(level):
                pair = (level[i] + level[i + 1]).encode("ascii")
                nxt.append(hashlib.sha256(pair).hexdigest())
            else:
                nxt.append(level[i])
        level = nxt
    return level[0]


def _round6(value: float) -> float:
    return round(float(value), 6)


def score_summary(records: list[dict]) -> dict:
    scores = []
    for rec in records:
        score = rec.get("sentiment_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            continue
        scores.append(float(score))
    if not scores:
        return {"n_scored": 0, "mean": None, "median": None, "min": None, "max": None}
    return {
        "n_scored": len(scores),
        "mean": _round6(sum(scores) / len(scores)),
        "median": _round6(statistics.median(scores)),
        "min": _round6(min(scores)),
        "max": _round6(max(scores)),
    }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump_json(obj: dict) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def chain_root(root: Path | None = None) -> Path:
    return (root or REPO_ROOT) / "chain"


def _load_obj(path: Path) -> dict | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return obj if isinstance(obj, dict) else None


def iter_header_files(chain_dir: Path) -> list[Path]:
    if not chain_dir.is_dir():
        return []
    return sorted(p for p in chain_dir.rglob("*.json") if p.is_file())


def day_blocks(chain_dir: Path) -> list[tuple[int, Path, dict]]:
    blocks: list[tuple[int, Path, dict]] = []
    for path in iter_header_files(chain_dir):
        if path.name == "checkpoint.json":
            continue
        obj = _load_obj(path)
        if not obj or obj.get("kind") != "day":
            continue
        try:
            height = int(obj["height"])
        except (KeyError, TypeError, ValueError):
            continue
        blocks.append((height, path, obj))
    blocks.sort(key=lambda item: (item[0], item[1].as_posix()))
    return blocks


def records_from_shards(paths: list[Path]) -> list[dict]:
    """Read shard files in order. The first copy of a key wins."""
    seen: set[tuple] = set()
    records: list[dict] = []
    for path in paths:
        if not path.is_file():
            continue
        for rec in _read_jsonl_lines(path):
            key = record_key(rec)
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)
    return records


def header_path_for(chain_dir: Path, day: str) -> Path:
    """Next header path for a day. Existing files stay where they are."""
    year, month, dd = day.split("-")
    primary = chain_dir / year / month / f"{dd}.json"
    if not primary.exists():
        return primary
    part_dir = chain_dir / year / month / dd
    n = 2
    while (part_dir / f"a{n:04d}.json").exists():
        n += 1
    return part_dir / f"a{n:04d}.json"


def build_day_header(
    *,
    day: str,
    height: int,
    prev: str | None,
    shard_rels: list[str],
    shard_hashes: dict[str, str],
    records: list[dict],
) -> dict:
    hashes = [canonical_report_hash(rec) for rec in records]
    return {
        "kind": "day",
        "day": day,
        "height": height,
        "prev": prev,
        "merkle_alg": MERKLE_ALG,
        "merkle_root": merkle_root(hashes),
        "count": len(records),
        "scores": score_summary(records),
        "shards": list(shard_rels),
        "shard_sha256": dict(shard_hashes),
    }


def write_header(path: Path, header: dict) -> None:
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_json(header), encoding="utf-8")


def seal_day(
    day: str,
    shard_paths: list[Path],
    *,
    repo: Path | None = None,
    data_dir: Path | None = None,
) -> Path | None:
    """Write one header that covers every shard currently stored for `day`.

    Returns the new header path, or None when a header already lists every
    shard. Does not rewrite an existing header.
    """
    root = repo or REPO_ROOT
    chain_dir = chain_root(root)
    data = data_dir or (root / "data")
    paths = shard_paths or shard_paths_for_day(day, data)
    if not paths:
        return None
    rels = [repo_relative(path, data) for path in paths]
    listed: set[str] = set()
    for _height, _path, obj in day_blocks(chain_dir):
        if obj.get("day") == day:
            listed.update(obj.get("shards") or [])
    if set(rels) <= listed:
        return None
    records = records_from_shards(paths)
    blocks = day_blocks(chain_dir)
    if blocks:
        _height, prev_path, prev_obj = blocks[-1]
        prev = sha256_file(prev_path)
        height = int(prev_obj["height"]) + 1
    else:
        prev = None
        height = 0
    hashes = {rel: sha256_file(path) for rel, path in zip(rels, paths)}
    header = build_day_header(
        day=day,
        height=height,
        prev=prev,
        shard_rels=rels,
        shard_hashes=hashes,
        records=records,
    )
    path = header_path_for(chain_dir, day)
    write_header(path, header)
    return path


def seal_unlisted(repo: Path | None = None, data_dir: Path | None = None) -> list[Path]:
    """Write headers for shard files that no day header lists yet."""
    root = repo or REPO_ROOT
    data = data_dir or (root / "data")
    chain_dir = chain_root(root)
    listed: set[str] = set()
    for _height, _path, obj in day_blocks(chain_dir):
        listed.update(obj.get("shards") or [])
    by_day: dict[str, list[Path]] = {}
    for path in iter_shard_files(data):
        rel = repo_relative(path, data)
        if rel in listed:
            continue
        # data/days/YYYY/MM/DD.jsonl.gz or data/days/YYYY/MM/DD/pNNNN.jsonl.gz
        parts = Path(rel).parts
        try:
            idx = parts.index("days")
            year, month = parts[idx + 1], parts[idx + 2]
            name = parts[idx + 3]
            dd = name[:2] if name.endswith(".jsonl.gz") else name
            day = f"{year}-{month}-{dd}"
        except (ValueError, IndexError):
            continue
        by_day.setdefault(day, []).append(path)
    written: list[Path] = []
    for day in sorted(by_day):
        # Cover the whole day so the new header's merkle includes earlier shards.
        path = seal_day(day, shard_paths_for_day(day, data), repo=root, data_dir=data)
        if path is not None:
            written.append(path)
    return written


def checkpoint_path(chain_dir: Path, month: str) -> Path:
    year, mm = month.split("-")
    return chain_dir / year / mm / "checkpoint.json"


def write_month_checkpoint(
    month: str,
    *,
    archive_tag: str,
    archive_name: str,
    archive_sha256: str,
    archive_bytes: int,
    shard_rels: list[str],
    shard_hashes: dict[str, str],
    count: int,
    repo: Path | None = None,
) -> Path | None:
    """Record a monthly archive hash. Returns None if that month is already sealed."""
    chain_dir = chain_root(repo)
    path = checkpoint_path(chain_dir, month)
    if path.exists():
        return None
    blocks = day_blocks(chain_dir)
    prev = sha256_file(blocks[-1][1]) if blocks else None
    header = {
        "kind": "checkpoint",
        "month": month,
        "prev": prev,
        "count": count,
        "shards": list(shard_rels),
        "shard_sha256": dict(shard_hashes),
        "archive": {
            "tag": archive_tag,
            "filename": archive_name,
            "sha256": archive_sha256,
            "bytes": archive_bytes,
        },
    }
    write_header(path, header)
    return path


def _scores_equal(stored: dict, fresh: dict) -> bool:
    for key in ("n_scored", "mean", "median", "min", "max"):
        if stored.get(key) != fresh.get(key):
            return False
    return True


def verify_chain(repo: Path | None = None, data_dir: Path | None = None) -> list[str]:
    """Recompute the chain. Returns a list of errors (empty means ok)."""
    root = repo or REPO_ROOT
    data = data_dir if data_dir is not None else root / "data"
    chain_dir = chain_root(root)
    errors: list[str] = []
    blocks = day_blocks(chain_dir)
    listed: set[str] = set()
    prev_hash: str | None = None
    expected_height = 0
    for height, path, obj in blocks:
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
        if height != expected_height:
            errors.append(f"{rel}: height {height} does not follow {expected_height - 1}")
        if obj.get("prev") != prev_hash:
            errors.append(f"{rel}: prev {obj.get('prev')} does not match {prev_hash}")
        if obj.get("merkle_alg") not in (None, MERKLE_ALG):
            errors.append(f"{rel}: merkle_alg {obj.get('merkle_alg')}")
        shard_rels = list(obj.get("shards") or [])
        shard_hashes = obj.get("shard_sha256") or {}
        paths: list[Path] = []
        for shard_rel in shard_rels:
            shard_path = root / shard_rel
            paths.append(shard_path)
            if not shard_path.is_file():
                errors.append(f"{rel}: missing shard {shard_rel}")
                continue
            digest = sha256_file(shard_path)
            if shard_hashes.get(shard_rel) != digest:
                errors.append(f"{rel}: sha256 mismatch for {shard_rel}")
        records = records_from_shards([p for p in paths if p.is_file()])
        fresh_root = merkle_root(canonical_report_hash(rec) for rec in records)
        if obj.get("merkle_root") != fresh_root:
            errors.append(f"{rel}: merkle root does not match the shard records")
        if obj.get("count") != len(records):
            errors.append(f"{rel}: count {obj.get('count')} != {len(records)}")
        stored_scores = obj.get("scores") or {}
        if not _scores_equal(stored_scores, score_summary(records)):
            errors.append(f"{rel}: scores do not match the shard records")
        listed.update(shard_rels)
        prev_hash = sha256_file(path)
        expected_height += 1

    if data.is_dir():
        for path in iter_shard_files(data):
            rel = repo_relative(path, data)
            if rel not in listed:
                errors.append(f"shard {rel} has no day header")

    for path in iter_header_files(chain_dir):
        if path.name != "checkpoint.json":
            continue
        obj = _load_obj(path)
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
        if not obj or obj.get("kind") != "checkpoint":
            errors.append(f"{rel}: not a checkpoint header")
            continue
        archive = obj.get("archive") or {}
        digest = str(archive.get("sha256") or "")
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            errors.append(f"{rel}: archive sha256 is missing")
        for shard_rel, expected in (obj.get("shard_sha256") or {}).items():
            shard_path = root / shard_rel
            if not shard_path.is_file():
                errors.append(f"{rel}: missing shard {shard_rel}")
                continue
            if sha256_file(shard_path) != expected:
                errors.append(f"{rel}: sha256 mismatch for {shard_rel}")
    return errors
