# Changelog

## 2.3.0 — 2026-12-08

- Add the supplied gemini-frontend-design and deep-research skills unchanged,
  preserving their metadata and Apache-2.0 license.
- Include third-party notices and a copy of Apache License 2.0.
- Expand package checks and documentation to cover all 11 skills; retain the
  existing four agents, notification channels, governance and permission tools.

## 2.2.0 — 2026-10-13

- Add a manual-only `project-safe-permissions` Skill with preview, explicit local confirmation, per-project backup, precise disable, and full backup restore.
- Use a compact, project-neutral rule profile without copying machine paths or broad Bash authorization.
- Add Marketplace, Plugin-root, and complete team-bundle distributions with deterministic archive and secret-hygiene checks.
- Require direct `git commit -m "title" -m "body"` usage and prohibit commit-message temporary files under protected `.git` paths.

## 2.1.0 — 2026-10-13

- Add a manual-only, per-project `subagent-context-guard` Skill backed by automatic Claude Code lifecycle Hooks after opt-in.
- Detect rapid automatic compaction and main-session prompt-token overflow, then deny only new `Agent` / `Task` dispatch until a fresh-session handoff.
- Keep child-agent overflow observational: notify the healthy parent to inspect evidence and retry only a smaller task when justified.
- Store only schema-validated enums, timestamps, and anonymous hashes in locked, isolated OS-temp state; malformed, forged, or concurrently updated state fails open without retaining unknown fields.
- Add a read-only worktree audit with configured/remote/`main`/`master` base discovery and no cleanup, reset, checkout, merge, deletion, or permission changes.
- Preserve the existing asynchronous mail and DingTalk notification handlers unchanged while adding synchronous 10-second Governance handlers.
- Bound interpreter discovery and cleanup within the same Hook deadline, and bootstrap same-directory runtime imports explicitly for long extracted Windows paths.
- Add offline tests for project routing, concurrent lifecycle idempotency, privacy, UTF-8 Windows launch, bounded Python discovery, fallback behavior, worktree non-mutation, and Hook coexistence.

## 2.0.1 — 2026-10-11

- Preserve Claude Code Hook JSON as UTF-8 bytes on Windows instead of decoding stdin with the GBK system locale.
- Render DingTalk completion metadata and Claude replies as clean plain text while preserving technical content and the 1500-character limit.
- Add regressions for Chinese input, Markdown headings/lists/emphasis/code, HTML entities, hard breaks, privacy, and package launcher byte preservation.

## 2.0.0 — 2026-10-10

- Add manual-only, per-project Alibaba enterprise mail and DingTalk completion-notification skills.
- Add independent asynchronous `Stop` / `StopFailure` plugin Hooks for both channels; failures remain nonblocking and isolated.
- Migrate the verified Windows notification runtimes, visible local-input launchers, offline regression tests, and direct `sendDingTalkMsg` MCP client.
- Require a real test delivery plus explicit receipt confirmation before activating either channel.
- Store mail security passwords only in Windows Credential Manager; package no credentials, employee numbers, machine paths, or project-specific exceptions.
- Keep the four reusable agents and five prior skills; add an explicit `audit` G6 guard and document manual/automatic routing boundaries.

## 1.3.0 — 2026-10-10

- Add self-contained, manual-only `grill-me` skill (one-question-at-a-time interview; recommendation and impact; no file modification).
- Add self-contained `grill-superpowers` staged workflow (requirements freeze, design approval, implementation, tests, review, evidence-based delivery).
- Optional routing to an **already installed** Superpowers; no hidden third-party dependency or vendored upstream skills.
- Prevent repeated grilling/brainstorming and competing orchestration by clarifying skill ownership and handoff rules.
- Extend static checks to 5 skills and cross-skill guards; extend manual scenario coverage.
- Preserve existing 4 agents and 3 original skill command names.

# CHANGELOG

## 1.2.0 — 2026-10-10

- 对照 Claude Code 官方 2026 文档：内置 Explore/Plan 优先，不再以插件自定义代理代替日常探索。
- 调度流程加入「主会话直做 → 1 代理隔离上下文 → 依赖波次 → 少量安全并行 → 独立复核」选路。
- 新增按需引用的决策表、任务契约及验证规范，压缩主技能的常驻指令负担。
- 并行规则进一步明确跨文件的共享接口冲突、worktree 隔离条件与集成责任；默认不启用实验性 Agent Teams。
- 明确 Plugin Agent 不具备独立的强制安全边界；不借 Skill/Agent 提升权限，也不加入自动 Hooks/MCP。
- 优化四个基础代理的职责和证据回报，使用短描述，减少上下文占用；保留命令名兼容。
- 补充 16 条行为场景测试及独立结构脚本检查。
- 修正全局安装文档，增加本地 Marketplace 的 user-scope 安装包。

## 1.1.0 — 2026-10-10
- 结合任务拆分原则：复杂度、上下文隔离、专业能力、独立并行及不适合拆分的情形。

## 1.0.0 — 2026-10-10
- 基础通用 Plugin，3 Skills、4 Agents。
