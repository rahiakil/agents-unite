#!/usr/bin/env python3
"""CI guard: contributor branches may only touch one data/DATE/TICKER/ folder."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

REPORT_BRANCH_RE = re.compile(
    r"^report/(\d{4}-\d{2}-\d{2})-(.+)-([a-f0-9]{8})$",
    re.IGNORECASE,
)
# Batch lane: one contributor, one session date, many ticker folders.
# Used by scheduled multi-ticker collectors (see CONTRIBUTING.md "Batch runs").
BATCH_BRANCH_RE = re.compile(
    r"^batch/(\d{4}-\d{2}-\d{2})-([a-f0-9]{8})$",
    re.IGNORECASE,
)
WEEKLY_BRANCH_RE = re.compile(
    r"^weekly/(patterns|findings)/(\d{4}-\d{2}-\d{2})-([a-f0-9]{8})$",
    re.IGNORECASE,
)

PROTECTED_PREFIXES = (
    "scripts/",
    "agents/",
    "docs/",
    "raw/",
    "wiki/",
    "tickers/",
    "schemas/",
    ".github/",
    "config/",
)

PROTECTED_FILES = {
    "WIKI.md",
    "CLAUDE.md",
    "AGENTS.md",
    "Makefile",
    "requirements.txt",
    ".gitignore",
}

ALLOWED_BASENAMES = {
    "report.md",
    "sources.json",
    "consensus.md",
}

ALLOWED_BASENAME_RES = (
    re.compile(r"^report\.[a-zA-Z0-9_-]+\.md$"),
    re.compile(r"^sources\.[a-zA-Z0-9_-]+\.json$"),
    re.compile(r"^verification\.[a-zA-Z0-9_-]+\.md$"),
    re.compile(r"^patterns\.[a-zA-Z0-9_-]+\.md$"),
    re.compile(r"^findings\.[a-zA-Z0-9_-]+\.md$"),
)

REQUIRED_WORKFLOW_CHECKS = {
    ".github/workflows/contributor-guard.yml": (
        "validate_contributor_scope.py",
        "validate_report.py",
        "--block-simulated",
    ),
    ".github/workflows/validate-report.yml": (
        "validate_report.py",
    ),
    ".github/workflows/verify-chain.yml": (
        "verify_chain.py",
    ),
    ".github/workflows/pack-size.yml": (
        "measure_pack_growth.py",
    ),
    ".github/workflows/archive-month.yml": (
        "archive_month.py",
    ),
    ".github/workflows/cleanup-branches.yml": (
        "cleanup_branches.py",
    ),
}

# Closed set of maintenance branches that may dispatch Contributor Guard.
# readme-refresh and compact-* were the original allowlist. daily-chart and
# accuracy-scorecard follow the same rule: a fixed bot branch (or the
# compact run-id prefix) plus the paths that bot's PR is allowed to touch.
# Bash case globs: * matches slashes, same as the guard's case statement.
MAINTENANCE_BOT_SCOPES = {
    "bot/readme-refresh": ("README.md", "data/_index/*"),
    "bot/daily-chart": ("docs/charts/*",),
    "bot/accuracy-scorecard": ("api/v1/accuracy.json", "api/v1/accuracy.html"),
    "bot/compact-*": ("data/*", "chain/*"),
}


def parse_weekly_branch(branch: str) -> tuple[str, str, str] | None:
    """Parse weekly/patterns|findings/DATE-HASH8 → (role, date, hash8)."""
    branch = branch.removeprefix("refs/heads/")
    match = WEEKLY_BRANCH_RE.match(branch)
    if not match:
        return None
    role, date, user_hash = match.group(1).lower(), match.group(2), match.group(3).lower()
    return role, date, user_hash


def parse_batch_branch(branch: str) -> tuple[str, str] | None:
    """Parse batch/DATE-HASH8 -> (date, hash8)."""
    branch = branch.removeprefix("refs/heads/")
    match = BATCH_BRANCH_RE.match(branch)
    if not match:
        return None
    return match.group(1), match.group(2).lower()


def tickers_match(path_ticker: str, branch_ticker: str) -> bool:
    """Branch names replace '.' with '-' (BRK.B -> BRK-B). Compare after that map."""
    return path_ticker.upper().replace(".", "-") == branch_ticker.upper().replace(".", "-")


def path_matches_report_assignment(path: str, date: str, branch_ticker: str) -> bool:
    parts = Path(path).parts
    if len(parts) != 4 or parts[0] != "data":
        return False
    if parts[1].startswith("_") or parts[1] != date:
        return False
    return tickers_match(parts[2], branch_ticker)


def validate_batch_scope(
    branch: str,
    changed_files: list[str],
    *,
    require_report: bool = True,
    root: Path | None = None,
    block_simulated: bool = False,
) -> list[str]:
    """Batch branches may add report/sources files under data/DATE/<any ticker>/ only.

    Same protections as report/ branches: no protected paths, allowed file
    names only, and every report's github_username must hash to the branch
    hash. Files must be slugged (report.<slug>.md) so a batch never claims the
    bare report.md of a single-ticker contributor.
    """
    parsed = parse_batch_branch(branch)
    if not parsed:
        return [f"branch must match batch/DATE-HASH8, got: {branch!r}"]
    date, branch_hash = parsed
    root = root or REPO_ROOT
    errors: list[str] = []
    allowed_prefix = f"data/{date}/"
    report_files = [f for f in changed_files if is_report_data_file(f)]
    if require_report and not report_files:
        errors.append(f"no report file in commit under {allowed_prefix}")
    for path in changed_files:
        if path.startswith(".github/workflows/"):
            errors.append(f"blocked: CI workflows are immutable for contributors ({path})")
            continue
        if path in PROTECTED_FILES:
            errors.append(f"blocked: protected file ({path})")
            continue
        if any(path.startswith(prefix) for prefix in PROTECTED_PREFIXES):
            errors.append(f"blocked: protected path ({path})")
            continue
        if not path.startswith(allowed_prefix):
            errors.append(f"out of scope: {path} (only {allowed_prefix}<TICKER>/* allowed for this branch)")
            continue
        if not is_allowed_data_file(path):
            errors.append(f"disallowed file type in report folder: {path}")
            continue
        name = Path(path).name
        if name in ("report.md", "sources.json"):
            errors.append(f"{path}: batch files must be slugged (report.<slug>.md / sources.<slug>.json)")
    for report_path in report_files:
        gh_user = read_github_username_from_report(root / report_path)
        if not gh_user:
            errors.append(f"{report_path}: missing github_username in frontmatter")
            continue
        if user_hash8(gh_user) != branch_hash:
            errors.append(
                f"{report_path}: branch hash {branch_hash} does not match "
                f"github_username {gh_user!r} (expected {user_hash8(gh_user)})"
            )
        if block_simulated:
            text = (root / report_path).read_text(encoding="utf-8") if (root / report_path).is_file() else ""
            errors.extend(simulated_partition_errors(gh_user, text))
    return errors


def parse_report_branch(branch: str) -> tuple[str, str, str] | None:
    """Parse report/DATE-TICKER-HASH8 → (date, ticker, hash8)."""
    branch = branch.removeprefix("refs/heads/")
    match = REPORT_BRANCH_RE.match(branch)
    if not match:
        return None
    date, ticker, user_hash = match.group(1), match.group(2), match.group(3).lower()
    return date, ticker.upper(), user_hash


def expected_data_dir(date: str, ticker: str) -> str:
    return f"data/{date}/{ticker}"


def is_allowed_data_file(path: str) -> bool:
    """Only allowed artifact files in data/DATE/TICKER/."""
    parts = Path(path).parts
    if len(parts) != 4 or parts[0] != "data":
        return False
    if parts[1].startswith("_"):
        return False
    name = parts[3]
    if name in ALLOWED_BASENAMES:
        return True
    return any(r.match(name) for r in ALLOWED_BASENAME_RES)


def is_weekly_data_file(path: str) -> bool:
    parts = Path(path).parts
    if len(parts) != 4 or parts[0] != "data":
        return False
    if parts[1] == "_patterns":
        return bool(re.match(r"^patterns\.[a-zA-Z0-9_-]+\.md$", parts[3]))
    if parts[1] == "_findings":
        return bool(re.match(r"^findings\.[a-zA-Z0-9_-]+\.md$", parts[3]))
    return False


def is_report_data_file(path: str) -> bool:
    name = Path(path).name
    if name in ("report.md", "consensus.md"):
        return True
    if name.startswith("report.") and name.endswith(".md"):
        return True
    if name.startswith("verification.") and name.endswith(".md"):
        return True
    if name.startswith("patterns.") and name.endswith(".md"):
        return True
    if name.startswith("findings.") and name.endswith(".md"):
        return True
    return False


def git_diff_names(base: str, head: str) -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=ACDMR", base, head],
        capture_output=True,
        text=True,
        check=True,
        cwd=REPO_ROOT,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def read_github_username_from_report(path: Path) -> str | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    for line in parts[1].splitlines():
        if line.strip().lower().startswith("github_username:"):
            return line.split(":", 1)[1].strip()
    return None


def user_hash8(username: str) -> str:
    return hashlib.sha256(username.lower().encode("utf-8")).hexdigest()[:8]


def simulated_partition_errors(username: str | None, report_text: str | None = None) -> list[str]:
    """Reserve the sim- prefix and simulated flag for the study ledger.

    Real contributor branches target main. Simulated personas archive on
    sim-data and must not merge as if they were human reports.
    """
    errors: list[str] = []
    if username and username.lower().startswith("sim-"):
        errors.append(
            f"simulated identity {username!r} cannot land on the main ledger"
        )
    if report_text:
        for line in report_text.splitlines():
            if line.lower().startswith("simulated:"):
                value = line.split(":", 1)[1].strip().strip("'\"").lower()
                if value in {"true", "yes", "1"}:
                    errors.append("simulated reports cannot land on the main ledger")
                break
    return errors


def validate_scope(
    branch: str,
    changed_files: list[str],
    *,
    require_report: bool = True,
    root: Path | None = None,
    block_simulated: bool = False,
) -> list[str]:
    """Validate a contributor diff.

    `root` is the tree the report files live in. CI uses the repo root.
    Tests and the simulation pass a scratch tree so they do not write into data/.
    """
    errors: list[str] = []
    root = root or REPO_ROOT
    branch = branch.removeprefix("refs/heads/")
    if branch.startswith("batch/"):
        return validate_batch_scope(
            branch,
            changed_files,
            require_report=require_report,
            root=root,
            block_simulated=block_simulated,
        )
    weekly = parse_weekly_branch(branch)
    if weekly:
        role, date, branch_hash = weekly
        allowed_prefix = f"data/_{role}s/{date}/"
        report_files_in_diff = [f for f in changed_files if is_report_data_file(f)]
        if require_report and not report_files_in_diff:
            errors.append(
                f"no weekly artifact in commit — add {role}.*.md under {allowed_prefix}"
            )
        for path in changed_files:
            if path.startswith(".github/workflows/"):
                errors.append(f"blocked: CI workflows are immutable for contributors ({path})")
                continue
            if path in PROTECTED_FILES:
                errors.append(f"blocked: protected file ({path})")
                continue
            for prefix in PROTECTED_PREFIXES:
                if path.startswith(prefix):
                    errors.append(f"blocked: protected path ({path})")
                    break
            else:
                if not path.startswith(allowed_prefix):
                    errors.append(f"out of scope: {path} — only {allowed_prefix}* allowed")
                    continue
                if not is_weekly_data_file(path):
                    errors.append(f"disallowed file type: {path}")
        for report_path in report_files_in_diff:
            full = root / report_path
            gh_user = read_github_username_from_report(full)
            if gh_user and user_hash8(gh_user) != branch_hash:
                errors.append(
                    f"{report_path}: branch hash {branch_hash} != github_username {gh_user!r}"
                )
            if block_simulated and gh_user:
                text = full.read_text(encoding="utf-8") if full.is_file() else ""
                errors.extend(simulated_partition_errors(gh_user, text))
        return errors

    parsed = parse_report_branch(branch)
    if not parsed:
        return [f"branch must match report/DATE-TICKER-HASH8, got: {branch!r}"]

    date, ticker, branch_hash = parsed
    allowed_prefix = expected_data_dir(date, ticker) + "/"

    report_files_in_diff = [f for f in changed_files if is_report_data_file(f)]

    if require_report and not report_files_in_diff:
        errors.append(
            "no report file in commit: must add report.md or report.<user>.md "
            f"under {allowed_prefix}"
        )

    for path in changed_files:
        if path.startswith(".github/workflows/"):
            errors.append(f"blocked: CI workflows are immutable for contributors ({path})")
            continue
        if path in PROTECTED_FILES:
            errors.append(f"blocked: protected file ({path})")
            continue
        for prefix in PROTECTED_PREFIXES:
            if path.startswith(prefix):
                errors.append(f"blocked: protected path ({path})")
                break
        else:
            if not path_matches_report_assignment(path, date, ticker):
                errors.append(
                    f"out of scope: {path} (only {allowed_prefix}* allowed for this branch)"
                )
                continue
            if not is_allowed_data_file(path):
                errors.append(f"disallowed file type in report folder: {path}")

    for report_path in report_files_in_diff:
        full = root / report_path
        gh_user = read_github_username_from_report(full)
        if not gh_user:
            errors.append(f"{report_path}: missing github_username in frontmatter")
            continue
        expected = user_hash8(gh_user)
        if expected != branch_hash:
            errors.append(
                f"{report_path}: branch hash {branch_hash} does not match "
                f"github_username {gh_user!r} (expected {expected})"
            )

        parts = Path(report_path).parts
        if len(parts) >= 3:
            if parts[1] != date:
                errors.append(f"{report_path}: date {parts[1]} != branch date {date}")
            if not tickers_match(parts[2], ticker):
                errors.append(f"{report_path}: ticker {parts[2]} != branch ticker {ticker}")
        if block_simulated:
            text = full.read_text(encoding="utf-8") if full.is_file() else ""
            errors.extend(simulated_partition_errors(gh_user, text))

    return errors


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _mapping_under(lines: list[str], header_index: int) -> dict[str, str]:
    """Parse a YAML mapping that is the child of the header line."""
    indent = _indent_of(lines[header_index])
    mapping: dict[str, str] = {}
    for line in lines[header_index + 1 :]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if _indent_of(line) <= indent:
            break
        body = line.split("#", 1)[0].strip()
        match = re.match(r"([A-Za-z0-9-]+)\s*:\s*(\S+)\s*$", body)
        if match:
            mapping[match.group(1)] = match.group(2)
    return mapping


def _effective_permissions(text: str, at_line: int) -> dict[str, str] | None:
    """Permissions that apply to a step line.

    A job-level permissions block replaces the workflow block for that job.
    """
    lines = text.splitlines()
    jobs_at = None
    for index in range(at_line, -1, -1):
        if lines[index].strip() == "jobs:" and _indent_of(lines[index]) == 0:
            jobs_at = index
            break
    if jobs_at is not None:
        job_header = None
        for index in range(jobs_at + 1, at_line + 1):
            line = lines[index]
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if _indent_of(line) == 2 and re.match(r"[A-Za-z0-9_-]+:\s*$", line.strip()):
                job_header = index
        if job_header is not None:
            for index in range(job_header + 1, at_line + 1):
                if lines[index].strip() == "steps:" and _indent_of(lines[index]) == 4:
                    break
                if lines[index].strip() == "permissions:" and _indent_of(lines[index]) == 4:
                    return _mapping_under(lines, index)
    workflow_perms = None
    limit = jobs_at if jobs_at is not None else at_line
    for index in range(limit):
        if lines[index].strip() == "permissions:" and _indent_of(lines[index]) == 0:
            workflow_perms = _mapping_under(lines, index)
    return workflow_perms


def _line_needs_actions_write(line: str) -> bool:
    """Approve and workflow_dispatch both 403 without actions: write."""
    if line.lstrip().startswith("#"):
        return False
    if "gh workflow run" in line:
        return True
    return "/approve" in line and "actions/runs/" in line


def approve_permission_errors(workflows: dict[str, str]) -> list[str]:
    """Workflows that approve runs or dispatch workflows must set actions: write."""
    errors: list[str] = []
    for name in sorted(workflows):
        text = workflows[name]
        for index, line in enumerate(text.splitlines()):
            if not _line_needs_actions_write(line):
                continue
            perms = _effective_permissions(text, index)
            if perms and perms.get("actions") == "write":
                continue
            errors.append(
                f"{name}: approves or dispatches workflow runs but the job "
                "permissions omit actions: write"
            )
            break
    return errors


def _step_script(workflow: str, step_name_prefix: str) -> str:
    """Return the run script of the first step whose name starts with prefix."""
    lines = workflow.splitlines()
    start = None
    for index, line in enumerate(lines):
        match = re.match(r"\s*- name:\s+(.*)$", line)
        if match and match.group(1).startswith(step_name_prefix):
            start = index
            break
    if start is None:
        return ""
    script: list[str] = []
    in_run = False
    run_indent = 0
    for line in lines[start + 1 :]:
        if not in_run and re.match(r"\s*- name:", line):
            break
        if not in_run:
            match = re.match(r"(\s+)run:\s*\|\s*$", line)
            if match:
                in_run = True
                run_indent = len(match.group(1))
            continue
        if line.strip() and _indent_of(line) <= run_indent:
            break
        script.append(line)
    return "\n".join(script)


def _file_globs_in_script(script: str) -> list[tuple[str, ...]]:
    """Allow-globs from each `case "$f"` block. The `*)` arm is the reject arm."""
    found: list[tuple[str, ...]] = []
    lines = script.splitlines()
    index = 0
    while index < len(lines):
        if 'case "$f" in' not in lines[index]:
            index += 1
            continue
        index += 1
        globs: list[str] = []
        while index < len(lines) and lines[index].strip() != "esac":
            match = re.match(r"^\s+(.+?)\)\s*;;\s*$", lines[index])
            if match and not match.group(1).startswith("*"):
                globs.extend(part.strip() for part in match.group(1).split("|") if part.strip())
            index += 1
        found.append(tuple(globs))
        index += 1
    return found


def _branch_case_arms(script: str) -> tuple[dict[str, str], str]:
    """Split the dispatch `case` on the branch. Returns arms and the script after esac."""
    lines = script.splitlines()
    start = None
    case_indent = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("case ") and "branch" in stripped and stripped.endswith(" in"):
            start = index
            case_indent = _indent_of(line)
            break
    if start is None:
        return {}, script
    arms: dict[str, str] = {}
    current_name: str | None = None
    current_lines: list[str] = []
    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if not line.strip():
            if current_name is not None:
                current_lines.append(line)
            continue
        indent = _indent_of(line)
        stripped = line.strip()
        if indent == case_indent and stripped == "esac":
            if current_name is not None:
                arms[current_name] = "\n".join(current_lines)
            end = index + 1
            break
        if indent == case_indent + 2 and ")" in stripped:
            name = stripped.split(")", 1)[0]
            if name.startswith("bot/") or name == "*":
                if current_name is not None:
                    arms[current_name] = "\n".join(current_lines)
                rest = stripped.split(")", 1)[1].strip()
                current_name = name
                current_lines = [rest] if rest else []
                continue
        if current_name is not None:
            current_lines.append(line)
    return arms, "\n".join(lines[end:])


def maintenance_dispatch_scopes(guard_text: str) -> dict[str, tuple[str, ...]]:
    """Branch pattern to file globs parsed from the Contributor Guard dispatch step.

    bot/readme-refresh falls through to the file check under the case.
    bot/compact-* exits early; its file check lives on the compaction step.
    """
    script = _step_script(guard_text, "Restrict maintenance dispatch")
    arms, after = _branch_case_arms(script)
    post = _file_globs_in_script(after)
    post_globs = post[0] if post else ()
    compact_globs_list = _file_globs_in_script(
        _step_script(guard_text, "Allow bot compaction PRs")
    )
    compact_globs = compact_globs_list[0] if compact_globs_list else ()
    scopes: dict[str, tuple[str, ...]] = {}
    for name, body in arms.items():
        if not name.startswith("bot/"):
            continue
        globs = _file_globs_in_script(body)
        if globs:
            scopes[name] = globs[0]
        elif body.strip() in {"", ";;"}:
            scopes[name] = post_globs
        elif name.endswith("*") and "exit 0" in body:
            scopes[name] = compact_globs
        else:
            scopes[name] = ()
    return scopes


def _bash_case_match(pattern: str, value: str) -> bool:
    regex = re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".")
    return re.fullmatch(regex, value) is not None


def _glob_prefix(pattern: str) -> str:
    for suffix in ("/**", "/*"):
        if pattern.endswith(suffix):
            return pattern[: -len(suffix)]
    return pattern.rstrip("/")


def add_path_covered(add_path: str, patterns: tuple[str, ...]) -> bool:
    """True when an add-paths entry stays inside the guard's bash case globs."""
    add_path = add_path.strip()
    if not add_path:
        return False
    is_tree = add_path.endswith("/") or "*" in add_path
    if not is_tree:
        return any(_bash_case_match(pattern, add_path) for pattern in patterns)
    prefix = _glob_prefix(add_path)
    for pattern in patterns:
        if "*" not in pattern and not pattern.endswith("/"):
            continue
        pattern_prefix = _glob_prefix(pattern)
        if prefix == pattern_prefix or prefix.startswith(pattern_prefix + "/"):
            return True
    return False


