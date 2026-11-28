from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))

from project_config import (  # noqa: E402
    GuardConfig,
    GuardDefaults,
    ProjectEntry,
    load_config,
    normalize_root,
    resolve_project,
    save_config,
    set_project,
)


class ProjectConfigTests(unittest.TestCase):
    def test_missing_config_is_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            config = load_config(Path(td) / "missing.json")

        self.assertEqual(config, GuardConfig(1, GuardDefaults(), ()))
        self.assertIsNone(resolve_project(r"D:\work\App", config.projects))

    def test_invalid_version_is_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "guard.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 2,
                        "defaults": {"autoCompactThreshold": 9, "windowSeconds": 9},
                        "projects": [{"root": r"D:\work\App", "enabled": True}],
                    }
                ),
                encoding="utf-8",
            )
            config = load_config(path)

        self.assertEqual(config, GuardConfig(1, GuardDefaults(), ()))

    def test_longest_enabled_root_wins(self) -> None:
        parent = ProjectEntry(normalize_root(r"D:\work\App"), True)
        child = ProjectEntry(normalize_root(r"D:\work\App\module"), True)

        self.assertEqual(resolve_project(r"d:\WORK\APP\MODULE\src", (parent, child)), child)
        self.assertEqual(resolve_project(r"D:\work\App\other", (parent, child)), parent)
        self.assertIsNone(resolve_project(r"D:\work\Apple", (parent, child)))

    def test_disabled_child_overrides_enabled_parent(self) -> None:
        parent = ProjectEntry(normalize_root(r"D:\work\App"), True)
        child = ProjectEntry(normalize_root(r"D:\work\App\private"), False)

        self.assertEqual(resolve_project(r"D:\work\App\private\src", (parent, child)), child)
        self.assertFalse(resolve_project(r"D:\work\App\private\src", (parent, child)).enabled)

    def test_windows_roots_are_case_insensitive(self) -> None:
        entry = ProjectEntry(normalize_root(r"D:\Work\MixedCase"), True)

        self.assertEqual(normalize_root("d:\\work\\mixedcase\\"), entry.root)
        self.assertEqual(resolve_project(r"d:\WORK\MIXEDCASE\src", (entry,)), entry)

    def test_set_project_replaces_duplicate_root(self) -> None:
        original = GuardConfig(
            1,
            GuardDefaults(3, 900),
            (ProjectEntry(normalize_root(r"D:\work\App"), True),),
        )

        updated = set_project(original, "d:\\WORK\\APP\\", False)

        self.assertEqual(updated.defaults, original.defaults)
        self.assertEqual(updated.projects, (ProjectEntry(normalize_root(r"D:\work\App"), False),))

    def test_save_is_parseable_and_uses_atomic_replace(self) -> None:
        config = GuardConfig(
            1,
            GuardDefaults(4, 1200),
            (ProjectEntry(normalize_root(r"D:\work\App"), True),),
        )
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "guard.json"
            with patch("project_config.os.replace", wraps=__import__("os").replace) as replace:
                save_config(path, config)

            self.assertEqual(load_config(path), config)
            self.assertEqual(replace.call_count, 1)
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["version"], 1)
            self.assertEqual(raw["defaults"]["autoCompactThreshold"], 4)
            self.assertEqual(raw["defaults"]["windowSeconds"], 1200)
            self.assertEqual(raw["projects"], [{"root": normalize_root(r"D:\work\App"), "enabled": True}])
            self.assertEqual(list(path.parent.glob(".project-context-guard-*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
