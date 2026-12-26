# 公开仓脱敏审计报告（AH-02 / AH-03）

由 `python3 scripts/audit_public_tree.py --write-report` 生成；仅含数字与类别，不含原始命中内容。

| 项目 | 结果 |
|---|---|
| 候选文件数 | 48 |
| 必需文件数 | 9 |
| `reports/cli/` 脱敏 JSON | 4 |
| `*.bak*` 残留 | 0 |
| 检查的防线 | FORBIDDEN, SENSITIVE_PATTERNS |
| 状态 | CLEAN |

## 检查项

- 全局禁止：真实绝对用户路径、机器实名、真实 AO 任务号（合成 `ao-synth.*` 除外）、会话/通知/路由标识、凭据、邮箱。
- 代码禁止：已废弃的私有 DB 桥接符号与选项（`cc` + `switch` 系列）、`sqlite3` 导入。
- 清单核对：`docs/public-repo-manifest.md` 入仓/不入仓列表；4 份脱敏 CLI JSON 与 `SENSITIVE_PATTERNS`/`FORBIDDEN` 防线保留。

## 结果

命中类别：无。
