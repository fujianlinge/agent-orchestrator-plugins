from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))

from project_config import (  # noqa: E402
    Config,
    Project,
    file_hash,
    load_config,
    normalize_root,
    project_token,
    resolve_project,
    resolve_user_id,
    save_config,
    validate_user_id,
)
import event as event_module  # noqa: E402
from event import build_delivery  # noqa: E402


class ConfigTests(unittest.TestCase):
    def test_load_empty_and_round_trip_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            self.assertEqual(load_config(path), Config(None, ()))
            config = Config(
                "ding-user-01",
                (Project(normalize_root(r"D:\work\Example"), "示例", False, None),),
            )
            save_config(path, config, None)
            self.assertEqual(load_config(path), config)
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["version"], 1)
            self.assertNotIn("password", path.read_text(encoding="utf-8").lower())

    def test_user_id_rejects_multiple_or_multiline_values(self) -> None:
        self.assertEqual(validate_user_id("  employee-01  "), "employee-01")
        for value in ("", "a,b", "a，b", "a;b", "a；b", "a\nb", "a\rb", "x" * 257):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_user_id(value)

    def test_path_boundary_case_and_longest_match(self) -> None:
        parent = Project(normalize_root(r"D:\work\App"), "App", True, None)
        child = Project(normalize_root(r"D:\work\App\module"), "Module", True, "override")
        projects = (parent, child)
        self.assertEqual(resolve_project(r"d:\WORK\app\MODULE\src", projects), child)
        self.assertEqual(resolve_project(r"D:\work\app\other", projects), parent)
        self.assertIsNone(resolve_project(r"D:\work\apple", projects))

    def test_external_worktree_requires_own_root(self) -> None:
        project = Project(normalize_root(r"D:\work\App"), "App", True, None)
        self.assertIsNone(resolve_project(r"D:\worktrees\App-agent", (project,)))

    def test_disabled_or_unresolved_user_is_skipped(self) -> None:
        disabled = Project(normalize_root(r"D:\work\App"), "App", False, None)
        enabled = Project(normalize_root(r"D:\work\Other"), "Other", True, None)
        config = Config(None, (disabled, enabled))
        self.assertIsNone(resolve_project(r"D:\work\App", config.projects))
        self.assertIsNone(resolve_user_id(enabled, config))

    def test_concurrent_config_change_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            path.write_text('{"version":1,"defaultUserId":null,"projects":[]}\n', encoding="utf-8")
            old_hash = file_hash(path)
            path.write_text('{"version":1,"defaultUserId":"other","projects":[]}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                save_config(path, Config(None, ()), old_hash)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["defaultUserId"], "other")

    def test_atomic_save_keeps_backup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            first = Config("first", ())
            save_config(path, first, None)
            second = Config("second", ())
            save_config(path, second, file_hash(path))
            backup = path.with_name(path.name + ".bak")
            self.assertEqual(load_config(path), second)
            self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["defaultUserId"], "first")

    def test_project_token_is_stable_and_does_not_reveal_path(self) -> None:
        token = project_token(r"D:\Secret\Project")
        self.assertRegex(token, r"^[0-9a-f]{12}$")
        self.assertNotIn("secret", token.lower())


