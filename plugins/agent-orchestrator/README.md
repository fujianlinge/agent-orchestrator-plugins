# Agent Orchestrator v2.3.0｜Claude Code Plugin

一个面向 Windows 10/11 的 Claude Code 插件：**十一个 Skill、四个 Agent、两条完成通知通道、一个子代理上下文保护模块和一个项目安全权限模块**。任务编排能力保持通用；邮件、钉钉通知、Context Guard 与安全权限均逐项目启用。

> 本包可通过 Git Marketplace 安装。安装后不会自动启用任何项目，也不会写入 `~/.claude/settings.json`；通知必须逐项目测试并由使用者确认收到后才启用，Context Guard 也必须逐项目手动启用。

## 组件和调用方式

| 类型 | 组件 | 调用行为 |
|---|---|---|
| Skill | `orchestrate` | 可按任务描述匹配；先判断 0/1/少量 Agent，简单任务默认 0 Agent |
| Skill | `audit` | 可按审查/验收请求匹配；若正在使用 `grill-superpowers`，服从 G6 阶段门禁 |
| Skill | `gemini-frontend-design` | 按前端设计请求匹配，也可手动调用；指导布局、色彩、排版、视觉与交互验收 |
| Skill | `deep-research` | 按复杂研究请求匹配，也可手动调用；并行调查、核验一手来源并汇总带引用的报告 |
| Skill | `design-agents` | 仅手动调用，用于设计或调整 Agent |
| Skill | `grill-me` | 仅手动调用；一次一个问题，只澄清，不开发 |
| Skill | `grill-superpowers` | 仅手动调用；需求冻结到证据交付的完整流程，复用既有决定 |
| Skill | `project-mail-notify` | 仅手动调用；配置、测试、启用或停用当前项目邮件通知 |
| Skill | `project-dingtalk-notify` | 仅手动调用；配置、测试、启用或停用当前项目钉钉通知 |
| Skill | `subagent-context-guard` | 仅手动调用；逐项目启用、停用、检查保护状态或运行只读 worktree 审计 |
| Skill | `project-safe-permissions` | 仅手动调用；预览、启用、停用或恢复项目级安全免确认规则 |
| Agent | `planner`、`implementer`、`tester`、`reviewer` | 由 Claude 在委派确有收益时按描述选择；安装本身不会自动启动 Agent |
| Hook | `Stop`、`StopFailure` | 邮件和钉钉各用独立异步处理器；某通道失败不阻塞 Claude Code 或另一通道 |
| Hook | Context Guard 生命周期事件 | 项目启用后自动记录压缩、注入预算提示并按需限制新的 Agent/Task；默认关闭、失败放行 |

命令使用插件命名空间，例如：

```text
/agent-orchestrator:grill-me 帮我找出方案里尚未确定的关键决定
/agent-orchestrator:gemini-frontend-design 为当前项目设计并实现前端页面
/agent-orchestrator:deep-research 深入研究这个主题，给出一手来源和结论
/agent-orchestrator:grill-superpowers 按已确认需求完成设计、实施和验收
/agent-orchestrator:project-mail-notify 为当前项目配置邮件完成通知
/agent-orchestrator:project-dingtalk-notify 为当前项目配置钉钉完成通知
/agent-orchestrator:subagent-context-guard 为当前项目启用子代理上下文保护
/agent-orchestrator:project-safe-permissions 为当前项目减少安全范围内的确认提示
```

`grill-me` 与 `grill-superpowers` 不会自动相互接管：前者只读澄清，后者拥有阶段门禁并复用前者已经确认的决定。`orchestrate` 仅在实施/验收阶段负责是否委派，`audit` 不能提前绕过完整流程。

## 插件目录

```text
agent-orchestrator-local-marketplace/
├── .claude-plugin/marketplace.json
└── plugins/agent-orchestrator/
    ├── .claude-plugin/plugin.json
    ├── agents/{planner,implementer,tester,reviewer}.md
    ├── skills/
    │   ├── orchestrate/              # 可按需匹配
    │   ├── audit/                    # 可按需匹配
    │   ├── gemini-frontend-design/    # 前端视觉设计与实现
    │   ├── deep-research/            # 多角度研究与证据综合
    │   ├── design-agents/            # 手动
    │   ├── grill-me/                 # 手动
    │   ├── grill-superpowers/        # 手动
    │   ├── project-mail-notify/      # 手动；含可见终端脚本
    │   ├── project-dingtalk-notify/  # 手动；含可见终端脚本
    │   ├── subagent-context-guard/   # 手动配置；启用后 Hook 自动运行
    │   └── project-safe-permissions/ # 手动配置；备份、合并、停用、恢复
    ├── hooks/hooks.json
    ├── scripts/
    │   ├── check_structure.py
    │   ├── notifications/
    │   │   ├── invoke-hook.ps1
    │   │   ├── mail/{runtime,tests}/
    │   │   └── dingtalk/{runtime,tests}/
    │   ├── governance/
    │   │   ├── invoke-hook.ps1
    │   │   ├── runtime/
    │   │   └── tests/
    │   └── permissions/{runtime,tests}/
    ├── licenses/Apache-2.0.txt
    ├── THIRD_PARTY_NOTICES.md
    └── tests/scenarios.md
```

