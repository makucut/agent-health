#!/usr/bin/env python3
"""Candidate-patch regression: blocked temp recycle vs shared protection."""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from dispatch_advisor import advise  # noqa: E402


def _plan(result):
    plan = result["resource_plan"]
    return plan["releasable"], {p["id"]: p["reason"] for p in plan["protected"]}


def _kinds(result, kind):
    return [s for s in result["suggestions"] if s["type"] == kind]


BASE = {
    "lines": {"mainline": {"kind": "mainline", "lead_role": "coordinator"}},
    "roles": [{"role": "qa", "machine": "local-air", "tools": ["shell"]}],
}


class BlockedPatchTests(unittest.TestCase):
    def test_other_line_finish_protected_by_blocked_holder(self):
        data = dict(BASE)
        data.update({
            "resources": [{"id": "s", "scope": "shared:cache", "enabled_by": "scheduler"}],
            "claims": [
                {"task": "t-blk", "line": "mainline", "role": "qa", "resources": ["s"],
                 "state": "blocked", "unblock_condition": "等待上游", "authorized": True},
                {"task": "t-fin", "line": "mainline", "role": "qa", "resources": ["s"],
                 "state": "in_progress", "authorized": True},
            ],
            "finishing_task": "t-fin",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, [])
        self.assertEqual(protected["s"], "shared_scope_in_use")

    def test_blocked_finishing_recycles_only_confirmed_temp(self):
        data = dict(BASE)
        data.update({
            "resources": [
                {"id": "s2", "scope": "tmp:sandbox", "enabled_by": "scheduler"},
                {"id": "r2", "scope": "tmp:scratch", "enabled_by": "scheduler"},
            ],
            "claims": [{"task": "t-blk2", "line": "mainline", "role": "qa",
                        "resources": ["s2", "r2"], "state": "blocked",
                        "unblock_condition": "x", "authorized": True,
                        "temp_resources": ["r2"]}],
            "finishing_task": "t-blk2",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, ["r2"])
        self.assertEqual(protected["s2"], "blocked_task_hold")
        self.assertEqual(len(_kinds(out, "blocked_task_note")), 1)
        self.assertEqual([a for a in out["anomalies"] if a["type"] == "blocked_finishing"], [])

    def test_blocked_finishing_without_temp_evidence_keeps_all(self):
        data = dict(BASE)
        data.update({
            "resources": [{"id": "s2", "scope": "tmp:sandbox", "enabled_by": "scheduler"}],
            "claims": [{"task": "t-blk3", "line": "mainline", "role": "qa",
                        "resources": ["s2"], "state": "blocked",
                        "unblock_condition": "x", "authorized": True}],
            "finishing_task": "t-blk3",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, [])
        self.assertEqual(protected["s2"], "blocked_task_hold")

    def test_pre_enabled_manual_hold_unknown_owner_survive_blocked_recycle(self):
        data = dict(BASE)
        data.update({
            "resources": [
                {"id": "r-pre", "scope": "app:other:global", "enabled_by": "scheduler",
                 "exclusive_to_line": "other-line"},
                {"id": "r-hold", "scope": "tmp:a", "enabled_by": "scheduler", "manual_hold": True},
                {"id": "r-unk", "scope": "tmp:b", "enabled_by": "scheduler", "unknown_owner": True},
            ],
            "claims": [{"task": "t-blk4", "line": "mainline", "role": "qa",
                        "resources": ["r-pre", "r-hold", "r-unk"], "state": "blocked",
                        "unblock_condition": "x", "authorized": True,
                        "temp_resources": ["r-pre", "r-hold", "r-unk"]}],
            "finishing_task": "t-blk4",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, [])
        self.assertEqual(protected["r-pre"], "exclusive_scope_denied")
        self.assertEqual(protected["r-hold"], "manual_hold")
        self.assertEqual(protected["r-unk"], "unknown_owner")

    def test_blocked_claim_does_not_change_role_eligibility(self):
        data = dict(BASE)
        data.update({
            "resources": [{"id": "s", "scope": "shared:cache", "enabled_by": "scheduler"}],
            "claims": [{"task": "t-blk", "line": "mainline", "role": "qa", "resources": ["s"],
                        "state": "blocked", "unblock_condition": "等待上游", "authorized": True}],
            "candidates": [{"task": "c-new", "line": "mainline", "authorized": True,
                            "ownership": "explicit", "owner_role": "qa",
                            "required_tools": ["shell"]}],
        })
        out = advise(data)
        assigned = [s for s in out["suggestions"] if s["type"] == "assign"]
        self.assertEqual([(s["task"], s["role"], s["reason"]) for s in assigned],
                         [("c-new", "qa", "explicit_owner")])
        self.assertEqual([a for a in out["anomalies"] if a["type"] == "shared_role_occupied"], [])

    def test_normal_completion_still_releases_last_user_scope(self):
        data = dict(BASE)
        data.update({
            "resources": [{"id": "t1", "scope": "tmp:solo", "enabled_by": "scheduler"}],
            "claims": [{"task": "t-done", "line": "mainline", "role": "qa", "resources": ["t1"],
                        "state": "done", "authorized": True}],
            "finishing_task": "t-done",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, ["t1"])
        self.assertEqual(protected, {})



    def test_temp_scope_shared_with_manual_hold_resource_not_recyclable(self):
        data = dict(BASE)
        data.update({
            "resources": [
                {"id": "r1", "scope": "tmp:x", "enabled_by": "scheduler"},
                {"id": "r2", "scope": "tmp:x", "enabled_by": "scheduler", "manual_hold": True},
            ],
            "claims": [{"task": "t-b", "line": "mainline", "role": "qa", "resources": ["r1"],
                        "state": "blocked", "unblock_condition": "x", "authorized": True,
                        "temp_resources": ["r1"]}],
            "finishing_task": "t-b",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, [])
        self.assertEqual(protected["r1"], "protected_scope")

    def test_finishing_claim_own_flags_block_recycle(self):
        data = dict(BASE)
        data.update({
            "resources": [{"id": "r1", "scope": "tmp:y", "enabled_by": "scheduler"}],
            "claims": [{"task": "t-d", "line": "mainline", "role": "qa", "resources": ["r1"],
                        "state": "blocked", "unblock_condition": "x", "authorized": True,
                        "temp_resources": ["r1"], "manual_hold": True}],
            "finishing_task": "t-d",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, [])
        self.assertEqual(protected["r1"], "protected_scope")

    def test_non_active_claim_unknown_owner_protects_scope(self):
        data = dict(BASE)
        data.update({
            "resources": [
                {"id": "r1", "scope": "tmp:z", "enabled_by": "scheduler"},
                {"id": "r9", "scope": "tmp:z", "enabled_by": "scheduler"},
            ],
            "claims": [
                {"task": "t-b", "line": "mainline", "role": "qa", "resources": ["r1"],
                 "state": "blocked", "unblock_condition": "x", "authorized": True,
                 "temp_resources": ["r1"]},
                {"task": "t-old", "role": "qa", "resources": ["r9"], "state": "done",
                 "unknown_owner": True},
            ],
            "finishing_task": "t-b",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, [])
        self.assertEqual(protected["r1"], "protected_scope")

    def test_unrelated_scope_stays_recyclable_for_blocked_temp(self):
        data = dict(BASE)
        data.update({
            "resources": [{"id": "r1", "scope": "tmp:clean", "enabled_by": "scheduler"}],
            "claims": [{"task": "t-b", "line": "mainline", "role": "qa", "resources": ["r1"],
                        "state": "blocked", "unblock_condition": "x", "authorized": True,
                        "temp_resources": ["r1"]}],
            "finishing_task": "t-b",
        })
        out = advise(data)
        releasable, protected = _plan(out)
        self.assertEqual(releasable, ["r1"])

if __name__ == "__main__":
    unittest.main()
