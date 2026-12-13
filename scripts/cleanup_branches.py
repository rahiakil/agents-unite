#!/usr/bin/env python3
"""Delete stale bot/compact-* branches.

A branch is deleted only when it matches bot/compact-* and either:

  * it is fully merged (git ancestor of main, or a merged pull request)
    and it has no open pull request, or
  * its tip is older than 7 days and it has no open pull request.

Young unmerged branches stay, so a compaction PR that is still opening is
left alone. The default run prints the plan. Pass --apply to delete.

  python3 scripts/cleanup_branches.py
  python3 scripts/cleanup_branches.py --apply
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass

PREFIX = "bot/compact-"
MAX_AGE_DAYS = 7


@dataclass
class BranchInfo:
    name: str
    age_days: float
    merged: bool
    open_prs: int


def should_delete(branch: BranchInfo) -> bool:
    if not branch.name.startswith(PREFIX):
        return False
    if branch.open_prs > 0:
        return False
    if branch.merged:
        return True
    return branch.age_days > MAX_AGE_DAYS


def _run(args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, check=check)


def list_compact_branches() -> list[str]:
    proc = _run(["git", "ls-remote", "--heads", "origin", "refs/heads/bot/compact-*"])
    names = []
    for line in proc.stdout.splitlines():
        if "\t" not in line:
            continue
        _sha, ref = line.split("\t", 1)
        name = ref.removeprefix("refs/heads/")
        if name.startswith(PREFIX):
            names.append(name)
    return names


def _repo_slug() -> str:
    proc = _run(["gh", "repo", "view", "--json", "nameWithOwner"])
    return json.loads(proc.stdout)["nameWithOwner"]


def inspect(name: str, slug: str) -> BranchInfo:
    prs = json.loads(_run([
        "gh", "pr", "list", "--repo", slug, "--head", name, "--state", "all",
        "--json", "state,mergedAt", "--limit", "20",
    ]).stdout)
    open_prs = sum(1 for pr in prs if pr.get("state") == "OPEN")
    merged_pr = any(pr.get("state") == "MERGED" or pr.get("mergedAt") for pr in prs)
    sha = _run(["git", "ls-remote", "--heads", "origin", f"refs/heads/{name}"]).stdout.split()[0]
    commit = json.loads(_run([
        "gh", "api", f"repos/{slug}/commits/{sha}", "--jq",
        "{date: .commit.committer.date}",
    ]).stdout)
    # gh --jq already filtered; the API returns JSON. When --jq is used, gh
    # prints the raw jq result, which for an object is JSON.
    from datetime import datetime, timezone
    raw_date = commit["date"] if isinstance(commit, dict) else json.loads(commit)["date"]
    committed = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
    age_days = (datetime.now(timezone.utc) - committed).total_seconds() / 86400
    ancestor = _run(
        ["git", "merge-base", "--is-ancestor", sha, "origin/main"],
        check=False,
    ).returncode == 0
    return BranchInfo(name=name, age_days=age_days, merged=ancestor or merged_pr, open_prs=open_prs)


def delete_branch(name: str) -> None:
    _run(["git", "push", "origin", "--delete", name])


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete merged or stale bot/compact-* branches.")
    parser.add_argument("--apply", action="store_true", help="Delete the branches. Default is a dry run.")
    args = parser.parse_args()
    try:
        names = list_compact_branches()
        slug = _repo_slug()
    except (subprocess.CalledProcessError, json.JSONDecodeError, OSError) as exc:
        print(f"Could not list branches: {exc}", file=sys.stderr)
        return 1
    planned: list[BranchInfo] = []
    for name in names:
        try:
            info = inspect(name, slug)
        except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError, IndexError) as exc:
            print(f"Skipping {name}: could not read PR state ({exc})", file=sys.stderr)
            continue
        if should_delete(info):
            planned.append(info)
            why = "merged" if info.merged else f"age {info.age_days:.1f} days"
            print(f"delete {name} ({why}, open PRs {info.open_prs})")
        else:
            print(f"keep   {name} (age {info.age_days:.1f} days, merged={info.merged}, open PRs {info.open_prs})")
    if not args.apply:
        print(f"Dry run. {len(planned)} branch(es) would be deleted.")
        return 0
    for info in planned:
        delete_branch(info.name)
        print(f"deleted {info.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
