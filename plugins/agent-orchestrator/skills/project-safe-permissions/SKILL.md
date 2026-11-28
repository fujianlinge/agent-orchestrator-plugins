---
name: project-safe-permissions
description: 手动检查、启用、停用或恢复 Claude Code 项目的安全免确认规则。Use only when the user explicitly asks to reduce project approval prompts.
disable-model-invocation: true
argument-hint: "[status|preview|enable|disable|restore-backup 项目路径]"
---

# 项目安全免确认（手动配置）

本技能只修改用户明确选择的项目中的 `.claude/settings.local.json`。它不会修改全局权限，不会复制其他项目的机器路径，也不会允许推送、强制重置、清理或整库恢复等危险 Git 操作。

## 固定流程

严格按以下顺序执行，不得跳步：

1. 运行 `status` 查看当前状态。
2. 运行 `preview` 展示将新增的安全 Git 规则和现有高风险宽泛授权。
3. 让用户在**可见终端**核对并确认；不得把本地确认改成聊天中的代答。
4. 用户本地确认后运行 `enable`。若检测到宽泛 Bash 授权，必须由可见终端再次确认收窄后才能继续。
5. 告知用户保存工作、**完全退出**所有 Claude Code / VS Code Claude 窗口后重新打开，使新权限稳定生效。

安全规则只能减少常见项目内编辑和 Git 检查/提交的提示，**不能消除所有确认**。访问 `.git` 等受保护路径、网络请求、危险命令和规则之外的复合命令仍可能要求确认。

## 运行入口

Windows 可见管理脚本：`${CLAUDE_PLUGIN_ROOT}/skills/project-safe-permissions/scripts/manage-visible.ps1`。

```powershell
& "${CLAUDE_PLUGIN_ROOT}/skills/project-safe-permissions/scripts/manage-visible.ps1" -Action status -Project "D:\path\to\project"
& "${CLAUDE_PLUGIN_ROOT}/skills/project-safe-permissions/scripts/manage-visible.ps1" -Action preview -Project "D:\path\to\project"
& "${CLAUDE_PLUGIN_ROOT}/skills/project-safe-permissions/scripts/manage-visible.ps1" -Action enable -Project "D:\path\to\project"
& "${CLAUDE_PLUGIN_ROOT}/skills/project-safe-permissions/scripts/manage-visible.ps1" -Action disable -Project "D:\path\to\project"
& "${CLAUDE_PLUGIN_ROOT}/skills/project-safe-permissions/scripts/manage-visible.ps1" -Action restore-backup -Project "D:\path\to\project"
```

`disable` 只移除本工具实际添加并记录的规则，保留用户之后增加的配置。`restore-backup` 会整体恢复启用前的备份，必须再次在本地终端确认。

提交说明必须直接使用 `git commit -m "标题" -m "正文"`；不得在 `.git` 中创建、编辑或删除临时提交消息文件。

