import sys
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from project_config import Project, config_lock, credential_target, file_hash, load_projects, normalize_root, save_projects
from event import route_notice


NOW = datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)


class ConfigEventTests(unittest.TestCase):
    def test_boundary_case_and_nested_precedence(self):
        outer = Project(normalize_root(r"D:\Work\App\\"), "Outer", "a@example.com", True)
        inner = Project(normalize_root(r"d:\work\app\Nested"), "Inner", "b@example.com", True)
        event = {"hook_event_name": "Stop", "cwd": r"D:\WORK\APP\nested\src", "session_id": "1234567890"}
        self.assertEqual(route_notice(event, [outer, inner], NOW)[0], inner)
        event["cwd"] = r"D:\Work\Application"
        self.assertIsNone(route_notice(event, [outer, inner], NOW))
        event["cwd"] = r"d:\work\app"
        self.assertEqual(route_notice(event, [outer, inner], NOW)[0], outer)

    def test_credential_target_per_root(self):
        self.assertNotEqual(credential_target(r"D:\A\Same"), credential_target(r"E:\B\Same"))
        self.assertEqual(credential_target(r"D:\A\Same\\"), credential_target(r"d:\a\same"))

    def test_invalid_or_background_event(self):
        p = Project(normalize_root(r"D:\A"), "A", "a@example.com", True)
        base = {"hook_event_name": "Stop", "cwd": r"D:\A", "session_id": "secret-session-12345678"}
        for bad in [None, {}, {**base, "agent_id": "x"}, {**base, "stop_hook_active": True},
                    {**base, "background_tasks": ["x"]}, {**base, "session_crons": ["x"]},
                    {**base, "cwd": "relative"}, {**base, "session_id": ""},
                    {**base, "hook_event_name": []}]:
            self.assertIsNone(route_notice(bad, [p], NOW))
        result = route_notice({**base, "last_assistant_message": "private reply"}, [p], NOW)
        self.assertIsNotNone(result)
        notice = result[1]
        self.assertNotIn(r"D:\A", notice.body)
        self.assertNotIn("secret-session-", notice.body)
        self.assertIn("private reply", notice.body)
        self.assertIn("12345678", notice.body)

    def test_complete_reply_and_beijing_end_time(self):
        outer = Project(normalize_root(r"D:\Work\App"), "Outer", "a@example.com", True)
        inner = Project(normalize_root(r"D:\Work\App\Nested"), "Inner", "b@example.com", True)
        reply = "第一行\n## 结果\n" + ("完整内容" * 300) + "\n最后一行"
        event = {"hook_event_name": "Stop", "cwd": r"D:\Work\App\Nested\src",
                 "session_id": "abcdef1234567890", "last_assistant_message": reply}
        project, notice = route_notice(event, [outer, inner], NOW)
        self.assertEqual(inner, project)
        self.assertEqual("Inner：本轮回复结束", notice.subject)
        self.assertIn("本轮回复结束时间（北京时间）：2026年10月4日 20:00", notice.body)
        self.assertNotIn("+0800", notice.body)
        self.assertIn("会话：34567890", notice.body)
        self.assertTrue(notice.body.endswith(reply))
        self.assertGreater(len(reply), 1000)
        self.assertNotIn(r"D:\Work\App", notice.body)

    def test_missing_or_invalid_reply_uses_placeholder(self):
        project = Project(normalize_root(r"D:\A"), "A", "a@example.com", True)
        base = {"hook_event_name": "Stop", "cwd": r"D:\A", "session_id": "12345678"}
        for reply in [None, 123, "  \n  "]:
            with self.subTest(reply=reply):
                event = {**base, "last_assistant_message": reply}
                notice = route_notice(event, [project], NOW)[1]
                self.assertTrue(notice.body.endswith("未获取到回复内容"))
        notice = route_notice(base, [project], NOW)[1]
        self.assertTrue(notice.body.endswith("未获取到回复内容"))

    def test_failure_excludes_api_error_text(self):
        project = Project(normalize_root(r"D:\A"), "A", "a@example.com", True)
        event = {"hook_event_name": "StopFailure", "cwd": r"D:\A", "session_id": "12345678",
                 "last_assistant_message": "API error in reply", "error_details": "API error details"}
        notice = route_notice(event, [project], NOW)[1]
        self.assertEqual("A：本轮异常停止", notice.subject)
        self.assertIn("本轮异常停止时间（北京时间）：2026年10月4日 20:00", notice.body)
        self.assertNotIn("API error", notice.body)
        self.assertNotIn("Claude 最后回复", notice.body)

    def test_config_round_trip_and_hash_conflict(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "projects.json"
            p = Project(normalize_root(r"D:\A"), "A", "a@example.com", False)
            save_projects(path, [p], None)
            self.assertEqual(load_projects(path), [p])
            self.assertNotIn("password", path.read_text(encoding="utf-8").lower())
            with self.assertRaises(ValueError):
                save_projects(path, [], "wrong")

    def test_invalid_roots(self):
        for raw in ["", "relative", "C:relative", "D:\\bad\x00name"]:
            with self.assertRaises(ValueError):
                normalize_root(raw)

    def test_existing_windows_alias_resolves_to_physical_root(self):
        with patch("project_config.os.path.realpath", return_value=r"D:\work\PhysicalProject") as resolver:
            self.assertEqual(normalize_root(r"D:\alias-to-project"), normalize_root(r"D:\work\PhysicalProject"))
            resolver.assert_called()

    def test_save_waits_for_other_config_writer(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "projects.json"
            save_projects(path, [], None)
            expected = file_hash(path)
            with ThreadPoolExecutor(max_workers=1) as pool:
                with config_lock(path):
                    future = pool.submit(save_projects, path, [], expected)
                    time.sleep(0.15)
                    self.assertFalse(future.done())
                future.result(timeout=2)


if __name__ == "__main__":
    unittest.main()
