# Superpowers 路由与降级策略

## 不捆绑的依赖
本插件**没有复制/安装**第三方 `obra/superpowers` 完整仓库，也不声称完整支持其所有命令。检测当前会话是否真的提供可用 Superpowers Skill；若没有，直接采用本文右栏的自包含行为。不要让用户必须安装额外组件才能使用 `grill-superpowers` 的主流程。

| 当前阶段 | 可用的 Superpowers 技能（仅在实际存在时） | 本插件自包含行为 |
|---|---|---|
| 已冻结需求后的设计 | `brainstorming`（仅讨论技术取舍） | 拿已定需求提出技术选项/权衡，获关键设计批准 |
| 实施计划 | `writing-plans` | 有依赖、范围、验收条件的可执行计划 |
| 测试驱动新增行为 | `test-driven-development` | 先写失败测试→最小实现→重构→回归 |
| 缺陷定位 | `systematic-debugging` | 复现→收集证据→根因假设→验证→最小修复 |
| 代码评审 | `requesting-code-review` | 按 diff/需求使用本插件 `reviewer` 或主代理审查 |
| 完成核查 | `verification-before-completion` | 实际运行检查并保留成功/失败/未运行的证据 |
| 隔离实现 | `using-git-worktrees` | 仅确需独立写入、获授权且 Git 环境适用时考虑 |
| 多任务实现 | `subagent-driven-development` / `executing-plans` | `orchestrate` 选择最少有效代理或主代理直接执行 |

## 去重规则

1. 已通过 Grill Me 冻结业务需求时，**不重复** brainstorming 的产品需求质询；仅补尚未确定的技术方案。
2. Superpowers 的 subagent-driven-development 和本插件 orchestrate 是两种执行调度策略，**不要同时重复派发同一任务**。主代理按当前实际可用工具选择其一，严格限制文件所有权。
3. Superpowers 请求代码审查时若已有独立审查结果，不为流程形式再重复同样检查；遇到重大变更可复检差异部分。
4. 第三方技能的先决条件（如 Git / 方案确认）不满足时跳过该能力，改用本插件通用执行方式；不强制创建仓库或 docs 目录。
5. 不借由流程技能授权高风险写入、网络访问或外部动作；一切遵循 Claude Code 和当前项目的权限控制。

官方第三方项目（未打包）：https://github.com/obra/superpowers