def _allowlist_hit(branch: str, pattern: str) -> bool:
    if pattern.endswith("*"):
        prefix = pattern[:-1]
        return branch.startswith(prefix) and len(branch) > len(prefix)
    return branch == pattern


def _pr_branch_paths(workflow: str) -> list[tuple[str, tuple[str, ...]]]:
    """(branch, add-paths) from create-pull-request steps that target bot/*."""
    lines = workflow.splitlines()
    found: list[tuple[str, tuple[str, ...]]] = []
    for index, line in enumerate(lines):
        match = re.match(r"\s+branch:\s*(\S.*?)\s*$", line)
        if not match or not match.group(1).startswith("bot/"):
            continue
        branch = match.group(1)
        paths: list[str] = []
        for follow_index, follow in enumerate(lines[index + 1 : index + 20], start=index + 1):
            if re.match(r"\s+add-paths:\s*\|\s*$", follow):
                base = _indent_of(follow)
                for path_line in lines[follow_index + 1 :]:
                    if not path_line.strip():
                        continue
                    if _indent_of(path_line) <= base:
                        break
                    paths.append(path_line.strip())
                break
            if re.match(r"\s+- name:", follow) or re.match(r"\s+branch:", follow):
                break
        found.append((branch, tuple(paths)))
    return found


