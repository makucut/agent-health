#!/usr/bin/env python3
"""Offline shadow replay: blind role/tool suggestion then compare with AO records.

Reads only desensitized fixtures inside this repo. The blind fixture never
contains original assignments; ground truth is loaded only in the compare phase.
No AO mutation, no real dispatch, no model/API calls.
"""

import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from dispatch_advisor import advise  # noqa: E402

BLIND = os.path.join(ROOT, "tests", "fixtures", "shadow_tasks.json")
ACTUAL = os.path.join(ROOT, "tests", "fixtures", "shadow_actual.json")
FORBIDDEN = frozenset({"actual_role", "worker_role", "assignee", "actual", "ground_truth"})


def _load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def replay(blind_path=BLIND, actual_path=ACTUAL):
    t0 = time.monotonic()
    blind = _load(blind_path)

    def check_blind(obj, path="root"):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in FORBIDDEN:
                    raise ValueError("blind fixture contains assignment field: %s.%s" % (path, k))
                check_blind(v, path + "." + k)
        elif isinstance(obj, list):
            for idx, v in enumerate(obj):
                check_blind(v, "%s[%d]" % (path, idx))

    check_blind(blind)
    result = advise({"roles": blind["roles"], "candidates": blind["candidates"]})
    predict_elapsed = time.monotonic() - t0

    by_task = collections.defaultdict(list)
    for s in result["suggestions"]:
        by_task[s.get("task")].append(s)

    actual = _load(actual_path)
    rows = []
    statuses = collections.Counter()
    for cand in blind["candidates"]:
        task = cand["task"]
        sug = by_task.get(task) or []
        assign = [s for s in sug if s["type"] == "assign"]
        truth = actual.get(task) or {}
        truth_role = truth.get("actual_role")
        if not sug:
            status = "遗漏"
        elif truth_role is None or truth.get("source") != "authoritative-role":
            status = "无权威基线"
        elif not assign:
            status = "需人工"
        elif assign[0]["role"] == truth_role:
            status = "一致"
        else:
            status = "分歧"
        statuses[status] += 1
        rows.append({
            "task": task,
            "ao_task": truth.get("ao_task"),
            "title": cand.get("title"),
            "proposed_role": assign[0]["role"] if assign else None,
            "proposed_reason": assign[0]["reason"] if assign else (sug[0]["type"] if sug else None),
            "proposed_tools": cand.get("required_tools") or [],
            "actual_role": truth_role,
            "status": status,
        })

    return {
        "mode": "offline-shadow-replay",
        "blind_verify": "passed",
        "sample_count": len(blind["candidates"]),
        "authoritative_baseline": sum(1 for r in rows if r["actual_role"]),
        "classifications": dict(statuses),
        "predict_elapsed_ms": int(round(predict_elapsed * 1000)),
        "total_elapsed_ms": int(round((time.monotonic() - t0) * 1000)),
        "extra_model_calls": 0,
        "rows": rows,
    }


def main(argv):
    if len(argv) > 1:
        print("usage: shadow_replay.py", file=sys.stderr)
        return 2
    print(json.dumps(replay(), ensure_ascii=False, indent=2, sort_keys=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
