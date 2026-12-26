# Agent Health

独立的团队运行健康与效能检查工作区。当前阶段为手动只读体检与角色目录级 skills/MCP 治理探查。
从本目录启动客户端，读 [职责](AGENTS.md)，核对 `ao role declare --help` 后用真实会话声明 agent-health。
确认角色读回后等待授权派单。首次执行见 [首轮计划](docs/first-run.md) 和 [指标](docs/metrics.md)；跨会话重要时间点、裁决与未决项见 [重要时间与里程碑](docs/timeline.md)，授权、语义与边界速查见 [关键点速查](docs/key-points.md)；CLI 安装与验收见 [CLI 说明](docs/cli-install.md)，公开仓入仓/不入仓清单见 [公开仓清单](docs/public-repo-manifest.md)。

## 公开仓基线（AH-01~AH-09）

- 仅含脱敏代码、合成模板、脱敏文档、全合成测试与 fixture 及 `reports/cli/` 4 份脱敏 JSON 与公开仓审计报告；真实登记表、真实报告、私有协作口径、真实 routes 映射与四客户端真实 MCP 配置均不入仓。
- 无 CC Switch SQLite 依赖；无网络拉取、无 MCP 服务器调用、无 AO 写入、0 模型调用。
- 快速离线验收：`python3 -m unittest discover -s tests`（venv 内执行含 CLI 用例）、`python3 scripts/audit_public_tree.py`。

## 运行节奏
- 首轮先用历史数据建立基线。日常目标为北京时间每天 09:00 检查一次，回看前一完整自然日。
- 每周一在同一次检查中附七日趋势。定时执行未安装，先验证手工报告。
- 本机报告存 `reports/daily/YYYY-MM-DD.md`，周报存 `reports/weekly/YYYY-Www.md`；脱敏 CLI 摘要存 `reports/cli/`。
- 同日重跑注明修订时间，保留旧结果。正常情况不额外通知，异常只回填原单。
- 详细数据只留本地，data/ 用于后续增量统计。当前无数据库、常驻服务或额外依赖。