def _guard_dispatch_refs(workflow: str) -> list[str]:
    """Branch refs passed to `gh workflow run contributor-guard.yml`."""
    refs: list[str] = []
    ref_re = re.compile(r'--ref\s+("([^"]+)"|\'([^\']+)\'|(\$\w+)|(\S+))')
    for line in workflow.splitlines():
        if line.lstrip().startswith("#") or "gh workflow run contributor-guard.yml" not in line:
            continue
        match = ref_re.search(line)
        if not match:
            refs.append("")
            continue
        token = next(group for group in match.groups()[1:] if group is not None)
        if token.startswith("$") and not token.startswith("${{"):
            var = token[1:]
            assigns = re.findall(rf"(?m)^[ \t]*{re.escape(var)}:[ \t]*(\S.*?)\s*$", workflow)
            unique = list(dict.fromkeys(assigns))
            refs.append(unique[0] if len(unique) == 1 else token)
        else:
            refs.append(token)
    return refs


def maintenance_dispatch_errors(workflows: dict[str, str]) -> list[str]:
    """Allowlist, file globs, and bot PR paths must stay the closed maintenance set."""
    errors: list[str] = []
    guard = workflows.get("contributor-guard.yml", "")
    if not guard:
        return ["contributor-guard.yml: missing, cannot check the dispatch allowlist"]
    script = _step_script(guard, "Restrict maintenance dispatch")
    arms, _after = _branch_case_arms(script)
    default_arm = arms.get("*", "")
    if "exit 1" not in default_arm:
        errors.append(
            "contributor-guard.yml: maintenance dispatch must reject branches outside the allowlist"
        )
    scopes = maintenance_dispatch_scopes(guard)
    if scopes != MAINTENANCE_BOT_SCOPES:
        errors.append(
            "contributor-guard.yml: dispatch allowlist is "
            f"{scopes!r}, expected {MAINTENANCE_BOT_SCOPES!r}"
        )
    dispatched: dict[str, list[str]] = {pattern: [] for pattern in MAINTENANCE_BOT_SCOPES}
    for name in sorted(workflows):
        for ref in _guard_dispatch_refs(workflows[name]):
            matched = [pattern for pattern in MAINTENANCE_BOT_SCOPES if _allowlist_hit(ref, pattern)]
            if len(matched) != 1:
                errors.append(
                    f"{name}: dispatches Contributor Guard on {ref!r}, "
                    "which is outside the maintenance bot allowlist"
                )
                continue
            dispatched[matched[0]].append(ref)
        for branch, paths in _pr_branch_paths(workflows[name]):
            matched = [pattern for pattern in MAINTENANCE_BOT_SCOPES if _allowlist_hit(branch, pattern)]
            if len(matched) != 1:
                continue
            pattern = matched[0]
            expected = MAINTENANCE_BOT_SCOPES[pattern]
            for path in paths:
                if not add_path_covered(path, expected):
                    errors.append(
                        f"{name}: {branch} add-path {path!r} is outside the "
                        f"Contributor Guard globs {expected}"
                    )
    for pattern, refs in dispatched.items():
        if not refs:
            errors.append(
                f"allowlisted branch {pattern} is not dispatched by any workflow"
            )
    return errors


