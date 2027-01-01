"""Offline, explicit model preset and handoff state management.

This module edits only files below a caller-selected workspace. It never starts
clients, contacts providers, or modifies session routes.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def _read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _client_model(client, model):
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must be a non-empty native identifier")
    if client == "opencode":
        if not re.fullmatch(r"[^/\s]+/[^/\s]+", model):
            raise ValueError("OpenCode model must use provider/model")
    elif "/" in model or any(ch.isspace() for ch in model):
        raise ValueError(f"{client} model must use its native identifier")


def _load(workspace):
    root = Path(workspace).resolve(strict=True)
    path = root / "index/model-presets.json"
    if (root / "index").is_symlink() or path.is_symlink():
        raise ValueError("redirected preset index")
    data = _read(path, {"schema": 1, "roles": {}})
    if data.get("schema") != 1 or not isinstance(data.get("roles"), dict):
        raise ValueError("expected schema 1 model preset index")
    for role, spec in data["roles"].items():
        if (not isinstance(role, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", role)
                or not isinstance(spec, dict)):
            raise ValueError("invalid role preset")
        client, model = spec.get("client"), spec.get("model")
        if client not in {"opencode", "codex", "claude", "agy"}:
            raise ValueError(f"unsupported client in preset: {role}")
        _client_model(client, model)
        fallback = spec.get("fallback", [])
        if not isinstance(fallback, list):
            raise ValueError(f"fallback must be an ordered list: {role}")
        for candidate in fallback:
            _client_model(client, candidate)
    return root, path, data


def _role_dir(root, role):
    if not isinstance(role, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", role):
        raise ValueError("invalid role name")
    roles = root / "roles"
    directory = roles / role
    if roles.is_symlink() or directory.is_symlink() or not directory.resolve().is_relative_to(root):
        raise ValueError("redirected role directory")
    return directory


def _role_config(root, role):
    path = _role_dir(root, role) / "model.json"
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError("redirected role model configuration")
    return path


def _handoff_file(root, role):
    if not isinstance(role, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", role):
        raise ValueError("invalid role name")
    directory = root / "handoffs"
    path = directory / f"{role}.json"
    if directory.is_symlink() or path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError("redirected handoff file")
    return path


def validate(workspace):
    _, path, data = _load(workspace)
    return {"valid": True, "path": str(path), "roles": len(data["roles"])}


def set_preset(workspace, role, client, model, fallback=None):
    root, path, data = _load(workspace)
    if not role or not isinstance(role, str):
        raise ValueError("role must be a non-empty exact name")
    if client not in {"opencode", "codex", "claude", "agy"}:
        raise ValueError("unsupported client")
    _client_model(client, model)
    candidates = list(fallback or [])
    for candidate in candidates:
        _client_model(client, candidate)
    data["roles"][role] = {"client": client, "model": model, "fallback": candidates}
    _write(path, data)
    return {"role": role, "client": client, "model": model,
            "fallback": candidates, "saved": True, "runtime_changed": False}


def list_presets(workspace):
    root, _, data = _load(workspace)
    result = []
    for role, spec in sorted(data["roles"].items()):
        current = _read(_role_config(root, role), {})
        result.append({
            "role": role, "preset_client": spec["client"], "preset_model": spec["model"],
            "fallback": spec.get("fallback", []),
            "current_client": current.get("client"), "current_model": current.get("model"),
        })
    return result


def export_presets(workspace, output):
    _, path, data = _load(workspace)
    target = Path(output)
    if target.exists():
        raise ValueError("export destination exists; choose a new path")
    _write(target, data)
    return {"exported": str(target), "roles": len(data["roles"]), "source": str(path)}


def apply_preview(workspace, role, client=None, model=None):
    root, _, data = _load(workspace)
    if role not in data["roles"]:
        raise ValueError(f"unknown role: {role}")
    old_spec = dict(data["roles"][role])
    spec = dict(old_spec)
    if client is not None:
        spec["client"] = client
    if model is not None:
        spec["model"] = model
    _client_model(spec["client"], spec["model"])
    current = _read(_role_config(root, role), {})
    return {
        "role": role,
        "from": {"client": current.get("client", old_spec["client"]),
                 "model": current.get("model", old_spec["model"])},
        "to": {"client": spec["client"], "model": spec["model"]},
        "fallback": spec.get("fallback", []),
        "writes": False,
    }


def begin_handoff(workspace, role, *, objective, task, progress, side_effects, blockers, next_step,
                  client=None, model=None):
    preview = apply_preview(workspace, role, client, model)
    if not all(isinstance(v, str) and v.strip() for v in
               (objective, task, progress, side_effects, blockers, next_step)):
        raise ValueError("handoff requires objective, task, progress, side_effects, blockers and next_step")
    root = Path(workspace).resolve(strict=True)
    handoff = _handoff_file(root, role)
    if handoff.exists():
        old = _read(handoff, {})
        if old.get("status") not in {"complete", "rolled_back"}:
            raise ValueError("an unfinished handoff already exists")
    _write(handoff, {
        "schema": 1, "role": role, "status": "awaiting_old_stop",
        "from": preview["from"], "to": preview["to"], "fallback": preview["fallback"],
        "handoff": {"objective": objective, "task": task, "progress": progress,
                    "side_effects": side_effects, "blockers": blockers, "next_step": next_step},
        "old_stop_confirmed": False, "new_resume_confirmed": False,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    })
    return _read(handoff, {})


def confirm_old_stop(workspace, role):
    root = Path(workspace).resolve(strict=True)
    handoff = _handoff_file(root, role)
    state = _read(handoff, {})
    if state.get("role") != role or state.get("status") != "awaiting_old_stop":
        raise ValueError("handoff is not awaiting old-session stop confirmation")
    target = state.get("to")
    if not isinstance(target, dict):
        raise ValueError("invalid handoff target")
    _client_model(target.get("client"), target.get("model"))
    config = _role_config(root, role)
    if config.exists():
        backup = config.with_suffix(".json.bak")
        if backup.exists():
            raise ValueError("backup already exists; preserve it and resolve manually")
        backup.write_bytes(config.read_bytes())
    _write(config, target)
    state.update(status="awaiting_new_resume", old_stop_confirmed=True,
                 updated_utc=datetime.now(timezone.utc).isoformat())
    _write(handoff, state)
    return state


def confirm_new_resume(workspace, role, *, continuation):
    root = Path(workspace).resolve(strict=True)
    handoff = _handoff_file(root, role)
    state = _read(handoff, {})
    if (state.get("role") != role or state.get("status") != "awaiting_new_resume"
            or not state.get("old_stop_confirmed")):
        raise ValueError("old-session stop has not been confirmed")
    if not isinstance(continuation, str) or not continuation.strip():
        raise ValueError("new-session continuation point is required")
    state.update(status="complete", new_resume_confirmed=True, continuation=continuation,
                 updated_utc=datetime.now(timezone.utc).isoformat())
    _write(handoff, state)
    return state


def rollback(workspace, role):
    root = Path(workspace).resolve(strict=True)
    config = _role_config(root, role)
    backup = config.with_suffix(".json.bak")
    if backup.is_symlink() or not backup.is_file() or not backup.resolve().is_relative_to(root):
        raise ValueError("no role configuration backup to restore")
    config.write_bytes(backup.read_bytes())
    state_path = _handoff_file(root, role)
    state = _read(state_path, {})
    state.update(status="rolled_back", updated_utc=datetime.now(timezone.utc).isoformat())
    _write(state_path, state)
    return {"role": role, "restored": True, "path": str(config)}
