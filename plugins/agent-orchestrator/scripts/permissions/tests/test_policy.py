import copy
import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "runtime"


def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class PolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = load_module("safe_permissions_policy", "policy.py")

    def test_safe_rule_inventory_is_narrow_and_complete(self):
        self.assertEqual(
            self.policy.SAFE_ALLOW_RULES,
            (
                "Bash(git status *)",
                "Bash(git diff *)",
                "Bash(git add *)",
                "Bash(git commit *)",
                "Bash(git log *)",
                "Bash(git show *)",
                "Bash(git rev-parse *)",
            ),
        )
        self.assertEqual(
            self.policy.SAFE_DENY_RULES,
            (
                "Bash(git push *)",
                "Bash(git reset --hard *)",
                "Bash(git clean *)",
                "Bash(git checkout -- *)",
                "Bash(git restore .)",
                "Bash(git restore --staged .)",
            ),
        )

    def test_merge_preserves_unrelated_growthpoints_style_fields_and_deduplicates(self):
        original = {
            "env": {"EXAMPLE": "kept"},
            "hooks": {"Stop": [{"hooks": []}]},
            "unknown": {"nested": True},
            "permissions": {
                "allow": ["WebFetch(domain:docs.anthropic.com)", "Bash(git status *)", "Bash(git status *)"],
                "deny": ["Read(./secrets/**)"],
                "defaultMode": "default",
                "extra": "kept",
            },
        }
        untouched = copy.deepcopy(original)
        plan = self.policy.build_merge_plan(original, remove_unsafe=False)
        self.assertFalse(plan.blocked)
        self.assertEqual(original, untouched)
        self.assertEqual(plan.settings["env"], original["env"])
        self.assertEqual(plan.settings["hooks"], original["hooks"])
        self.assertEqual(plan.settings["unknown"], original["unknown"])
        self.assertEqual(plan.settings["permissions"]["extra"], "kept")
        self.assertEqual(plan.settings["permissions"]["allow"].count("Bash(git status *)"), 1)
        self.assertEqual(plan.settings["permissions"]["defaultMode"], "acceptEdits")

    def test_broad_bash_and_bypass_mode_block_until_explicit_removal(self):
        settings = {
            "permissions": {
                "allow": ["Bash", "Bash(*)", "Bash(git status *)"],
                "defaultMode": "bypassPermissions",
            }
        }
        self.assertEqual(
            self.policy.detect_unsafe_permissions(settings),
            ("Bash", "Bash(*)", "defaultMode:bypassPermissions"),
        )
        blocked = self.policy.build_merge_plan(settings, remove_unsafe=False)
        self.assertTrue(blocked.blocked)
        self.assertEqual(blocked.status, "UNSAFE_EXISTING_ALLOW")
        narrowed = self.policy.build_merge_plan(settings, remove_unsafe=True)
        self.assertFalse(narrowed.blocked)
        self.assertNotIn("Bash", narrowed.settings["permissions"]["allow"])
        self.assertNotIn("Bash(*)", narrowed.settings["permissions"]["allow"])
        self.assertEqual(narrowed.settings["permissions"]["defaultMode"], "acceptEdits")

    def test_invalid_permissions_shape_is_rejected(self):
        for value in ([], "all", {"allow": "Bash(git status *)"}, {"deny": "x"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.policy.build_merge_plan({"permissions": value}, remove_unsafe=False)


if __name__ == "__main__":
    unittest.main()

