---
name: project-dingtalk-notify
description: 手动配置、测试、启用、检查或停用某个本地 Claude Code 项目的钉钉工作通知。Use only when the user explicitly invokes this skill for per-project DingTalk notifications.
disable-model-invocation: true
argument-hint: "[项目路径或 status|prepare|test|activate|disable]"
---

# Claude Code 项目钉钉通知（手动）

本技能只管理逐项目配置；插件的 `Stop` / `StopFailure` Hook 负责在任务结束时发送工作通知。安装插件不会自动给任何项目发钉钉，每个项目都必须按 `status → prepare → test → 用户确认收到 → activate` 的顺序启用。测试未确认收到时保持停用。

## 调用边界

- 直接调用公共消息推送 MCP 的 `sendDingTalkMsg`；不调用“AI行业情报官”，不使用群机器人，不创建群，也不经由其他智能体。
- 使用者须先在本机用户环境变量 `AGENT_ORCHESTRATOR_DINGTALK_ENDPOINT` 中配置组织提供的 HTTPS MCP 服务地址；服务须支持 `sendDingTalkMsg`。配置后重启 Claude Code 使其继承环境变量。插件不包含公司中继地址或访问标识，未配置时返回 `ENDPOINT_NOT_CONFIGURED`。
- 配置时直接询问：**钉钉工号（例如 38593）**。工号不是群机器人地址；只接受一个单行值。
- 工号只在本机可见终端输入，不从聊天内容复制到配置。状态输出只显示末四位。
- 不修改 `~/.claude/settings.json`，不改邮件配置和凭据，不影响其他项目。

## 路径与运行时

插件运行时：`${CLAUDE_PLUGIN_ROOT}/scripts/notifications/dingtalk/runtime/manage.py`；可见输入启动器：`${CLAUDE_PLUGIN_ROOT}/skills/project-dingtalk-notify/scripts/manage-visible.ps1`。在 Windows 上解析实际插件根和 Python 3.10+ 可执行文件；路径不明确时停止并报告。

## 固定流程

1. `status`：解析用户明确指定或当前工作区的项目根；若有歧义先确认。运行 `status --root <root>`，只报告脱敏状态。
2. 若没有默认工号，在可见终端运行 `set-default`，提示必须显示“钉钉工号（例如 38593）”。
3. `prepare`：通过可见终端登记项目。用户可直接回车继承默认工号，或输入本项目覆盖工号；项目仍保持停用。
4. `test`：仅在用户明确同意发送真实测试通知后运行一次 `test --root <root>`。
5. 询问并等待用户明确确认手机钉钉**确认收到**测试消息。
6. `activate`：仅在本项目明确确认收到后运行 `activate --root <root> --confirmed-received`。
7. `disable`：运行 `disable --root <root>`，只停用本项目的钉钉通知，邮件与其他项目不受影响。

修改已启用项目的覆盖工号时，先 `disable`；修改被已启用项目继承的默认工号时，先停用这些项目。之后逐项目重新 `prepare → test → 确认收到 → activate`。失败时读取 `~/.claude/logs/project-dingtalk-notify.log` 的固定状态码，不输出用户工号全文或远端原始响应。
