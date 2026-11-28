#!/usr/bin/env python3
"""Run every test tree in an isolated interpreter.

The plugin intentionally keeps each runtime self-contained so that its
scripts can run directly from Claude hooks. Several runtimes therefore use
the same top-level module names (for example ``project_config`` and
``manage``). Running all test trees in one pytest interpreter makes those
unrelated modules collide in ``sys.modules``. Isolating each tree matches
the way the runtimes execute in production and still gives one release-gate
command for the complete suite.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TEST_DIRS = (
    PLUGIN_ROOT / "scripts" / "governance" / "tests",
    PLUGIN_ROOT / "scripts" / "notifications" / "dingtalk" / "tests",
    PLUGIN_ROOT / "scripts" / "notifications" / "mail" / "tests",
    PLUGIN_ROOT / "scripts" / "permissions" / "tests",
)


def main() -> int:
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    failures: list[Path] = []

    for test_dir in TEST_DIRS:
        print(f"=== {test_dir.relative_to(PLUGIN_ROOT)} ===", flush=True)
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                str(test_dir),
            ],
            cwd=PLUGIN_ROOT,
            env=environment,
            check=False,
        )
        if completed.returncode != 0:
            failures.append(test_dir)

    if failures:
        rendered = ", ".join(str(path.relative_to(PLUGIN_ROOT)) for path in failures)
        print(f"FAILED TEST TREES: {rendered}", file=sys.stderr)
        return 1

    print(f"PASS: {len(TEST_DIRS)} isolated test trees")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
