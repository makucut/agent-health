#!/usr/bin/env python3
"""Security regression tests: authorization precedence and release boundaries."""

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


class SecurityRegressionTests(unittest.TestCase):
    def setUp(self):
        self.roles = [
            {"role": "qa", "machine": "local-air", "tools": ["shell", "mcp:browser", "ao"],
             "scopes": ["app:codex:global"], "authorized": True},
            {"role": "devops", "machine": "local-air", "tools": ["shell", "mcp:deploy"],
             "scopes": ["app:opencode:global"], "authorized": True},
        ]

    def test_authorization_precedes_human_pinned(self):
        data = {
            "roles": self.roles,
            "candidates": [
                {"task": "t1", "authorized": False, "human_pinned": True,
                 "pinned_role": "qa", "required_tools": ["mcp:browser", "ao"]},
            ],
        }
        res = advise(data)
        self.assertEqual(_sugg(res, "assign"), [])
        self.assertEqual(_sugg(res, "manual_bypass")[0]["reason"], "unauthorized")
        self.assertEqual(len(_anom(res, "unauthorized_candidate")), 1)

    def test_authorization_missing_or_non_bool(self):
        variants = [
            {},
            {"authorized": None},
            {"authorized": "true"},
            {"authorized": 1},
            {"authorized": 0},
            {"authorized": "false"},
        ]
        for idx, extra in enumerate(variants):
            with self.subTest(variant=idx):
                cand = {"task": "c%d" % idx, "human_pinned": True,
                        "pinned_role": "qa", "required_tools": ["mcp:browser", "ao"]}
                cand.update(extra)
                res = advise({"roles": self.roles, "candidates": [cand]})
                self.assertEqual(_sugg(res, "assign"), [], extra)
                self.assertEqual(_sugg(res, "manual_bypass")[0]["reason"], "unauthorized", extra)

    def test_pinned_role_cannot_bypass_scope(self):
        data = {
            "roles": self.roles,
            "candidates": [
                {"task": "t-scope", "authorized": True, "human_pinned": True,
                 "pinned_role": "qa", "scope": "app:opencode:global",
                 "required_tools": ["mcp:browser"]},
                {"task": "t-role", "authorized": True, "human_pinned": True,
                 "pinned_role": "qa", "authorized_roles": ["devops"],
                 "required_tools": ["mcp:browser"]},
            ],
        }
        res = advise(data)
        self.assertEqual(_sugg(res, "assign"), [])
        bypass = _sugg(res, "manual_bypass")
        self.assertEqual(len(bypass), 2)
        self.assertEqual({b["reason"] for b in bypass},
                         {"pinned_role_scope_denied", "pinned_role_not_authorized"})

    def test_still_executing_claim_blocks_release(self):
        data = {
            "resources": [
                {"id": "r1", "scope": "app:codex:global", "enabled_by": "scheduler"},
                {"id": "r2", "scope": "app:opencode:global", "enabled_by": "scheduler"},
            ],
            "claims": [
                {"task": "t-finish", "role": "qa", "resources": ["r1", "r2"], "state": "in_progress"},
                {"task": "t-running", "role": "qa", "resources": ["r1", "r2"], "state": "running"},
            ],
            "finishing_task": "t-finish",
        }
        res = advise(data)
        self.assertEqual(res["resource_plan"]["releasable"], [])
        self.assertEqual(_sugg(res, "release"), [])
        self.assertEqual(len(_sugg(res, "keep_shared")), 2)
        self.assertTrue(all(s["holders"] == 1 for s in _sugg(res, "keep_shared")))

    def test_finishing_claim_still_in_progress_no_release(self):
        data = {
            "resources": [{"id": "r1", "scope": "app:codex:global", "enabled_by": "scheduler"}],
            "claims": [
                {"task": "t-finish", "role": "qa", "resources": ["r1"],
                 "state": "in_progress", "still_in_progress": True},
            ],
            "finishing_task": "t-finish",
        }
        res = advise(data)
        self.assertEqual(res["resource_plan"]["releasable"], [])
        self.assertEqual(_sugg(res, "release"), [])
        self.assertEqual(_anom(res, "still_in_progress")[0]["action"], "report_and_return_open")

    def test_unknown_scope_blocks_release(self):
        for scope in ("unknown", "", None, "unknown:r-external"):
            with self.subTest(scope=scope):
                res = {"id": "r1", "enabled_by": "scheduler"}
                if scope is not None:
                    res["scope"] = scope
                data = {
                    "resources": [res],
                    "claims": [
                        {"task": "t-finish", "role": "qa", "resources": ["r1"], "state": "in_progress"},
                    ],
                    "finishing_task": "t-finish",
                }
                out = advise(data)
                self.assertEqual(out["resource_plan"]["releasable"], [], scope)
                self.assertEqual(_sugg(out, "release"), [], scope)
                self.assertEqual(len(_anom(out, "unknown_scope")), 1, scope)

    def test_excluded_session_shared_occupation_blocks_release(self):
        data = {
            "resources": [{"id": "r1", "scope": "app:codex:global", "enabled_by": "scheduler"}],
            "claims": [
                {"task": "t-finish", "role": "qa", "resources": ["r1"], "state": "in_progress"},
                {"task": "t-science", "role": "researcher", "resources": ["r1"],
                 "state": "in_progress", "research": True},
                {"task": "t-self", "role": "agent-health", "resources": ["r1"],
                 "state": "in_progress", "self": True},
            ],
            "finishing_task": "t-finish",
        }
        out = advise(data)
        self.assertEqual(out["excluded"], {"research": 1, "self": 1})
        self.assertEqual(out["resource_plan"]["releasable"], [])
        self.assertEqual(_sugg(out, "release"), [])
        self.assertIn("excluded_occupation",
                      {p["reason"] for p in out["resource_plan"]["protected"]})

    def test_unrelated_resource_not_released(self):
        data = {
            "resources": [
                {"id": "r-used", "scope": "app:codex:global", "enabled_by": "scheduler"},
                {"id": "r-other", "scope": "app:opencode:global", "enabled_by": "scheduler"},
            ],
            "claims": [
                {"task": "t-finish", "role": "qa", "resources": ["r-used"], "state": "in_progress"},
            ],
            "finishing_task": "t-finish",
        }
        out = advise(data)
        self.assertEqual(out["resource_plan"]["releasable"], ["r-used"])
        self.assertEqual([s["resource"] for s in _sugg(out, "release")], ["r-used"])
        protected = {p["id"]: p["reason"] for p in out["resource_plan"]["protected"]}
        self.assertEqual(protected["r-other"], "unrelated_to_finishing_task")


if __name__ == "__main__":
    unittest.main()
