"""Typer entry point for the Agent Health CLI (AH-01~AH-09).

Prerequisites: Python 3 + typer installed in the dedicated .venv (see docs/cli-install.md).
Cost: 0 model/API calls, no AO writes, no MCP server calls.
Boundaries: read-only unified routes config, live ao role list, governance registry,
role-directory skills and four independent client MCP config adapters.
"""

import json
from pathlib import Path
from typing import Optional

import typer

from . import core, __version__

app = typer.Typer(
    name="agent-health",
    invoke_without_command=True,
    help=(
        "Agent Health CLI（健康检查与角色技能管理）。\n"
        "前提：独立 .venv 内安装 typer；其余逻辑仅用标准库。\n"
        "数据源：统一 routes 配置（AGENTOPS_ROUTE_CONFIG > 默认 routes 文件 > 显式参数）、实时 ao role list、"
        "脱敏登记表（治理层字段）、角色目录 skills 与四客户端配置文件（只读 adapter）。\n"
        "费用：0 次模型/API 调用；不调用 MCP 服务器、不跨机 SSH、技能写入仅限显式管理命令、不启停工具、不回写 AO。\n"
        "边界：只读报告输出 stdout 与本地脱敏报告目录，不接 AO 运行代码、不做会话隔离。\n"
        "口径：四层状态（已安装/配置已启用/目标会话实际可见/任务实际调用）与四类结论不得互推；"
        "unknown 不判掉线或卡死，不产出实际节省结论。"
    ),
    no_args_is_help=True,
)
hook_app = typer.Typer(
    name="hook",
    help="独立只读通知探查入口（本期不接入 ao 运行代码，fail-open）。",
    no_args_is_help=True,
)
app.add_typer(hook_app, name="hook")


def _opts(ctx):
    node = ctx
    while node is not None:
        if isinstance(node.obj, dict):
            return node.obj
        node = node.parent
    return {}


def _context(opts):
    try:
        registry = core.read_registry(opts.get("registry"))
        route_cfg = core.load_route_config(opts.get("route_config"))
        live_roles = core.load_live_roles(route_cfg)
    except core.CliInputError as exc:
        typer.echo("输入错误: %s" % str(exc), err=True)
        raise typer.Exit(code=2) from exc
    return registry, route_cfg, live_roles