`.claude-plugin/plugin.json` 只在插件根内；Skills、Agents、Hooks 均位于官方约定目录。Hook 使用 `${CLAUDE_PLUGIN_ROOT}` 定位插件脚本，配置与凭据不写进插件安装缓存。

## 环境要求

- Windows 10 或 Windows 11。
- Claude Code 支持 Plugins、Skills 和 Hooks。
- Python 3.10+；Windows 启动器会验证可用的 `python` 或 `py -3`，损坏的应用商店别名不会阻止回退。
- 钉钉通知需要在本机设置 `AGENT_ORCHESTRATOR_DINGTALK_ENDPOINT`，指向组织提供的 HTTPS MCP 服务；包内不附带公司中继地址或凭据。
- 邮件仅支持阿里企业邮箱 `smtp.mxhichina.com:465`（SSL）。

两个新增技能均为指令型技能，没有额外脚本依赖。前端技能不需要 Gemini API Key，也不会自动调用 Gemini 模型；深度研究使用宿主提供的搜索、浏览和子代理能力，不支持子代理时按原技能指引直接执行研究。新增技能原文及 Apache-2.0 元数据保持不变，授权文本与来源声明见 `licenses/Apache-2.0.txt` 和 `THIRD_PARTY_NOTICES.md`。

## 不安装的本机验证（推荐先做）

解压 ZIP，在 Marketplace 上一级打开 PowerShell。先验证结构：

```powershell
py -3 .\agent-orchestrator-local-marketplace\plugins\agent-orchestrator\scripts\check_structure.py
claude plugin validate --strict .\agent-orchestrator-local-marketplace\plugins\agent-orchestrator
```

若本机 Claude Code 版本不支持 `--strict`，再运行普通验证并记录版本限制：

```powershell
claude plugin validate .\agent-orchestrator-local-marketplace\plugins\agent-orchestrator
```

直接加载插件根进行一次隔离会话，不安装 Marketplace：

```powershell
claude --plugin-dir .\agent-orchestrator-local-marketplace\plugins\agent-orchestrator
```

按 `tests/scenarios.md` 验证命令可见性、Skill 路由、Agent 按需委派以及两个通知配置流程。不要把 Marketplace 根传给 `--plugin-dir`。

## 正式安装（验证后）

从 GitHub 全新安装时，在 **PowerShell 或 VS Code 底部终端**依次执行：

```powershell
claude plugin marketplace add fujianlinge/agent-orchestrator-plugins
claude plugin install agent-orchestrator@agent-orchestrator-local --scope user
claude plugin list
```

如果对话窗口提示 `/plugin isn't available in this environment`，请使用上面的终端命令；该提示说明当前聊天入口不提供插件命令，还没有进入仓库下载流程。这个包是 Claude Code 插件，不能把其安装命令直接用于普通网页聊天或 Codex。若终端也找不到 `claude`，需先安装 Claude Code 并重新打开终端。

以下为已经下载本地 Marketplace 时的安装方式：

```powershell
claude plugin marketplace add .\agent-orchestrator-local-marketplace
claude plugin install agent-orchestrator@agent-orchestrator-local --scope user
claude plugin list
```

`--scope user` 让插件命令对本机所有项目可见，但通知仍是逐项目 opt-in。保留 Marketplace 解压目录。安装或升级前先保存工作并完全退出所有 Claude Code / VS Code Claude 窗口；替换完成后重新打开 Claude Code 会话，不对已加载的 Plugin 做热替换。

升级已安装的本地 Marketplace：

```powershell
claude plugin marketplace update agent-orchestrator-local
claude plugin update agent-orchestrator@agent-orchestrator-local
```

## 邮件配置

手动运行 `/agent-orchestrator:project-mail-notify`。每个项目依次执行 `status → prepare → test → 确认收到 → activate`。

