import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1] / "runtime"


def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class SettingsStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = load_module("safe_permissions_policy_store", "policy.py")
        sys.modules["policy"] = cls.policy
        cls.store = load_module("safe_permissions_store", "settings_store.py")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="权限 配置 & ")
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "项目 (甲)"
        self.path = self.project / ".claude" / "settings.local.json"

    def write(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def test_missing_file_is_created_atomically_with_backup_metadata(self):
        loaded = self.store.load_settings(self.path)
        plan = self.policy.build_merge_plan({}, remove_unsafe=False)
        change = self.store.apply_plan(self.path, loaded, plan)
        self.assertTrue(self.path.is_file())
        self.assertIsNone(change.backup_path)
        self.assertEqual(change.before_hash, loaded.sha256)
        self.assertEqual(self.store.load_settings(self.path).sha256, change.after_hash)

    def test_malformed_or_non_object_json_is_rejected_without_change(self):
        for raw in (b"{broken", b"[]\n"):
            with self.subTest(raw=raw):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_bytes(raw)
                with self.assertRaises(self.store.SettingsError):
                    self.store.load_settings(self.path)
                self.assertEqual(self.path.read_bytes(), raw)

    def test_apply_detects_preview_hash_conflict_and_changes_nothing(self):
        self.write({"permissions": {"allow": []}})
        loaded = self.store.load_settings(self.path)
        plan = self.policy.build_merge_plan(loaded.settings, remove_unsafe=False)
        changed = b'{"changed":true}\n'
        self.path.write_bytes(changed)
        with self.assertRaises(self.store.SettingsConflict):
            self.store.apply_plan(self.path, loaded, plan)
        self.assertEqual(self.path.read_bytes(), changed)

    def test_existing_file_gets_timestamped_backup_and_round_trips_chinese(self):
        self.write({"label": "中文", "permissions": {"allow": ["Read(./docs/**)"]}})
        loaded = self.store.load_settings(self.path)
        plan = self.policy.build_merge_plan(loaded.settings, remove_unsafe=False)
        change = self.store.apply_plan(self.path, loaded, plan)
        self.assertIsNotNone(change.backup_path)
        self.assertTrue(change.backup_path.is_file())
        self.assertEqual(change.backup_path.read_bytes(), loaded.raw)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["label"], "中文")

    def test_replace_failure_preserves_original_bytes(self):
        self.write({"permissions": {"allow": []}})
        loaded = self.store.load_settings(self.path)
        plan = self.policy.build_merge_plan(loaded.settings, remove_unsafe=False)
        before = self.path.read_bytes()
        with mock.patch.object(self.store.os, "replace", side_effect=OSError("simulated")):
            with self.assertRaises(OSError):
                self.store.apply_plan(self.path, loaded, plan)
        self.assertEqual(self.path.read_bytes(), before)

    def test_disable_removes_only_recorded_rules_and_preserves_later_user_edits(self):
        self.write({"permissions": {"allow": ["Read(./docs/**)"], "defaultMode": "default"}})
        loaded = self.store.load_settings(self.path)
        plan = self.policy.build_merge_plan(loaded.settings, remove_unsafe=False)
        applied = self.store.apply_plan(self.path, loaded, plan)
        current = json.loads(self.path.read_text(encoding="utf-8"))
        current["permissions"]["allow"].append("WebFetch(domain:example.com)")
        current["userLater"] = True
        self.write(current)
        state = self.store.ProjectState.from_applied(str(self.project), applied)
        self.store.disable_policy(self.path, state)
        disabled = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(disabled["permissions"]["allow"], ["Read(./docs/**)", "WebFetch(domain:example.com)"])
        self.assertEqual(disabled["permissions"]["defaultMode"], "default")
        self.assertTrue(disabled["userLater"])

    def test_restore_requires_expected_current_hash_and_restores_backup_bytes(self):
        self.write({"before": "原始"})
        loaded = self.store.load_settings(self.path)
        plan = self.policy.build_merge_plan(loaded.settings, remove_unsafe=False)
        applied = self.store.apply_plan(self.path, loaded, plan)
        restored = self.store.restore_backup(self.path, applied.backup_path, applied.after_hash)
        self.assertEqual(self.path.read_bytes(), loaded.raw)
        self.assertEqual(restored.after_hash, loaded.sha256)

    def test_state_lock_serializes_two_project_ledger_updates(self):
        state = self.project / "shared-state.json"
        first_entered = threading.Event()
        release_first = threading.Event()
        second_entered = threading.Event()

        def update(key, project, hold=False):
            with self.store.state_lock(state):
                projects = self.store.load_state(state)
                if hold:
                    first_entered.set()
                    self.assertTrue(release_first.wait(5))
                else:
                    second_entered.set()
                projects[key] = self.store.ProjectState(
                    project=project,
                    added_allow=(),
                    added_deny=(),
                    previous_default_mode_present=False,
                    previous_default_mode=None,
                    changed_default_mode=False,
                    backup_path=None,
                    before_hash="before",
                    after_hash="after",
                )
                self.store.save_state(state, projects)

        first = threading.Thread(target=update, args=("one", "project-one", True))
        second = threading.Thread(target=update, args=("two", "project-two"))
        first.start()
        self.assertTrue(first_entered.wait(5))
        second.start()
        time.sleep(0.2)
        self.assertFalse(second_entered.is_set(), "second writer entered while ledger lock was held")
        release_first.set()
        first.join(5)
        second.join(5)
        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(set(self.store.load_state(state)), {"one", "two"})

    def test_missing_file_rollback_refuses_to_delete_a_later_edit(self):
        loaded = self.store.load_settings(self.path)
        plan = self.policy.build_merge_plan({}, remove_unsafe=False)
        change = self.store.apply_plan(self.path, loaded, plan)
        later = b'{"later":"user edit"}\n'
        self.path.write_bytes(later)
        with self.assertRaises(self.store.SettingsConflict):
            self.store.rollback_applied(self.path, change)
        self.assertEqual(self.path.read_bytes(), later)


if __name__ == "__main__":
    unittest.main()
