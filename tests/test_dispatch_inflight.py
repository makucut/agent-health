#!/usr/bin/env python3
"""Regression tests: special in-flight states must block specified-role assignment."""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from dispatch_advisor import advise  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def _example2():
    with open(os.path.join(FIX, "collab_example2.json"), encoding="utf-8") as handle:
        return json.load(handle)


def _sugg(result, kind):
    return [s for s in result["suggestions"] if s["type"] == kind]


def _anom(result, kind):
    return [a for a in result["anomalies"] if a["type"] == kind]


class InflightStateTests(unittest.TestCase):
    def test_c3_blocked_for_each_special_inflight_state(self):
        for flag in ("manual_hold", "unknown_owner", "standby"):
            with self.subTest(flag=flag):
                data = _example2()
                data["claims"][0][flag] = True
                out = advise(data)
                c3 = [s for s in out["suggestions"] if s.get("task") == "c3"]
                self.assertEqual(len(c3), 1, flag)
                self.assertEqual(c3[0]["type"], "manual_bypass", flag)
                self.assertEqual(c3[0]["reason"], "role_occupied", flag)

    def test_explicit_owner_cross_line_blocked_for_each_state(self):
        for flag in ("manual_hold", "unknown_owner", "standby"):
            with self.subTest(flag=flag):
                data = {
                    "lines": {
                        "mainline": {"kind": "mainline", "lead_role": "coordinator"},
                        "special:wechat": {"kind": "special", "lead_role": "ecology"},
                    },
                    "roles": [
                        {"role": "qa", "machine": "local-air", "tools": ["shell"], "duties": ["test_verify"]},
                        {"role": "ecology", "machine": "remote-mini", "tools": ["mcp:mail"],
                         "duties": ["mail_isolation"]},
                    ],
                    "claims": [
                        {"task": "t-main", "line": "mainline", "role": "qa",
                         "resources": [], "state": "in_progress", "authorized": True, flag: True},
                    ],
                    "candidates": [
                        {"task": "t-special", "line": "special:wechat", "authorized": True,
                         "ownership": "explicit", "owner_role": "qa", "required_tools": ["shell"]},
                        {"task": "t-special-lead", "line": "special:wechat", "authorized": True,
                         "ownership": "explicit", "owner_role": "ecology", "required_tools": ["mcp:mail"]},
                    ],
                }
                out = advise(data)
                t_special = [s for s in out["suggestions"] if s.get("task") == "t-special"][0]
                self.assertEqual(t_special["type"], "manual_bypass", flag)
                self.assertEqual(t_special["reason"], "role_occupied_cross_line", flag)
                self.assertEqual(len(_anom(out, "cross_line_preemption")), 1, flag)
                # The special lead (ecology) is not occupied, so it remains assignable.
                self.assertEqual(_sugg(out, "assign")[0]["task"], "t-special-lead", flag)

    def test_human_pinned_cross_line_blocked_for_each_state(self):
        for flag in ("manual_hold", "unknown_owner", "standby"):
            with self.subTest(flag=flag):
                data = {
                    "lines": {
                        "mainline": {"kind": "mainline", "lead_role": "coordinator"},
                        "special:wechat": {"kind": "special", "lead_role": "ecology"},
                    },
                    "roles": [{"role": "qa", "machine": "local-air", "tools": ["shell"]}],
                    "claims": [
                        {"task": "t-special-active", "line": "special:wechat", "role": "qa",
                         "resources": [], "state": "in_progress", flag: True},
                    ],
                    "candidates": [
                        {"task": "t-pin", "line": "mainline", "authorized": True,
                         "human_pinned": True, "pinned_role": "qa", "required_tools": ["shell"]},
                    ],
                }
                out = advise(data)
                self.assertEqual(_sugg(out, "assign"), [], flag)
                self.assertEqual(_sugg(out, "manual_bypass")[0]["reason"], "role_occupied_cross_line", flag)
                self.assertEqual(len(_anom(out, "cross_line_preemption")), 1, flag)

    def test_special_lead_blocked_when_lead_role_has_inflight_state(self):
        for flag in ("manual_hold", "unknown_owner", "standby"):
            with self.subTest(flag=flag):
                data = {
                    "lines": {
                        "mainline": {"kind": "mainline", "lead_role": "coordinator"},
                        "special:wechat": {"kind": "special", "lead_role": "ecology"},
                    },
                    "roles": [{"role": "ecology", "machine": "remote-mini", "tools": ["mcp:mail"]}],
                    "claims": [
                        {"task": "t-lead-active", "line": "mainline", "role": "ecology",
                         "resources": [], "state": "in_progress", flag: True},
                    ],
                    "candidates": [
                        {"task": "t-special", "line": "special:wechat", "authorized": True,
                         "ownership": "explicit", "simulation_only": True, "required_tools": ["mcp:mail"]},
                    ],
                }
                out = advise(data)
                self.assertEqual(_sugg(out, "assign"), [], flag)
                self.assertEqual(_sugg(out, "manual_bypass")[0]["reason"], "role_occupied_cross_line", flag)

    def test_auto_selection_unchanged_for_special_state_claims(self):
        # Original example2 t-free (automatic selection) must still assign devops.
        with open(os.path.join(FIX, "example2.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        out = advise(data)
        assigned = {s["task"]: s["role"] for s in _sugg(out, "assign")}
        self.assertEqual(assigned["t-free"], "devops")


if __name__ == "__main__":
    unittest.main()
