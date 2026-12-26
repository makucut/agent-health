#!/usr/bin/env python3
"""Unit tests for the offline dispatch advisor (synthetic, desensitized data)."""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from dispatch_advisor import advise  # noqa: E402


def _sugg(result, kind):
    return [s for s in result["suggestions"] if s["type"] == kind]


def _anom(result, kind):
    return [a for a in result["anomalies"] if a["type"] == kind]


class DispatchAdvisorTests(unittest.TestCase):
    def test_human_pinned_priority(self):
        data = {
            "roles": [
                {"role": "frontend", "machine": "local-air", "tools": ["shell", "mcp:browser"]},
                {"role": "qa", "machine": "local-air", "tools": ["shell", "mcp:browser"]},
            ],
            "candidates": [
                {"task": "t1", "human_pinned": True, "pinned_role": "qa",
                 "required_tools": ["mcp:browser"], "authorized": True},
                {"task": "t2", "human_pinned": True, "pinned_role": "unknown-role",
                 "required_tools": ["mcp:browser"], "authorized": True},
            ],
        }
        res = advise(data)
        assigned = _sugg(res, "assign")
        self.assertEqual([(s["task"], s["role"]) for s in assigned], [("t1", "qa")])
        self.assertEqual(_sugg(res, "manual_bypass")[0]["task"], "t2")
        self.assertEqual(res["counts"]["suggestions"], 2)

    def test_shared_tool_concurrency(self):
        data = {
            "resources": [{"id": "r1", "scope": "app:codex:global", "enabled_by": "scheduler"}],
            "claims": [
                {"task": "t1", "role": "frontend", "resources": ["r1"], "state": "in_progress"},
                {"task": "t2", "role": "qa", "resources": ["r1"], "state": "in_progress"},
            ],
            "finishing_task": "t1",
        }
        res = advise(data)
        self.assertEqual(res["resource_plan"]["releasable"], [])
        keep = _sugg(res, "keep_shared")
        self.assertEqual(len(keep), 1)
        self.assertEqual(keep[0]["holders"], 1)
        self.assertEqual(_sugg(res, "release"), [])

    def test_last_user_release(self):
        data = {
            "resources": [
                {"id": "r1", "scope": "app:codex:global", "enabled_by": "scheduler"},
                {"id": "r2", "scope": "shared:ao-routes", "enabled_by": "human"},
            ],
            "claims": [
                {"task": "t1", "role": "frontend", "resources": ["r1"], "state": "done"},
                {"task": "t2", "role": "qa", "resources": ["r1", "r2"], "state": "in_progress"},
            ],
            "finishing_task": "t2",
        }
        res = advise(data)
        self.assertEqual(res["resource_plan"]["releasable"], ["r1"])
        self.assertEqual([s["resource"] for s in _sugg(res, "release")], ["r1"])
        reasons = {p["id"]: p["reason"] for p in res["resource_plan"]["protected"]}
        self.assertEqual(reasons["r2"], "not_scheduler_enabled")

    def test_manual_hold(self):
        data = {
            "resources": [
                {"id": "r1", "scope": "app:opencode:global", "enabled_by": "scheduler", "manual_hold": True}
            ],
            "claims": [
                {"task": "t1", "role": "devops", "resources": ["r1"], "state": "in_progress", "manual_hold": True}
            ],
            "finishing_task": "t1",
        }
        res = advise(data)
        self.assertEqual(res["resource_plan"]["releasable"], [])
        self.assertEqual(res["resource_plan"]["protected"][0]["reason"], "manual_hold")
        self.assertEqual(_sugg(res, "release"), [])

    def test_unknown_occupation(self):
        data = {
            "resources": [
                {"id": "r1", "scope": "host:remote-mini", "enabled_by": "scheduler", "unknown_owner": True}
            ],
            "claims": [
                {"task": "t1", "role": "ecology", "resources": ["r1"], "state": "in_progress", "unknown_owner": True}
            ],
            "finishing_task": "t1",
        }
        res = advise(data)
        self.assertEqual(res["resource_plan"]["releasable"], [])
        self.assertEqual(len(_anom(res, "unknown_occupation")), 2)
        self.assertTrue(all(a["action"] == "manual_bypass" for a in _anom(res, "unknown_occupation")))

    def test_research_exclusion(self):
        data = {
            "roles": [
                {"role": "researcher", "machine": "remote-mini", "tools": ["fs"], "research": True},
                {"role": "devops", "machine": "local-air", "tools": ["shell"]},
            ],
            "resources": [
                {"id": "r-sci", "scope": "host:remote-mini", "enabled_by": "scheduler", "research": True}
            ],
            "claims": [
                {"task": "t-sci", "role": "researcher", "resources": ["r-sci"], "state": "in_progress", "research": True}
            ],
            "candidates": [
                {"task": "c-sci", "required_tools": ["fs"], "authorized": True, "research": True},
                {"task": "c-ok", "required_tools": ["shell"], "authorized": True},
            ],
        }
        res = advise(data)
        self.assertEqual(res["excluded"]["research"], 4)
        self.assertEqual(res["resource_plan"]["union_scopes"], [])
        self.assertEqual([s["task"] for s in _sugg(res, "assign")], ["c-ok"])

    def test_self_recursion(self):
        data = {
            "roles": [
                {"role": "agent-health", "machine": "local-air", "tools": ["ao", "shell:readonly"]},
                {"role": "qa", "machine": "local-air", "tools": ["ao"]},
            ],
            "claims": [
                {"task": "t-self", "role": "agent-health", "resources": [], "state": "in_progress", "self": True}
            ],
            "candidates": [
                {"task": "c-self", "required_tools": ["ao"], "authorized": True, "self": True},
                {"task": "c-ok", "required_tools": ["ao"], "authorized": True, "pinned_role": "agent-health",
                 "human_pinned": True},
            ],
        }
        res = advise(data)
        self.assertEqual(res["excluded"]["self"], 4)
        self.assertEqual(_sugg(res, "assign"), [])

    def test_standby_unreleased(self):
        data = {
            "resources": [{"id": "r1", "scope": "app:codex:global", "enabled_by": "scheduler"}],
            "claims": [
                {"task": "t1", "role": "frontend", "resources": ["r1"], "state": "in_progress", "standby": True}
            ],
            "finishing_task": "t1",
        }
        res = advise(data)
        self.assertEqual(_anom(res, "standby_unreleased")[0]["action"], "report_and_return_open")
        self.assertEqual(res["resource_plan"]["releasable"], [])
        self.assertEqual(_sugg(res, "release"), [])

    def test_union_scopes_all_sources(self):
        data = {
            "resources": [
                {"id": "r-human", "scope": "shared:ao-routes", "enabled_by": "human"},
                {"id": "r-manual", "scope": "app:codex:global", "enabled_by": "scheduler", "manual_hold": True},
                {"id": "r-unknown", "scope": "host:remote-mini", "enabled_by": "scheduler", "unknown_owner": True},
            ],
            "claims": [
                {"task": "t1", "role": "frontend", "resources": ["r-inflight"], "state": "in_progress"}
            ],
        }
        res = advise(data)
        self.assertEqual(
            res["resource_plan"]["union_scopes"],
            ["app:codex:global", "host:remote-mini", "shared:ao-routes", "unknown:r-inflight"],
        )

    def test_no_finishing_task_no_release(self):
        data = {
            "resources": [{"id": "r1", "scope": "app:codex:global", "enabled_by": "scheduler"}],
            "claims": [],
        }
        res = advise(data)
        self.assertEqual(res["resource_plan"]["releasable"], [])
        self.assertEqual(res["resource_plan"]["protected"][0]["reason"], "no_finishing_task")

    def test_unauthorized_and_missing_unblock(self):
        data = {
            "claims": [
                {"task": "t-blocked", "role": "qa", "resources": [], "state": "blocked"},
                {"task": "t-unauth", "role": "qa", "resources": [], "state": "in_progress", "authorized": False},
            ],
            "candidates": [
                {"task": "c-unauth", "required_tools": [], "authorized": False}
            ],
        }
        res = advise(data)
        self.assertEqual(len(_anom(res, "missing_unblock_condition")), 1)
        self.assertEqual(len(_anom(res, "unauthorized_claim")), 1)
        self.assertEqual(_sugg(res, "manual_bypass")[0]["reason"], "unauthorized")

    def test_examples_match_documented_outputs(self):
        with open(os.path.join(ROOT, "tests", "fixtures", "example1.json"), encoding="utf-8") as handle:
            r1 = advise(json.load(handle))
        self.assertEqual(r1["resource_plan"]["releasable"], [])
        self.assertEqual(_sugg(r1, "keep_shared")[0]["holders"], 1)
        self.assertEqual(_sugg(r1, "assign")[0]["role"], "qa")

        with open(os.path.join(ROOT, "tests", "fixtures", "example2.json"), encoding="utf-8") as handle:
            r2 = advise(json.load(handle))
        self.assertEqual(r2["excluded"], {"research": 3, "self": 3})
        self.assertEqual(r2["resource_plan"]["releasable"], [])
        self.assertEqual(_sugg(r2, "assign")[0]["role"], "devops")
        self.assertEqual(len(_anom(r2, "unknown_occupation")), 2)
        self.assertEqual(len(_anom(r2, "standby_unreleased")), 1)


if __name__ == "__main__":
    unittest.main()
