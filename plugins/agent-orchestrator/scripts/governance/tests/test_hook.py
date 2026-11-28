from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))

import hook as hook_module  # noqa: E402
from hook import event_handler, load_state, save_state, state_directory, state_file  # noqa: E402
from project_config import (  # noqa: E402
    GuardConfig,
    GuardDefaults,
    ProjectEntry,
    normalize_root,
    save_config,
)


class HookRoutingTests(unittest.TestCase):
    def _write_config(self, path: Path, *entries: ProjectEntry) -> None:
        save_config(path, GuardConfig(1, GuardDefaults(), tuple(entries)))

    @staticmethod
    def _event(cwd: str, **changes: object) -> dict[str, object]:
        event: dict[str, object] = {
            "hook_event_name": "PreCompact",
            "cwd": cwd,
            "session_id": "session-routing-01",
            "trigger": "auto",
        }
        event.update(changes)
        return event

    def test_disabled_project_has_no_output_or_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            config_path = base / "guard.json"
            self._write_config(config_path, ProjectEntry(normalize_root(r"D:\work\App"), False))

            result = event_handler(self._event(r"D:\work\App\src"), config_path=config_path, temp_root=base)

            self.assertIsNone(result)
            self.assertFalse((base / "claude-governance").exists())

    def test_hook_script_runs_without_pythonpath(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            completed = subprocess.run(
                [sys.executable, str(RUNTIME / "hook.py"), "hook", "--config", str(Path(td) / "missing.json")],
                input="{}",
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=td,
                check=False,
            )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "")

    def test_unrelated_project_has_no_output_or_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            config_path = base / "guard.json"
            self._write_config(config_path, ProjectEntry(normalize_root(r"D:\work\App"), True))

            result = event_handler(self._event(r"E:\other\Repo"), config_path=config_path, temp_root=base)

            self.assertIsNone(result)
            self.assertFalse((base / "claude-governance").exists())


