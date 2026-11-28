"""Read-only Git worktree inventory for the subagent context guard."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess


_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,200}$")


def git(project: Path, *args: str) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            ["git", "-C", str(project), *args],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
        )
        return completed.returncode, completed.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def _valid_branch(value: str) -> bool:
    return (
        bool(_BRANCH.fullmatch(value))
        and ".." not in value
        and "@{" not in value
        and not value.endswith(("/", ".", ".lock"))
    )


def _local_branch_exists(project: Path, branch: str) -> bool:
    code, _ = git(project, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}")
    return code == 0


def detect_base_branch(project: Path, configured: str | None = None) -> str | None:
    if configured is not None:
        value = configured.strip()
        return value if _valid_branch(value) and _local_branch_exists(project, value) else None

    code, remote = git(project, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if code == 0 and _valid_branch(remote):
        return remote
    for candidate in ("main", "master"):
        if _local_branch_exists(project, candidate):
            return candidate
    return None


def _parse_worktrees(output: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in [*output.splitlines(), ""]:
        if not line:
            if current.get("worktree"):
                entries.append(current)
            current = {}
            continue
        if " " in line:
            key, value = line.split(" ", 1)
            current[key] = value
        else:
            current[line] = "true"
    return entries


def audit_worktrees(project: Path, base_branch: str | None = None) -> dict[str, object]:
    project = Path(project).resolve()
    base = detect_base_branch(project, base_branch)
    code, output = git(project, "worktree", "list", "--porcelain")
    result: dict[str, object] = {
        "base_branch": base,
        "entries": [],
        "cleanup_performed": False,
        "notice": "Read-only inventory; no reset, clean, checkout, merge, branch deletion, or worktree removal.",
    }
    if code != 0:
        result["error"] = "GIT_WORKTREE_LIST_FAILED"
        return result

    audited: list[dict[str, object]] = []
    for item in _parse_worktrees(output):
        worktree = Path(item["worktree"])
        status_code, status = git(worktree, "status", "--porcelain=v1", "--untracked-files=all")
        status_dirty: bool | None = bool(status) if status_code == 0 else None
        ahead_count: int | None = None
        verdict = "BLOCKED_UNVERIFIED"
        if status_code == 0 and base is not None:
            ahead_code, ahead = git(worktree, "rev-list", "--count", f"{base}..HEAD")
            if ahead_code == 0 and ahead.isdigit():
                ahead_count = int(ahead)
                if status_dirty:
                    verdict = "BLOCKED_UNCOMMITTED_OR_UNTRACKED"
                elif ahead_count:
                    verdict = "BLOCKED_UNMERGED_COMMITS"
                else:
                    verdict = "REVIEW_ELIGIBLE_NOT_DELETE_APPROVED"
        audited.append(
            {
                "path": str(worktree),
                "head": item.get("HEAD", ""),
                "base_ahead_count": ahead_count,
                "status_dirty": status_dirty,
                "verdict": verdict,
            }
        )
    result["entries"] = audited
    return result