def _emit(result, opts, command):
    if opts.get("report"):
        result["report_file"] = core.write_report(result, command)
    if opts.get("json_output"):
        text = core.desensitize(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        text = core.desensitize(_render_text(result))
    typer.echo(text)


def _render_text(result, compact=False):
    cmd = result.get("command")
    lines = []
    if not compact:
        lines.append("[agent-health %s] %s" % (cmd, result.get("generated_utc")))
        reg_label = result.get("registry_mode")
        if reg_label == "absent":
            reg_label = "absent/optional"
        lines.append("数据源: registry=%s, client_mcp=%s, ssh_cross_machine=false, ao_write=false, model_api_calls=0"
                     % (reg_label,
                        result["data_scope"]["client_mcp_config"]))
        if result.get("hint"):
            lines.append("提示: %s" % result["hint"])
    if cmd == "probe":
        lines.append("角色=%s 客户端=%s 工具来源=%s"
                     % (result.get("role") or "-", result.get("client") or "-",
                        result.get("requirement_source")))
        placement = result.get("effective_placement") or {}
        if placement:
            lines.append("位置真源: machine=%s client=%s 来源=%s"
                         % (placement.get("machine"), placement.get("client"),
                            "、".join(placement.get("placement_sources") or [])))
        for item in result.get("items") or []:
            lines.append("  - %s [%s/%s] installed=%s config_enabled=%s session_visible=unknown actually_invoked=unknown"
                         % (item["ref"], item["ref_type"], item["registration_status"],
                            item["installed"], item["config_enabled"]))
            for note in item.get("notes") or []:
                lines.append("      注: %s" % note)
        lines.append("unknown 项=%d 待核项=%s" % (len(result.get("unknown_items") or []),
                                                 "、".join(result.get("gaps") or []) or "无"))
        lines.append("四层状态: 已安装 / 配置已启用 / 目标会话实际可见 / 任务实际调用；%s"
                     % result.get("interpretation", ""))
    elif cmd == "skills":
        s = result.get("summary") or {}
        lines.append("覆盖角色=%s 跳过角色=%s skills=%s lock一致=%s 本地改动=%s 缺失=%s 采样版本=%s"
                     % (s.get("roles_covered"), s.get("roles_skipped"), s.get("skills"),
                        s.get("consistent"), s.get("local_changes"), s.get("missing"),
                        (result.get("skills_baseline") or {}).get("version")))
        for row in result.get("roles") or []:
            lines.append("  - 角色=%s client=%s covered=%s gap=%s"
                         % (row["role"], row["client"] or "-", row["covered"], row["gap_reason"] or "无"))
            for c in row.get("clients") or []:
                lines.append("      %s: %s" % (c["client"], c.get("counts") or c.get("error")))
        if result.get("coverage_gaps"):
            lines.append("覆盖缺口: %s" % json.dumps(result["coverage_gaps"], ensure_ascii=False))
    elif cmd == "mcp":
        s = result.get("summary") or {}
        lines.append("adapter=%s registered=%s enabled=%s disabled=%s fail_open=%s"
                     % (s.get("adapters"), s.get("registered"), s.get("enabled"),
                        s.get("disabled"), s.get("fail_open")))
        for snap in result.get("snapshots") or []:
            lines.append("  - %s: source=%s scope=%s registered=%s enabled=%s disabled=%s visibility=%s errors=%s"
                         % (snap["client"], snap["source"], snap["scope"],
                            len(snap["registered"]), len(snap["enabled"]), len(snap["disabled"]),
                            snap["visibility"], "、".join(snap["errors"]) or "无"))
    elif cmd == "status":
        c = result.get("registry_counts") or {}
        lines.append("登记: 角色=%s 工具=%s 已注册AO=%s 缺AO=%s 有规划=%s 待核引用=%s"
                     % (c.get("roles"), c.get("tools"), c.get("roles_registered_ao"),
                        c.get("roles_missing_ao"), c.get("roles_with_plan"),
                        c.get("tool_ref_unresolved")))
        ms = result.get("client_mcp_summary") or {}
        lines.append("本机四客户端 MCP: fail_open=%s codes=%s"
                     % (ms.get("fail_open_count"), "、".join(ms.get("error_codes") or []) or "无"))
        rt = result.get("route_truth") or {}
        lines.append("统一配置: 本机映射=%s 配置机器=%s 配置角色=%s 实时角色=%s"
                     % (rt.get("local_host_mapped"), rt.get("config_machine_count"),
                        rt.get("config_role_count"), rt.get("live_role_count")))
        if result.get("role"):
            lines.append("角色明细: %s" % json.dumps(result.get("role_detail"), ensure_ascii=False))
        if result.get("machine"):
            lines.append("机器明细: %s" % json.dumps(result.get("machines"), ensure_ascii=False))
        lines.append("未知项数=%d（不判断活跃/掉线，不编节省量）" % len(result.get("registry_unknowns") or []))
    elif cmd == "binding":
        s = result.get("summary") or {}
        lines.append("核对=%s ok=%s mismatch=%s unknown=%s"
                     % (s.get("checked"), s.get("ok"), s.get("mismatch"), s.get("unknown")))
        for row in result.get("rows") or []:
            lines.append("  - %s: machine=%s client=%s adapter=%s status=%s reasons=%s"
                         % (row["role"], row["effective_machine"], row["effective_client"],
                            row["adapter_client"], row["status"], "、".join(row["reasons"]) or "无"))
    elif cmd == "hook pre-notify":
        lines.append("模式=%s 任务=%s 角色=%s fail_open=%s ao代码未改=%s 不回写AO=%s 不阻断AO=%s"
                     % (result.get("mode"), result.get("task"), result.get("role"),
                        result.get("fail_open"), result.get("ao_code_modified"),
                        result.get("ao_comment_written"), result.get("would_block_ao")))
        lines.extend(_render_text(result.get("probe") or {}, compact=True).splitlines())
    lines.append("边界: %s" % "；".join(result.get("boundaries") or []))
    return "\n".join(lines)


@app.callback()
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-V"),
    registry: Optional[Path] = typer.Option(
        None, "--registry", help="可选只读登记表路径（默认 data/tool-registry.json，缺失时自动回退 routes + ao role list；显式传入且缺失时报错）"
    ),
    route_config: Optional[Path] = typer.Option(
        None, "--route-config", help="只读统一路由配置路径（优先级低于 AGENTOPS_ROUTE_CONFIG 与默认 routes 文件）"
    ),
    config_home: Optional[Path] = typer.Option(
        None, "--config-home", help="只读客户端配置家目录覆盖（仅离线合成验收用）"
    ),
    json_output: bool = typer.Option(False, "--json", help="输出脱敏 JSON"),
    report: bool = typer.Option(False, "--report", help="另写本地脱敏报告到 reports/cli/"),
):
    """前提、费用与边界见 --help；技能管理可写入工作区。"""
    if version:
        typer.echo("agent-health " + __version__)
        raise typer.Exit()
    ctx.obj = {
        "registry": registry,
        "route_config": route_config,
        "config_home": config_home,
        "json_output": json_output,
        "report": report,
    }


