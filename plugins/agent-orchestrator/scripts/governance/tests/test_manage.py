from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))

import manage  # noqa: E402
from project_config import (  # noqa: E402
    GuardConfig,
    GuardDefaults,
    ProjectEntry,
    load_config,
    normalize_root,
    save_config,
)


class ManageTests(unittest.TestCase):
    PROJECT = r"D:\work\App"

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.config_path = self.base / "guard.json"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_main(self, *args: str) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = manage.main([*args, "--config", str(self.config_path)])
        return code, output.getvalue()

    def test_enable_registers_normalized_project(self) -> None:
        code, output = self.run_main("enable", "--project", self.PROJECT)

        self.assertEqual(code, 0)
        self.assertIn("已启用", output)
        self.assertEqual(
            load_config(self.config_path).projects,
            (ProjectEntry(normalize_root(self.PROJECT), True),),
        )

    def test_disable_preserves_entry_but_turns_it_off(self) -> None:
        self.run_main("enable", "--project", self.PROJECT)

        code, output = self.run_main("disable", "--project", self.PROJECT)

        self.assertEqual(code, 0)
        self.assertIn("已停用", output)
        self.assertEqual(
            load_config(self.config_path).projects,
            (ProjectEntry(normalize_root(self.PROJECT), False),),
        )

    def test_status_is_machine_parseable_and_contains_no_other_project_paths(self) -> None:
        other = r"E:\private\OtherProject"
        save_config(
            self.config_path,
            GuardConfig(
                1,
                GuardDefaults(3, 900),
                (
                    ProjectEntry(normalize_root(other), True),
                    ProjectEntry(normalize_root(self.PROJECT), False),
                ),
            ),
        )

        code, output = self.run_main("status", "--project", self.PROJECT)

        self.assertEqual(code, 0)
        value = json.loads(output)
        self.assertEqual(value["project"], normalize_root(self.PROJECT))
        self.assertTrue(value["registered"])
        self.assertFalse(value["enabled"])
        self.assertEqual(value["auto_compact_threshold"], 3)
        self.assertEqual(value["window_seconds"], 900)
        self.assertNotIn(other, output)
        self.assertNotIn(normalize_root(other), output)

    def test_audit_action_delegates_to_read_only_audit(self) -> None:
        expected = {"entries": [], "cleanup_performed": False}
        with patch("manage.audit_worktrees", return_value=expected) as audit:
            code, output = self.run_main("audit-worktrees", "--project", self.PROJECT)

        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output), expected)
        audit.assert_called_once_with(Path(self.PROJECT), None)

    def test_invalid_action_exits_nonzero_without_config_change(self) -> None:
        save_config(
            self.config_path,
            GuardConfig(1, GuardDefaults(), (ProjectEntry(normalize_root(self.PROJECT), True),)),
        )
        before = self.config_path.read_bytes()

        with self.assertRaises(SystemExit) as stopped:
            self.run_main("invalid-action", "--project", self.PROJECT)

        self.assertNotEqual(stopped.exception.code, 0)
        self.assertEqual(self.config_path.read_bytes(), before)

    def test_manage_script_runs_without_pythonpath(self) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                str(RUNTIME / "manage.py"),
                "status",
                "--project",
                self.PROJECT,
                "--config",
                str(self.config_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=self.base,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(json.loads(completed.stdout)["enabled"])


if __name__ == "__main__":
    unittest.main()
