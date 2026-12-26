# 重要时间与里程碑（公开脱敏版）

用途：记录本仓脱敏后的关键阶段与口径变更；与 [关键点速查](key-points.md) 互补。真实 AO 任务号、私有协作记录与本机绝对路径已迁出至本机私有备份，不进入公开仓。本文件为内部记录，不写入 AO、Beads、公共 Skills 或任何程序校验。

## 一、阶段摘要

| 阶段 | 事项 | 产物与证据 |
|---|---|---|
| 基线期 | 七日基线、指标口径与只读 SQLite/客户端统计草案 | `docs/metrics.md`、`docs/first-run.md` |
| 离线建议器 | 离线派前建议、blocked 语义与影子回放（全合成数据） | `scripts/dispatch_advisor.py`、`scripts/shadow_replay.py`、`tests/` |
| 基础 CLI | Typer 独立 venv（仅装 `typer`）、四命令与独立 hook 探查；统一 routes 配置 + 实时 `ao role list` 为真源 | `agent_health/`、`bin/agent-health`、`docs/cli-install.md` |
| AH v1 架构纠偏 | 移除 CC Switch SQLite 依赖；合成登记表与模板；角色目录 skills 纯标准库盘点；四客户端只读 MCP adapter；六命令与全合成测试 | `agent_health/mcp_adapters.py`、`agent_health/skills_scan.py`、`docs/public-repo-manifest.md`、`reports/public-repo-audit.md` |

## 二、口径与复跑

- 证据等级：离线规范验证、合成数据单测与本机只读实测；真实客户端会话可见性、MCP 服务器连通性、技能实际启用效果与节省量均未验证，不得据此判掉线或量化收益。
- 回归：`python3 -m unittest discover -s tests`（用独立 `.venv/bin/python` 执行可覆盖 CLI 用例）；`python3 scripts/audit_public_tree.py`。
- 报告脱敏扫描覆盖：用户绝对路径、会话/通知/路由标识、邮箱、令牌前缀与机器实名；公开仓候选集当前 `CLEAN`。

## 三、未实施边界

- 定时执行未安装；真实客户端配置写入、skills 安装/同步/更新/删除、MCP 服务器调用、AO 运行代码接入、跨机 SSH、生产部署与付费动作均未动。
- 所有资源规划结论为「规范完成」级；「实际节省」全部未知。
