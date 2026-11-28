import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
MANAGER = RUNTIME / "manage.py"


class ManageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="权限管理 & ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / "项目 (甲)"
        self.project.mkdir()
        self.state = self.root / "global state.json"

    def run_cli(self, *args, input_text=None):
        # On Windows, the NUL device reports isatty() as true. Use a real
        # pipe so non-interactive confirmation tests cannot inherit the PTY
        # used by the test runner or be mistaken for a visible terminal.
        stdin_options = {"input": input_text} if input_text is not None else {"stdin": subprocess.PIPE}
        completed = subprocess.run(
            [sys.executable, str(MANAGER), *args, "--state", str(self.state)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            check=False,
            **stdin_options,
        )
        payload = json.loads(completed.stdout) if completed.stdout.strip() else None
        return completed, payload

    def settings_path(self, project=None):
        return (project or self.project) / ".claude" / "settings.local.json"

    def write_settings(self, value):
        path = self.settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")

    def test_status_preview_enable_idempotent_and_disable(self):
        status, payload = self.run_cli("status", "--project", str(self.project))
        self.assertEqual(status.returncode, 0)
        self.assertEqual(payload["status"], "DISABLED")

        preview, payload = self.run_cli("preview", "--project", str(self.project))
        self.assertEqual(preview.returncode, 0)
        self.assertEqual(payload["status"], "READY")
        self.assertEqual(len(payload["addAllow"]), 7)

        enabled, payload = self.run_cli("enable", "--project", str(self.project))
        self.assertEqual(enabled.returncode, 0, enabled.stderr)
        self.assertEqual(payload["status"], "ENABLED")
        record = next(iter(json.loads(self.state.read_text(encoding="utf-8"))["projects"].values()))
        self.assertEqual(record["policyVersion"], "1")
        self.assertRegex(record["enabledAt"], r"^\d{4}-\d{2}-\d{2}T.*Z$")
        first = self.settings_path().read_bytes()

        repeated, payload = self.run_cli("enable", "--project", str(self.project))
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        self.assertEqual(payload["status"], "ENABLED")
        self.assertEqual(self.settings_path().read_bytes(), first)

        disabled, payload = self.run_cli("disable", "--project", str(self.project))
        self.assertEqual(disabled.returncode, 0, disabled.stderr)
        self.assertEqual(payload["status"], "DISABLED")

    def test_unsafe_broad_permissions_refuse_non_tty_even_with_flag(self):
        self.write_settings({"permissions": {"allow": ["Bash(*)"]}})
        denied, payload = self.run_cli(
            "enable", "--project", str(self.project), "--confirm-remove-unsafe"
        )
        self.assertEqual(denied.returncode, 3)
        self.assertEqual(payload["status"], "UNSAFE_EXISTING_ALLOW")
        self.assertEqual(json.loads(self.settings_path().read_text(encoding="utf-8"))["permissions"]["allow"], ["Bash(*)"])

    def test_enable_rejects_unsafe_without_confirmation(self):
        self.write_settings({"permissions": {"allow": ["Bash"], "defaultMode": "bypassPermissions"}})
        denied, payload = self.run_cli("enable", "--project", str(self.project))
        self.assertEqual(denied.returncode, 3)
        self.assertEqual(payload["status"], "UNSAFE_EXISTING_ALLOW")
        self.assertNotIn("settings", payload)

    def test_visible_tty_confirmation_can_narrow_unsafe_permissions(self):
        self.write_settings({"permissions": {"allow": ["Bash", "Bash(*)"]}})
        spec = importlib.util.spec_from_file_location("safe_permissions_manage_tty", MANAGER)
        manager = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(manager)
        output = io.StringIO()
        with mock.patch.object(manager.sys.stdin, "isatty", return_value=True), contextlib.redirect_stdout(output):
            code = manager.main(
                [
                    "enable",
                    "--project",
                    str(self.project),
                    "--state",
                    str(self.state),
                    "--confirm-remove-unsafe",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["status"], "ENABLED")
        allow = json.loads(self.settings_path().read_text(encoding="utf-8"))["permissions"]["allow"]
        self.assertNotIn("Bash", allow)
        self.assertNotIn("Bash(*)", allow)

    def test_two_projects_have_isolated_state(self):
        second = self.root / "另一个项目"
        second.mkdir()
        for project in (self.project, second):
            result, payload = self.run_cli("enable", "--project", str(project))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(payload["status"], "ENABLED")
        ledger = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(len(ledger["projects"]), 2)

    def test_enable_rejects_change_after_preview_hash(self):
        self.write_settings({"permissions": {"allow": []}, "marker": "previewed"})
        preview, payload = self.run_cli("preview", "--project", str(self.project))
        self.assertEqual(preview.returncode, 0)
        preview_hash = payload["settingsHash"]
        changed = {"permissions": {"allow": []}, "marker": "changed elsewhere"}
        self.write_settings(changed)
        before = self.settings_path().read_bytes()
        enabled, payload = self.run_cli(
            "enable",
            "--project",
            str(self.project),
            "--expected-hash",
            preview_hash,
        )
        self.assertEqual(enabled.returncode, 4)
        self.assertEqual(payload, {"status": "ERROR", "code": "CONFLICT"})
        self.assertEqual(self.settings_path().read_bytes(), before)

    def test_reenable_after_drift_preserves_original_disable_ownership(self):
        self.write_settings({"permissions": {"allow": ["Read(./docs/**)"], "defaultMode": "default"}})
        first, _ = self.run_cli("enable", "--project", str(self.project))
        self.assertEqual(first.returncode, 0, first.stderr)
        current = json.loads(self.settings_path().read_text(encoding="utf-8"))
        removed = current["permissions"]["allow"].pop()
        current["permissions"]["allow"].append("WebFetch(domain:example.com)")
        self.write_settings(current)

        repaired, payload = self.run_cli("enable", "--project", str(self.project))
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertEqual(payload["status"], "ENABLED")
        self.assertIn(removed, json.loads(self.settings_path().read_text(encoding="utf-8"))["permissions"]["allow"])

        disabled, payload = self.run_cli("disable", "--project", str(self.project))
        self.assertEqual(disabled.returncode, 0, disabled.stderr)
        final = json.loads(self.settings_path().read_text(encoding="utf-8"))
        self.assertEqual(final["permissions"]["defaultMode"], "default")
        self.assertEqual(final["permissions"]["allow"], ["Read(./docs/**)", "WebFetch(domain:example.com)"])

    def test_state_save_failure_preserves_later_edit_to_new_settings(self):
        spec = importlib.util.spec_from_file_location("safe_permissions_manage_rollback", MANAGER)
        manager = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(manager)
        later = b'{"later":"user edit"}\n'

        def fail_after_later_edit(_path, _projects):
            self.settings_path().write_bytes(later)
            raise OSError("simulated ledger failure")

        output = io.StringIO()
        with mock.patch.object(manager, "save_state", side_effect=fail_after_later_edit), contextlib.redirect_stdout(output):
            code = manager.main(["enable", "--project", str(self.project), "--state", str(self.state)])
        self.assertNotEqual(code, 0)
        self.assertEqual(self.settings_path().read_bytes(), later)

    def test_missing_project_and_malformed_json_are_sanitized(self):
        missing = self.root / "不存在"
        result, payload = self.run_cli("status", "--project", str(missing))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload, {"status": "ERROR", "code": "PROJECT_NOT_FOUND"})

        self.settings_path().parent.mkdir(parents=True, exist_ok=True)
        self.settings_path().write_text("{secret-broken", encoding="utf-8")
        result, payload = self.run_cli("status", "--project", str(self.project))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "ERROR")
        self.assertNotIn("secret-broken", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