@app.command("probe")
def probe_cmd(
    ctx: typer.Context,
    role: Optional[str] = typer.Option(None, "--role", help="按登记表角色取其工具需求"),
    app: Optional[str] = typer.Option(None, "--app", help="按客户端/app 汇总相关角色工具需求"),
    tools: Optional[str] = typer.Option(None, "--tools", help="显式所需工具清单（逗号分隔，覆盖登记表需求）"),
):
    """只读探查所需 MCP/Skill 的四层状态与 unknown；不推定可用、技能写入仅限显式管理命令。"""
    if bool(role) == bool(app):
        typer.echo("参数错误: --role 与 --app 必须且只能指定一个", err=True)
        raise typer.Exit(code=2)
    opts = _opts(ctx)
    registry, route_cfg, live_roles = _context(opts)
    try:
        result = core.probe(registry, role=role, app=app, tools=tools,
                            route_cfg=route_cfg, live_roles=live_roles,
                            config_home=opts.get("config_home"))
    except core.CliInputError as exc:
        typer.echo("输入错误: %s" % str(exc), err=True)
        raise typer.Exit(code=2) from exc
    _emit(result, opts, "probe")


skills_app = typer.Typer(invoke_without_command=True)
app.add_typer(skills_app, name="skills")

presets_app = typer.Typer(no_args_is_help=True, help="Manage offline, user-owned role model presets.")
app.add_typer(presets_app, name="presets")
quota_app = typer.Typer(no_args_is_help=True, help="Normalize an explicitly supplied local quota snapshot.")
app.add_typer(quota_app, name="quota")


def _preset_call(fn, *args, **kwargs):
    from . import presets
    try:
        result = fn(*args, **kwargs)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        typer.echo(f"Preset operation failed: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, sort_keys=True))


@presets_app.command("list")
def preset_list(workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False)):
    from .presets import list_presets
    _preset_call(list_presets, workspace)


@presets_app.command("validate")
def preset_validate(workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False)):
    from .presets import validate
    _preset_call(validate, workspace)


@presets_app.command("set")
def preset_set(role: str, client: str = typer.Option(..., "--client"),
               model: str = typer.Option(..., "--model"),
               fallback: list[str] = typer.Option([], "--fallback"),
               workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False)):
    """Save one role's long-term preset without changing a live session."""
    from .presets import set_preset
    _preset_call(set_preset, workspace, role, client, model, fallback)


@presets_app.command("export")
def preset_export(workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False),
                  output: Path = typer.Option(..., "--output")):
    from .presets import export_presets
    _preset_call(export_presets, workspace, output)


@presets_app.command("preview")
def preset_preview(role: str, workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False),
                   client: Optional[str] = typer.Option(None, "--client"),
                   model: Optional[str] = typer.Option(None, "--model")):
    from .presets import apply_preview
    _preset_call(apply_preview, workspace, role, client, model)


@presets_app.command("apply")
def preset_apply(role: str, workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False),
                 objective: str = typer.Option(..., "--objective"),
                 task: str = typer.Option(..., "--task"),
                 progress: str = typer.Option(..., "--progress"),
                 side_effects: str = typer.Option(..., "--side-effects"),
                 blockers: str = typer.Option(..., "--blockers"),
                 next_step: str = typer.Option(..., "--next-step"),
                 client: Optional[str] = typer.Option(None, "--client"),
                 model: Optional[str] = typer.Option(None, "--model")):
    """Create a handoff record; no model config changes until old-stop confirmation."""
    from .presets import begin_handoff
    _preset_call(begin_handoff, workspace, role, objective=objective, task=task, progress=progress,
                 side_effects=side_effects, blockers=blockers, next_step=next_step,
                 client=client, model=model)


