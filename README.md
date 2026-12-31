# Agent Health

AH 0.2.1 提供角色技能盘点、配置维护和冷启动恢复。健康检查默认只读。技能管理命令按指定工作区写入，不安装全局技能。

## 安装与快速验证

下载 [GitHub Release](https://github.com/makucut/agent-health/releases/tag/v0.2.1) 的 wheel，使用 Python 3.10+ 与 uv。技能管理使用 POSIX 文件锁和相对软链接，支持 macOS 与 Linux。

```bash
uv tool install ./agent_health-0.2.1-py3-none-any.whl
ah --version
root=$(mktemp -d)
mkdir -p "$root"/{index,roles/editor,roles/reviewer}
echo '{"editor":"roles/editor","reviewer":"roles/reviewer"}' > "$root/index/roles.json"
cat > "$root/index/skill-sources.json" <<'JSON'
{
  "schema": 1,
  "private_source": "private",
  "sources": {
    "private": {"root":"share","visibility":"private"},
    "public": {"root":"tools","visibility":"public"}
  },
  "collections": [],
  "revisions": {},
  "links": {}
}
JSON
ah skills create review --role editor --workspace "$root"
ah skills link review --role reviewer --workspace "$root"
ah skills list --workspace "$root"
ah skills rm review --role editor --workspace "$root"
ah skills restore --workspace "$root" --check
```

实际内容保存在 `share/library/review/SKILL.md`。移除 editor 的链接后 reviewer 仍能使用。公开技能先由包管理器安装到配置好的目录，再用 `--source public/example` 指定来源。所有路径相对工作区，目录布局可自行配置。只使用可信的配置与来源。

使用 Git 管理源库时，在 revisions 中配置来源及其提交号。提交源库改动后执行 `ah skills sync --source private --workspace "$root"` 更新版本引用。命令不联网、不提交。若工作区有 SHA256SUMS，配置变更会同步维护对应摘要。新机先准备技能来源，再执行 `ah skills restore --workspace "$root"` 补齐链接。管理命令支持 `--dry-run`，遇到冲突保留原文件。

日常可以用 `~/.config/agent-health/skills-workspace.json` 指定 workspace（角色根）、index（配置目录）和 sources（别名到本地目录的映射），均使用绝对路径。显式 --workspace 使用该目录内的 index 和源目录，不读取个人映射。

[技能使用说明](skills/agent-health/SKILL.md) · [健康检查说明](docs/cli-install.md)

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