- 输入自己的个人企业邮箱和**三方客户端安全密码**，不是网页登录密码。
- 获取安全密码：登录 <https://qiye.aliyun.com/alimail/> → 设置 → 查看更多设置 → 账户与安全 → 账户安全 → 三方客户端登录安全管理 → 生成新密码。
- 邮箱与密码只在本机弹出的可见终端输入，不要发到聊天。
- 密码保存在 Windows 凭据管理器；非秘密项目配置位于 `~/.claude/project-mail-notify.json`。

## 钉钉配置

手动运行 `/agent-orchestrator:project-dingtalk-notify`。配置窗口直接询问**钉钉工号（例如 38593）**，然后依次执行测试、确认收到和启用。

先在本机用户环境变量 `AGENT_ORCHESTRATOR_DINGTALK_ENDPOINT` 中设置组织提供的 HTTPS MCP 服务地址，再重启 Claude Code。服务须提供 `sendDingTalkMsg`；包内不包含公司中继地址或访问标识，未配置时不会发送通知。逐项目配置位于 `~/.claude/project-dingtalk-notify.json`。

钉钉 Hook 直接按 UTF-8 读取 Claude Code 事件，并将回复转换为清洁纯文本，避免 Windows GBK 乱码以及 Markdown 列表产生的 `&#x20;\` 等格式杂质。

## Context Guard 配置与边界

手动运行 `/agent-orchestrator:subagent-context-guard`，先执行 `status`，用户明确同意后再对目标项目执行 `enable`。启用后 **Hook 自动**处理对应生命周期事件；不需要每轮再次调用 Skill。

大模型仍负责判断是否需要子代理、如何拆分任务、如何保存交接和是否在新会话中继续。Guard 不主动创建 Agent，不自动重试，不自动合并，**不自动删除** worktree/分支/文件，也不自动修改权限。

- 两次自动压缩在默认 600 秒窗口内发生时，会话进入 `SESSION_HANDOFF_REQUIRED`，只拒绝新的 `Agent` / `Task`，普通读取、测试和保存进度仍可继续。
- 子代理上下文溢出只返回 `AGENT_RECOVERY_REQUIRED`，不会冻结健康的主会话。
- 配置缺失、项目未登记、状态损坏、Python 缺失或 Hook 异常时安全放行。
- 状态位于系统临时目录，只含固定枚举、时间戳和匿名哈希，不保存提示词、回复、错误原文、账号、凭据或源码路径。
- `audit-worktrees` 只读；即使结果为 `REVIEW_ELIGIBLE_NOT_DELETE_APPROVED`，也不代表允许删除。
- `disable` 只停用指定项目的 Guard，使该项目恢复 v2.0.1 行为；邮件、钉钉和其他项目不受影响。

替换或安装新版 Plugin 前必须保存工作并**完全退出所有 Claude Code / VS Code Claude 窗口**。未确认完全退出时，只准备 ZIP，不热替换正在加载的插件。

## 项目安全免确认

手动运行 `/agent-orchestrator:project-safe-permissions`，固定执行 `status → preview → 本地确认 → enable`。工具仅合并所选项目的 `.claude/settings.local.json`，写入前创建备份，并记录自己实际添加的规则。

- `disable` 只移除工具添加的规则，保留 Hooks、环境变量、未知字段和用户后续修改。
- `restore-backup` 整体恢复启用前备份，必须在可见终端再次确认。
- 规则允许常见的 Git 状态、差异、暂存、提交和只读历史命令，同时拒绝推送、强制重置、清理及整库恢复。
- 它只能减少提示，不能消除所有确认；`.git` 等**受保护路径**、网络访问、危险命令及未匹配的复合命令仍可能要求批准。
- 提交说明直接使用 `git commit -m "标题" -m "正文"`；不得向 `.git` 写入提交消息临时文件。
- 修改后保存工作，完全退出所有 Claude Code / VS Code Claude 窗口，再重新打开项目。

## 运行边界与回退

- 两个通知 Hook 都以退出码 0 收口；配置缺失、网络失败或运行时缺失不会阻塞 Claude Code。
- `disable` 只停用指定项目，默认保留配置/凭据，方便恢复；删除配置或凭据必须另行明确操作。
- 插件不包含真实邮箱、密码、钉钉工号或机器绝对路径。
- 现有已安装邮件和钉钉 Hook 保持原样；此待验证包不会安装、迁移、停止或覆盖它们。
- 插件包内测试不发送真实邮件或钉钉消息；真实通道测试只会在用户显式调用对应 Skill 后执行一次。

官方参考：[Plugins](https://code.claude.com/docs/en/plugins)、[Plugin components](https://code.claude.com/docs/en/plugins/components)、[Manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference)。