class CompactionTests(unittest.TestCase):
    PROJECT = r"D:\work\App"
    SESSION = "session-compaction-01"

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.config_path = self.base / "guard.json"
        save_config(
            self.config_path,
            GuardConfig(
                1,
                GuardDefaults(auto_compact_threshold=2, window_seconds=600),
                (ProjectEntry(normalize_root(self.PROJECT), True),),
            ),
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _event(self, trigger: str = "auto") -> dict[str, object]:
        return {
            "hook_event_name": "PreCompact",
            "cwd": self.PROJECT,
            "session_id": self.SESSION,
            "trigger": trigger,
        }

    def _state(self) -> dict[str, object]:
        directory = state_directory(self.PROJECT, self.base)
        return load_state(state_file(directory, self.SESSION))

    def test_manual_compact_is_ignored(self) -> None:
        result = event_handler(
            self._event(trigger="manual"),
            config_path=self.config_path,
            temp_root=self.base,
            now=1000.0,
        )

        self.assertIsNone(result)
        self.assertEqual(self._state(), {})

    def test_two_auto_compacts_in_600_seconds_require_handoff(self) -> None:
        first = event_handler(self._event(), config_path=self.config_path, temp_root=self.base, now=1000.0)
        second = event_handler(self._event(), config_path=self.config_path, temp_root=self.base, now=1599.0)

        self.assertIsNone(first)
        self.assertIsNone(second)
        state = self._state()
        self.assertEqual(state["status"], "SESSION_HANDOFF_REQUIRED")
        self.assertEqual(state["reason"], "RAPID_AUTO_COMPACTION")
        self.assertEqual(state["auto_compacts"], [1000.0, 1599.0])

    def test_old_auto_compaction_does_not_count(self) -> None:
        event_handler(self._event(), config_path=self.config_path, temp_root=self.base, now=1000.0)
        event_handler(self._event(), config_path=self.config_path, temp_root=self.base, now=1601.0)
        state = self._state()
        self.assertEqual(state["status"], "NORMAL")
        self.assertEqual(state["auto_compacts"], [1601.0])

        for offset in range(11):
            event_handler(
                self._event(),
                config_path=self.config_path,
                temp_root=self.base,
                now=1700.0 + offset,
            )
        self.assertEqual(len(self._state()["auto_compacts"]), 10)


class HookLifecycleTests(unittest.TestCase):
    PROJECT = r"D:\work\App"
    OTHER_PROJECT = r"E:\work\Other"
    SESSION = "session-lifecycle-01"

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.config_path = self.base / "guard.json"
        save_config(
            self.config_path,
            GuardConfig(
                1,
                GuardDefaults(),
                (
                    ProjectEntry(normalize_root(self.PROJECT), True),
                    ProjectEntry(normalize_root(self.OTHER_PROJECT), True),
                ),
            ),
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _event(self, name: str, **changes: object) -> dict[str, object]:
        event: dict[str, object] = {
            "hook_event_name": name,
            "cwd": self.PROJECT,
            "session_id": self.SESSION,
        }
        event.update(changes)
        return event

    def _path(self, project: str | None = None, session: str | None = None) -> Path:
        return state_file(
            state_directory(project or self.PROJECT, self.base),
            session or self.SESSION,
        )

    def _state(self, project: str | None = None, session: str | None = None) -> dict[str, object]:
        return load_state(self._path(project, session))

    def _handle(self, event: dict[str, object], now: float = 1000.0) -> dict[str, object] | None:
        return event_handler(event, config_path=self.config_path, temp_root=self.base, now=now)

    def _prime_handoff(self) -> None:
        self._handle(self._event("PreCompact", trigger="auto"), now=1000.0)
        self._handle(self._event("PreCompact", trigger="auto"), now=1001.0)

    def test_startup_and_clear_reset_state(self) -> None:
        for source in ("startup", "clear"):
            with self.subTest(source=source):
                self._prime_handoff()
                result = self._handle(self._event("SessionStart", source=source), now=1100.0)
                self.assertIsNone(result)
                self.assertEqual(
                    self._state(),
                    {
                        "version": 1,
                        "status": "NORMAL",
                        "auto_compacts": [],
                        "agents_started": [],
                        "agents_stopped": [],
                        "agent_recovery_required": False,
                    },
                )

    def test_compact_session_start_injects_handoff_context(self) -> None:
        self._prime_handoff()

        result = self._handle(self._event("SessionStart", source="compact"), now=1100.0)

        self.assertIsNotNone(result)
        output = result["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        self.assertIn("SESSION_HANDOFF_REQUIRED", output["additionalContext"])
        self.assertIn("fresh Claude Code session", output["additionalContext"])

    def test_subagent_start_injects_once_per_agent_id(self) -> None:
        event = self._event("SubagentStart", agent_id="worker-secret-id")

        first = self._handle(event, now=1200.0)
        second = self._handle(event, now=1201.0)

        self.assertIsNotNone(first)
        self.assertIn("SUBAGENT_CONTEXT_BUDGET", first["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(second)
        text = self._path().read_text(encoding="utf-8")
        self.assertNotIn("worker-secret-id", text)
        self.assertEqual(len(self._state()["agents_started"]), 1)

    def test_subagent_stop_records_only_anonymous_evidence(self) -> None:
        result = self._handle(
            self._event("SubagentStop", agent_id="worker-secret-id", last_assistant_message="PRIVATE"),
            now=1300.0,
        )

        self.assertIsNone(result)
        digest = hashlib.sha256("worker-secret-id".encode("utf-8")).hexdigest()[:12]
        self.assertEqual(self._state()["agents_stopped"], [{"agent_hash": digest, "at": 1300}])
        text = self._path().read_text(encoding="utf-8")
        self.assertNotIn("worker-secret-id", text)
        self.assertNotIn("PRIVATE", text)

    def test_stopfailure_marks_main_session_overflow(self) -> None:
        result = self._handle(
            self._event("StopFailure", error_details="request failed: max_prompt_tokens exceeded"),
            now=1400.0,
        )

        self.assertIsNone(result)
        state = self._state()
        self.assertEqual(state["status"], "SESSION_HANDOFF_REQUIRED")
        self.assertEqual(state["reason"], "SESSION_PROMPT_TOKEN_OVERFLOW")

    def test_child_failure_sets_recovery_without_freezing_parent(self) -> None:
        result = self._handle(
            self._event(
                "PostToolUseFailure",
                tool_name="Agent",
                error="child context_length exceeded",
            ),
            now=1500.0,
        )

        self.assertIsNotNone(result)
        self.assertIn("AGENT_RECOVERY_REQUIRED", result["hookSpecificOutput"]["additionalContext"])
        state = self._state()
        self.assertEqual(state["status"], "NORMAL")
        self.assertTrue(state["agent_recovery_required"])
        self.assertEqual(state["last_agent_failure"], "CHILD_PROMPT_TOKEN_OVERFLOW")

    def test_posttool_success_can_detect_wrapped_child_failure(self) -> None:
        result = self._handle(
            self._event(
                "PostToolUse",
                tool_name="Task",
                tool_response={"status": "failed", "message": "total prompt tokens exceeded"},
            ),
            now=1550.0,
        )

        self.assertIsNotNone(result)
        self.assertTrue(self._state()["agent_recovery_required"])

    def test_handoff_denies_only_agent_and_task(self) -> None:
        self._prime_handoff()

        for tool in ("Agent", "Task"):
            with self.subTest(tool=tool):
                result = self._handle(self._event("PreToolUse", tool_name=tool), now=1600.0)
                self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self._handle(self._event("PreToolUse", tool_name="Bash"), now=1600.0))

    def test_corrupt_state_fails_open(self) -> None:
        self._path().parent.mkdir(parents=True, exist_ok=True)
        self._path().write_text("{not-json", encoding="utf-8")

        result = self._handle(self._event("PreToolUse", tool_name="Agent"), now=1700.0)

        self.assertIsNone(result)

    def test_valid_json_with_forged_status_or_unknown_fields_fails_open(self) -> None:
        self._path().parent.mkdir(parents=True, exist_ok=True)
        self._path().write_text(
            '{"version":1,"status":"SESSION_HANDOFF_REQUIRED",'
            '"auto_compacts":[],"agents_started":[],"agents_stopped":[],'
            '"agent_recovery_required":false,"private_prompt":"do not persist"}',
            encoding="utf-8",
        )

        result = self._handle(self._event("PreToolUse", tool_name="Agent"), now=1700.0)

        self.assertIsNone(result)
        self.assertEqual(load_state(self._path()), {})
        self._handle(self._event("SubagentStart", agent_id="safe-agent"), now=1701.0)
        self.assertNotIn("private_prompt", self._path().read_text(encoding="utf-8"))

    def test_concurrent_duplicate_subagent_start_injects_once(self) -> None:
        event = self._event("SubagentStart", agent_id="parallel-agent")
        ready = threading.Barrier(2)
        original_save = save_state

        def slow_save(path: Path, state: dict[str, object]) -> None:
            time.sleep(0.1)
            original_save(path, state)

        def run() -> dict[str, object] | None:
            ready.wait(timeout=2)
            try:
                return self._handle(event, now=1750.0)
            except OSError:
                return {"unexpected_state_write_error": True}

        with patch.object(hook_module, "save_state", side_effect=slow_save):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: run(), range(2)))

        self.assertFalse(any(result and result.get("unexpected_state_write_error") for result in results))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(len(self._state()["agents_started"]), 1)

    def test_concurrent_compaction_and_lifecycle_updates_are_merged(self) -> None:
        ready = threading.Barrier(2)
        original_save = save_state

        def slow_save(path: Path, state: dict[str, object]) -> None:
            time.sleep(0.1)
            original_save(path, state)

        events = (
            (self._event("PreCompact", trigger="auto"), 1760.0),
            (self._event("SubagentStop", agent_id="parallel-agent"), 1761.0),
        )

        def run(item: tuple[dict[str, object], float]) -> None:
            ready.wait(timeout=2)
            self._handle(item[0], now=item[1])

        with patch.object(hook_module, "save_state", side_effect=slow_save):
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(run, events))

        state = self._state()
        self.assertEqual(state["auto_compacts"], [1760.0])
        self.assertEqual(len(state["agents_stopped"]), 1)

    def test_separate_sessions_and_projects_are_isolated(self) -> None:
        self._prime_handoff()

        self.assertEqual(self._state()["status"], "SESSION_HANDOFF_REQUIRED")
        self.assertEqual(self._state(session="session-other"), {})
        self.assertEqual(self._state(project=self.OTHER_PROJECT), {})
        other = self._event("PreToolUse", cwd=self.OTHER_PROJECT, tool_name="Agent")
        self.assertIsNone(self._handle(other, now=1800.0))

    def test_state_contains_no_raw_diagnostic_text(self) -> None:
        canaries = [
            "raw-secret-error",
            "person@example.com",
            r"D:\private\source.kt",
            "assistant-private-reply",
        ]
        self._handle(
            self._event(
                "PostToolUseFailure",
                tool_name="Agent",
                error=f"context.window {canaries[0]}",
                error_details=canaries[1],
                tool_response={"path": canaries[2]},
                last_assistant_message=canaries[3],
            ),
            now=1900.0,
        )

        stored = self._path().read_text(encoding="utf-8")
        for canary in canaries:
            self.assertNotIn(canary, stored)


if __name__ == "__main__":
    unittest.main()
