"""On-demand, offline quota snapshot normalization; no provider calls."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json


SUPPORTED = {"agy", "codex", "opencode", "claude"}


def _unknown(source, reason, observed=None):
    return {"source": source, "status": "unknown", "reason": reason,
            "observed_at": observed, "pools": []}


def _pool(row, *, group=None):
    if not isinstance(row, dict):
        return None
    remaining = row.get("remaining", row.get("remaining_percent"))
    reset = row.get("reset_at", row.get("resets_at"))
    if remaining is None or reset is None:
        return None
    unit = row.get("unit", "percent" if "remaining_percent" in row else "units")
    total = row.get("total")
    used = row.get("used")
    if isinstance(remaining, (int, float)) and unit == "percent":
        percent = remaining
    elif isinstance(remaining, (int, float)) and isinstance(total, (int, float)) and total > 0:
        percent = max(0, min(100, 100 * remaining / total))
    else:
        percent = None
    return {"group": group or row.get("group"), "pool": row.get("pool", row.get("name", "default")),
            "remaining": remaining, "unit": unit, "percent_remaining": percent,
            "used": used, "total": total, "reset_at": reset}


def normalize(source, payload):
    """Normalize documented sanitized fixtures. Never infer from absent/invalid fields."""
    observed = payload.get("observed_at") if isinstance(payload, dict) else None
    if source not in SUPPORTED:
        return _unknown(source, "no trusted local adapter", observed)
    if not isinstance(payload, dict):
        return _unknown(source, "invalid snapshot", observed)
    if not observed:
        return _unknown(source, "missing observation timestamp", observed)
    if observed:
        try:
            observed_dt = datetime.fromisoformat(observed.replace("Z", "+00:00"))
            if observed_dt.tzinfo is None:
                raise ValueError("timestamp has no timezone")
            age = datetime.now(timezone.utc) - observed_dt.astimezone(timezone.utc)
            if age > timedelta(hours=24) or age < -timedelta(minutes=5):
                return _unknown(source, "snapshot is stale or from the future", observed)
        except (AttributeError, TypeError, ValueError):
            return _unknown(source, "invalid observation timestamp", observed)
    if payload.get("error") or payload.get("status_code") in (401, 403, 429):
        return _unknown(source, "snapshot error or rate-limit response; not evidence of exhaustion", observed)
    rows = []
    if source == "agy":
        buckets = payload.get("buckets")
        if isinstance(buckets, list):
            for bucket in buckets:
                if isinstance(bucket, dict):
                    group = bucket.get("group")
                    pools = bucket.get("pools")
                    if isinstance(pools, list):
                        rows.extend(_pool(item, group=group) for item in pools)
    elif source == "codex":
        account = payload.get("account")
        limits = payload.get("rate_limits")
        if isinstance(account, str) and isinstance(limits, list):
            rows.extend(_pool(item, group=account) for item in limits)
    elif source == "opencode":
        if isinstance(payload.get("account_scope"), str) and isinstance(payload.get("limits"), list):
            rows.extend(_pool(item, group=payload["account_scope"]) for item in payload["limits"])
    elif source == "claude":
        if payload.get("redacted") is True and isinstance(payload.get("rate_limits"), list):
            rows.extend(_pool(item, group="user-provided statusline") for item in payload["rate_limits"])
    rows = [row for row in rows if row is not None]
    if not rows:
        return _unknown(source, "missing trusted pool evidence", observed)
    return {"source": source, "status": "observed", "observed_at": observed, "pools": rows}


def diagnose_file(source, path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return normalize(source, payload)
