"""Four independent read-only MCP config adapters (AH-06/AH-07).

Each adapter parses only the client's own MCP configuration into the shared
``ClientMcpSnapshot`` shape. No MCP server is called, no config is written,
no subprocess is started, and no raw path, credential or exception text is
returned. Missing/unreadable/invalid config fails open with ``errors`` and
``visibility=unknown``.
"""

import datetime
import json
import re
from pathlib import Path

CLIENTS = ("codex", "opencode", "claude", "agy")

_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
_KV_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*(.*?)\s*(?:#.*)?$")


def _stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _empty_snapshot(client, source, scope="global", errors=None):
    return {
        "client": client,
        "source": source,
        "scope": scope,
        "registered": [],
        "enabled": [],
        "disabled": [],
        "transport": {},
        "visibility": "unknown" if errors else "configured",
        "observed_at": _stamp(),
        "errors": list(errors or []),
    }


def _read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _read_json(path):
    text = _read_text(path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _parse_toml_mcp(text):
    """Minimal stdlib TOML subset for `[mcp_servers.<name>]` sections."""
    servers = {}
    current = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sec = _SECTION_RE.match(line)
        if sec:
            header = sec.group(1).strip().strip('"')
            parts = header.split(".")
            if len(parts) >= 2 and parts[0] == "mcp_servers":
                current = parts[1]
                servers.setdefault(current, {})
            else:
                current = None
            continue
        if current is None:
            continue
        kv = _KV_RE.match(line)
        if kv:
            key, val = kv.group(1), kv.group(2)
            servers[current][key] = val.strip('"').strip("'")
    return servers


def _transport_of(entry):
    if not isinstance(entry, dict):
        return "unknown"
    if "command" in entry:
        return "stdio"
    if entry.get("httpUrl") or entry.get("url"):
        return "http" if "sse" not in str(entry.get("url", "")).lower() else "sse"
    return "unknown"


def _normalize_names(raw):
    if isinstance(raw, dict):
        return sorted(str(k) for k in raw.keys() if str(k).strip())
    if isinstance(raw, list):
        return sorted({str(k) for k in raw if str(k).strip()})
    return []


def probe_codex(config_home, project_dir=None):
    """Codex TOML adapter: `[mcp_servers.<name>]` in ~/.codex/config.toml."""
    path = config_home / ".codex" / "config.toml"
    text = _read_text(path)
    if text is None:
        return _empty_snapshot("codex", "codex_config_toml", errors=["mcp_config_unavailable"])
    servers = _parse_toml_mcp(text)
    names = sorted(servers)
    return {
        "client": "codex",
        "source": "codex_config_toml",
        "scope": "global",
        "registered": names,
        "enabled": names,
        "disabled": [],
        "transport": {n: _transport_of(servers[n]) for n in names},
        "visibility": "configured" if names else "configured_empty",
        "observed_at": _stamp(),
        "errors": [],
    }


def probe_opencode(config_home, project_dir=None):
    """OpenCode JSON adapter: top-level `mcp` map in ~/.config/opencode/opencode.json."""
    path = config_home / ".config" / "opencode" / "opencode.json"
    data = _read_json(path)
    if data is None:
        return _empty_snapshot("opencode", "opencode_config_json", errors=["mcp_config_unavailable"])
    if not isinstance(data, dict):
        return _empty_snapshot("opencode", "opencode_config_json", errors=["mcp_config_schema_invalid"])
    raw = data.get("mcp")
    if raw is None:
        return _empty_snapshot("opencode", "opencode_config_json", errors=["mcp_config_schema_invalid"])
    names = _normalize_names(raw)
    entries = raw if isinstance(raw, dict) else {}
    disabled = sorted(
        str(k) for k, v in entries.items()
        if isinstance(v, dict) and (v.get("enabled") is False or v.get("disabled") is True)
    )
    enabled = sorted(n for n in names if n not in disabled)
    return {
        "client": "opencode",
        "source": "opencode_config_json",
        "scope": "global",
        "registered": names,
        "enabled": enabled,
        "disabled": disabled,
        "transport": {n: _transport_of(entries.get(n)) for n in names},
        "visibility": "configured" if names else "configured_empty",
        "observed_at": _stamp(),
        "errors": [],
    }


def probe_claude(config_home, project_dir=None):
    """Claude JSON adapter: global + per-project `mcpServers`, disabled list wins."""
    path = config_home / ".claude.json"
    data = _read_json(path)
    if data is None:
        return _empty_snapshot("claude", "claude_settings_json", errors=["mcp_config_unavailable"])
    if not isinstance(data, dict):
        return _empty_snapshot("claude", "claude_settings_json", errors=["mcp_config_schema_invalid"])
    global_servers = data.get("mcpServers")
    scope = "global"
    entries = global_servers if isinstance(global_servers, dict) else {}
    disabled = set(_normalize_names(data.get("disabledMcpServers")))
    if project_dir is not None:
        projects = data.get("projects")
        key = str(project_dir)
        if isinstance(projects, dict) and isinstance(projects.get(key), dict):
            p = projects[key]
            proj_servers = p.get("mcpServers")
            if isinstance(proj_servers, dict):
                entries = dict(entries)
                entries.update(proj_servers)
                scope = "global+project"
            disabled.update(_normalize_names(p.get("disabledMcpServers")))
            disabled.update(_normalize_names(p.get("disabledMcpjsonServers")))
    names = sorted(entries)
    enabled = sorted(n for n in names if n not in disabled)
    return {
        "client": "claude",
        "source": "claude_settings_json",
        "scope": scope,
        "registered": names,
        "enabled": enabled,
        "disabled": sorted(disabled),
        "transport": {n: _transport_of(entries.get(n)) for n in names},
        "visibility": "configured" if names else "configured_empty",
        "observed_at": _stamp(),
        "errors": [],
    }


def probe_agy(config_home, project_dir=None):
    """AGY/Antigravity JSON adapter: `mcpServers` in ~/.gemini/settings.json."""
    path = config_home / ".gemini" / "settings.json"
    data = _read_json(path)
    if data is None:
        return _empty_snapshot("agy", "agy_settings_json", errors=["mcp_config_unavailable"])
    if not isinstance(data, dict):
        return _empty_snapshot("agy", "agy_settings_json", errors=["mcp_config_schema_invalid"])
    raw = data.get("mcpServers")
    if raw is None:
        return _empty_snapshot("agy", "agy_settings_json", errors=["mcp_config_schema_invalid"])
    names = _normalize_names(raw)
    entries = raw if isinstance(raw, dict) else {}
    return {
        "client": "agy",
        "source": "agy_settings_json",
        "scope": "global",
        "registered": names,
        "enabled": names,
        "disabled": [],
        "transport": {n: _transport_of(entries.get(n)) for n in names},
        "visibility": "configured" if names else "configured_empty",
        "observed_at": _stamp(),
        "errors": [],
    }


ADAPTERS = {
    "codex": probe_codex,
    "opencode": probe_opencode,
    "claude": probe_claude,
    "agy": probe_agy,
}


def probe_mcp(client=None, config_home=None, project_dir=None):
    """Run one or all four independent adapters; always fail-open."""
    home = Path(config_home) if config_home is not None else Path.home()
    targets = [client] if client else list(CLIENTS)
    snaps = []
    for name in targets:
        adapter = ADAPTERS.get(name)
        if adapter is None:
            snaps.append(_empty_snapshot(name, "unsupported_client", errors=["client_not_supported"]))
            continue
        try:
            snaps.append(adapter(home, project_dir))
        except (OSError, ValueError, TypeError):
            snaps.append(_empty_snapshot(name, "adapter_error", errors=["mcp_adapter_unavailable"]))
    return snaps
