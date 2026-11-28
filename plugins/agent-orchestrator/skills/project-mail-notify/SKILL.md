---
name: project-mail-notify
description: 手动配置、测试、启用、检查或停用某个本地 Claude Code 项目的阿里企业邮箱完成通知。Use only when the user explicitly invokes this skill for per-project mail notifications.
disable-model-invocation: true
argument-hint: "[项目路径或 status|prepare|test|activate|disable]"
---

# Claude Code 项目邮件通知（手动）

本技能只管理逐项目配置；插件的 `Stop` / `StopFailure` Hook 负责在任务结束时发送通知。安装插件不会自动给任何项目发邮件，每个项目都必须按 `status → prepare → test → 用户确认收到 → activate` 的顺序启用。测试未确认收到时保持停用。

## 安全边界

- 邮箱账号是使用者自己的**个人企业邮箱**，发件人与收件人相同；当前只支持阿里企业邮箱 `smtp.mxhichina.com:465`（SSL）。
- 密码必须是**三方客户端安全密码**，不是网页登录密码。获取路径：登录 <https://qiye.aliyun.com/alimail/> → **设置** → **查看更多设置** → **账户与安全** → **账户安全** → **三方客户端登录安全管理** → **生成新密码**。
- 邮箱和安全密码只能由用户在本机弹出的可见终端输入。不要在聊天、命令参数、环境变量、普通文件或日志中收集/回显密码。若密码曾发到聊天，要求立即废止并重新生成。
- 安全密码按项目根目录隔离保存在 Windows 凭据管理器；项目 JSON 只保存非秘密配置。不要读取、打印或打包现有凭据。
- 不修改 `~/.claude/settings.json`，不改其他项目配置，不迁移或覆盖用户已有的独立 Hook。

## 路径与运行时

插件运行时：`${CLAUDE_PLUGIN_ROOT}/scripts/notifications/mail/runtime/manage.py`；可见输入启动器：`${CLAUDE_PLUGIN_ROOT}/skills/project-mail-notify/scripts/prepare-visible.ps1`。在 Windows 上解析实际插件根和 Python 3.10+ 可执行文件；路径不明确时停止并报告，不猜测全局安装目录。

## 固定流程

1. `status`：解析用户明确指定或当前工作区的项目根；若有歧义先确认。运行管理器的 `status --root <root>`，只报告脱敏状态和固定错误码。
2. `prepare`：确认项目根和单行显示名，通过 `prepare-visible.ps1` 打开可见终端；终端会询问“企业邮箱地址”和隐藏显示的“三方客户端安全密码”。窗口成功结束后，项目仍保持停用。
3. `test`：只有用户明确同意发送测试邮件时，运行一次 `test --root <root>`。命令成功只代表已提交，不能当作实际收件。
4. 询问并等待用户明确确认手机或邮箱客户端**确认收到**测试邮件。
5. `activate`：仅在本项目明确确认收到后运行 `activate --root <root> --confirmed-received`。不得沿用另一个项目的确认，不得从沉默推断确认。
6. `disable`：运行 `disable --root <root>`，只停用本项目；Windows 凭据管理器中的凭据默认保留，删除凭据需要另行明确授权。

修改已启用项目的邮箱或密码时，必须先 `disable`，再重新 `prepare → test → 确认收到 → activate`。任一步失败都保持停用，并用 `status` 与 `~/.claude/logs/project-mail-notify.log` 的固定状态码诊断；不得输出秘密或 SMTP 原始异常。
