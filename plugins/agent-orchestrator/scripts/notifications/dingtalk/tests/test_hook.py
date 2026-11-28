from __future__ import annotations

from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))

import hook  # noqa: E402
from hook import main  # noqa: E402
from mcp_client import McpDeliveryError  # noqa: E402
from project_config import Config, Project, normalize_root, save_config  # noqa: E402


NOW = datetime(2026, 10, 7, 13, 30, tzinfo=timezone.utc)


def event(**changes: object) -> dict[str, object]:
    value: dict[str, object] = {
        "hook_event_name": "Stop",
        "cwd": r"D:\work\DemoProject",
        "session_id": "12345678aabbccdd",
        "stop_hook_active": False,
        "background_tasks": [],
        "session_crons": [],
        "last_assistant_message": "任务完成",
    }
    value.update(changes)
    return value


class HookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.config_path = root / "config.json"
        self.log_path = root / "notifier.log"
        project = Project(normalize_root(r"D:\work\DemoProject"), "DemoProject", True, None)
        save_config(self.config_path, Config("ding-user-01", (project,)), None)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_hook(self, value: object, sender) -> int:
        return main(
            io.StringIO(json.dumps(value, ensure_ascii=False)),
            config_path=self.config_path,
            log_path=self.log_path,
            now=lambda: NOW,
            sender=sender,
        )

    def test_valid_event_sends_exact_delivery(self) -> None:
        deliveries: list[tuple[str, str]] = []
        result = self.run_hook(event(), lambda content, user_id: deliveries.append((content, user_id)))
        self.assertEqual(result, 0)
        self.assertEqual(len(deliveries), 1)
        self.assertEqual(deliveries[0][1], "ding-user-01")
        self.assertIn("完成时间（北京时间）：2026年10月7日 21:30", deliveries[0][0])
        self.assertNotIn("\n- ", deliveries[0][0])
        self.assertTrue(deliveries[0][0].endswith("任务完成"))

    def test_entrypoint_selects_raw_utf8_stdin_in_gbk_environment(self) -> None:
        expected = "已完成并收口至 STOP。"
        payload = json.dumps(
            event(last_assistant_message=expected), ensure_ascii=False
        ).encode("utf-8")

        class GbkTextFacade:
            def __init__(self) -> None:
                self.buffer = io.BytesIO(payload)

            def read(self, *args: object, **kwargs: object) -> str:
                raise AssertionError("text stdin must not be read")

        select_input = getattr(hook, "_binary_stdin", None)
        self.assertTrue(callable(select_input), "hook entrypoint must select binary stdin")
        deliveries: list[tuple[str, str]] = []
        result = main(
            select_input(GbkTextFacade()),
            config_path=self.config_path,
            log_path=self.log_path,
            now=lambda: NOW,
            sender=lambda content, user_id: deliveries.append((content, user_id)),
        )

        self.assertEqual(result, 0)
        self.assertEqual(len(deliveries), 1)
        self.assertIn(expected, deliveries[0][0])
        self.assertNotIn("宸插畬鎴", deliveries[0][0])

    def test_one_event_calls_sender_once(self) -> None:
        calls = 0

        def sender(content: str, user_id: str) -> None:
            nonlocal calls
            calls += 1

        self.run_hook(event(), sender)
        self.assertEqual(calls, 1)

    def test_unconfigured_or_disabled_event_never_calls_network(self) -> None:
        calls = 0

        def sender(content: str, user_id: str) -> None:
            nonlocal calls
            calls += 1

        self.config_path.unlink()
        self.assertEqual(self.run_hook(event(), sender), 0)
        disabled = Project(normalize_root(r"D:\work\DemoProject"), "DemoProject", False, None)
        save_config(self.config_path, Config("ding-user-01", (disabled,)), None)
        self.assertEqual(self.run_hook(event(), sender), 0)
        self.assertEqual(calls, 0)

    def test_bad_input_and_all_failures_return_zero(self) -> None:
        result = main(
            io.StringIO("not json"),
            config_path=self.config_path,
            log_path=self.log_path,
            now=lambda: NOW,
            sender=lambda content, user_id: None,
        )
        self.assertEqual(result, 0)
        self.config_path.write_text("bad config", encoding="utf-8")
        self.assertEqual(self.run_hook(event(), lambda content, user_id: None), 0)
        self.config_path.unlink()
        project = Project(normalize_root(r"D:\work\DemoProject"), "DemoProject", True, None)
        save_config(self.config_path, Config("ding-user-01", (project,)), None)
        self.assertEqual(self.run_hook(event(), lambda content, user_id: (_ for _ in ()).throw(RuntimeError("CANARY"))), 0)

    def test_mcp_error_maps_to_fixed_status_code(self) -> None:
        def sender(content: str, user_id: str) -> None:
            raise McpDeliveryError("TOOL_ERROR")

        self.assertEqual(self.run_hook(event(), sender), 0)
        line = self.log_path.read_text(encoding="utf-8").strip()
        self.assertRegex(line, r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:]{8} \+0800 [0-9a-f]{12} MCP_TOOL_ERROR$")

    def test_log_is_sanitized(self) -> None:
        canaries = [
            "ding-user-01",
            r"D:\work\DemoProject",
            "REPLY-CANARY",
            "FULLSESSION-CANARY-12345678",
            "ERROR-CANARY",
            "MCP-RESPONSE-CANARY",
        ]

        def sender(content: str, user_id: str) -> None:
            raise RuntimeError("ERROR-CANARY MCP-RESPONSE-CANARY")

        private_event = event(
            session_id="FULLSESSION-CANARY-12345678",
            last_assistant_message="REPLY-CANARY",
        )
        self.assertEqual(self.run_hook(private_event, sender), 0)
        log = self.log_path.read_text(encoding="utf-8")
        self.assertIn("SEND_FAILED", log)
        for canary in canaries:
            self.assertNotIn(canary, log)


if __name__ == "__main__":
    unittest.main()
