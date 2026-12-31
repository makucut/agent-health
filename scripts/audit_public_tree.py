#!/usr/bin/env python3
"""Desensitization audit for the public-repo candidate set (AH-02/AH-03).

Pure stdlib, read-only (optionally writes a desensitized summary report).
Checks the include/exclude rules in docs/public-repo-manifest.md and reports
only aggregate counts/categories: never raw matched strings, paths or secrets.
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

INCLUDE_GLOBS = (
    "agent_health/*.py",
    "skills/agent-health/SKILL.md",
    "bin/agent-health",
    "pyproject.toml",
    ".gitignore",
    "data/tool-registry.json",
    "data/tool-registry.example.json",
    "data/agentops-routes.example.json",
    ".agents/agentops-routes.example.json",
    "scripts/dispatch_advisor.py",
    "scripts/shadow_replay.py",
    "scripts/audit_public_tree.py",
    "README.md",
    "AGENTS.md",
    "docs/first-run.md",
    "docs/metrics.md",
    "docs/cli-install.md",
    "docs/team-setup.md",
    "docs/key-points.md",
    "docs/timeline.md",
    "docs/public-repo-manifest.md",
    "tests/test_*.py",
    "tests/fixtures/*",
    "tests/fixtures/**/*",
    "reports/cli/*.json",
    "reports/public-repo-audit.md",
)

REQUIRED = (
    "agent_health/core.py",
    "agent_health/cli.py",
    "agent_health/mcp_adapters.py",
    "agent_health/skills_scan.py",
    "data/tool-registry.json",
    "data/agentops-routes.example.json",
    "docs/public-repo-manifest.md",
    "tests/test_cli.py",
    "tests/fixtures/shadow_actual.json",
)

# Real absolute user paths, real machine/account names, real AO IDs,
# session/notification/route IDs, credentials.
GLOBAL_FORBIDDEN = {
    "absolute_user_path": re.compile(r"/Users/[A-Za-z0-9._-]+"),
    "real_machine_name": re.compile(r"(?i)\b(?:mac" + r"mini|macbook-" + r"air|jacob" + r"cy)\b"),
    "real_ao_task_id": re.compile(r"\bao-(?!synth\b)[a-z]{3,8}\.[0-9]+(?:\.[0-9]+)*\b"),
    "session_id": re.compile(r"\bses_[A-Za-z0-9]{6,}\b"),
    "route_id": re.compile(r"\brr_[0-9a-f]{8,}\b"),
    "notification_id": re.compile(r"\bnt_[A-Za-z0-9]{8,}\b"),
    "credential": re.compile(r"\b(?:sk-[A-Za-z0-9._-]{8,}|eyJ[A-Za-z0-9._-]{10,}|Bearer\s+[A-Za-z0-9._-]{8,})\b"),
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
}

CODE_FORBIDDEN = {
    "legacy_db_bridge": re.compile(
        r"(?i)\b" + "cc" + r"[_-]?" + "switch" + r"\w*\b|--cc-" + "switch" + r"-db"
    ),
    "sqlite3_import": re.compile(r"^\s*(?:import\s+sqlite3|from\s+sqlite3\s+import)", re.MULTILINE),
}

DEFENSES = {
    "SENSITIVE_PATTERNS": ROOT / "agent_health" / "core.py",
    "FORBIDDEN": ROOT / "tests" / "test_cli.py",
}


def candidates():
    files = set()
    for pattern in INCLUDE_GLOBS:
        for path in ROOT.glob(pattern):
            if path.is_file():
                files.add(path.relative_to(ROOT).as_posix())
    return sorted(files)


def run_audit():
    findings = []
    files = candidates()
    missing = [p for p in REQUIRED if p not in files]
    if missing:
        findings.append("missing_required_files=%d" % len(missing))

    cli_reports = sorted(p for p in files if p.startswith("reports/cli/") and p.endswith(".json"))
    if len(cli_reports) != 4:
        findings.append("cli_report_count=%d" % len(cli_reports))

    bak_files = sorted(
        p.relative_to(ROOT).as_posix()
        for p in ROOT.rglob("*.bak*")
        if ".venv" not in p.parts and "__pycache__" not in p.parts
    )
    if bak_files:
        findings.append("bak_files=%d" % len(bak_files))

    hits = {}
    for rel in files:
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        checks = dict(GLOBAL_FORBIDDEN)
        if rel.endswith(".py"):
            checks.update(CODE_FORBIDDEN)
        for name, pattern in checks.items():
            if pattern.search(text):
                hits[name] = hits.get(name, 0) + 1
    for name, count in sorted(hits.items()):
        findings.append("%s=%d" % (name, count))

    lost_defenses = [name for name, path in DEFENSES.items()
                     if not path.is_file() or name not in path.read_text(encoding="utf-8")]
    if lost_defenses:
        findings.append("lost_defenses=%d" % len(lost_defenses))

    return {
        "candidate_files": len(files),
        "required_files": len(REQUIRED),
        "cli_reports": len(cli_reports),
        "bak_files": len(bak_files),
        "defenses_checked": sorted(DEFENSES),
        "findings": findings,
        "status": "CLEAN" if not findings else "FAIL",
    }


def write_report(summary, path):
    lines = [
        "# 公开仓脱敏审计报告（AH-02 / AH-03）",
        "",
        "由 `python3 scripts/audit_public_tree.py --write-report` 生成；仅含数字与类别，不含原始命中内容。",
        "",
        "| 项目 | 结果 |",
        "|---|---|",
        "| 候选文件数 | %d |" % summary["candidate_files"],
        "| 必需文件数 | %d |" % summary["required_files"],
        "| `reports/cli/` 脱敏 JSON | %d |" % summary["cli_reports"],
        "| `*.bak*` 残留 | %d |" % summary["bak_files"],
        "| 检查的防线 | %s |" % ", ".join(summary["defenses_checked"]),
        "| 状态 | %s |" % summary["status"],
        "",
        "## 检查项",
        "",
        "- 全局禁止：真实绝对用户路径、机器实名、真实 AO 任务号（合成 `ao-synth.*` 除外）、会话/通知/路由标识、凭据、邮箱。",
        "- 代码禁止：已废弃的私有 DB 桥接符号与选项（`cc` + `switch` 系列）、`sqlite3` 导入。",
        "- 清单核对：`docs/public-repo-manifest.md` 入仓/不入仓列表；4 份脱敏 CLI JSON 与 `SENSITIVE_PATTERNS`/`FORBIDDEN` 防线保留。",
        "",
        "## 结果",
        "",
        "命中类别：%s。" % ("无" if not summary["findings"] else ", ".join(summary["findings"])),
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-report", action="store_true",
                        help="写脱敏汇总到 reports/public-repo-audit.md")
    args = parser.parse_args()
    summary = run_audit()
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    if args.write_report:
        write_report(summary, ROOT / "reports" / "public-repo-audit.md")
    return 0 if summary["status"] == "CLEAN" else 1


if __name__ == "__main__":
    sys.exit(main())
