# 双私仓初始化与换机恢复

以下示例使用 Bash、Git、GitHub CLI 和 AH 0.2.1。先完成 [AH 安装](../README.md)。只想试用请运行 README 的临时示例。本页的 GitHub 命令会在你指定的账号下真实创建仓库并推送文件，先核对账号、仓名和可见性。已有仓库直接跳到[换机恢复](#换机恢复)。

## 1. 创建自己的两个私仓

工作区仓库保存角色说明、交接和 `index/`。技能仓库保存内部方法。任务数据库、凭据、真实会话、路由和运行日志都不入库。公开仓库仅提供工具和示例。`visibility` 只是 AH 的来源分类，Git 访问权限由托管平台控制。

```bash
gh auth status
owner=$(gh api user --jq .login)
team="$owner/my-role-config"
library="$owner/my-skill-library"
printf '%s\n' "$team" "$library"
```

如果使用组织，先把 owner 改为有权创建私仓的组织名，再重设 team 与 library。以下各段在同一个新 Bash 会话按顺序执行，遇错停止。Git 须已配置提交身份。若已有同名仓库，不要覆盖。

```bash
set -e
gh repo create "$team" --private
gh repo create "$library" --private
for repo in "$team" "$library"; do
  test "$(gh repo view "$repo" --json visibility --jq .visibility)" = PRIVATE
done
root="$HOME/my-role-config"
mkdir "$root"
git init -b main "$root"
git -C "$root" remote add origin "https://github.com/$team.git"
git init -b main "$root/share"
git -C "$root/share" remote add origin "https://github.com/$library.git"
```

Git HTTPS 需要本机已配置的凭据助手，也可替换为自己的 SSH 地址。`share/` 是独立检出，父仓忽略它。这样两者可以分别提交和授权。

## 2. 建角色和来源表

```bash
cd "$root"
mkdir -p index roles/editor roles/reviewer
printf '%s\n' '/share/' '/tools/' '**/.agents/skills/' '.env*' '.beads/' > .gitignore
echo 'Draft and revise articles.' > roles/editor/AGENTS.md
echo 'Review drafts and report issues.' > roles/reviewer/AGENTS.md
echo '{"editor":"roles/editor","reviewer":"roles/reviewer"}' > index/roles.json
cat > index/skill-sources.json <<'JSON'
{
  "schema": 1,
  "private_source": "private",
  "sources": {
    "private": {"visibility":"private","root":"share","library":"library"},
    "ao": {"visibility":"public","root":"tools/ao"}
  },
  "revisions": {"private":"","ao":""},
  "collections": [],
  "links": {}
}
JSON
```

`roles.json` 把角色名映射到唯一的工作目录。`sources` 中的别名和根目录由你决定，路径相对工作区，使用普通目录，避免 `..` 或跨目录软链接。`private_source` 指定创建目标，`library` 是其下的技能目录。`collections` 可列出额外的共享入口目录。`links` 由 AH 维护。`revisions` 必须预先声明需要固定版本的别名，下面用真实提交填充空值。不要把尚有空值的示例直接推送。

## 3. 私有技能与公开协议

```bash
ah skills create review --role editor --workspace "$root"
printf '\nCheck the sources and flag unsupported claims.\n' >> share/library/review/SKILL.md
ah skills link review --role reviewer --workspace "$root"
git -C share add library/review/SKILL.md
git -C share diff --cached
git -C share commit -m "Add shared review skill"
git -C share push -u origin main
ah skills sync --source private --workspace "$root"
```

同名技能可用 `--source private/library/review` 指明来源。只解除一个角色时先用 `ah skills rm review --role editor --workspace "$root" --dry-run` 预览。已有实体目录或指向别处的链接会阻止替换，先核对原件。

下面把公开 AO 的基础协议分配给两岗。选择 Git 检出是为了能恢复到固定提交。只加载技能不会初始化 AO 数据库、声明角色或开启服务。要接通任务板，按 [AO 安装指南](https://github.com/makucut/agent-ops/blob/main/INSTALL.md) 选择权威端或客户端。

```bash
git clone https://github.com/makucut/agent-ops.git tools/ao
for role in editor reviewer; do
  ah skills link agent-ops --source ao/skills/agent-ops --role "$role" --workspace "$root"
done
ah skills sync --source ao --workspace "$root"
ah skills restore --workspace "$root" --check
git add .gitignore index/roles.json index/skill-sources.json roles/*/AGENTS.md
git diff --cached
git commit -m "Configure roles and pin skill sources"
git push -u origin main
```

预期输出有 2 个公开链接、2 个私有链接、0 个缺失。请在提交前审阅暂存内容。以后先提交并推送技能源，再用 `sync` 更新对应引用，最后提交工作区的配置变更。`sync` 读取本地 HEAD，不执行网络同步，未提交的相关技能改动会阻止更新。单纯改角色分配不需要重新发布技能。

## 换机恢复

新机器先安装 AH，确认能读取两个私仓。把示例账号换成自己的账号，在空目录恢复。`restore` 只装配本机已有文件，不会下载来源或自动切换版本。

```bash
set -e
owner=YOUR_ACCOUNT
root="$HOME/my-role-config"
git clone "https://github.com/$owner/my-role-config.git" "$root"
cd "$root"
git clone "https://github.com/$owner/my-skill-library.git" share
git clone https://github.com/makucut/agent-ops.git tools/ao
pin() {
  python3 -c 'import json,sys; print(json.load(open("index/skill-sources.json"))["revisions"][sys.argv[1]])' "$1"
}
git -C share checkout --detach "$(pin private)"
git -C tools/ao checkout --detach "$(pin ao)"
ah skills restore --workspace "$root" --dry-run
ah skills restore --workspace "$root"
ah skills restore --workspace "$root" --check
```

首次恢复创建 4 个链接，重跑不会重复创建。`--check` 核对链接和 SKILL.md，版本由上面的 Git 步骤保证。缺提交时先确认仓库权限和来源是否已推送。准备编辑前从固定提交创建工作分支，避免在分离状态提交。AH 不会清理未登记的旧链接。

## 本机快捷配置

可选。把下例写入本机 `~/.config/agent-health/skills-workspace.json`，替换为真实绝对路径。先检查已有文件，路径配置不要提交到仓库。

```json
{
  "workspace": "/path/to/my-role-config",
  "index": "/path/to/my-role-config/index",
  "sources": {
    "private": "/path/to/my-role-config/share",
    "ao": "/path/to/my-role-config/tools/ao"
  }
}
```

这样日常可运行 `ah skills list --role editor` 等命令。显式传 `--workspace` 时会绕过快捷配置。恢复始终按指定根目录下的配置表与相对路径装配。
