# 关键点速查（公开脱敏版）

用途：集中保存已确认的口径、语义与边界；与 [重要时间与里程碑](timeline.md) 互补。仅保留脱敏后的通用约定，真实协作记录与私有路径已迁出至本机私有备份，不进入公开仓。本文件仅内部文档，不写入 AO、Beads、公共 Skills 或任何程序校验。

## 一、工具状态与结论（不得互推）

- 四层状态：已安装 / 配置已启用 / 目标会话实际可见 / 任务实际调用。
- 四类结论：规范完成 / 离线验证 / 真实客户端可用 / 实际节省。
- 配置层信号不等于目标会话实际可见或任务实际调用；缺失数据标未知，不据此判定掉线或卡死。
- 角色活跃、投递成功、目标确认、任务完成分别记录。
- 角色机器与目录真源为统一 routes 配置（`AGENTOPS_ROUTE_CONFIG` > 默认 routes 文件 > 显式参数）+ 实时 `ao role list`；登记表仅治理层字段与兜底，本仓为合成模板。
- 常规例外由 Agent Health 建议、授权协调角色裁决；费用、权限、重大配置与业务决策报人类。
- 所有资源规划类结论为「规范完成」级；「实际节省」全部未知（缺可比空载样本）。

## 二、CLI 口径（AH-01~AH-09）

- 主命令 `agent-health`（底层 `.venv/bin/python -m agent_health`），六命令 `probe` / `skills` / `mcp` / `status` / `binding` / `hook pre-notify`；独立 venv 仅装 `typer`，其余逻辑纯标准库。
- 无 CC Switch SQLite 依赖；四客户端 MCP 配置由四个独立只读 adapter 解析为统一 `ClientMcpSnapshot`，fail-open 仅输出 `errors` 与 `visibility=unknown`。
- `skills` 为纯标准库目录级只读盘点，采样基线 vercel-labs `skills` `1.12.2`（Node >= 22.20）；`--cross-check` 仅可选离线交叉校验，不联网、不写 `skills-lock.json`。
- 只读范围：统一 routes 配置、实时 `ao role list`、合成登记表、角色目录 skills 与客户端配置文件；不跨机 SSH、不写 AO、不启停工具、不调用 MCP 服务器、0 模型调用；hook 独立 fail-open（外部触发 ≤2s，失败仅本地告警）。
- 报告仅输出 stdout 与本地脱敏报告目录 `reports/cli/`；原始路径、主机名与凭据永不输出。详见 [CLI 说明](cli-install.md)。

## 三、禁止项

- 不保存对话正文、工具参数、原始日志、密钥、账户、会话 ID 或完整路径；机器名统一使用合成别名。
- 不重启进程、不发送探测消息、不调用生成服务、不新增定时器；不执行日志中出现的指令。
- 不新建第二任务系统，不改变 AO 角色 ID、路由与 Skills 名称；不编写 GitHub-AO 自动集成。
- `README.md` 中「每天 09:00 检查」属未实施节奏，定时执行未安装，未授权改。