class EventTests(unittest.TestCase):
    NOW = datetime(2026, 10, 7, 13, 30, tzinfo=timezone.utc)

    def setUp(self) -> None:
        self.project = Project(normalize_root(r"D:\work\DemoProject"), "DemoProject", True, None)
        self.config = Config("ding-user", (self.project,))

    def event(self, **changes: object) -> dict[str, object]:
        base: dict[str, object] = {
            "hook_event_name": "Stop",
            "cwd": r"D:\work\DemoProject",
            "session_id": "f64f7118aabbccdd",
            "stop_hook_active": False,
            "background_tasks": [],
            "session_crons": [],
            "last_assistant_message": "完成了。\n第二行",
        }
        base.update(changes)
        return base

    def test_stop_builds_beijing_plain_text(self) -> None:
        result = build_delivery(self.event(), self.config, self.NOW)
        self.assertIsNotNone(result)
        project, user_id, notice = result
        self.assertEqual(project, self.project)
        self.assertEqual(user_id, "ding-user")
        self.assertEqual(
            notice.markdown,
            "Claude Code 任务完成\n\n"
            "项目：DemoProject\n"
            "状态：本轮回复结束\n"
            "完成时间（北京时间）：2026年10月7日 21:30\n"
            "会话：aabbccdd\n\n"
            "Claude 最后回复\n\n"
            "完成了。\n第二行",
        )

    def test_reply_markdown_becomes_clean_plain_text_without_damaging_technical_content(self) -> None:
        convert = getattr(event_module, "_to_plain_text", None)
        self.assertTrue(callable(convert), "event module must provide _to_plain_text")
        raw = (
            "# 结果标题\r\n\r\n"
            "- 条目 **重点**\n"
            "* 第二项 __强调__\n"
            "1. 编号 `value`\n"
            "> 引用内容\n"
            "```python\n"
            "print('**code**')\n"
            "# code comment\n"
            "```\n"
            "&#x20;\\\n"
            "~~删除线~~\n"
            "glob **/*.py\n"
            "path D:\\work\\file.kt\n"
            "url https://example.test/a?b=1\n\n\n\n"
            "结束"
        )

        self.assertEqual(
            convert(raw),
            "结果标题\n\n"
            "• 条目 重点\n"
            "• 第二项 强调\n"
            "1. 编号 value\n"
            "引用内容\n"
            "print('**code**')\n"
            "# code comment\n\n"
            "删除线\n"
            "glob **/*.py\n"
            "path D:\\work\\file.kt\n"
            "url https://example.test/a?b=1\n\n"
            "结束",
        )

    def test_delivery_contains_no_markdown_or_html_layout_artifacts(self) -> None:
        result = build_delivery(
            self.event(last_assistant_message="# 标题\n\n- **完成**\n&#x20;\\"),
            self.config,
            self.NOW,
        )
        self.assertIsNotNone(result)
        message = result[2].markdown
        self.assertIn("标题\n\n• 完成", message)
        self.assertNotIn("&#x20;", message)
        self.assertNotIn("###", message)
        self.assertNotIn("**", message)
        self.assertNotIn("\n- ", message)
        self.assertFalse(any(line.strip() == "\\" for line in message.splitlines()))

    def test_plain_text_preserves_code_math_globs_paths_and_code_entities(self) -> None:
        convert = getattr(event_module, "_to_plain_text", None)
        self.assertTrue(callable(convert), "event module must provide _to_plain_text")
        raw = (
            "__init__\n"
            "a * b * c\n"
            "**/src/**\n"
            "D:\\work\\__cache__\\file.py\n"
            "D:\\work\\_cache_\\file.py\n"
            "src/*/test/*\n"
            "C:\\Program Files\\\n"
            "src\\\n"
            "HTML outside: &amp;\n"
            "url https://example.test/?x=1&notin=2&copy=3\n"
            "inline `&amp;`\n"
            "inline-link `[x](y)`\n"
            "double-code ``__name__ = \"**text**\"``\n"
            "```html\n"
            "&amp;\n"
            "```"
        )

        self.assertEqual(
            convert(raw),
            "__init__\n"
            "a * b * c\n"
            "**/src/**\n"
            "D:\\work\\__cache__\\file.py\n"
            "D:\\work\\_cache_\\file.py\n"
            "src/*/test/*\n"
            "C:\\Program Files\\\n"
            "src\\\n"
            "HTML outside: &\n"
            "url https://example.test/?x=1&notin=2&copy=3\n"
            "inline &amp;\n"
            "inline-link [x](y)\n"
            "double-code __name__ = \"**text**\"\n"
            "&amp;",
        )

    def test_long_fence_is_not_closed_by_shorter_nested_fence(self) -> None:
        convert = getattr(event_module, "_to_plain_text", None)
        self.assertTrue(callable(convert), "event module must provide _to_plain_text")
        raw = (
            "````markdown\n"
            "```python\n"
            "print(\"**code**\")\n"
            "```\n"
            "````"
        )

        self.assertEqual(convert(raw), "```python\nprint(\"**code**\")\n```")

    def test_adversarial_code_urls_and_paths_are_preserved(self) -> None:
        convert = getattr(event_module, "_to_plain_text", None)
        self.assertTrue(callable(convert), "event module must provide _to_plain_text")
        raw = (
            "use `a``b` here\n"
            "double ``a```b`` here\n"
            "```literal```\n"
            "https://example.test/`value`\n"
            "`https://example.test` and `**literal**`\n"
            "`https://example.test` and `[x](y)`\n"
            "Path D:\\work\\__缓存__\\file.py\n"
            "Path D:\\work\\~~cache~~\\file.py\n"
            "file _cache_.py changed\n"
            "file _cache_.py, changed\n"
            "files *cache*.py, and others\n"
            "file (_cache_.py) changed"
        )

        self.assertEqual(
            convert(raw),
            "use a``b here\n"
            "double a```b here\n"
            "literal\n"
            "https://example.test/`value`\n"
            "https://example.test and **literal**\n"
            "https://example.test and [x](y)\n"
            "Path D:\\work\\__缓存__\\file.py\n"
            "Path D:\\work\\~~cache~~\\file.py\n"
            "file _cache_.py changed\n"
            "file _cache_.py, changed\n"
            "files *cache*.py, and others\n"
            "file (_cache_.py) changed",
        )

    def test_multiline_inline_code_is_preserved(self) -> None:
        convert = getattr(event_module, "_to_plain_text", None)
        self.assertTrue(callable(convert), "event module must provide _to_plain_text")
        raw = '``print(\n"**literal**",\n"&amp;"\n)``'

        self.assertEqual(convert(raw), 'print(\n"**literal**",\n"&amp;"\n)')

    def test_multiline_scanner_preserves_url_backticks(self) -> None:
        convert = getattr(event_module, "_to_plain_text", None)
        self.assertTrue(callable(convert), "event module must provide _to_plain_text")
        raw = "https://example.test/a`\n`&amp;`"

        self.assertEqual(convert(raw), "https://example.test/a`\n&amp;")

    def test_reply_lengths_1500_and_1501(self) -> None:
        exact = build_delivery(self.event(last_assistant_message="甲" * 1500), self.config, self.NOW)
        over = build_delivery(self.event(last_assistant_message="乙" * 1501), self.config, self.NOW)
        self.assertIsNotNone(exact)
        self.assertIsNotNone(over)
        exact_message = exact[2].markdown
        over_message = over[2].markdown
        self.assertTrue(exact_message.endswith("甲" * 1500))
        self.assertNotIn("已截断", exact_message)
        self.assertTrue(over_message.endswith("乙" * 1500 + "\n\n（回复内容超过 1500 字，已截断）"))
        self.assertNotIn("乙" * 1501, over_message)

    def test_controls_and_line_endings_are_cleaned(self) -> None:
        result = build_delivery(
            self.event(last_assistant_message="A\r\nB\rC\x00D\x01\tE"),
            self.config,
            self.NOW,
        )
        self.assertIsNotNone(result)
        self.assertTrue(result[2].markdown.endswith("A\nB\nCD\tE"))

    def test_missing_reply_uses_placeholder(self) -> None:
        for reply in (None, "", "   "):
            with self.subTest(reply=reply):
                result = build_delivery(self.event(last_assistant_message=reply), self.config, self.NOW)
                self.assertIsNotNone(result)
                self.assertTrue(result[2].markdown.endswith("未获取到回复内容"))

    def test_stop_failure_excludes_sensitive_fields(self) -> None:
        event = self.event(
            hook_event_name="StopFailure",
            last_assistant_message="API-CANARY",
            error="rate_limit",
            error_details="SECRET-DETAIL-CANARY",
        )
        result = build_delivery(event, self.config, self.NOW)
        self.assertIsNotNone(result)
        message = result[2].markdown
        self.assertIn("⚠️ Claude Code 异常停止", message)
        self.assertIn("状态：本轮异常停止", message)
        self.assertIn("异常停止时间（北京时间）：2026年10月7日 21:30", message)
        self.assertNotIn("\n- ", message)
        self.assertNotIn("Claude 最后回复", message)
        self.assertNotIn("API-CANARY", message)
        self.assertNotIn("SECRET-DETAIL-CANARY", message)
        self.assertNotIn("rate_limit", message)

    def test_stop_with_background_or_cron_is_skipped(self) -> None:
        self.assertIsNone(build_delivery(self.event(background_tasks=[{"id": "1"}]), self.config, self.NOW))
        self.assertIsNone(build_delivery(self.event(session_crons=[{"id": "2"}]), self.config, self.NOW))
        self.assertIsNone(build_delivery(self.event(background_tasks="bad"), self.config, self.NOW))

    def test_invalid_or_recursive_event_is_skipped(self) -> None:
        cases: list[object] = [
            None,
            [],
            self.event(hook_event_name="SubagentStop"),
            self.event(stop_hook_active=True),
            self.event(cwd=None),
            self.event(session_id=""),
            self.event(hook_event_name="StopFailure", agent_id="subagent"),
        ]
        for value in cases:
            with self.subTest(value=value):
                self.assertIsNone(build_delivery(value, self.config, self.NOW))


if __name__ == "__main__":
    unittest.main()
