"""Pure-standard-library role-directory skills inventory (AH-04/AH-05).

Discovery truth is ``~/.agents/agentops-routes.json`` role ``target_dir`` plus
live ``ao role list``; the registry is governance-only fallback. Only approved
team role directories are scanned; personal/research/unrelated directories are
skipped and reported as coverage gaps. Raw paths are used for filesystem reads
only and never placed in the returned report payload.

The canonical normalized file-set SHA-256 is a stdlib-compatible approximation
used for consistent/local_changes classification; upstream `npx skills check`
remains an optional offline advisory only when Node >= 22.20 is available.
"""

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

SKILLS_BASELINE = {
    "package": "skills",
    "publisher": "vercel-labs",
    "version": "1.12.2",
    "node_min": "22.20.0",
    "spec": "Agent Skills Specification (SKILL.md YAML frontmatter)",
}

CLIENT_SKILL_DIRS = {
    "codex": (".agents/skills",),
    "opencode": (".agents/skills",),
    "claude": (".claude/skills",),
    "agy": (".gemini/config/skills",),
}

SKIP_SEGMENTS = frozenset({"personal", "research", "private", "experimental", "tmp", "scratch"})
_SIMPLE_KV = re.compile(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*?)\s*$")


def parse_frontmatter(text):
    """Parse a safe subset of SKILL.md YAML frontmatter (no external deps)."""
    lines = (text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = _SIMPLE_KV.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if val.startswith('"') and val.endswith('"'):
            val = val[1:-1]
        elif val.startswith("'") and val.endswith("'"):
            val = val[1:-1]
        if key in ("name", "description", "allowed-tools"):
            fields[key] = val
        elif key == "internal":
            fields["metadata.internal"] = val
    return fields


def load_skills_lock(path):
    """Read skills-lock.json v2 entries (computedHash / commit) without writes."""
    result = {"available": False, "version": None, "entries": {}, "error": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result["error"] = "skills_lock_unavailable"
        return result
    if not isinstance(data, dict):
        result["error"] = "skills_lock_schema_invalid"
        return result
    result["version"] = data.get("version")
    raw = data.get("skills") or {}
    if isinstance(raw, dict):
        entries = raw
    elif isinstance(raw, list):
        entries = {str(e.get("name")): e for e in raw if isinstance(e, dict) and e.get("name")}
    else:
        entries = {}
    for name, entry in entries.items():
        if isinstance(entry, dict):
            result["entries"][str(name)] = {
                "computedHash": entry.get("computedHash"),
                "commit": entry.get("commit"),
            }
    result["available"] = True
    return result


def compute_skill_hash(skill_dir):
    """Canonical normalized file-set SHA-256 of a skill directory (v2 algorithm).

    Skips metadata.json / .git / __pycache__, normalizes CRLF to LF, sorts by
    UTF-8 relative path bytes, and hashes path + content in one SHA-256 pass.
    """
    digest = hashlib.sha256()
    try:
        files = sorted(
            (p for p in skill_dir.rglob("*") if p.is_file()),
            key=lambda p: str(p.relative_to(skill_dir)).encode("utf-8"),
        )
    except OSError:
        return None
    for file in files:
        rel = file.relative_to(skill_dir).parts
        if any(part in ("metadata.json", ".git", "__pycache__") for part in rel):
            continue
        try:
            content = file.read_bytes().replace(b"\r\n", b"\n")
        except OSError:
            return None
        digest.update("/".join(rel).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(content)
    return digest.hexdigest()


def _find_skills(scan_dir):
    """Breadth-first walk up to 3 levels under a container for SKILL.md (shallowest wins)."""
    found = {}
    if not scan_dir.is_dir():
        return found
    try:
        queue = [(p, 0) for p in sorted(scan_dir.iterdir(), key=lambda p: p.name)
                 if p.is_dir() and p.name not in (".git", "node_modules", "__pycache__")]
    except OSError:
        return found
    while queue:
        cur, depth = queue.pop(0)
        skill_md = cur / "SKILL.md"
        if skill_md.is_file():
            try:
                text = skill_md.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            fm = parse_frontmatter(text)
            name = fm.get("name") or cur.name
            if name not in found:
                found[name] = (cur, fm)
            continue
        if depth < 3:
            try:
                subs = sorted((p for p in cur.iterdir() if p.is_dir()), key=lambda p: p.name)
            except OSError:
                continue
            queue.extend((p, depth + 1) for p in subs
                         if p.name not in (".git", "node_modules", "__pycache__"))
    return found


def scan_client_skills(role_dir, client, lock_path=None):
    """Inventory one client's skill container inside a role directory."""
    rel_dirs = CLIENT_SKILL_DIRS.get(client)
    if not rel_dirs:
        return {"client": client, "available": False, "error": "client_not_mapped"}
    for rel in rel_dirs:
        scan_dir = role_dir / rel
        if not scan_dir.is_dir():
            continue
        lock = load_skills_lock(lock_path or (scan_dir / "skills-lock.json"))
        entries = lock["entries"]
        skills = []
        consistent = modified = missing = hidden = 0
        for name, (skill_path, fm) in sorted(_find_skills(scan_dir).items()):
            if fm.get("metadata.internal", "").lower() in ("true", "1", "yes"):
                hidden += 1
                continue
            recorded = entries.get(name)
            actual_hash = compute_skill_hash(skill_path)
            if recorded is None:
                lock_status = "unlocked"
            elif recorded.get("computedHash") is None:
                lock_status = "missing"
                missing += 1
            elif actual_hash == recorded["computedHash"]:
                lock_status = "consistent"
                consistent += 1
            else:
                lock_status = "local_changes"
                modified += 1
            skills.append({
                "name": name,
                "description_present": bool(fm.get("description")),
                "allowed_tools_present": bool(fm.get("allowed-tools")),
                "lock_status": lock_status,
                "commit_pinned": bool(recorded and recorded.get("commit")),
            })
        for name in sorted(entries):
            if name not in [s["name"] for s in skills]:
                skills.append({"name": name, "lock_status": "missing",
                               "description_present": False, "allowed_tools_present": False,
                               "commit_pinned": bool(entries[name].get("commit"))})
                missing += 1
        return {
            "client": client,
            "available": True,
            "container": rel,
            "lock_version": lock["version"],
            "lock_available": lock["available"],
            "skills": skills,
            "counts": {
                "skills": len(skills),
                "consistent": consistent,
                "local_changes": modified,
                "missing": missing,
                "hidden_internal": hidden,
            },
        }
    return {"client": client, "available": False, "error": "skills_dir_not_found"}


def role_directory_plan(cfg, live_roles, registry=None, approved_roots=None):
    """Derive role directory truth and coverage gaps (AH-04).

    ``cfg`` stores raw target_dir values internally; returned rows contain only
    sanitized role/client/machine labels and coverage status, never raw paths.
    """
    cfg_roles = (cfg or {}).get("roles") or {}
    live = (live_roles or {}).get("roles") or {}
    registry_roles = {}
    for rec in (registry or {}).get("roles") or []:
        if rec.get("role"):
            registry_roles[rec["role"]] = rec
    roots = [Path(str(r)).expanduser().resolve() for r in (approved_roots or [])]
    rows = []
    gaps = []
    paths = {}
    names = sorted(set(cfg_roles) | set(live) | set(registry_roles))
    for name in names:
        cfg_rec = cfg_roles.get(name) or {}
        reg_rec = registry_roles.get(name) or {}
        raw_dir = cfg_rec.get("target_dir") or reg_rec.get("dir")
        sources = []
        if cfg_rec.get("target_dir_configured"):
            sources.append("routes_config")
        elif raw_dir:
            sources.append("registry_dir_fallback")
        else:
            sources.append("target_dir_unknown")
        client = (live.get(name) or {}).get("client") or (
            (reg_rec.get("plan") or {}).get("client") or reg_rec.get("client_pref") or [None]
        )[0]
        machine = (live.get(name) or {}).get("machine") or cfg_rec.get("default_machine") or "unknown"
        reason = None
        if not raw_dir:
            reason = "no_target_dir"
        elif any(seg in SKIP_SEGMENTS for seg in Path(str(raw_dir)).parts):
            reason = "personal_or_unrelated_dir_skipped"
        elif roots and not any(_under(Path(str(raw_dir)).expanduser().resolve(), r) for r in roots):
            reason = "outside_approved_roots"
        if reason:
            gaps.append({"role": name, "reason": reason})
            rows.append({
                "role": name, "client": client, "machine": machine,
                "covered": False, "gap_reason": reason, "sources": sources,
            })
            continue
        paths[name] = Path(str(raw_dir)).expanduser()
        rows.append({
            "role": name, "client": client, "machine": machine,
            "covered": True, "gap_reason": None, "sources": sources,
        })
    return rows, gaps, paths


def _under(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def cross_check_offline(role_dir, client):
    """Optional offline `npx skills list/check` cross-check (never network, never writes).

    Returns an advisory only; it is never used as the sole source of truth.
    """
    result = {"available": False, "reason": "cross_check_not_run", "version": SKILLS_BASELINE["version"]}
    try:
        node = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=2, check=False)
        if node.returncode != 0:
            result["reason"] = "node_unavailable"
            return result
        ver = tuple(int(x) for x in re.findall(r"\d+", node.stdout)[:3])
        need = tuple(int(x) for x in SKILLS_BASELINE["node_min"].split("."))
        if ver < need:
            result["reason"] = "node_below_minimum"
            return result
        env = dict(os.environ)
        env["npm_config_offline"] = "true"
        env["NPM_CONFIG_OFFLINE"] = "true"
        proc = subprocess.run(
            ["npx", "--no-install", "skills", "list"],
            cwd=str(role_dir), capture_output=True, text=True, timeout=3,
            env=env, check=False,
        )
        if proc.returncode != 0:
            result["reason"] = "npx_skills_unavailable_offline"
            return result
        result["available"] = True
        result["reason"] = "offline_advisory_only"
        result["line_count"] = len([l for l in proc.stdout.splitlines() if l.strip()])
    except (OSError, ValueError, subprocess.SubprocessError):
        result["reason"] = "cross_check_unavailable"
    return result
