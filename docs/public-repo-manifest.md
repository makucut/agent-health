# 公开仓入仓/不入仓清单（AH-03）

真源：本文件定义公开仓候选集；`scripts/audit_public_tree.py` 按此清单做脱敏核验，输出汇总到 `reports/public-repo-audit.md`。依据 `PRD` 的 `AH-02`/`AH-03`（见 `docs/cli-install.md` 引用）与架构预研 §1.4。

## 一、入仓（公开）

| 类别 | 路径 | 说明 |
|---|---|---|
| 代码 | `agent_health/*.py` | 已剥离 CC Switch 与 `sqlite3`；纯标准库核心 + 四客户端 adapter + skills 扫描 |
| 入口与包装 | `bin/agent-health`、`pyproject.toml`、`.gitignore` | 独立 venv 仅装 `typer`，本机使用不发 PyPI |
| 合成模板 | `data/tool-registry.json`、`data/tool-registry.example.json`、`data/agentops-routes.example.json`、`.agents/agentops-routes.example.json` | 全合成治理层示例；真实登记表不入仓 |
| 离线脚本 | `scripts/dispatch_advisor.py`、`scripts/shadow_replay.py`、`scripts/audit_public_tree.py` | 全合成输入、无私有路径 |
| 说明与口径 | `README.md`、`AGENTS.md`、`docs/first-run.md`、`docs/metrics.md`、`docs/cli-install.md`、`docs/key-points.md`、`docs/timeline.md`、`docs/public-repo-manifest.md` | 脱敏后的安装、指标与运行口径 |
| 测试 | `tests/test_*.py`、`tests/fixtures/*`、`tests/fixtures/synthetic-home/**` | 全合成用例、MCP 配置目录与 fixture；含 `FORBIDDEN` 哨兵与 `SENSITIVE_PATTERNS` 防线 |
| 脱敏报告 | `reports/cli/*.json`（4 份）、`reports/public-repo-audit.md` | 脱敏汇总，无原始路径/凭据/会话标识 |

## 二、不入仓（私有运行数据与协作口径）

| 类别 | 路径/模式 | 去向 |
|---|---|---|
| 真实登记表 | `data/tool-registry.json` 真实版及 `*.bak*` | 本机私有备份 `~/.agents/agent-health/data/` |
| 真实报告 | `reports/daily/`、`reports/weekly/`、`reports/handoff/`、`reports/mvp-trial/`、`reports/*.md`（除 `public-repo-audit.md`）、`reports/role-tool-inventory.json` 等 | 本机私有备份 `~/.agents/agent-health/reports/`；仓内仅保留 4 份脱敏 `reports/cli/` JSON |
| 备份残留 | `*.bak`、`*.bak-*` | 本机私有备份 `~/.agents/agent-health/`，仓内清零 |
| 私有协作口径与 PRD | `docs/cli-command-plan.md`、`docs/dispatch-*.md`、`docs/tool-dispatch-baseline.md`、`docs/product/requirements/ah-v1-skills-mcp.md`、原 `AGENTS.md`/`docs/key-points.md`/`docs/timeline.md` | 本机私有备份 `~/.agents/agent-health/docs/`；PRD 保留在工作目录供任务引用但不纳入公开候选集 |
| 真实配置与凭据 | `<home>/.agents/agentops-routes.json`、四客户端真实 MCP 配置、会话标识、令牌 | 不复制、不落盘、不输出 |

## 三、扫描规则

- 全局禁止：真实绝对用户路径、机器实名（`<机型>.local` 与用户账户名）、真实 AO 任务号（非合成 `ao-synth.*` 的 `ao-<project>.<num>`）、会话/通知/路由标识、凭据前缀与 `*.bak` 文件。
- 代码禁止：已废弃的私有 DB 桥接符号与选项（`ccswitch*` 系列）、`import sqlite3` / `from sqlite3`。
- 防线保留：`agent_health/core.py` 的 `SENSITIVE_PATTERNS`、`tests/test_cli.py` 的 `FORBIDDEN`、合成 `ao-synth.*` 占位任务号。
- 命令：`python3 scripts/audit_public_tree.py`（退出码 0 表示候选集 `CLEAN`）。

## 0.2.1

公开技能说明位于 skills/agent-health/SKILL.md。agent_health 下包含角色链接生成和配置维护模块。测试使用临时目录与合成角色，真实技能来源、角色表和用户配置不入仓。

## 0.2.2

增加公开技能的批量更新、预设交接及回滚和本地额度快照诊断。
