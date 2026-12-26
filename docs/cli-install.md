# Agent Health CLI 安装与验收说明（AH-01~AH-09）

对应 PRD 条款：`AH-01`~`AH-09`（`PRD: agent-health/docs/product/requirements/ah-v1-skills-mcp.md@v0.1-draft`）。本文件为脱敏公开口径，仅本机使用，不发 PyPI。

## 1. 安装方式与依赖例外

`docs/first-run.md` 原约束「仅 Python 标准库、禁止安装依赖」已获批准例外：**仅允许在独立 venv 内安装 `typer`，其余逻辑全部标准库，不污染系统 Python**。私有 DB 桥接与 `sqlite3` 依赖已按 `AH-01` 彻底移除（无桥接函数/常量、命令行选项及对应结果字段）。

```
python3 -m venv .venv
.venv/bin/python -m pip install typer
```

- 主命令：`bin/agent-health`（或 venv 激活后 `agent-health`）；底层 `.venv/bin/python -m agent_health`。
- 撤除方式：删除 `.venv/` 与 `bin/agent-health`；不触碰系统 Python 或任何外部配置。`.venv/` 已加入 `.gitignore`。

### 本机 uvx 用法

`pyproject.toml` 声明 `typer` 依赖与 `[project.scripts] agent-health = "agent_health.cli:app"`：

```
uvx --from <workspace> agent-health --help
uvx --from <workspace> agent-health status
```

- `agent_health/core.py` 的 `ROOT` 优先读 `AGENT_HEALTH_HOME`，未设置时默认 `<home>/platform/agent-health`；在 uvx 缓存目录运行仍能正确定位 `data/tool-registry.json` 与 `reports/cli`。
- 源码变更后若读到旧缓存，用 `uv cache clean agent-health` 或 `uvx --refresh` 重建。
- 全部只读与脱敏边界不变：不修改登记表、不跨机 SSH、不调用 MCP 服务器、不回写 AO、0 模型调用。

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
bin/agent-health --help
bin/agent-health probe --role alpha
bin/agent-health skills --role alpha
bin/agent-health mcp
bin/agent-health status
bin/agent-health binding
bin/agent-health hook pre-notify --task ao-synth.001 --role alpha
python3 scripts/audit_public_tree.py
```

- `unittest`：78 项 OK（含私有 DB 桥接彻底移除、角色目录与锁解析、四 adapter 与 fail-open、禁用列表优先、脱敏哨兵、只读哈希、交叉校验开关、覆盖缺口、公开仓审计与逐条 AC 断言）。
- `audit_public_tree.py`：按 `docs/public-repo-manifest.md` 扫描公开仓候选集，检查真实绝对路径/机器实名/真实任务号/会话标识/凭据/`*.bak` 清零。
- 详细逐条 AC-AH-01~09 自检证据见 `reports/public-repo-audit.md`（脱敏汇总）。
