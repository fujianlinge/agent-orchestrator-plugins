import sys
import tempfile
import unittest
import io
import json
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from project_config import Project, credential_target, file_hash, load_projects, save_projects
from manage import activate, disable, prepare, send_test, status
from hook import main as hook_main


class ManageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Path(self.tmp.name) / "projects.json"
        self.settings = Path(self.tmp.name) / "settings.json"
        self.settings.write_text('{"hooks":{}}', encoding="utf-8")

    def test_prepare_stays_disabled_until_activate(self):
        writes = []
        p = prepare(r"D:\Other Project", "Other", prompt=lambda _: "other@example.com",
                    secret_prompt=lambda _: "app-password", writer=lambda *args: writes.append(args),
                    config_path=self.config, settings_path=self.settings)
        self.assertFalse(p.enabled)
        self.assertEqual(writes, [(credential_target(p.root), "other@example.com", "app-password")])
        self.assertFalse(status(p.root, self.config, Path(self.tmp.name) / "log")["enabled"])
        sent = []
        send_test(p.root, config_path=self.config, credential_reader=lambda _: "app-password",
                  sender=lambda *args: sent.append(args), now=lambda: datetime.now(timezone.utc))
        self.assertEqual(len(sent), 1)
        self.assertIn("测试", sent[0][0].subject)
        with self.assertRaises(ValueError):
            activate(p.root, config_path=self.config, confirmed_received=False)
        self.assertFalse(load_projects(self.config)[0].enabled)
        activate(p.root, config_path=self.config, confirmed_received=True)
        self.assertTrue(load_projects(self.config)[0].enabled)

    def test_project_names_are_not_reserved(self):
        writes = []
        for index, root in enumerate([r"D:\test", r"D:\test\AnyProject", r"D:\test\AnyProject\child"]):
            prepare(root, f"Project {index}", prompt=lambda _: "x@example.com", secret_prompt=lambda _: "x",
                    writer=lambda *args: writes.append(args), config_path=self.config, settings_path=self.settings)
        self.assertEqual(len(writes), 3)

    def test_disable_leaves_other_projects_and_credential(self):
        a = Project(r"d:\one", "One", "one@example.com", True)
        b = Project(r"d:\two", "Two", "two@example.com", True)
        save_projects(self.config, [a, b], None)
        disable(a.root, config_path=self.config)
        self.assertEqual(load_projects(self.config), [Project(a.root, a.label, a.address, False), b])

    def test_concurrent_config_change_refused(self):
        def prompt(_):
            self.config.write_text('{"version":1,"projects":[]}', encoding="utf-8")
            return "x@example.com"
        with self.assertRaises(ValueError):
            prepare(r"D:\Other", "Other", prompt=prompt, secret_prompt=lambda _: "secret",
                    writer=lambda *args: self.fail("credential must not be changed"), config_path=self.config, settings_path=self.settings)

    def test_failed_credential_write_leaves_disabled_retryable_project(self):
        def fail(*args): raise OSError("WinCred unavailable")
        with self.assertRaises(OSError):
            prepare(r"D:\Other", "Other", prompt=lambda _: "x@example.com", secret_prompt=lambda _: "secret",
                    writer=fail, config_path=self.config, settings_path=self.settings)
        self.assertFalse(load_projects(self.config)[0].enabled)
        writes = []
        prepare(r"D:\Other", "Other", prompt=lambda _: "x@example.com", secret_prompt=lambda _: "secret",
                writer=lambda *args: writes.append(args), config_path=self.config, settings_path=self.settings)
        self.assertEqual(len(writes), 1)

    def test_visible_launcher_preserves_space_in_path(self):
        content = (Path(__file__).resolve().parents[4] / "skills" / "project-mail-notify" / "scripts" / "prepare-visible.ps1").read_text(encoding="utf-8")
        self.assertIn("ArgumentList", content)
        self.assertIn("ProjectRoot", content)
        self.assertIn("-Wait", content)
        self.assertIn("ExitCode", content)
        self.assertNotIn("Password", content)

    def test_status_error_is_scoped_to_project(self):
        a = Project(r"d:\one", "One", "one@example.com", True)
        b = Project(r"d:\two", "Two", "two@example.com", True)
        save_projects(self.config, [a, b], None)
        log = Path(self.tmp.name) / "log"
        event = {"hook_event_name": "Stop", "cwd": r"D:\two", "session_id": "abc"}
        hook_main(io.StringIO(json.dumps(event)), config_path=self.config, log_path=log,
                  credential_reader=lambda _: "secret", sender=lambda *args: (_ for _ in ()).throw(RuntimeError("fail")))
        self.assertIsNone(status(a.root, self.config, log)["last_error_code"])
        self.assertEqual(status(b.root, self.config, log)["last_error_code"], "SEND_FAILED")


if __name__ == "__main__": unittest.main()
