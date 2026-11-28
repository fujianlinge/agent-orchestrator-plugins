from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


PLUGIN_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = PLUGIN_ROOT / "scripts" / "governance" / "invoke-hook.ps1"
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")


@unittest.skipUnless(POWERSHELL, "PowerShell is required")
class InvokeHookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.plugin_root = self.base / "plugin root"
        runtime = self.plugin_root / "scripts" / "governance" / "runtime"
        runtime.mkdir(parents=True)
        (runtime / "hook.py").write_text(
            """from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument('mode')
parser.add_argument('--config')
args = parser.parse_args()
payload = json.load(sys.stdin)
print(json.dumps({'echo': payload, 'source': str(Path(__file__).resolve()), 'mode': args.mode}, ensure_ascii=False))
""",
            encoding="utf-8",
        )
        (runtime / "python_probe.py").write_text(
            "import sys\nraise SystemExit(0 if sys.version_info >= (3, 10) else 1)\n",
            encoding="utf-8",
        )
        self.fake_bin = self.base / "fake-bin"
        self.fake_bin.mkdir()
        self.user_profile = self.base / "profile"
        self.user_profile.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _environment(self, *, with_python: bool) -> dict[str, str]:
        environment = os.environ.copy()
        environment["CLAUDE_PLUGIN_ROOT"] = str(self.plugin_root)
        environment["USERPROFILE"] = str(self.user_profile)
        environment["HOME"] = str(self.user_profile)
        environment["PATH"] = str(self.fake_bin)
        environment["PYTHONUTF8"] = "1"
        if with_python:
            environment["TEST_REAL_PYTHON"] = sys.executable
            (self.fake_bin / "python.cmd").write_text("@echo off\r\nexit /b 77\r\n", encoding="ascii")
            (self.fake_bin / "py.cmd").write_text(
                "@echo off\r\n"
                "if not \"%~1\"==\"-3\" exit /b 78\r\n"
                "shift\r\n"
                "\"%TEST_REAL_PYTHON%\" %1 %2 %3 %4 %5 %6 %7 %8 %9\r\n",
                encoding="ascii",
            )
        return environment

    def _run(self, payload: dict[str, object], *, with_python: bool, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(LAUNCHER)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd or self.base,
            env=self._environment(with_python=with_python),
            timeout=20,
            check=False,
        )

    def test_launcher_uses_working_py_when_python_alias_is_broken(self) -> None:
        completed = self._run({"message": "回退成功"}, with_python=True)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["echo"]["message"], "回退成功")

    def test_launcher_preserves_utf8_stdin_and_json_stdout(self) -> None:
        payload = {"hook_event_name": "测试", "nested": {"内容": "完成✓"}}

        completed = self._run(payload, with_python=True)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        output = json.loads(completed.stdout)
        self.assertEqual(output["echo"], payload)
        self.assertEqual(output["mode"], "hook")

    def test_launcher_missing_python_fails_open(self) -> None:
        completed = self._run({"safe": True}, with_python=False)

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        launcher = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn("ProcessStartInfo", launcher)
        self.assertIn("AddSeconds(10)", launcher)
        self.assertIn("WaitForExit($remainingMilliseconds)", launcher)

        hooks = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        governance_commands = [
            command
            for groups in hooks["hooks"].values()
            for group in groups
            for command in group["hooks"]
            if "governance/invoke-hook.ps1" in "/".join(command.get("args", []))
        ]
        self.assertTrue(governance_commands)
        self.assertTrue(all(command.get("timeout") == 10 for command in governance_commands))

    def test_hung_python_probe_is_bounded(self) -> None:
        environment = self._environment(with_python=False)
        marker = self.base / "child.pid"
        sleeper = self.base / "sleep.py"
        sleeper.write_text(
            "import os, time\nfrom pathlib import Path\n"
            "Path(os.environ['TEST_PID_FILE']).write_text(str(os.getpid()))\ntime.sleep(60)\n",
            encoding="utf-8",
        )
        environment.update(TEST_REAL_PYTHON=sys.executable, TEST_SLEEP_SCRIPT=str(sleeper), TEST_PID_FILE=str(marker))
        (self.fake_bin / "python.cmd").write_text(
            '@echo off\r\n"%TEST_REAL_PYTHON%" "%TEST_SLEEP_SCRIPT%"\r\n', encoding="ascii"
        )
        started = time.monotonic()
        completed = subprocess.run(
            [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(LAUNCHER)],
            input='{}', capture_output=True, text=True, encoding="utf-8",
            errors="replace", cwd=self.base, env=environment, timeout=14,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertLess(time.monotonic() - started, 12)
        self.assertTrue(marker.exists(), "the shim must have started its child")
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x100000, False, int(marker.read_text()))
        if handle:
            try:
                self.assertEqual(kernel.WaitForSingleObject(handle, 1000), 0, "timed-out child survived")
            finally:
                kernel.CloseHandle(handle)

    def test_launcher_uses_plugin_root_not_project_copy(self) -> None:
        project = self.base / "project copy"
        wrong_runtime = project / "scripts" / "governance" / "runtime"
        wrong_runtime.mkdir(parents=True)
        (wrong_runtime / "hook.py").write_text("raise SystemExit('WRONG COPY')\n", encoding="utf-8")

        completed = self._run({"source": "plugin"}, with_python=True, cwd=project)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        output = json.loads(completed.stdout)
        self.assertEqual(Path(output["source"]), (self.plugin_root / "scripts/governance/runtime/hook.py").resolve())
        self.assertNotIn(str(project), completed.stdout)

if __name__ == "__main__":
    unittest.main()
