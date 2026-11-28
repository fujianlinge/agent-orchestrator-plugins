---
name: subagent-context-guard
description: 手动启用、停用、检查 Claude Code 项目的子代理上下文保护，或执行只读 worktree 审计。Use only when the user explicitly asks to configure or inspect Context Guard.
disable-model-invocation: true
argument-hint: "[enable|disable|status|audit-worktrees 项目路径]"
---

# Claude Code 子代理上下文保护（手动配置）

本技能只做一次性、逐项目配置和只读检查。安装插件不会自动给任何项目启用 Context Guard；执行 `enable` 后，插件 Hook 才会在该项目的 Claude Code 生命周期事件上自动运行，无需每次调用本技能。

## 自动边界

- Hook 自动记录短时间内的自动压缩、注入精简的子代理上下文预算，并在当前主会话明确需要交接时只拒绝新的 `Agent` / `Task` 派发。
- 大模型仍负责判断是否需要子代理、如何拆分任务、如何保存交接以及是否重试。Guard 不主动创建子代理，不自动重试、合并、删除、重置、清理 worktree，也不修改权限。
- 子代理溢出只给主会话恢复提示，不冻结健康的主会话。配置或状态损坏时默认放行。
- 状态只保存固定枚举、时间戳和匿名哈希，不保存提示词、回复、错误原文、账号、凭据或源码路径。

## 运行入口

Windows 可见管理脚本：`${CLAUDE_PLUGIN_ROOT}/skills/subagent-context-guard/scripts/manage-visible.ps1`。

对用户明确指定的项目根执行：

```powershell
& "${CLAUDE_PLUGIN_ROOT}/skills/subagent-context-guard/scripts/manage-visible.ps1" -Action status -Project "D:\path\to\project"
& "${CLAUDE_PLUGIN_ROOT}/skills/subagent-context-guard/scripts/manage-visible.ps1" -Action enable -Project "D:\path\to\project"
& "${CLAUDE_PLUGIN_ROOT}/skills/subagent-context-guard/scripts/manage-visible.ps1" -Action audit-worktrees -Project "D:\path\to\project"
& "${CLAUDE_PLUGIN_ROOT}/skills/subagent-context-guard/scripts/manage-visible.ps1" -Action disable -Project "D:\path\to\project"
```

固定流程：先 `status`，用户明确要求后再 `enable`；需要检查 worktree 时使用 `audit-worktrees`；不再需要时执行 `disable`。`disable` 只关闭这个项目的 Context Guard，保留邮件、钉钉和其他项目设置，并恢复该项目未启用 Guard 时的行为。

`audit-worktrees` 只读取 worktree、状态、引用和相对基线提交数。`REVIEW_ELIGIBLE_NOT_DELETE_APPROVED` 仍不代表允许删除；不得据此自动执行 worktree remove、branch delete、reset、clean、checkout 或 merge。自定义基线可追加 `-BaseBranch <branch>`，无法确认基线时按 `BLOCKED_UNVERIFIED` 处理。

## 更新插件前

替换或安装新版 Plugin 前，必须让用户保存工作并**完全退出所有 Claude Code / VS Code Claude 窗口**。用户没有明确确认完全退出时，只准备安装包，不热替换正在使用的插件。重新打开后再对目标项目运行 `status` 验证。
