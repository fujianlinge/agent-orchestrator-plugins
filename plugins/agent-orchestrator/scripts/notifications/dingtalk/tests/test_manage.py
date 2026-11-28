from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RUNTIME))

import manage  # noqa: E402
from project_config import Config, Project, load_config, normalize_root, save_config  # noqa: E402


class ManageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config_path = self.root / "config.json"
        self.log_path = self.root / "notify.log"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_set_default_and_prepare_store_only_nonsecret_values(self) -> None:
        manage.set_default(prompt=lambda _: "ding-default-01", config_path=self.config_path)
        project = manage.prepare(
            r"D:\work\Example",
            "Example",
            prompt_override=lambda _: "",
            config_path=self.config_path,
        )
        config = load_config(self.config_path)
        self.assertEqual(config.default_user_id, "ding-default-01")
        self.assertEqual(project.user_id, None)
        text = self.config_path.read_text(encoding="utf-8")
        self.assertNotIn("password", text.lower())
        self.assertNotIn("token", text.lower())

    def test_prepare_override_and_default_resolution(self) -> None:
        manage.set_default(prompt=lambda _: "ding-default", config_path=self.config_path)
        first = manage.prepare(r"D:\work\One", "One", prompt_override=lambda _: "ding-override", config_path=self.config_path)
        second = manage.prepare(r"D:\work\Two", "Two", prompt_override=lambda _: "", config_path=self.config_path)
        self.assertEqual(first.user_id, "ding-override")
        self.assertIsNone(second.user_id)

    def test_prepare_always_starts_disabled(self) -> None:
        project = manage.prepare(r"D:\work\Example", "Example", prompt_override=lambda _: "ding-user", config_path=self.config_path)
        self.assertFalse(project.enabled)
        self.assertFalse(load_config(self.config_path).projects[0].enabled)

    def test_test_message_has_fixed_marker(self) -> None:
        manage.prepare(r"D:\work\Example", "Example", prompt_override=lambda _: "ding-user", config_path=self.config_path)
        sent: list[tuple[str, str]] = []
        manage.send_test(
            r"D:\work\Example",
            config_path=self.config_path,
            sender=lambda content, user_id: sent.append((content, user_id)),
        )
        self.assertEqual(sent, [("Example 钉钉通知测试——收到此消息说明连接正常。", "ding-user")])
        self.assertFalse(load_config(self.config_path).projects[0].enabled)

    def test_activate_requires_explicit_phone_confirmation(self) -> None:
        manage.prepare(r"D:\work\Example", "Example", prompt_override=lambda _: "ding-user", config_path=self.config_path)
        with self.assertRaises(ValueError):
            manage.activate(r"D:\work\Example", config_path=self.config_path, confirmed_received=False)
        self.assertFalse(load_config(self.config_path).projects[0].enabled)
        manage.activate(r"D:\work\Example", config_path=self.config_path, confirmed_received=True)
        self.assertTrue(load_config(self.config_path).projects[0].enabled)

    def test_change_account_requires_disable(self) -> None:
        manage.prepare(r"D:\work\Example", "Example", prompt_override=lambda _: "ding-one", config_path=self.config_path)
        manage.activate(r"D:\work\Example", config_path=self.config_path, confirmed_received=True)
        with self.assertRaises(ValueError):
            manage.prepare(r"D:\work\Example", "Example", prompt_override=lambda _: "ding-two", config_path=self.config_path)
        self.assertEqual(load_config(self.config_path).projects[0].user_id, "ding-one")

    def test_default_change_requires_dependent_projects_disabled(self) -> None:
        manage.set_default(prompt=lambda _: "ding-one", config_path=self.config_path)
        manage.prepare(r"D:\work\Example", "Example", prompt_override=lambda _: "", config_path=self.config_path)
        manage.activate(r"D:\work\Example", config_path=self.config_path, confirmed_received=True)
        with self.assertRaises(ValueError):
            manage.set_default(prompt=lambda _: "ding-two", config_path=self.config_path)
        self.assertEqual(load_config(self.config_path).default_user_id, "ding-one")

    def test_disable_affects_only_one_project(self) -> None:
        first = Project(normalize_root(r"D:\work\One"), "One", True, "ding-one")
        second = Project(normalize_root(r"D:\work\Two"), "Two", True, "ding-two")
        save_config(self.config_path, Config(None, (first, second)), None)
        manage.disable(r"D:\work\One", config_path=self.config_path)
        projects = load_config(self.config_path).projects
        self.assertFalse(projects[0].enabled)
        self.assertTrue(projects[1].enabled)

    def test_status_masks_user_id(self) -> None:
        manage.prepare(r"D:\work\Example", "Example", prompt_override=lambda _: "ding-sensitive-7890", config_path=self.config_path)
        value = manage.status(r"D:\work\Example", config_path=self.config_path, log_path=self.log_path)
        rendered = json.dumps(value, ensure_ascii=False)
        self.assertTrue(value["configured"])
        self.assertEqual(value["user_source"], "override")
        self.assertEqual(value["user_hint"], "***7890")
        self.assertNotIn("ding-sensitive-7890", rendered)

    def test_cli_refuses_non_tty_account_input(self) -> None:
        with mock.patch.object(manage, "CONFIG_PATH", self.config_path), mock.patch.object(sys.stdin, "isatty", return_value=False):
            stderr = io.StringIO()
            with mock.patch("sys.stderr", stderr):
                result = manage.cli(["set-default"])
        self.assertEqual(result, 1)
        self.assertFalse(self.config_path.exists())
        self.assertIn("本地交互终端", stderr.getvalue())

    def test_visible_launcher_preserves_paths_with_spaces(self) -> None:
        runtime = self.root / "runtime with spaces"
        runtime.mkdir()
        capture = self.root / "capture.json"
        (runtime / "manage.py").write_text(
            "import json, os, pathlib, sys\npathlib.Path(os.environ['CAPTURE_PATH']).write_text(json.dumps(sys.argv[1:], ensure_ascii=False), encoding='utf-8')\n",
            encoding="utf-8",
        )
        script = ROOT.parents[2] / "skills" / "project-dingtalk-notify" / "scripts" / "manage-visible.ps1"
        command = [
            "pwsh.exe", "-NoProfile", "-File", str(script),
            "-PythonPath", sys.executable,
            "-RuntimeDir", str(runtime),
            "-Command", "prepare",
            "-Root", r"D:\Project With Spaces",
            "-Label", "Label With Spaces",
            "-Inline",
        ]
        environment = dict(os.environ)
        environment["CAPTURE_PATH"] = str(capture)
        result = subprocess.run(command, capture_output=True, text=True, timeout=15, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(capture.read_text(encoding="utf-8")), [
            "prepare", "--root", r"D:\Project With Spaces", "--label", "Label With Spaces"
        ])


if __name__ == "__main__":
    unittest.main()
