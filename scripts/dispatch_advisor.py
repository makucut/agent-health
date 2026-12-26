#!/usr/bin/env python3
"""Offline, read-only dispatch advisor (phase 1-3, offline advisory only).

Consumes desensitized simulated judgments and role/resource data, and emits
suggestions only. Never touches AO routes, client configs, processes or timers.

Input JSON keys (all optional):
  lines:      {line_id: {kind:"mainline"|"special"|"research_excluded",
                         lead_role?:str, exclusive_scopes?:[str], shared_scopes?:[str]}}
  roles:      [{role, machine, client, tools:[str], research?:bool,
                domain?:str, authorized?:bool, scopes?:[str], duties?:[str],
                lines?:[str], exclusive_to_line?:str}]
  resources:  [{id, scope, enabled_by:"scheduler"|"human"|"unknown",
                manual_hold?:bool, unknown_owner?:bool, research?:bool,
                domain?:str, line?:str, exclusive_to_line?:str}]
  claims:     [{task, role, resources:[str], state, line?:str, standby?:bool,
                still_in_progress?:bool, manual_hold?:bool, unknown_owner?:bool,
                research?:bool, domain?:str, self?:bool, human_pinned?:bool,
                authorized?:bool, unblock_condition?:str}]
  finishing_task: task id that just finished (null disables release suggestions)
  candidates: [{task, human_pinned?:bool, pinned_role?:str,
                required_tools:[str], authorized?:bool, research?:bool,
                domain?:str, self?:bool, preferred_machine?:str, scope?:str,
                authorized_roles?:[str], intent?:[str], evidence?:str,
                line?:str, ownership?:"explicit"|"unknown", owner_role?:str,
                lead_role?:str, simulation_only?:bool, touch_customers?:bool}]

Usage: python3 scripts/dispatch_advisor.py <input.json>
"""

import collections
import json
import sys

SELF_ROLE = "agent-health"
FINAL_STATES = frozenset({"done", "open", "closed"})  # blocked 在途占用，不再视为终态（选项A）
ENABLED_BY = frozenset({"scheduler", "human", "unknown"})

GAPS = [
    "AO 未发现派单前后事件钩子；authority 侧是否存在未知",
    "客户端会话级隔离、禁用对在途会话影响与人工保留锁均未知",
    "空载输入缺同模型同版本同目录同请求对照样本",
    "阶段一仅离线建议，不接真实钩子、不自动释放",
    "主线/支线归属与专属范围仅软约定，不改 Beads；微信案例仅脱敏模拟",
]


def _flag(item, key):
    return bool(item.get(key, False))


def _research_domain(item):
    return _flag(item, "research") or item.get("domain") == "research_excluded"


def _is_self(item):
    return (_flag(item, "self") or item.get("role") == SELF_ROLE
            or item.get("pinned_role") == SELF_ROLE
            or item.get("owner_role") == SELF_ROLE
            or item.get("lead_role") == SELF_ROLE)


def _excluded(item):
    return (_research_domain(item), _is_self(item))


def _scope_of(resource_id, scope_by_id):
    return scope_by_id.get(resource_id, "unknown:" + str(resource_id))


def _known_scope(scope):
    return (isinstance(scope, str) and bool(scope.strip())
            and scope != "unknown" and not scope.startswith("unknown:"))


def _holds_resource(claim):
    """Any state other than a released/final state is still holding resources."""
    return claim.get("state") not in FINAL_STATES


def _role_allowed(role, cand):
    if role.get("authorized") is False:
        return False
    allowed_roles = cand.get("authorized_roles")
    if allowed_roles is not None and role["role"] not in allowed_roles:
        return False
    scopes = role.get("scopes")
    scope = cand.get("scope")
    if scopes is not None and scope is not None and scope not in scopes:
        return False
    role_lines = role.get("lines")
    line = cand.get("line")
    if role_lines is not None and line is not None and line not in role_lines:
        return False
    exclusive = role.get("exclusive_to_line")
    if exclusive is not None and line is not None and exclusive != line:
        return False
    return True


