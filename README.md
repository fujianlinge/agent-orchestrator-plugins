# Agent Orchestrator Marketplace

Independent Claude Code marketplace for the `agent-orchestrator` plugin.
It packages orchestration skills, specialist agents, project-scoped
notification tools, context governance, and reversible safe permissions.

Version 2.3.0 includes 11 skills and 4 agents. New skill commands:

```text
/agent-orchestrator:gemini-frontend-design Build a polished interface for this project
/agent-orchestrator:deep-research Research this topic and cite primary sources
```

These are instruction-based skills: Gemini Frontend Design does not require a
Gemini API key or invoke a Gemini model. Deep Research uses the host's available
search, browsing and subagent tools, with direct research as a fallback when
subagents are unavailable.

## Install from Git

For a new installation, open a system terminal (PowerShell, macOS Terminal,
or the VS Code integrated terminal) and run these commands in order:

```powershell
claude plugin marketplace add fujianlinge/agent-orchestrator-plugins
claude plugin install agent-orchestrator@agent-orchestrator-local --scope user
claude plugin list
```

These are terminal commands, not chat messages. Restart Claude Code or its
VS Code extension after installation.

If the chat says "/plugin isn't available in this environment", use the terminal
commands above. That message means the current chat surface does not expose the
plugin command; it is not a repository download failure. This bundle is a
Claude Code plugin, not a universal plugin for ordinary web chat or Codex.

In an interactive Claude Code terminal session that supports /plugin, the
equivalent chat commands are:

```text
/plugin marketplace add fujianlinge/agent-orchestrator-plugins
/plugin install agent-orchestrator@agent-orchestrator-local
```

Recent CLI versions also support this one-step terminal form:

```powershell
claude plugin install agent-orchestrator --marketplace fujianlinge/agent-orchestrator-plugins --scope user
```

If the shell cannot find `claude`, install Claude Code first and reopen the
terminal. See the [official installation guide](https://code.claude.com/docs/en/setup)
and [plugin installation documentation](https://code.claude.com/docs/en/discover-plugins).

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

Existing users can refresh and upgrade their installation with:

```powershell
claude plugin marketplace update agent-orchestrator-local
claude plugin update agent-orchestrator@agent-orchestrator-local
```

Restart Claude Code or its VS Code extension after upgrading.

```powershell
py -3 .\plugins\agent-orchestrator\scripts\check_structure.py
py -3 .\plugins\agent-orchestrator\scripts\run_tests.py
claude plugin validate .
claude plugin validate .\plugins\agent-orchestrator
```
