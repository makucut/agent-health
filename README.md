# Agent Health

用同一张配置表管理角色技能。编辑者和审稿人可以共用一份技能，换机后从固定版本恢复各自的入口。AH 也提供只读健康检查。任务板由 [Agent Ops](https://github.com/makucut/agent-ops) 管理，单独试用 AH 无需任务库或模型密钥。

## 直接试用或安装 0.2.2

[PyPI 发行包](https://pypi.org/project/makucut-agent-health/)名为 `makucut-agent-health`，命令为 `ah` 和 `agent-health`。需要 Python 3.10 及以上版本。

临时运行，无需永久安装。

```bash
uvx --from makucut-agent-health ah --version
```

长期使用时，在新环境安装。

```bash
uv tool install makucut-agent-health
ah --version
```

以后升级用 `uv tool upgrade makucut-agent-health`。如已通过旧版 GitHub wheel 或定制启动器安装，先用 `uv tool list` 和 `command -v ah` 核对来源。两种发行包使用相同的命令名，避免直接覆盖既有入口。CLI 升级与角色技能更新分开执行。

### 下载校验后安装

技能管理适用于 macOS 和 Linux，需要 Python 3.10+、Git 和 uv。在空目录下载 [GitHub Release](https://github.com/makucut/agent-health/releases/tag/v0.2.2) 的 wheel 和 SHA256SUMS，校验后安装。已有 AH 时先核对版本和扩展，避免覆盖定制安装。

```bash
base=https://github.com/makucut/agent-health/releases/download/v0.2.2
wheel=agent_health-0.2.2-py3-none-any.whl
curl -fLsS "$base/$wheel" -o "$wheel" &&
curl -fLsS "$base/SHA256SUMS" -o SHA256SUMS &&
(shasum -a 256 -c SHA256SUMS || sha256sum -c SHA256SUMS) &&
uv tool install "./$wheel" &&
ah --version
```

预期输出 `agent-health 0.2.2`。找不到命令时检查 `uv tool dir --bin` 是否在 PATH 中。让客户端读取[技能说明](skills/agent-health/SKILL.md)可了解使用方法。单独安装提示词不会安装 CLI。

## 五分钟试用

在 Bash 中运行。只写入临时目录，无需 GitHub 账号。

```bash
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

结果应为 `private=1`、`missing_before=0`。审稿人的 `roles/reviewer/.agents/skills/review` 仍指向 `share/library/review`。创建命令只生成模板，实际流程写进源目录的 `SKILL.md`。示例没有 Git 来源，`revisions` 为空，不能直接执行 `sync`。

## 用自己的私仓组建团队

按[双私仓初始化与换机恢复](docs/team-setup.md)建立两个由你控制的私仓。一个保存角色和分配表，另一个保存私有技能。仓名和路径可自选。公开技能可直接使用已安装的包或公开 Git 检出。无需访问作者的任何私仓。

| 目的 | 命令 | 作用 |
| --- | --- | --- |
| 核对分配 | `ah skills list` | 查看配置表，可选 `--role` |
| 盘点实际目录 | `ah skills --role editor` | 按客户端和 AO 路由盘点，可能查询 AO |
| 日常维护 | `ah skills create`、`link`、`rm` | 修改单个角色入口和配置表 |
| 固定来源版本 | `ah skills sync --source private` | 记录本地 Git 提交，不推送 |
| 冷启动 | `ah skills restore --workspace "$root"` | 从已准备的来源补齐链接，`--check` 只验证 |

管理命令使用 `--workspace` 或[本机路径配置](docs/team-setup.md#本机快捷配置)。`restore` 始终显式传入工作区。AH 不接管用户全局技能，也不授予任务权限。

[健康检查与源码安装](docs/cli-install.md) · [公开内容边界](docs/public-repo-manifest.md)

### Update public role skills together

Use a dedicated public source alias without Git revision pins, e.g. `runtime`
with mappings like `runtime/agent-ops`. Run on each workstation. For a local
profile omit `--workspace ROOT`. Update only from a trusted repository.

```sh
ah skills update --workspace ROOT --source runtime --from makucut/agent-ops --dry-run
ah skills update --workspace ROOT --source runtime --from makucut/agent-ops
ah skills restore --workspace ROOT --check
```

Each invocation downloads the selected names once with npx skills add in a
temporary project and HOME. Preview may access the network and npm cache.
Use an absolute path to a reviewed checkout for reproducible input. Compare
the returned content revision. A moving repository can change after preview.
This updates documentation and skill files only. Install executable upgrades
separately. No live session reload is implied.

AH stores immutable releases in ROOT/.ah-public and changes the alias in
the source manifest or machine profile. Keep the release for offline restore
or repopulate it with update before restore on a fresh machine. Private sources
and Git pins stay separate. Conflicting copies or managed edits stop the batch.
Review skipped unmounted roles. Reapply the prior checkout to roll back.
# Role model presets and quota snapshots

These commands operate only on an explicitly selected workspace. Presets are
long-term user data; saving or previewing one does not change a running client.
OpenCode preset models use full `provider/model` names. Other clients use their
native identifiers. Fallbacks are ordered candidates, not an automatic switch.
Validation checks schema and identifier shape offline; it does not assert that
a provider account can access a model.

```sh
ah presets validate --workspace ./team
ah presets list --workspace ./team
ah presets set writer --workspace ./team --client opencode --model example/primary --fallback alternate/backup
ah presets preview writer --workspace ./team --client opencode --model example/primary
ah presets export --workspace ./team --output ./team-presets-copy.json
```

Explicitly applying a preset uses a recorded two-confirmation handoff. First
create the handoff record with objective, task, progress, side effects, blockers
and next step. The old session must stop writing before `confirm-stop`; only
then does AH back up and update that role's local `model.json`. The new session
is started by the user through the client's existing mechanism and must confirm
its continuation point with `confirm-resume`. AH never starts a client, changes
a route, declares a session, or treats a timeout as confirmation. An incomplete
handoff remains pending; `rollback` restores the saved role configuration.
Each handoff has a stable local ID, its own history record and (when a prior
config existed) its own checksum-verified backup. Rollback verifies the active
handoff and the exact config version AH wrote. If the config changed, handoff
state diverged, or a backup is missing/corrupt, AH refuses to overwrite and
reports why. When the config did not exist before the handoff, a valid rollback
removes only AH's unchanged file and restores that absence.

Quota diagnosis is explicitly on-demand and reads a user-provided local,
sanitized snapshot. It never calls a provider or client:

```sh
ah quota diagnose --source agy --snapshot ./fixtures/agy-usage.json
```

Supported offline shapes cover AGY grouped buckets, Codex account rate limits,
OpenCode Go limits and a user-provided redacted Claude statusline. Pools and
AGY groups remain separate. Missing evidence, stale or untimestamped data,
authentication errors, 429 responses and unsupported providers are `unknown`, not exhaustion. No
quota result is sent to AO.
