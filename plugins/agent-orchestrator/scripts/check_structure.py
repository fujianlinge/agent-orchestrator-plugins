#!/usr/bin/env python3
"""Zero-dependency package checks; Claude CLI validation remains authoritative."""

from __future__ import annotations

import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_SKILLS = {
    "orchestrate",
    "audit",
    "design-agents",
    "grill-me",
    "grill-superpowers",
    "project-mail-notify",
    "project-dingtalk-notify",
    "subagent-context-guard",
    "project-safe-permissions",
    "gemini-frontend-design",
    "deep-research",
}
MANUAL_SKILLS = {
    "design-agents",
    "grill-me",
    "grill-superpowers",
    "project-mail-notify",
    "project-dingtalk-notify",
    "subagent-context-guard",
    "project-safe-permissions",
}
REQUIRED_AGENTS = {"planner", "implementer", "tester", "reviewer"}
RUNTIME_FILES = {
    "mail": {"credential_store.py", "event.py", "hook.py", "mailer.py", "manage.py", "project_config.py"},
    "dingtalk": {"event.py", "hook.py", "manage.py", "mcp_client.py", "project_config.py"},
}
GOVERNANCE_FILES = {"hook.py", "manage.py", "project_config.py", "python_probe.py", "worktree_audit.py"}
PERMISSION_FILES = {"policy.py", "settings_store.py", "manage.py"}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.DOTALL)
    require(match is not None, f"{path}: missing YAML frontmatter")
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if re.match(r"^[a-z][A-Za-z-]*\s*:", line):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip("\"'")
    return fields, match.group(2)


manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
require(manifest.get("name") == "agent-orchestrator", "Wrong plugin name")
require(manifest.get("version") == "2.3.0", "Wrong plugin version")

skill_inventory = {path.name for path in (ROOT / "skills").iterdir() if path.is_dir()}
agent_inventory = {path.stem for path in (ROOT / "agents").glob("*.md")}
require(skill_inventory == REQUIRED_SKILLS, f"Wrong skill inventory: {sorted(skill_inventory)}")
require(agent_inventory == REQUIRED_AGENTS, f"Wrong agent inventory: {sorted(agent_inventory)}")

for name in REQUIRED_SKILLS:
    metadata, body = frontmatter(ROOT / "skills" / name / "SKILL.md")
    require(metadata.get("name") == name, f"Wrong skill name: {name}")
    require(bool(metadata.get("description")), f"Missing skill description: {name}")
    require(bool(body.strip()), f"Empty skill body: {name}")
    if name in MANUAL_SKILLS:
        require(metadata.get("disable-model-invocation") == "true", f"Manual-only flag missing: {name}")

for name in REQUIRED_AGENTS:
    metadata, body = frontmatter(ROOT / "agents" / f"{name}.md")
    require(metadata.get("name") == name, f"Wrong agent name: {name}")
    require(bool(metadata.get("description")), f"Missing agent description: {name}")
    require(metadata.get("model") == "inherit", f"Agent must inherit model: {name}")
    for forbidden in ("permissionMode", "hooks", "mcpServers"):
        require(forbidden not in metadata, f"Unsupported plugin-agent field {forbidden}: {name}")
    require(bool(body.strip()), f"Empty agent body: {name}")

for name in ("gemini-frontend-design", "deep-research"):
    metadata, _ = frontmatter(ROOT / "skills" / name / "SKILL.md")
    require(metadata.get("license") == "Apache-2.0", f"Third-party license missing: {name}")

audit_text = (ROOT / "skills" / "audit" / "SKILL.md").read_text(encoding="utf-8")
require(all(token in audit_text for token in ("grill-superpowers", "G6", "不得提前触发")), "Audit stage guard missing")

hooks_path = ROOT / "hooks" / "hooks.json"
hooks = json.loads(hooks_path.read_text(encoding="utf-8"))["hooks"]
for event in ("Stop", "StopFailure"):
    require(event in hooks and len(hooks[event]) == 1, f"Wrong hook group for {event}")
    handlers = hooks[event][0].get("hooks", [])
    expected_count = 2 if event == "Stop" else 3
    require(len(handlers) == expected_count, f"Wrong handler count for {event}")
    notifications = handlers[:2]
    rendered = [" ".join(handler.get("args", [])) for handler in notifications]
    require(all(handler.get("type") == "command" and handler.get("async") is True for handler in notifications), f"Notification handlers must be async commands: {event}")
    require(any("-Channel mail" in item for item in rendered), f"Mail handler missing: {event}")
    require(any("-Channel dingtalk" in item for item in rendered), f"DingTalk handler missing: {event}")
    require(all("${CLAUDE_PLUGIN_ROOT}/scripts/notifications/invoke-hook.ps1" in item for item in rendered), f"Plugin-root hook path missing: {event}")

