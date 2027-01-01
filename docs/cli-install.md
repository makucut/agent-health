# AH 0.2.2 安装与健康检查

[安装发布版](../README.md) · [使用自己的私仓初始化与恢复](team-setup.md)

## 1. 源码安装

在可信检出根目录使用 Python 3.10+。以下示例在独立虚拟环境安装项目及依赖。离开虚拟环境使用 deactivate。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
ah --version
ah skills --help
```

以下只读说明仅适用于健康检查。`ah skills list` 读取工作区角色分配表，`ah skills` 单独执行走健康盘点。create、link、rm、sync 和 restore 可写入工作区。`AGENT_HEALTH_HOME` 选择健康检查的数据根，工作区管理另用 `--workspace`。

### 统一路由配置 SSOT（AH-04）

与 Agent Ops 共用唯一真源 `<home>/.agents/agentops-routes.json`（读取优先级：`AGENTOPS_ROUTE_CONFIG` > 默认 routes 文件 > 显式 `--route-config`）：

- `machines`：把实时 `ao role list` 的主机名规范成配置机器名；本机 hostname 映射后作为 `local_machine`。
- `roles.<role>.default_machine` / `target_dir`：角色位置与目录真源；实时 `ao role list` 优先，routes 配置次之，登记表旧字段仅兜底并在输出标注来源。
- `data/tool-registry.json` 为合成治理层模板；真实登记表已迁出至本地备份，不入公开仓。
- 仅扫获准团队角色目录；个人/科研/无关目录跳过并在 `skills` 报告的 `coverage_gaps` 列出。
- 统一配置缺失时命令正常 fail-open：`available=false`、`local_machine=unknown`，`binding` 标 `unknown_machine_in_unified_config`。

## 2. 六命令与只读数据范围

| 命令 | 用途 | 主要参数 |
|---|---|---|
| `agent-health probe` | 所需 MCP/Skill 的四层状态与 unknown 探查 | `--role` 或 `--app`（互斥必选）、`--tools` |
| `agent-health skills` | 角色目录级 skills 与 `skills-lock.json` v2 只读盘点 | `--role`、`--cross-check`（可选离线交叉校验） |
| `agent-health mcp` | 四客户端独立 adapter → 统一 `ClientMcpSnapshot` | `--client`（codex/opencode/claude/agy） |
| `agent-health status` | 登记快照、四客户端 MCP 配置摘要与缺口汇总 | `--role`、`--machine` |
| `agent-health binding` | 角色↔机器↔客户端 adapter 绑定一致性 | `--role` |
| `agent-health hook pre-notify` | 独立只读通知前探查（fail-open） | `--task`、`--role`、`--app`、`--tools` |

全局选项（须置于子命令前）：`--registry`、`--route-config`、`--config-home`（客户端配置家目录合成替代）、`--json`、`--report`。

- 严格只读：统一 routes 配置、实时 `ao role list`、合成登记表、角色目录 skills 与四客户端配置文件；全部 fail-open，缺失数据标 `unknown`。
- 四客户端 adapter：codex TOML `[mcp_servers]`、opencode JSON `mcp`、claude `~/.claude.json` 全局+项目级 `mcpServers`（禁用列表优先）、agy `~/.gemini/settings.json` `mcpServers`。
- `skills` 以纯标准库目录扫描为真源，采样基线 vercel-labs `skills` `1.12.2`（Node >= 22.20）；`--cross-check` 仅离线建议，绝不网络拉取或写 `skills-lock.json`，不执行 `skills add/install/sync/update/remove/use`。
- 不做跨机 SSH；不修改 ao 运行代码；不回写 AO 评论；不启停工具、不调用 MCP 服务器；0 次模型/API 调用。
- 报告仅输出 stdout 与本地脱敏报告目录 `reports/cli/`（`--report` 时写入）。
- 四层状态（已安装 / 配置已启用 / 目标会话实际可见 / 任务实际调用）与四类结论不得互推；`unknown` 不判掉线；本期不产出「实际节省」结论。

## 3. 离线验收命令与结果

合成输入：`data/tool-registry.json`、`data/agentops-routes.example.json`、`tests/fixtures/`（全合成，含合成技能目录与四客户端配置）。

```
.venv/bin/python -m unittest discover -s tests
agent-health --help
agent-health probe --role alpha
agent-health skills --role alpha
agent-health mcp
agent-health status
agent-health binding
agent-health hook pre-notify --task ao-synth.001 --role alpha
python3 scripts/audit_public_tree.py
```

- `unittest`：在对应检出上运行并核对结果（含私有 DB 桥接彻底移除、角色目录与锁解析、四 adapter 与 fail-open、禁用列表优先、脱敏哨兵、只读哈希、交叉校验开关、覆盖缺口、公开仓审计与逐条 AC 断言）。
- `audit_public_tree.py`：按 `docs/public-repo-manifest.md` 扫描公开仓候选集，检查真实绝对路径/机器实名/真实任务号/会话标识/凭据/`*.bak` 清零。
- 详细逐条 AC-AH-01~09 自检证据见 `reports/public-repo-audit.md`（脱敏汇总）。