@presets_app.command("confirm-stop")
def preset_confirm_stop(role: str, workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False)):
    from .presets import confirm_old_stop
    _preset_call(confirm_old_stop, workspace, role)


@presets_app.command("confirm-resume")
def preset_confirm_resume(role: str, continuation: str = typer.Option(..., "--continuation"),
                          workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False)):
    from .presets import confirm_new_resume
    _preset_call(confirm_new_resume, workspace, role, continuation=continuation)


@presets_app.command("rollback")
def preset_rollback(role: str, workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False)):
    from .presets import rollback
    _preset_call(rollback, workspace, role)


@quota_app.command("diagnose")
def quota_diagnose(source: str = typer.Option(..., "--source"),
                   snapshot: Path = typer.Option(..., "--snapshot", exists=True, dir_okay=False)):
    from .quota import diagnose_file
    try:
        result = diagnose_file(source, snapshot)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        typer.echo(f"Quota snapshot unavailable: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(json.dumps(result, ensure_ascii=False, sort_keys=True))


@skills_app.callback()
def skills_cmd(
    ctx: typer.Context,
    role: Optional[str] = typer.Option(None, "--role", help="只看指定角色目录"),
    cross_check: bool = typer.Option(False, "--cross-check", help="可选离线 npx skills 交叉校验（仅建议，不联网）"),
):
    """Inventory or manage workspace skill links."""
    if ctx.invoked_subcommand is not None:
        return
    opts = _opts(ctx)
    registry, route_cfg, live_roles = _context(opts)
    try:
        result = core.skills(registry, role=role, route_cfg=route_cfg,
                             live_roles=live_roles, config_home=opts.get("config_home"),
                             cross_check=cross_check)
    except core.CliInputError as exc:
        typer.echo("输入错误: %s" % str(exc), err=True)
        raise typer.Exit(code=2) from exc
    _emit(result, opts, "skills")


@app.command("mcp")
def mcp_cmd(
    ctx: typer.Context,
    client: Optional[str] = typer.Option(None, "--client", help="只看指定客户端（codex/opencode/claude/agy）"),
):
    """四独立只读 adapter → 统一 ClientMcpSnapshot；fail-open，不调用服务器。"""
    opts = _opts(ctx)
    registry, route_cfg, live_roles = _context(opts)
    try:
        result = core.mcp(registry, client=client, route_cfg=route_cfg,
                          live_roles=live_roles, config_home=opts.get("config_home"))
    except core.CliInputError as exc:
        typer.echo("输入错误: %s" % str(exc), err=True)
        raise typer.Exit(code=2) from exc
    _emit(result, opts, "mcp")


@app.command("status")
def status_cmd(
    ctx: typer.Context,
    role: Optional[str] = typer.Option(None, "--role", help="只看指定角色的登记状态"),
    machine: Optional[str] = typer.Option(None, "--machine", help="只看指定机器的只读摘要"),
):
    """汇总 AO 声明快照、四客户端 MCP 配置摘要与登记缺口；不判断活跃或掉线。"""
    opts = _opts(ctx)
    registry, route_cfg, live_roles = _context(opts)
    try:
        result = core.status(registry, role=role, machine=machine,
                             route_cfg=route_cfg, live_roles=live_roles,
                             config_home=opts.get("config_home"))
    except core.CliInputError as exc:
        typer.echo("输入错误: %s" % str(exc), err=True)
        raise typer.Exit(code=2) from exc
    _emit(result, opts, "status")


@app.command("binding")
def binding_cmd(
    ctx: typer.Context,
    role: Optional[str] = typer.Option(None, "--role", help="只看指定角色（默认全量）"),
):
    """只读核对角色与机器、客户端 adapter 一致性；不写路由。"""
    opts = _opts(ctx)
    registry, route_cfg, live_roles = _context(opts)
    try:
        result = core.binding(registry, role=role, route_cfg=route_cfg,
                              live_roles=live_roles, config_home=opts.get("config_home"))
    except core.CliInputError as exc:
        typer.echo("输入错误: %s" % str(exc), err=True)
        raise typer.Exit(code=2) from exc
    _emit(result, opts, "binding")


@hook_app.command("pre-notify")
def hook_pre_notify_cmd(
    ctx: typer.Context,
    task: str = typer.Option(..., "--task", help="任务号（仅 ID，不传正文或会话标识）"),
    role: str = typer.Option(..., "--role", help="目标角色"),
    app: Optional[str] = typer.Option(None, "--app", help="可选覆盖客户端/app"),
    tools: Optional[str] = typer.Option(None, "--tools", help="可选显式所需工具清单"),
):
    """独立只读通知前探查（fail-open）；不改 ao、不回写 AO 评论、不阻断通知。"""
    opts = _opts(ctx)
    registry, route_cfg, live_roles = _context(opts)
    try:
        result = core.hook_pre_notify(registry, task=task, role=role, app=app, tools=tools,
                                      route_cfg=route_cfg, live_roles=live_roles,
                                      config_home=opts.get("config_home"))
    except core.CliInputError as exc:
        typer.echo("输入错误: %s" % str(exc), err=True)
        raise typer.Exit(code=2) from exc
    _emit(result, opts, "hook pre-notify")


@skills_app.command("restore")
def restore_cmd(
    workspace: Path = typer.Option(..., "--workspace", exists=True, file_okay=False),
    dry_run: bool = typer.Option(False, "--dry-run"),
    check: bool = typer.Option(False, "--check"),
):
    """Link configured public and private skills without replacing existing files."""
    from .assemble import assemble
    try:
        report = assemble(workspace, dry_run=dry_run, check=check)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        typer.echo(f"Cannot assemble skills: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(json.dumps(report, sort_keys=True))


def _binding(action, workspace, **kwargs):
    import subprocess
    from .bindings import edit
    try:
        value = edit(action, workspace, **kwargs)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.CalledProcessError) as exc:
        raise typer.BadParameter(str(exc)) from None
    typer.echo(json.dumps(value, ensure_ascii=False, sort_keys=True))


@skills_app.command("create")
def create_skill(skill: str, role: str = typer.Option(..., "--role"),
                 workspace: Optional[Path] = typer.Option(None,"--workspace"),
                 dry_run: bool = typer.Option(False,"--dry-run")):
    """Create a private skill and register its first role."""
    _binding("create", workspace, name=skill, role=role, dry_run=dry_run)


@skills_app.command("link")
def link_skill(skill: str, role: str = typer.Option(...,"--role"),
               source: Optional[str] = typer.Option(None,"--source"),
               workspace: Optional[Path] = typer.Option(None,"--workspace"),
               dry_run: bool = typer.Option(False,"--dry-run")):
    """Link an existing skill. Use --source alias/path/name for ambiguous names."""
    _binding("link", workspace, name=skill,role=role,source=source,dry_run=dry_run)


@skills_app.command("list")
def list_skills(role: Optional[str] = typer.Option(None,"--role"),
                workspace: Optional[Path] = typer.Option(None,"--workspace")):
    """Show configured skill references for one role or the whole workspace."""
    _binding("list",workspace,role=role)


@skills_app.command("sync")
def sync_skills(source: Optional[str] = typer.Option(None,"--source"),
                workspace: Optional[Path] = typer.Option(None,"--workspace"),
                dry_run: bool = typer.Option(False,"--dry-run")):
    """Pin a reviewed source commit and refresh checksums. Does not push."""
    _binding("sync",workspace,source=source,dry_run=dry_run)

@skills_app.command("rm")
def unlink_skill(skill: str, role: str = typer.Option(...,"--role"),
                 workspace: Optional[Path] = typer.Option(None,"--workspace"),
                 dry_run: bool = typer.Option(False,"--dry-run")):
    """Remove one configured role link, preserving the source."""
    _binding("rm", workspace, name=skill,role=role,dry_run=dry_run)

@skills_app.command("update")
def update_skills(source: str = typer.Option(..., "--source"),
                  repo: str = typer.Option(..., "--from"),
                  workspace: Optional[Path] = typer.Option(None, "--workspace"),
                  dry_run: bool = typer.Option(False, "--dry-run")):
    """Fetch a public source once via npx and update its configured role links."""
    import subprocess
    from .public_update import update
    try:
        report = update(workspace, source, repo, dry_run)
    except subprocess.SubprocessError:
        raise typer.BadParameter("npx fetch failed or timed out") from None
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from None
    typer.echo(json.dumps(report, sort_keys=True))
