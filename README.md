# Agent Orchestrator Marketplace

Independent Claude Code marketplace for the `agent-orchestrator` plugin.
It packages orchestration skills, specialist agents, project-scoped
notification tools, context governance, and reversible safe permissions.

## Install from Git

Run this command in the Claude Code conversation window:

```text
/plugin install agent-orchestrator --marketplace fujianlinge/agent-orchestrator-plugins
```

From a system terminal, install it for the current user with:

```powershell
claude plugin install agent-orchestrator --marketplace fujianlinge/agent-orchestrator-plugins --scope user
```

Mail and DingTalk credentials are intentionally not included. After
installation, run the corresponding plugin skill to configure each channel
on the local machine.

DingTalk also requires an organization-provided HTTPS MCP endpoint supporting
`sendDingTalkMsg`. Set it locally before starting Claude Code:

```powershell
[Environment]::SetEnvironmentVariable('AGENT_ORCHESTRATOR_DINGTALK_ENDPOINT', 'https://YOUR-SERVICE/mcp', 'User')
```

Restart Claude Code after configuration. No organization relay URL or access
identifier is distributed in this repository.

## Release checks

```powershell
py -3 .\plugins\agent-orchestrator\scripts\check_structure.py
py -3 .\plugins\agent-orchestrator\scripts\run_tests.py
claude plugin validate .
claude plugin validate .\plugins\agent-orchestrator
```
