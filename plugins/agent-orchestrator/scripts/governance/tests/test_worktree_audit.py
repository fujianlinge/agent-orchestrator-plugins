from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))

from worktree_audit import audit_worktrees, detect_base_branch  # noqa: E402


def run_git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return completed.stdout.strip()


class WorktreeAuditTests(unittest.TestCase):
    def make_repo(self, branch: str = "main") -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        repo = Path(temporary.name) / "repo with spaces"
        repo.mkdir()
        subprocess.run(["git", "init", "-b", branch, str(repo)], check=True, capture_output=True)
        run_git(repo, "config", "user.email", "tests@example.invalid")
        run_git(repo, "config", "user.name", "Context Guard Tests")
        (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
        run_git(repo, "add", "tracked.txt")
        run_git(repo, "commit", "-m", "base")
        return temporary, repo

    def test_clean_worktree_is_review_eligible_not_delete_approved(self) -> None:
        temporary, repo = self.make_repo()
        self.addCleanup(temporary.cleanup)

        result = audit_worktrees(repo)

        self.assertFalse(result["cleanup_performed"])
        self.assertEqual(result["base_branch"], "main")
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["entries"][0]["verdict"], "REVIEW_ELIGIBLE_NOT_DELETE_APPROVED")

    def test_dirty_and_untracked_worktree_is_blocked(self) -> None:
        temporary, repo = self.make_repo()
        self.addCleanup(temporary.cleanup)
        (repo / "tracked.txt").write_text("dirty\n", encoding="utf-8")
        (repo / "untracked.txt").write_text("new\n", encoding="utf-8")

        result = audit_worktrees(repo)

        self.assertEqual(result["entries"][0]["verdict"], "BLOCKED_UNCOMMITTED_OR_UNTRACKED")
        self.assertTrue(result["entries"][0]["status_dirty"])

    def test_ahead_commit_is_blocked(self) -> None:
        temporary, repo = self.make_repo()
        self.addCleanup(temporary.cleanup)
        run_git(repo, "switch", "-c", "feature")
        (repo / "tracked.txt").write_text("feature\n", encoding="utf-8")
        run_git(repo, "add", "tracked.txt")
        run_git(repo, "commit", "-m", "feature")

        result = audit_worktrees(repo)

        self.assertEqual(result["entries"][0]["verdict"], "BLOCKED_UNMERGED_COMMITS")
        self.assertEqual(result["entries"][0]["base_ahead_count"], 1)

    def test_master_or_configured_base_is_supported(self) -> None:
        temporary, repo = self.make_repo(branch="master")
        self.addCleanup(temporary.cleanup)
        run_git(repo, "branch", "release-base")

        self.assertEqual(detect_base_branch(repo), "master")
        self.assertEqual(detect_base_branch(repo, "release-base"), "release-base")
        self.assertEqual(audit_worktrees(repo)["entries"][0]["verdict"], "REVIEW_ELIGIBLE_NOT_DELETE_APPROVED")

    def test_unknown_base_is_blocked_unverified(self) -> None:
        temporary, repo = self.make_repo(branch="trunk")
        self.addCleanup(temporary.cleanup)

        result = audit_worktrees(repo, base_branch="missing-base")

        self.assertIsNone(result["base_branch"])
        self.assertEqual(result["entries"][0]["verdict"], "BLOCKED_UNVERIFIED")

    def test_audit_does_not_mutate_repository(self) -> None:
        temporary, repo = self.make_repo()
        self.addCleanup(temporary.cleanup)
        (repo / "untracked.txt").write_text("keep\n", encoding="utf-8")

        status_before = run_git(repo, "status", "--porcelain=v1", "--untracked-files=all")
        refs_before = run_git(repo, "show-ref")
        inventory_before = sorted(
            (path.relative_to(repo).as_posix(), path.stat().st_size, path.stat().st_mtime_ns)
            for path in repo.rglob("*")
            if path.is_file() and ".git" not in path.relative_to(repo).parts
        )

        result = audit_worktrees(repo)

        status_after = run_git(repo, "status", "--porcelain=v1", "--untracked-files=all")
        refs_after = run_git(repo, "show-ref")
        inventory_after = sorted(
            (path.relative_to(repo).as_posix(), path.stat().st_size, path.stat().st_mtime_ns)
            for path in repo.rglob("*")
            if path.is_file() and ".git" not in path.relative_to(repo).parts
        )
        self.assertFalse(result["cleanup_performed"])
        self.assertEqual(status_after, status_before)
        self.assertEqual(refs_after, refs_before)
        self.assertEqual(inventory_after, inventory_before)


if __name__ == "__main__":
    unittest.main()
