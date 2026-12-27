"""Standard-library core for the Agent Health read-only CLI (AH-01~AH-09).

Data scope (strictly read-only, no CC Switch dependency):
  - unified routes config (AGENTOPS_ROUTE_CONFIG > ~/.agents/agentops-routes.json > explicit)
  - live `ao role list` for role placement (read-only)
  - data/tool-registry.json for governance fields only (or an explicit synthetic registry)
  - per-role skill directories (SKILL.md / skills-lock.json v2) via skills_scan
  - per-client MCP configuration via four independent adapters in mcp_adapters

No writes to any source, no SSH, no AO mutation, no model/API calls, no MCP
server calls and no subprocess except read-only `ao role list` and optional
offline `npx skills` cross-check.
"""

import datetime
import json
import os
import re
import subprocess
from pathlib import Path

from . import mcp_adapters, skills_scan

HOME_ROOT = Path.home() / "platform" / "agent-health"
DEFAULT_ROUTE_CONFIG = Path.home() / ".agents" / "agentops-routes.json"


def resolve_root():
    """Locate the data root (AGENT_HEALTH_HOME wins, else workspace default)."""
    env = os.environ.get("AGENT_HEALTH_HOME")
    if env and env.strip():
        return Path(env.strip()).expanduser().resolve()
    return HOME_ROOT


ROOT = resolve_root()
DEFAULT_REGISTRY = ROOT / "data" / "tool-registry.json"
REPORT_DIR = ROOT / "reports" / "cli"

CLIENT_ALIASES = {
    "codex": "codex",
    "codex-desktop": "codex",
    "claude": "claude",
    "claude-code": "claude",
    "gemini": "agy",
    "agy": "agy",
    "antigravity": "agy",
    "opencode": "opencode",
    "workbuddy": "workbuddy",
    "codebuddy": "codebuddy",
    "copilot": "copilot",
    "dsh": "dsh",
    "kaka": "kaka",
}
TASK_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