governance_events = {
    "PreCompact",
    "SessionStart",
    "SubagentStart",
    "SubagentStop",
    "StopFailure",
    "PostToolUseFailure",
    "PostToolUse",
    "PreToolUse",
}
for event in governance_events:
    require(event in hooks, f"Governance event missing: {event}")
    governance = [
        handler
        for group in hooks[event]
        for handler in group.get("hooks", [])
        if "${CLAUDE_PLUGIN_ROOT}/scripts/governance/invoke-hook.ps1" in handler.get("args", [])
    ]
    require(len(governance) == 1, f"Wrong Governance handler count: {event}")
    handler = governance[0]
    require(handler.get("type") == "command", f"Governance handler must be a command: {event}")
    require(handler.get("command") == "powershell.exe", f"Governance handler must use PowerShell: {event}")
    require(handler.get("timeout") == 10 and not handler.get("async", False), f"Governance handler timing is wrong: {event}")
require(hooks["PreCompact"][0].get("matcher") == "auto", "PreCompact matcher missing")
for event in ("PostToolUseFailure", "PostToolUse", "PreToolUse"):
    require(hooks[event][0].get("matcher") == "Agent|Task", f"Agent tool matcher missing: {event}")

notify_root = ROOT / "scripts" / "notifications"
require((notify_root / "invoke-hook.ps1").is_file(), "Hook launcher missing")
for channel, expected in RUNTIME_FILES.items():
    runtime = notify_root / channel / "runtime"
    present = {path.name for path in runtime.glob("*.py")}
    require(expected <= present, f"Missing {channel} runtime files: {sorted(expected - present)}")

governance_root = ROOT / "scripts" / "governance"
require((governance_root / "invoke-hook.ps1").is_file(), "Governance Hook launcher missing")
governance_present = {path.name for path in (governance_root / "runtime").glob("*.py")}
require(GOVERNANCE_FILES <= governance_present, f"Missing Governance runtime files: {sorted(GOVERNANCE_FILES - governance_present)}")

permissions_root = ROOT / "scripts" / "permissions"
permissions_present = {path.name for path in (permissions_root / "runtime").glob("*.py")}
require(PERMISSION_FILES <= permissions_present, f"Missing permission runtime files: {sorted(PERMISSION_FILES - permissions_present)}")

for required in (
    "README.md",
    "CHANGELOG.md",
    "LICENSE",
    "licenses/Apache-2.0.txt",
    "THIRD_PARTY_NOTICES.md",
    "tests/scenarios.md",
    "skills/project-mail-notify/scripts/prepare-visible.ps1",
    "skills/project-dingtalk-notify/scripts/manage-visible.ps1",
    "skills/subagent-context-guard/scripts/manage-visible.ps1",
    "skills/project-safe-permissions/scripts/manage-visible.ps1",
    "skills/orchestrate/references/context-guard-recovery.md",
    "scripts/run_tests.py",
):
    require((ROOT / required).is_file(), f"Missing {required}")

for path in ROOT.rglob("*"):
    if not path.is_file():
        continue
    require("__pycache__" not in path.parts and path.suffix.lower() != ".pyc", f"Generated file packaged: {path}")
    require(path.name.lower() not in {
        "settings.json",
        "settings.local.json",
        "project-subagent-context-guard.json",
        "project-mail-notify.json",
        "project-dingtalk-notify.json",
        "safe-permissions-state.json",
    }, f"Project configuration fragment packaged: {path}")
    if path.suffix.lower() in {".md", ".json", ".py", ".ps1"}:
        text = path.read_text(encoding="utf-8")
        machine_marker = "C:" + "\\Users\\"
        project_marker = "Growth" + "Points"
        page_marker = "PAGE" + "-ID"
        require(machine_marker not in text, f"Machine path packaged: {path}")
        require(project_marker not in text, f"Project-specific term packaged: {path}")
        require(page_marker not in text, f"Project-specific scope term packaged: {path}")

print("PASS: v2.3.0, 11 skills, 4 agents, 2 notification channels, 1 governance module, 1 permission module, hooks, docs, licenses, and package hygiene")