def advise(data):
    lines = data.get("lines") or {}
    roles = data.get("roles") or []
    resources = data.get("resources") or []
    claims = data.get("claims") or []
    candidates = data.get("candidates") or []
    finishing_task = data.get("finishing_task")

    scope_by_id = {r["id"]: r.get("scope", "unknown") for r in resources}
    exclusive_scope_owner = {}
    for line_id, meta in lines.items():
        for scope in (meta.get("exclusive_scopes") or []):
            exclusive_scope_owner[scope] = line_id
    lead_by_line = {line_id: meta.get("lead_role") for line_id, meta in lines.items()}

    excluded = {"research": 0, "self": 0}
    excluded_scopes = set()
    suggestions = []
    anomalies = []

    def keep(item):
        r, s = _excluded(item)
        if r or s:
            for rid in (item.get("resources") or []):
                excluded_scopes.add(_scope_of(rid, scope_by_id))
            if item.get("scope"):
                excluded_scopes.add(item["scope"])
            if r:
                excluded["research"] += 1
            if s:
                excluded["self"] += 1
            return False
        return True

    roles = [r for r in roles if keep(r)]
    resources = [r for r in resources if keep(r)]
    claims = [c for c in claims if keep(c)]
    candidates = [c for c in candidates if keep(c)]

    active = [c for c in claims if _holds_resource(c)]
    claim_by_task = {c.get("task"): c for c in claims}
    # Role occupation from team claims only; excluded sessions protect scopes, not team role slots.
    role_claims = collections.defaultdict(list)
    for c in claims:
        if c.get("role"):
            role_claims[c["role"]].append(c)

    # Union of persistent, manual-hold, unknown-owner and all in-flight demands by scope.
    union_scopes = set()
    for r in resources:
        if r.get("enabled_by") == "human" or _flag(r, "manual_hold") or _flag(r, "unknown_owner"):
            union_scopes.add(r.get("scope", "unknown"))
    for c in claims:
        if _flag(c, "manual_hold") or _flag(c, "unknown_owner"):
            for rid in c.get("resources") or []:
                union_scopes.add(_scope_of(rid, scope_by_id))
    for c in active:
        for rid in c.get("resources") or []:
            union_scopes.add(_scope_of(rid, scope_by_id))

    # Release evaluation only when a finishing task is named.
    finishing = claim_by_task.get(finishing_task) if finishing_task else None
    releasable = []
    protected = []
    if finishing_task and finishing is None:
        anomalies.append({
            "type": "unknown_finishing_task",
            "task": finishing_task,
            "action": "manual_bypass",
            "reason": "finishing task not present in claims",
        })
    elif finishing_task and finishing and (_flag(finishing, "standby") or finishing.get("state") == "standby"):
        anomalies.append({
            "type": "standby_unreleased",
            "task": finishing_task,
            "action": "report_and_return_open",
            "reason": "executor standby while still in_progress; report result and release claim before resource release",
        })
    elif finishing_task and finishing and _flag(finishing, "still_in_progress"):
        anomalies.append({
            "type": "still_in_progress",
            "task": finishing_task,
            "action": "report_and_return_open",
            "reason": "finishing task still executing; do not release resources",
        })
    elif finishing_task and finishing and finishing.get("state") == "blocked":
        # blocked finishing: keep everything by default; recycle only its own
        # confirmed-unused task-temp resources explicitly listed in temp_resources.
        temp_ids = set(finishing.get("temp_resources") or [])
        finishing_resources = set(finishing.get("resources") or [])
        protected_scopes = set()
        for r in resources:
            if r.get("enabled_by") == "human" or _flag(r, "manual_hold") or _flag(r, "unknown_owner"):
                protected_scopes.add(r.get("scope", "unknown"))
        for c in claims:
            if _flag(c, "manual_hold") or _flag(c, "unknown_owner"):
                for rid in c.get("resources") or []:
                    protected_scopes.add(_scope_of(rid, scope_by_id))
        others_scopes = set()
        for c in active:
            if c.get("task") == finishing_task:
                continue
            for rid in c.get("resources") or []:
                others_scopes.add(_scope_of(rid, scope_by_id))
        for r in resources:
            rid = r["id"]
            scope = r.get("scope", "unknown")
            if rid not in finishing_resources:
                protected.append({"id": rid, "scope": scope, "reason": "unrelated_to_finishing_task"})
                continue
            recyclable = (rid in temp_ids and r.get("enabled_by") == "scheduler"
                          and r.get("exclusive_to_line") is None
                          and not _flag(r, "manual_hold") and not _flag(r, "unknown_owner")
                          and _known_scope(scope) and scope not in excluded_scopes
                          and scope not in others_scopes
                          and scope not in protected_scopes)
            if recyclable:
                releasable.append(rid)
                suggestions.append({
                    "type": "release", "resource": rid, "scope": scope,
                    "task": finishing_task, "reason": "blocked_task_temp_recyclable",
                })
            elif _flag(r, "manual_hold"):
                protected.append({"id": rid, "scope": scope, "reason": "manual_hold"})
            elif _flag(r, "unknown_owner"):
                protected.append({"id": rid, "scope": scope, "reason": "unknown_owner"})
            elif r.get("enabled_by") != "scheduler":
                protected.append({"id": rid, "scope": scope, "reason": "not_scheduler_enabled"})
            elif r.get("exclusive_to_line") is not None:
                protected.append({"id": rid, "scope": scope, "reason": "exclusive_scope_denied"})
            elif scope in protected_scopes:
                holders = sum(1 for c in active
                              if c.get("task") != finishing_task and rid in (c.get("resources") or []))
                protected.append({"id": rid, "scope": scope,
                                  "reason": "shared_scope_in_use" if holders else "protected_scope"})
            else:
                protected.append({"id": rid, "scope": scope, "reason": "blocked_task_hold"})
        suggestions.append({
            "type": "blocked_task_note", "task": finishing_task,
            "reason": "blocked task holds resources; only confirmed-unused temp resources were considered",
        })
    elif finishing_task and finishing:
        remaining = [c for c in active if c.get("task") != finishing_task]
        finishing_resources = set(finishing.get("resources") or [])
        finishing_line = finishing.get("line")
        protected_scopes = set()
        for r in resources:
            if r.get("enabled_by") == "human" or _flag(r, "manual_hold") or _flag(r, "unknown_owner"):
                protected_scopes.add(r.get("scope", "unknown"))
        for c in remaining:
            for rid in c.get("resources") or []:
                protected_scopes.add(_scope_of(rid, scope_by_id))
        for c in claims:
            if _flag(c, "manual_hold") or _flag(c, "unknown_owner"):
                for rid in c.get("resources") or []:
                    protected_scopes.add(_scope_of(rid, scope_by_id))
        # A role shared with an active claim on another line blocks its shared scopes.
        shared_role_scopes = set()
        for other in remaining:
            if other.get("line") and finishing_line and other["line"] != finishing_line \
                    and other.get("role") == finishing.get("role"):
                for rid in other.get("resources") or []:
                    shared_role_scopes.add(_scope_of(rid, scope_by_id))
                for line_id in {finishing_line, other.get("line")}:
                    meta = lines.get(line_id) or {}
                    for sh in (meta.get("shared_scopes") or []):
                        shared_role_scopes.add(sh)
                anomalies.append({
                    "type": "shared_role_occupied",
                    "task": other.get("task"),
                    "action": "manual_bypass",
                    "reason": "shared role still held by another line; do not release shared scopes",
                })
        protected_scopes.update(shared_role_scopes)
        for r in resources:
            rid = r["id"]
            scope = r.get("scope", "unknown")
            if r.get("enabled_by") != "scheduler":
                protected.append({"id": rid, "scope": scope, "reason": "not_scheduler_enabled"})
                continue
            if _flag(r, "manual_hold"):
                protected.append({"id": rid, "scope": scope, "reason": "manual_hold"})
                continue
            if _flag(r, "unknown_owner"):
                protected.append({"id": rid, "scope": scope, "reason": "unknown_owner"})
                anomalies.append({"type": "unknown_occupation", "resource": rid, "action": "manual_bypass"})
                continue
            owner = exclusive_scope_owner.get(scope)
            if (owner is not None and finishing_line is not None and owner != finishing_line) or (
                    r.get("exclusive_to_line") is not None and r["exclusive_to_line"] != finishing_line):
                protected.append({"id": rid, "scope": scope, "reason": "exclusive_scope_denied"})
                continue
            if rid not in finishing_resources:
                protected.append({"id": rid, "scope": scope, "reason": "unrelated_to_finishing_task"})
                continue
            if not _known_scope(scope):
                protected.append({"id": rid, "scope": scope, "reason": "unknown_scope"})
                anomalies.append({"type": "unknown_scope", "resource": rid, "action": "manual_bypass"})
                continue
            if scope in excluded_scopes:
                protected.append({"id": rid, "scope": scope, "reason": "excluded_occupation"})
                suggestions.append({
                    "type": "keep_excluded_occupation",
                    "resource": rid,
                    "scope": scope,
                    "reason": "research or self session shares scope; do not release",
                })
                continue
            if scope in shared_role_scopes:
                protected.append({"id": rid, "scope": scope, "reason": "shared_role_occupied"})
                continue
            if scope in protected_scopes:
                holders = sum(1 for c in remaining if rid in (c.get("resources") or []))
                reason = "shared_scope_in_use" if holders else "protected_scope"
                protected.append({"id": rid, "scope": scope, "reason": reason})
                if holders:
                    suggestions.append({
                        "type": "keep_shared",
                        "resource": rid,
                        "scope": scope,
                        "holders": holders,
                        "reason": "other in-flight users or protected demands remain in scope",
                    })
            else:
                releasable.append(rid)
                suggestions.append({
                    "type": "release",
                    "resource": rid,
                    "scope": scope,
                    "task": finishing_task,
                    "reason": "scheduler-enabled and last user in scope",
                })
    else:
        for r in resources:
            protected.append({"id": r["id"], "scope": r.get("scope", "unknown"), "reason": "no_finishing_task"})

    role_by_name = {r["role"]: r for r in roles}

    def occupation_conflict(role_name, cand, explicit=False):
        # Explicitly designated roles must wait for every in-flight state,
        # including manual_hold, unknown_owner and standby.
        others = [c for c in role_claims.get(role_name, [])
                  if c.get("task") != cand.get("task") and _holds_resource(c)
                  and (explicit or (not _flag(c, "manual_hold") and not _flag(c, "unknown_owner")
                                    and not _flag(c, "standby")))
                  and c.get("state") != "blocked"]  # blocked 不占用角色，接单资格不变（选项A）
        if not others:
            return None
        line = cand.get("line")
        if line and any(c.get("line") and c["line"] != line for c in others):
            return {"reason": "role_occupied_cross_line", "anomaly": "cross_line_preemption"}
        if not _flag(cand, "human_pinned"):
            return {"reason": "role_occupied", "anomaly": "shared_role_occupied"}
        return None

    def emit_role_decision(cand, target, reason, pinned=False, explicit=False):
        role = role_by_name.get(target)
        needed = set(cand.get("required_tools") or [])
        if pinned:
            if role is None or not needed.issubset(set(role.get("tools") or [])):
                pinned_reason = "human-pinned role missing or lacks required tools"
            elif role.get("authorized") is False or (
                    cand.get("authorized_roles") is not None and target not in cand["authorized_roles"]):
                pinned_reason = "pinned_role_not_authorized"
            elif cand.get("scope") is not None and role.get("scopes") is not None \
                    and cand["scope"] not in role["scopes"]:
                pinned_reason = "pinned_role_scope_denied"
            else:
                pinned_reason = None
            if pinned_reason:
                suggestions.append({"type": "manual_bypass", "task": cand.get("task"),
                                    "reason": pinned_reason})
                return
        if role is None or not _role_allowed(role, cand) or not needed.issubset(set(role.get("tools") or [])):
            suggestions.append({
                "type": "manual_bypass", "task": cand.get("task"),
                "reason": "role missing, out of scope or lacks required tools",
            })
            return
        conflict = occupation_conflict(target, cand, explicit=explicit)
        if conflict:
            suggestions.append({"type": "manual_bypass", "task": cand.get("task"), "reason": conflict["reason"]})
            anomalies.append({
                "type": conflict["anomaly"], "task": cand.get("task"),
                "role": target, "action": "manual_bypass",
                "reason": "role occupied by another in-flight claim; no preemption",
            })
            return
        suggestions.append({
            "type": "assign", "task": cand.get("task"), "role": target, "reason": reason,
        })

    # Assignment suggestions: strict authorization gate precedes pin and tools.
    for cand in candidates:
        task = cand.get("task")
        if cand.get("authorized") is not True:
            suggestions.append({"type": "manual_bypass", "task": task, "reason": "unauthorized"})
            anomalies.append({
                "type": "unauthorized_candidate", "task": task,
                "action": "manual_bypass",
                "reason": "authorization must be explicitly true; pinned role cannot bypass scope",
            })
            continue
        line = cand.get("line")
        meta = lines.get(line) or {}
        kind = meta.get("kind")
        lead = meta.get("lead_role") or cand.get("lead_role")
        if kind == "research_excluded" or cand.get("domain") == "research_excluded":
            excluded["research"] += 1
            continue
        if lead == SELF_ROLE:
            excluded["self"] += 1
            continue
        if cand.get("simulation_only") and _flag(cand, "touch_customers"):
            suggestions.append({"type": "manual_bypass", "task": task,
                                "reason": "customer_contact_forbidden"})
            anomalies.append({
                "type": "customer_contact_forbidden", "task": task,
                "action": "manual_bypass", "reason": "wechat simulation must not touch real customers",
            })
            continue
        if cand.get("ownership") == "unknown" or (line is not None and line not in lines) \
                or (kind == "special" and not lead):
            suggestions.append({"type": "needs_judgment", "task": task,
                                "reason": "unknown_ownership"})
            anomalies.append({
                "type": "unknown_ownership", "task": task,
                "action": "manual_bypass", "reason": "unknown line or ownership; coordinator decides",
            })
            continue
        scope = cand.get("scope")
        if scope is not None and scope in exclusive_scope_owner and exclusive_scope_owner[scope] != line:
            suggestions.append({"type": "manual_bypass", "task": task,
                                "reason": "exclusive_scope_denied"})
            anomalies.append({
                "type": "exclusive_scope_denied", "task": task, "scope": scope,
                "action": "manual_bypass", "reason": "scope belongs to another line",
            })
            continue
        # Special line: only its lead may be suggested; no cross-line executor substitution.
        if kind == "special":
            owner = cand.get("owner_role")
            if owner:
                conflict = occupation_conflict(owner, cand, explicit=True)
                if conflict:
                    suggestions.append({"type": "manual_bypass", "task": task,
                                        "reason": conflict["reason"]})
                    anomalies.append({
                        "type": conflict["anomaly"], "task": task, "role": owner,
                        "action": "manual_bypass", "reason": "role occupied by another line; no preemption",
                    })
                    continue
            if owner and owner != lead:
                suggestions.append({"type": "manual_bypass", "task": task,
                                    "reason": "owner_role_not_lead"})
                anomalies.append({
                    "type": "special_lead_only", "task": task, "role": lead,
                    "action": "manual_bypass", "reason": "special line only suggests its lead",
                })
                continue
            emit_role_decision(cand, lead, "special_lead_only", explicit=True)
            continue
        # Explicit owner/authorization on mainline precedes intent scoring.
        if cand.get("ownership") == "explicit" and cand.get("owner_role"):
            emit_role_decision(cand, cand["owner_role"], "explicit_owner", explicit=True)
            continue
        if cand.get("human_pinned"):
            emit_role_decision(cand, cand.get("pinned_role"), "human_pinned", pinned=True, explicit=True)
            continue
        if cand.get("evidence") == "insufficient":
            suggestions.append({
                "type": "needs_judgment", "task": task,
                "reason": "insufficient evidence; coordinator judgment required",
            })
            continue
        needed = set(cand.get("required_tools") or [])
        pref = cand.get("preferred_machine")
        eligible = [
            r for r in roles
            if needed.issubset(set(r.get("tools") or []))
            and (not pref or r.get("machine") == pref)
            and _role_allowed(r, cand)
        ]
        if not eligible:
            suggestions.append({"type": "manual_bypass", "task": task, "reason": "no_eligible_role"})
            continue
        top = sorted(r["role"] for r in eligible)
        if len(top) == 1:
            emit_role_decision(cand, top[0], "single_eligible_role")
        else:
            suggestions.append({
                "type": "needs_coordinator_choice", "task": task,
                "roles": top,
                "reason": "multiple eligible roles; coordinator decides (intent scoring removed)",
            })

    # State and occupation anomalies.
    for c in claims:
        task = c.get("task")
        if c.get("state") == "in_progress" and _flag(c, "standby"):
            anomalies.append({
                "type": "standby_unreleased", "task": task,
                "action": "report_and_return_open",
                "reason": "standby executor still holds in_progress claim",
            })
        if _flag(c, "unknown_owner"):
            anomalies.append({
                "type": "unknown_occupation", "task": task,
                "action": "manual_bypass", "reason": "unknown occupation; do not release",
            })
        if c.get("state") == "blocked" and not c.get("unblock_condition"):
            anomalies.append({
                "type": "missing_unblock_condition", "task": task,
                "action": "request_unblock_condition",
                "reason": "blocked task needs concrete release condition",
            })
        if c.get("authorized") is False:
            anomalies.append({
                "type": "unauthorized_claim", "task": task,
                "action": "manual_bypass", "reason": "claim outside authorized team scope",
            })

    return {
        "version": 3,
        "mode": "offline-advisory-only",
        "excluded": excluded,
        "resource_plan": {
            "union_scopes": sorted(union_scopes),
            "releasable": releasable,
            "protected": protected,
        },
        "suggestions": suggestions,
        "anomalies": anomalies,
        "gaps": GAPS,
        "counts": {
            "suggestions": len(suggestions),
            "anomalies": len(anomalies),
            "releasable": len(releasable),
        },
    }


def main(argv):
    if len(argv) != 2:
        print("usage: dispatch_advisor.py <input.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
    print(json.dumps(advise(data), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
