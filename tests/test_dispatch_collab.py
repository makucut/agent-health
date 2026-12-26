#!/usr/bin/env python3
"""Tests for mainline/special-line collaboration and conflict offline checks."""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from dispatch_advisor import advise  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def _load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as handle:
        return json.load(handle)


def _sugg(result, kind):
    return [s for s in result["suggestions"] if s["type"] == kind]


def _anom(result, kind):
    return [a for a in result["anomalies"] if a["type"] == kind]


def _assigns(result):
    return {s["task"]: s["role"] for s in _sugg(result, "assign")}


class CollabAdvisorTests(unittest.TestCase):
    def test_example1_first_two_cases(self):
        out = advise(_load("collab_example1.json"))
        assigned = _assigns(out)
        # intent scoring removed: c1 has several eligible roles -> coordinator choice
        self.assertNotIn("c1", assigned)
        self.assertEqual(_sugg(out, "needs_coordinator_choice")[0]["task"], "c1")
        self.assertEqual(assigned["c2"], "qa")
        self.assertEqual(assigned["c4"], "ecology")
        self.assertEqual(_sugg(out, "needs_judgment")[0]["task"], "c3")

    def test_example2_conflict_and_isolation(self):
        out = advise(_load("collab_example2.json"))
        assigned = _assigns(out)
        self.assertEqual(assigned.get("c1"), "ecology")
        self.assertNotIn("c2", assigned)
        self.assertNotIn("c3", assigned)
        self.assertNotIn("c4", assigned)
        self.assertNotIn("c5", assigned)
        self.assertNotIn("c6", assigned)
        self.assertEqual(out["resource_plan"]["releasable"], [])
        self.assertGreaterEqual(len(_anom(out, "cross_line_preemption")), 1)
        self.assertGreaterEqual(out["excluded"]["research"], 2)
        self.assertGreaterEqual(out["excluded"]["self"], 2)

    def test_intent_scoring_removed_coordinator_choice(self):
        data = {
            "lines": {"mainline": {"kind": "mainline", "lead_role": "coordinator"}},
            "roles": [
                {"role": "researcher", "machine": "remote-mini", "tools": ["fs", "search"],
                 "domain": "team", "duties": ["investigation", "source_review"]},
                {"role": "pm", "machine": "local-air", "tools": ["fs", "search"],
                 "duties": ["docs", "source_review"]},
            ],
            "candidates": [{
                "task": "t1", "line": "mainline", "authorized": True,
                "intent": ["investigation", "source_review"], "required_tools": ["fs", "search"],
            }],
        }
        out = advise(data)
        choice = _sugg(out, "needs_coordinator_choice")[0]
        self.assertEqual(choice["task"], "t1")
        self.assertEqual(sorted(choice["roles"]), ["pm", "researcher"])

    def test_explicit_authorization_overrides_intent(self):
        data = {
            "lines": {"mainline": {"kind": "mainline", "lead_role": "coordinator"}},
            "roles": [
                {"role": "researcher", "machine": "remote-mini", "tools": ["fs", "search"],
                 "domain": "team", "duties": ["investigation"]},
                {"role": "qa", "machine": "local-air", "tools": ["fs", "search"],
                 "duties": ["test_verify"]},
            ],
            "candidates": [{
                "task": "t1", "line": "mainline", "authorized": True, "ownership": "explicit",
                "owner_role": "qa", "intent": ["investigation"], "required_tools": ["fs", "search"],
            }],
        }
        out = advise(data)
        self.assertEqual(_assigns(out)["t1"], "qa")
        self.assertEqual(_sugg(out, "assign")[0]["reason"], "explicit_owner")

    def test_unknown_ownership_to_human(self):
        data = {
            "lines": {"mainline": {"kind": "mainline", "lead_role": "coordinator"}},
            "roles": [{"role": "qa", "machine": "local-air", "tools": ["shell"], "duties": ["test_verify"]}],
            "candidates": [
                {"task": "t1", "line": "mainline", "authorized": True, "ownership": "unknown",
                 "required_tools": ["shell"]},
                {"task": "t2", "line": "unlisted-line", "authorized": True,
                 "required_tools": ["shell"]},
            ],
        }
        out = advise(data)
        self.assertEqual(_assigns(out), {})
        self.assertEqual(len(_sugg(out, "needs_judgment")), 2)
        self.assertEqual(len(_anom(out, "unknown_ownership")), 2)

    def test_special_line_only_lead(self):
        data = {
            "lines": {"special:wechat": {"kind": "special", "lead_role": "ecology",
                                         "exclusive_scopes": ["special:wechat"]}},
            "roles": [
                {"role": "ecology", "machine": "remote-mini", "tools": ["mcp:mail"],
                 "duties": ["mail_isolation"]},
                {"role": "qa", "machine": "local-air", "tools": ["shell"], "duties": ["test_verify"]},
            ],
            "candidates": [
                {"task": "t1", "line": "special:wechat", "authorized": True, "ownership": "explicit",
                 "simulation_only": True, "intent": ["mail_isolation"], "required_tools": ["mcp:mail"]},
                {"task": "t2", "line": "special:wechat", "authorized": True, "ownership": "explicit",
                 "owner_role": "qa", "intent": ["test_verify"], "required_tools": ["shell"]},
                {"task": "t3", "line": "special:wechat", "authorized": True, "ownership": "explicit",
                 "intent": ["test_verify"], "required_tools": ["shell"]},
            ],
        }
        out = advise(data)
        self.assertEqual(_assigns(out), {"t1": "ecology"})
        self.assertGreaterEqual(len(_sugg(out, "manual_bypass")), 2)
        self.assertEqual(_sugg(out, "assign")[0]["reason"], "special_lead_only")

    def test_shared_role_occupation_blocks_cross_line_preemption(self):
        data = {
            "lines": {
                "mainline": {"kind": "mainline", "lead_role": "coordinator"},
                "special:wechat": {"kind": "special", "lead_role": "ecology"},
            },
            "roles": [
                {"role": "qa", "machine": "local-air", "tools": ["shell", "ao"], "duties": ["test_verify"]},
                {"role": "ecology", "machine": "remote-mini", "tools": ["mcp:mail"],
                 "duties": ["mail_isolation"]},
            ],
            "claims": [
                {"task": "t-active", "line": "mainline", "role": "qa",
                 "resources": [], "state": "in_progress", "authorized": True},
            ],
            "candidates": [
                {"task": "t-preempt", "line": "special:wechat", "authorized": True,
                 "ownership": "explicit", "owner_role": "qa",
                 "intent": ["test_verify"], "required_tools": ["shell", "ao"]},
            ],
        }
        out = advise(data)
        self.assertEqual(_assigns(out), {})
        self.assertEqual(_sugg(out, "manual_bypass")[0]["reason"], "role_occupied_cross_line")
        self.assertEqual(len(_anom(out, "cross_line_preemption")), 1)

    def test_exclusive_scope_blocks_other_line(self):
        data = {
            "lines": {
                "mainline": {"kind": "mainline", "lead_role": "coordinator",
                             "exclusive_scopes": ["shared:mainline-notes"]},
                "special:wechat": {"kind": "special", "lead_role": "ecology",
                                   "exclusive_scopes": ["special:wechat"]},
            },
            "roles": [
                {"role": "qa", "machine": "local-air", "tools": ["shell"], "duties": ["test_verify"]},
                {"role": "ecology", "machine": "remote-mini", "tools": ["shell", "mcp:mail"],
                 "duties": ["mail_isolation"]},
            ],
            "candidates": [
                {"task": "t1", "line": "mainline", "authorized": True, "ownership": "explicit",
                 "owner_role": "qa", "scope": "special:wechat", "required_tools": ["shell"]},
                {"task": "t2", "line": "special:wechat", "authorized": True, "ownership": "explicit",
                 "owner_role": "ecology", "scope": "shared:mainline-notes", "required_tools": ["shell"]},
            ],
        }
        out = advise(data)
        self.assertEqual(_assigns(out), {})
        self.assertEqual(len(_anom(out, "exclusive_scope_denied")), 2)

    def test_research_synthetic_isolation(self):
        data = {
            "lines": {"mainline": {"kind": "mainline", "lead_role": "coordinator"}},
            "roles": [
                {"role": "researcher", "machine": "remote-mini", "tools": ["fs"], "domain": "team",
                 "duties": ["investigation"]},
                {"role": "qa", "machine": "local-air", "tools": ["shell"], "duties": ["test_verify"]},
            ],
            "resources": [
                {"id": "r-sci", "scope": "app:codex:global", "enabled_by": "scheduler",
                 "domain": "research_excluded"}
            ],
            "claims": [
                {"task": "t-sci", "line": "synthetic-science", "role": "researcher",
                 "resources": ["r-sci"], "state": "in_progress",
                 "domain": "research_excluded", "research": True},
            ],
            "candidates": [
                {"task": "c-sci", "authorized": True, "domain": "research_excluded",
                 "research": True, "required_tools": ["fs"]},
                {"task": "c-main", "line": "mainline", "authorized": True,
                 "intent": ["investigation"], "required_tools": ["fs"]},
            ],
        }
        out = advise(data)
        self.assertGreaterEqual(out["excluded"]["research"], 2)
        # single eligible role (fs only matches researcher) still auto-assigns
        self.assertEqual(_assigns(out)["c-main"], "researcher")
        self.assertEqual(_sugg(out, "assign")[0]["reason"], "single_eligible_role")
        self.assertEqual(out["resource_plan"]["union_scopes"], [])

    def test_wechat_simulation_no_customer_contact(self):
        data = {
            "lines": {"special:wechat-sim": {"kind": "special", "lead_role": "ecology",
                                             "exclusive_scopes": ["special:wechat-sim"]}},
            "roles": [{"role": "ecology", "machine": "remote-mini", "tools": ["mcp:mail"],
                       "duties": ["mail_isolation"]}],
            "candidates": [{
                "task": "t1", "line": "special:wechat-sim", "authorized": True,
                "simulation_only": True, "touch_customers": True,
                "required_tools": ["mcp:mail"],
            }],
        }
        out = advise(data)
        self.assertEqual(_assigns(out), {})
        self.assertEqual(_sugg(out, "manual_bypass")[0]["reason"], "customer_contact_forbidden")
        self.assertEqual(_anom(out, "customer_contact_forbidden")[0]["action"], "manual_bypass")

    def test_non_recursion_self_role_and_claim(self):
        data = {
            "lines": {
                "mainline": {"kind": "mainline", "lead_role": "coordinator"},
                "special:self": {"kind": "special", "lead_role": "agent-health"},
            },
            "roles": [
                {"role": "agent-health", "machine": "local-air", "tools": ["ao"]},
                {"role": "qa", "machine": "local-air", "tools": ["ao"]},
            ],
            "claims": [
                {"task": "t-self", "line": "mainline", "role": "agent-health",
                 "resources": [], "state": "in_progress", "self": True},
            ],
            "candidates": [
                {"task": "c-self1", "line": "special:self", "authorized": True,
                 "required_tools": ["ao"]},
                {"task": "c-self2", "line": "mainline", "authorized": True,
                 "owner_role": "agent-health", "required_tools": ["ao"]},
                {"task": "c-ok", "line": "mainline", "authorized": True,
                 "owner_role": "qa", "required_tools": ["ao"]},
            ],
        }
        out = advise(data)
        self.assertEqual(_assigns(out), {"c-ok": "qa"})
        self.assertGreaterEqual(out["excluded"]["self"], 3)

    def test_release_respects_exclusive_and_shared_role_occupation(self):
        data = {
            "lines": {
                "mainline": {"kind": "mainline", "lead_role": "coordinator",
                             "shared_scopes": ["app:codex:global"]},
                "special:wechat": {"kind": "special", "lead_role": "ecology",
                                   "exclusive_scopes": ["special:wechat"]},
            },
            "roles": [
                {"role": "qa", "machine": "local-air", "tools": ["shell"]},
                {"role": "ecology", "machine": "remote-mini", "tools": ["shell"]},
            ],
            "resources": [
                {"id": "r-shared", "scope": "app:codex:global", "enabled_by": "scheduler",
                 "line": "mainline"},
                {"id": "r-excl", "scope": "special:wechat", "enabled_by": "scheduler",
                 "line": "special:wechat"},
            ],
            "claims": [
                {"task": "t-finish", "line": "mainline", "role": "qa",
                 "resources": ["r-shared"], "state": "in_progress", "authorized": True},
                {"task": "t-other-line", "line": "special:wechat", "role": "qa",
                 "resources": ["r-excl"], "state": "in_progress", "authorized": True},
            ],
            "finishing_task": "t-finish",
        }
        out = advise(data)
        self.assertEqual(out["resource_plan"]["releasable"], [])
        reasons = {p["id"]: p["reason"] for p in out["resource_plan"]["protected"]}
        self.assertEqual(reasons["r-excl"], "exclusive_scope_denied")


if __name__ == "__main__":
    unittest.main()