SENSITIVE_PATTERNS = (
    re.compile(r"/Users/[A-Za-z0-9._/\-]+"),
    re.compile(r"~[A-Za-z0-9._/\-]+"),
    re.compile(r"\b[A-Za-z0-9_-]+\.local\b"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\bses_[A-Za-z0-9]{6,}\b"),
    re.compile(r"\bnt_[A-Za-z0-9]{8,}\b"),
    re.compile(r"\brr_[0-9a-f]{8,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9._-]{10,}"),
    re.compile(r"\bsk-[A-Za-z0-9._-]{8,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{8,}"),
)

PRESET_TOOLS = frozenset({"node_repl"})
MANUAL_TOOLS = frozenset({"keyrotator-secrets"})

FAIL_OPEN_CODES = {
    "skills": "skills_inventory_unavailable",
    "mcp": "client_mcp_config_unavailable",
    "routes": "route_config_unavailable",
}


class CliInputError(ValueError):
    """Safe, desensitized input error."""


def desensitize(text):
    """Defense-in-depth redaction for any rendered output or report."""
    out = str(text)
    for pattern in SENSITIVE_PATTERNS:
        out = pattern.sub("[redacted]", out)
    return out


def normalize_app(name):
    if not name:
        return None
    return CLIENT_ALIASES.get(str(name).strip().lower())


def utc_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def empty_registry():
    """Return an empty optional registry when the default file is absent."""
    return {
        "mode": "absent",
        "schema": "optional_absent",
        "roles": [],
        "tools": [],
        "tool_ref_map": {},
        "reference_rules": {},
        "counts": {},
        "unknowns": [],
    }


def _is_registry_absent(registry):
    return not registry or registry.get("mode") == "absent"


def read_registry(path=None):
    """Read the optional governance registry JSON without modifying it.

    If `path` is omitted and DEFAULT_REGISTRY does not exist, return an empty
    optional registry (`mode="absent"`). If `path` is explicitly provided and
    missing, raise CliInputError("registry_not_found").
    """
    explicit = path is not None
    p = Path(path) if explicit else DEFAULT_REGISTRY
    if not p.is_file():
        if explicit:
            raise CliInputError("registry_not_found")
        return empty_registry()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CliInputError("registry_unreadable") from exc
    if not isinstance(data, dict) or "roles" not in data or "tools" not in data:
        raise CliInputError("registry_schema_invalid")
    return data


def resolve_route_config_path(explicit=None):
    """Precedence: AGENTOPS_ROUTE_CONFIG > ~/.agents/agentops-routes.json > explicit."""
    env = os.environ.get("AGENTOPS_ROUTE_CONFIG")
    if env and env.strip():
        return Path(env.strip()).expanduser().resolve()
    if DEFAULT_ROUTE_CONFIG.is_file():
        return DEFAULT_ROUTE_CONFIG
    if explicit:
        return Path(explicit).expanduser().resolve()
    return DEFAULT_ROUTE_CONFIG


def _machine_aliases(name, info):
    aliases = {name}
    if isinstance(info, dict):
        for key in ("host", "hostname", "ssh_alias", "alias", "machine"):
            val = info.get(key)
            if isinstance(val, str) and val.strip():
                aliases.add(val.strip())
    return sorted(aliases)


def map_machine_name(raw, route_cfg):
    """Map a live AO hostname or alias to the canonical config machine name."""
    if not raw:
        return "unknown"
    key = str(raw).strip().lower()
    for name, aliases in (route_cfg.get("machine_aliases") or {}).items():
        if key in [str(a).lower() for a in aliases]:
            return name
    return "unknown"


def load_route_config(explicit=None):
    """Read unified routes config (read-only), tolerant of legacy `ssh` layout."""
    path = resolve_route_config_path(explicit)
    cfg = {
        "available": False,
        "source": "env" if os.environ.get("AGENTOPS_ROUTE_CONFIG") else "default",
        "machines": {},
        "machine_aliases": {},
        "roles": {},
        "local_machine": "unknown",
        "local_host_mapped": False,
    }
    if explicit and not os.environ.get("AGENTOPS_ROUTE_CONFIG") and not DEFAULT_ROUTE_CONFIG.is_file():
        cfg["source"] = "explicit"
    if not path.is_file():
        cfg["error"] = "route_config_not_found"
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg["error"] = "route_config_unreadable"
        return cfg
    if not isinstance(data, dict):
        cfg["error"] = "route_config_schema_invalid"
        return cfg
    machines = {}
    raw_machines = data.get("machines") or data.get("ssh") or {}
    if isinstance(raw_machines, dict):
        for name, info in raw_machines.items():
            machines[str(name)] = info if isinstance(info, dict) else {}
    roles = {}
    raw_roles = data.get("roles") or {}
    if isinstance(raw_roles, dict):
        for name, info in raw_roles.items():
            if isinstance(info, dict):
                roles[str(name)] = {
                    "default_machine": info.get("default_machine"),
                    "target_dir": info.get("target_dir"),
                    "target_dir_configured": bool(info.get("target_dir")),
                    "health_check": info.get("health_check"),
                }
    cfg["machines"] = machines
    cfg["machine_aliases"] = {
        name: _machine_aliases(name, info) for name, info in machines.items()
    }
    cfg["roles"] = roles
    hostname = socket_hostname()
    for name, aliases in cfg["machine_aliases"].items():
        if hostname in [a.lower() for a in aliases]:
            cfg["local_machine"] = name
            cfg["local_host_mapped"] = True
            break
    cfg["available"] = True
    return cfg


def socket_hostname():
    import socket
    return socket.gethostname().lower()


def load_live_roles(route_cfg=None, inject=None):
    """Read live `ao role list` (read-only); canonicalize machine names via routes config."""
    result = {"available": False, "roles": {}, "error": None}
    if inject is not None:
        raw_items = inject
        result["available"] = True
        result["source"] = "synthetic"
    else:
        try:
            proc = subprocess.run(
                ["ao", "role", "list"], capture_output=True, text=True, timeout=3, check=False
            )
            if proc.returncode != 0:
                result["error"] = "ao_role_list_unavailable"
                return result
            payload = json.loads(proc.stdout)
            raw_items = payload.get("items") or []
            result["available"] = True
            result["source"] = "ao_role_list"
        except (OSError, ValueError, subprocess.SubprocessError):
            result["error"] = "ao_role_list_unavailable"
            return result
    cfg = route_cfg or {"machine_aliases": {}}
    for item in raw_items:
        if not isinstance(item, dict) or not item.get("role"):
            continue
        result["roles"][str(item["role"])] = {
            "client": item.get("client"),
            "machine": map_machine_name(item.get("machine"), cfg),
            "declared_at": item.get("declared_at"),
        }
    return result


def _split_refs(value):
    if not value:
        return []
    if isinstance(value, list):
        parts = value
    else:
        parts = re.split(r"[/,，\s]+", str(value))
    seen = set()
    out = []
    for part in parts:
        p = str(part).strip()
        if p in ("", "—", "-", "无", "N/A", "n/a"):
            continue
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def role_by_name(registry, role, optional=False):
    if not role:
        return None
    for r in (registry or {}).get("roles") or []:
        if r.get("role") == role:
            return r
    if optional or _is_registry_absent(registry):
        return None
    raise CliInputError("role_not_in_registry")


def resolve_ref(ref, registry):
    builtin = set((registry.get("reference_rules") or {}).get("builtin") or [])
    tools = {t.get("id"): t for t in registry.get("tools") or []}
    ref_map = registry.get("tool_ref_map") or {}
    if ref in builtin:
        return {"ref": ref, "ref_type": "builtin", "resolved": ref, "status": "内建能力"}
    entry = ref_map.get(ref)
    if isinstance(entry, dict) and entry.get("resolves_to") in tools:
        return {
            "ref": ref, "ref_type": "tool_id",
            "resolved": entry["resolves_to"], "status": "已登记",
        }
    if ref in tools:
        return {"ref": ref, "ref_type": "tool_id", "resolved": ref, "status": "已登记"}
    status = entry.get("status", "未登记待核") if isinstance(entry, dict) else "未登记待核"
    return {"ref": ref, "ref_type": "abstract", "resolved": None, "status": status}


def _required_refs(registry, role=None, app=None, tools=None):
    explicit = _split_refs(tools) if isinstance(tools, str) else (list(tools) if tools else [])
    if explicit:
        return explicit, "explicit"
    rec = role_by_name(registry, role)
    if rec:
        plan = rec.get("plan") or {}
        raw = _split_refs(rec.get("base_tools"))
        raw += _split_refs(plan.get("base_tools"))
        raw += _split_refs(plan.get("on_demand_tools"))
        seen = set()
        refs = []
        for item in raw:
            if item not in seen:
                seen.add(item)
                refs.append(item)
        return refs, "role_plan"
    if app:
        refs = []
        for rec in registry.get("roles") or []:
            clients = [normalize_app(c) for c in (rec.get("plan", {}).get("client") or [])]
            clients += [normalize_app(c) for c in (rec.get("client_pref") or [])]
            if app in clients:
                refs += _split_refs(rec.get("base_tools"))
        return refs, "app_roles"
    return [], "none"


def _meta(command, registry, route_cfg=None, live_roles=None, config_home=None):
    route_cfg = route_cfg or {"available": False, "local_machine": "unknown"}
    live_roles = live_roles or {"available": False}
    local = route_cfg.get("local_machine") or "unknown"
    snaps = mcp_adapters.probe_mcp(config_home=config_home)
    mcp_ok = any(not s["errors"] for s in snaps)
    absent = _is_registry_absent(registry)
    empty_sources = absent and not route_cfg.get("available") and not live_roles.get("available")
    meta = {
        "command": command,
        "generated_utc": utc_stamp(),
        "registry_mode": "absent" if absent else registry.get("mode", "unknown"),
        "registry_schema": "optional_absent" if absent else registry.get("schema", "unknown"),
        "registry_optional": True,
        "skills_baseline": skills_scan.SKILLS_BASELINE,
        "data_scope": {
            "route_config": "read-only" if route_cfg.get("available") else "unavailable",
            "live_ao_roles": "read-only" if live_roles.get("available") else "unavailable",
            "registry": "absent/optional" if absent else "read-only (governance fields)",
            "client_mcp_config": "read-only (four adapters)" if mcp_ok else FAIL_OPEN_CODES["mcp"],
            "skills_directories": "read-only (stdlib directory scan)",
            "ssh_cross_machine": False,
            "ao_write": False,
            "mcp_server_calls": 0,
            "model_api_calls": 0,
        },
        "route_truth": {
            "local_machine": local,
            "local_host_mapped": bool(route_cfg.get("local_host_mapped")),
            "config_machine_count": len(route_cfg.get("machines") or {}),
            "config_role_count": len(route_cfg.get("roles") or {}),
            "live_role_count": len(live_roles.get("roles") or {}),
            "precedence": "AGENTOPS_ROUTE_CONFIG > default routes config > explicit; live ao role list for placement; tool-registry.json optional governance-only",
        },
        "tool_state_layers": registry.get("tool_state_layers") or [
            "installed 已安装", "config_enabled 配置已启用",
            "session_visible 目标会话实际可见", "actually_invoked 任务实际调用",
        ],
        "state_layer_coverage": {
            "installed": "offline_registry_and_directory",
            "config_enabled": "offline_client_config",
            "session_visible": "not_verified_unknown",
            "actually_invoked": "not_verified_unknown",
        },
        "conclusion_classes": registry.get("conclusion_classes") or {},
        "interpretation": (
            "配置层信号不等于目标会话实际可见或任务实际调用；unknown 不判掉线或卡死；"
            "本期不产出实际节省结论"
        ),
    }
    if empty_sources:
        meta["hint"] = (
            "未检测到 routes 配置、ao role list 与登记表；返回空状态，"
            "可通过 --route-config 或 --registry 指定"
        )
    return meta


def effective_role_placement(registry, role, route_cfg=None, live_roles=None):
    """Resolve machine/client/dir truth: live ao role list + routes config, registry fallback."""
    cfg = route_cfg or {"roles": {}, "machines": {}, "machine_aliases": {}, "local_machine": "unknown"}
    live = (live_roles or {}).get("roles") or {}
    rec = role_by_name(registry, role, optional=True) or {}
    live_rec = live.get(role)
    cfg_role = (cfg.get("roles") or {}).get(role) or {}
    machines = cfg.get("machines") or {}
    sources = []
    machine = None
    if live_rec and live_rec.get("machine") != "unknown":
        machine = live_rec["machine"]
        sources.append("live_ao_role_list")
    elif cfg_role.get("default_machine"):
        machine = cfg_role["default_machine"]
        sources.append("routes_config")
    else:
        fallback = (rec.get("plan") or {}).get("machine") or rec.get("machine_pref") or []
        if fallback:
            machine = str(fallback[0]).split()[0]
            sources.append("registry_machine_pref_fallback")
    if machine and machine not in machines:
        machine = "unknown"
    client = (live_rec or {}).get("client") if live_rec else None
    if not client:
        plan = (rec.get("plan") or {})
        fallback_client = (plan.get("client") or rec.get("client_pref") or [None])[0]
        if fallback_client:
            client = fallback_client
            sources.append("registry_client_fallback")
    return {
        "machine": machine or "unknown",
        "client": client,
        "target_dir_configured": bool(cfg_role.get("target_dir_configured") or rec.get("dir")),
        "target_dir_source": "routes_config" if cfg_role.get("target_dir_configured") else (
            "registry_dir_fallback" if rec.get("dir") else "unknown"
        ),
        "placement_sources": sources,
        "registered_in_live_ao": bool(live_rec),
    }


def _enabled_names(snaps, client):
    for snap in snaps:
        if snap["client"] == client:
            return set(snap.get("enabled") or [])
    return set()


def probe(registry, role=None, app=None, tools=None, route_cfg=None, live_roles=None,
          config_home=None):
    """Probe required MCP/Skill refs against offline config (four-layer, no inference)."""
    role_rec = role_by_name(registry, role)
    placement = effective_role_placement(registry, role, route_cfg, live_roles) if role else None
    plan = (role_rec or {}).get("plan") or {}
    app_raw = (
        app
        or (plan.get("client") or [None])[0]
        or ((role_rec or {}).get("client_pref") or [None])[0]
        or ((placement or {}).get("client"))
    )
    client = normalize_app(app_raw)
    refs, source = _required_refs(registry, role, client, tools)
    tools_by_id = {t.get("id"): t for t in registry.get("tools") or []}
    snaps = mcp_adapters.probe_mcp(config_home=config_home)
    enabled = _enabled_names(snaps, client)
    items = []
    for ref in refs:
        res = resolve_ref(ref, registry)
        tid = res["resolved"]
        tool_rec = tools_by_id.get(tid, {})
        clients = tool_rec.get("clients") or {}
        client_rec = clients.get(client) if client else None
        installed = True if res["ref_type"] == "builtin" else (
            client_rec.get("installed") if isinstance(client_rec, dict) else None
        )
        if res["ref_type"] == "builtin":
            config_enabled = None
        elif ref in PRESET_TOOLS or tid in PRESET_TOOLS:
            config_enabled = "app_preset"
        elif ref in enabled or (tid and tid in enabled):
            config_enabled = True
        elif isinstance(client_rec, dict) and client_rec.get("enabled") is False:
            config_enabled = False
        else:
            config_enabled = None
        notes = []
        if ref in PRESET_TOOLS or tid in PRESET_TOOLS:
            notes.append("应用预置，不计入派发集")
        if ref in MANUAL_TOOLS or tid in MANUAL_TOOLS:
            notes.append("人工管理默认，不按客户端配置勾选推定")
        if config_enabled is True:
            notes.append("仅配置启用信号，未知会话可见与调用")
        if res["status"] in ("占位待核", "未登记待核"):
            notes.append("待核，不自动启用或禁用")
        items.append({
            "ref": ref,
            "ref_type": res["ref_type"],
            "resolved": tid,
            "registration_status": res["status"],
            "installed": installed,
            "config_enabled": config_enabled,
            "session_visible": None,
            "actually_invoked": None,
            "conclusion_class": "offline_verified" if config_enabled is not None or installed is not None else "unknown",
            "notes": notes,
        })
    result = _meta("probe", registry, route_cfg, live_roles, config_home)
    result.update({
        "role": role,
        "effective_placement": effective_role_placement(registry, role, route_cfg, live_roles) if role else None,
        "client": client,
        "requirement_source": source,
        "client_mcp": [s for s in snaps if not client or s["client"] == client],
        "items": items,
        "unknown_items": [
            i["ref"] for i in items
            if i["session_visible"] is None or i["actually_invoked"] is None
        ],
        "gaps": [i["ref"] for i in items if i["registration_status"] in ("占位待核", "未登记待核")],
        "boundaries": [
            "只读探查，不改配置、不启停工具、不做会话隔离",
            "不调用 MCP 服务器、不回写 AO 评论、不做活跃/掉线判断",
        ],
    })
    return result


def skills(registry, role=None, route_cfg=None, live_roles=None, config_home=None,
           cross_check=False, approved_roots=None):
    """Role-directory skills inventory (AH-04/AH-05), pure stdlib + optional offline cross-check."""
    cfg = route_cfg or {"available": False, "roles": {}, "local_machine": "unknown"}
    live = live_roles or {"available": False, "roles": {}}
    rows, gaps, paths = skills_scan.role_directory_plan(
        cfg, live, registry=registry, approved_roots=approved_roots
    )
    reports = []
    for row in rows:
        if role and row["role"] != role:
            continue
        entry = {
            "role": row["role"], "client": row["client"], "machine": row["machine"],
            "covered": row["covered"], "gap_reason": row["gap_reason"],
            "sources": row["sources"], "clients": [],
        }
        if row["covered"]:
            for client in ([normalize_app(row["client"])] if row["client"] else list(mcp_adapters.CLIENTS)):
                if client not in skills_scan.CLIENT_SKILL_DIRS:
                    entry["clients"].append({"client": client, "available": False,
                                             "error": "client_not_mapped"})
                    continue
                item = skills_scan.scan_client_skills(paths[row["role"]], client)
                if cross_check:
                    item["cross_check"] = skills_scan.cross_check_offline(paths[row["role"]], client)
                entry["clients"].append(item)
        reports.append(entry)
    result = _meta("skills", registry, cfg, live, config_home)
    totals = {"roles_covered": 0, "roles_skipped": len(gaps), "skills": 0,
              "consistent": 0, "local_changes": 0, "missing": 0}
    for entry in reports:
        totals["roles_covered"] += 1 if entry["covered"] else 0
        for c in entry["clients"]:
            counts = c.get("counts") or {}
            for key in ("skills", "consistent", "local_changes", "missing"):
                totals[key] += counts.get(key, 0)
    result.update({
        "role": role,
        "roles": reports,
        "coverage_gaps": gaps,
        "summary": totals,
        "cross_check_enabled": bool(cross_check),
        "boundaries": [
            "仅扫获准团队角色目录；个人/科研/无关目录跳过并列覆盖缺口",
            "纯标准库目录扫描为真源；npx skills 仅可选离线交叉校验，绝不网络拉取或写锁文件",
            "不执行 skills add/install/sync/update/remove/use；unknown 不判掉线，不编实际节省",
        ],
    })
    return result


def mcp(registry, client=None, route_cfg=None, live_roles=None, config_home=None):
    """Unified read-only MCP probe across four independent adapters (AH-06/AH-07)."""
    snaps = mcp_adapters.probe_mcp(client=client, config_home=config_home)
    result = _meta("mcp", registry, route_cfg, live_roles, config_home)
    result.update({
        "client": client,
        "snapshots": snaps,
        "summary": {
            "adapters": len(snaps),
            "registered": sum(len(s["registered"]) for s in snaps),
            "enabled": sum(len(s["enabled"]) for s in snaps),
            "disabled": sum(len(s["disabled"]) for s in snaps),
            "fail_open": sum(1 for s in snaps if s["errors"]),
        },
        "boundaries": [
            "四独立只读 adapter → 统一 ClientMcpSnapshot；claude 禁用列表优先",
            "fail-open 仅含 errors 与 visibility=unknown，不输出原始路径或凭据",
            "不调用 MCP 服务器、不写配置、不启动进程；四层状态不互推，unknown 不判掉线",
        ],
    })
    return result


def status(registry, role=None, machine=None, route_cfg=None, live_roles=None, config_home=None):
    cfg = route_cfg or {"available": False, "machines": {}, "roles": {}, "local_machine": "unknown"}
    live = live_roles or {"available": False, "roles": {}}
    snaps = mcp_adapters.probe_mcp(config_home=config_home)
    result = _meta("status", registry, cfg, live, config_home)
    counts = dict(registry.get("counts") or {})
    result.update({
        "role": role,
        "machine": machine,
        "registry_counts": counts,
        "registry_unknowns": registry.get("unknowns") or [],
        "client_mcp_summary": {
            "snapshots": snaps,
            "fail_open_count": sum(1 for s in snaps if s["errors"]),
            "error_codes": sorted({e for s in snaps for e in s["errors"]}),
        },
        "machines": {},
        "role_detail": None,
        "boundaries": [
            "机器与角色位置真源为统一 routes.json + 实时 ao role list；登记表仅保留治理层字段",
            "MCP 配置摘要来自四客户端只读 adapter；不调用服务器、不据此判会话可见或实际调用",
            "不判断活跃或掉线；缺失数据标未知；不编造节省量",
        ],
    })
    machines = cfg.get("machines") or {}
    for name, info in machines.items():
        if machine and name != machine:
            continue
        result["machines"][name] = {
            "ssh_configured": bool(isinstance(info, dict) and info.get("host")),
            "is_local": name == cfg.get("local_machine"),
            "repo_configured": bool(isinstance(info, dict) and info.get("repo")),
        }
    if machine and machine not in machines:
        result["machines"][machine] = {"status": "unknown", "note": "统一配置无该机器条目，不跨机读取"}
    if role:
        rec = role_by_name(registry, role)
        result["role_detail"] = {
            "role": (rec or {}).get("role") or role,
            "cn": (rec or {}).get("cn"),
            "governance": {
                k: rec.get(k) for k in ("model_tier", "client_pref", "base_tools", "task_tools", "plan")
                if k in rec
            } if rec else {},
            "placement": effective_role_placement(registry, role, cfg, live),
            "registered_status": (rec or {}).get("status"),
            "registry_fallback_only": bool(rec) and not live.get("available"),
        }
    return result


def binding(registry, role=None, route_cfg=None, live_roles=None, config_home=None):
    if role:
        role_by_name(registry, role)
    cfg = route_cfg or {"available": False, "machines": {}, "roles": {}, "local_machine": "unknown"}
    live = live_roles or {"available": False, "roles": {}}
    snaps = mcp_adapters.probe_mcp(config_home=config_home)
    rows = []
    local = cfg.get("local_machine") or "unknown"
    supported = set(mcp_adapters.CLIENTS)
    reg_roles = {r.get("role"): r for r in (registry.get("roles") or []) if r.get("role")}
    if reg_roles:
        role_names = sorted(reg_roles)
    else:
        role_names = sorted(set((cfg.get("roles") or {}).keys()) | set((live.get("roles") or {}).keys()))
    for rname in role_names:
        if role and rname != role:
            continue
        rec = reg_roles.get(rname) or {}
        placement = effective_role_placement(registry, rname, cfg, live)
        machine = placement["machine"]
        client = normalize_app(placement["client"])
        status_field = rec.get("status")
        reg_text = str((status_field.get("registered") if isinstance(status_field, dict) else status_field) or "")
        reasons = list(placement["placement_sources"])
        state = "ok"
        if "已注册" not in reg_text and not placement["registered_in_live_ao"]:
            state = "mismatch"
            reasons.append("not_registered_ao")
        if machine not in (cfg.get("machines") or {}):
            state = "mismatch"
            reasons.append("unknown_machine_in_unified_config")
        elif machine != local:
            reasons.append("other_machine_readonly_unknown_no_ssh")
            if state == "ok":
                state = "unknown"
        if client not in supported:
            state = "mismatch"
            reasons.append("client_not_mapped_to_supported_adapter")
        pref = [normalize_app(c) for c in (rec.get("client_pref") or [])]
        if client and pref and client not in pref:
            reasons.append("human_pref_differs_from_route_snapshot_informational")
        if placement["target_dir_source"] == "registry_dir_fallback":
            reasons.append("target_dir_from_registry_fallback")
        snap = next((s for s in snaps if s["client"] == client), None)
        rows.append({
            "role": rname,
            "effective_machine": machine,
            "effective_client": placement["client"],
            "target_dir_configured": placement["target_dir_configured"],
            "target_dir_source": placement["target_dir_source"],
            "adapter_client": client,
            "client_mcp_configured": bool(snap and not snap["errors"]),
            "client_mcp_enabled_count": len(snap.get("enabled", [])) if snap else None,
            "status": state,
            "reasons": reasons,
            "conclusion": "配置层只读核对；不写路由、不推定会话可用",
        })
    result = _meta("binding", registry, cfg, live, config_home)
    result.update({
        "role": role,
        "rows": rows,
        "summary": {
            "checked": len(rows),
            "ok": sum(1 for r in rows if r["status"] == "ok"),
            "mismatch": sum(1 for r in rows if r["status"] == "mismatch"),
            "unknown": sum(1 for r in rows if r["status"] == "unknown"),
        },
        "boundaries": ["只读核对统一配置与实时 AO 声明一致性，不写 AO 路由、不改客户端配置"],
    })
    return result


def hook_pre_notify(registry, task, role, app=None, tools=None, route_cfg=None,
                    live_roles=None, config_home=None):
    if not TASK_ID_RE.match(str(task or "")):
        raise CliInputError("invalid_task_id_format")
    role_by_name(registry, role)
    p = probe(registry, role=role, app=app, tools=tools,
              route_cfg=route_cfg, live_roles=live_roles, config_home=config_home)
    result = _meta("hook pre-notify", registry, route_cfg, live_roles, config_home)
    result.update({
        "mode": "standalone_readonly",
        "task": str(task),
        "role": role,
        "app_override": app,
        "fail_open": True,
        "timeout_budget_sec_if_externally_triggered": 2,
        "ao_code_modified": False,
        "ao_comment_written": False,
        "would_block_ao": False,
        "probe": p,
        "boundaries": [
            "本期为独立只读命令，不接入或修改 ao 运行代码",
            "仅输出 stdout 与本地脱敏报告，不回写任务板、不触发循环唤醒",
            "外部触发须 fail-open：超时或失败仅本地告警，绝不阻断通知",
            "所需工具来源仅登记表与显式 --tools；本期不读取任意外部文件",
        ],
    })
    return result


def write_report(result, command):
    """Write a desensitized JSON report under reports/cli/ only."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    name = "%s-%s.json" % (re.sub(r"[^a-z0-9-]", "", command.replace(" ", "-")), utc_stamp())
    path = REPORT_DIR / name
    payload = desensitize(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    path.write_text(payload + "\n", encoding="utf-8")
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return name