def load_workflow_texts() -> dict[str, str]:
    root = REPO_ROOT / ".github" / "workflows"
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(root.glob("*.yml"))
    }


def bot_auto_merge_errors(workflows: dict[str, str] | None = None) -> list[str]:
    """Lint bot PR workflows that approve held runs and dispatch the guard."""
    texts = load_workflow_texts() if workflows is None else workflows
    return approve_permission_errors(texts) + maintenance_dispatch_errors(texts)


def verify_workflows() -> list[str]:
    """Ensure required CI workflows exist and still call guard scripts."""
    errors: list[str] = []
    for rel_path, needles in REQUIRED_WORKFLOW_CHECKS.items():
        path = REPO_ROOT / rel_path
        if not path.is_file():
            errors.append(f"missing required workflow: {rel_path}")
            continue
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in text:
                errors.append(f"{rel_path}: missing required check {needle!r}")
    errors.extend(bot_auto_merge_errors())
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate contributor branch scope for CI.")
    parser.add_argument("--branch", help="Branch name (e.g. report/2026-06-06-GE-5cd8be5d)")
    parser.add_argument("--base", help="Git base SHA for diff")
    parser.add_argument("--head", help="Git head SHA for diff")
    parser.add_argument(
        "--files",
        nargs="*",
        help="Changed file paths (instead of git diff)",
    )
    parser.add_argument(
        "--verify-workflows",
        action="store_true",
        help="Verify CI workflow integrity on main (cloud-side trust anchor)",
    )
    parser.add_argument(
        "--skip-report-required",
        action="store_true",
        help="Do not require a report file in diff (maintainer use)",
    )
    parser.add_argument(
        "--block-simulated",
        action="store_true",
        help="Reject sim- usernames and simulated: true on branches that target main",
    )
    args = parser.parse_args()

    if args.verify_workflows:
        errors = verify_workflows()
        if errors:
            print("Workflow integrity check failed:", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        print("Workflow integrity OK.")
        return 0

    branch = args.branch or ""
    if not branch:
        print("error: --branch required", file=sys.stderr)
        return 1

    if args.files is not None:
        changed = args.files
    elif args.base and args.head:
        changed = git_diff_names(args.base, args.head)
    else:
        print("error: provide --base/--head or --files", file=sys.stderr)
        return 1

    errors = validate_scope(
        branch,
        changed,
        require_report=not args.skip_report_required,
        block_simulated=args.block_simulated,
    )
    if errors:
        print("Contributor scope validation failed:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    parsed = parse_report_branch(branch)
    if parsed:
        date, ticker, _ = parsed
        print(f"OK: scope valid for {expected_data_dir(date, ticker)}/ ({len(changed)} file(s))")
    elif parse_batch_branch(branch):
        date, _ = parse_batch_branch(branch)  # type: ignore[misc]
        print(f"OK: batch scope valid for data/{date}/ ({len(changed)} file(s))")
    else:
        print(f"OK: scope valid for {branch} ({len(changed)} file(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
