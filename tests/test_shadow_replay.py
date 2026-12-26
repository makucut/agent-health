#!/usr/bin/env python3
"""Tests for the offline shadow replay harness."""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from shadow_replay import BLIND, ACTUAL, replay  # noqa: E402


class ShadowReplayTests(unittest.TestCase):
    def test_blind_fixture_has_no_assignment_fields(self):
        with open(BLIND, encoding="utf-8") as handle:
            text = handle.read()
        for field in ("actual_role", "worker_role", "assignee", "ground_truth"):
            self.assertNotIn(field, text)

    def test_replay_classification(self):
        out = replay()
        self.assertTrue(out["blind_verify"] == "passed")
        self.assertEqual(out["sample_count"], 12)
        self.assertEqual(out["authoritative_baseline"], 12)
        # intent scoring removed (option A): most historical cases now need human choice
        self.assertEqual(out["classifications"], {"一致": 2, "需人工": 10})
        self.assertEqual(out["extra_model_calls"], 0)
        self.assertEqual([r["status"] for r in out["rows"]].count("分歧"), 0)
        self.assertEqual([r["status"] for r in out["rows"]].count("遗漏"), 0)
        for row in out["rows"]:
            if row["proposed_role"] is not None:
                self.assertTrue(row["proposed_reason"].startswith("single_eligible_role"))

    def test_no_backfill_from_ground_truth(self):
        base = replay()
        with open(ACTUAL, encoding="utf-8") as handle:
            alt = json.load(handle)
        alt["s01"]["actual_role"] = "qa"
        with tempfile.TemporaryDirectory() as tmp:
            alt_path = os.path.join(tmp, "actual.json")
            with open(alt_path, "w", encoding="utf-8") as handle:
                json.dump(alt, handle)
            changed = replay(BLIND, alt_path)
        # ground truth never feeds back into the blind proposal
        self.assertEqual(changed["rows"][0]["proposed_role"], base["rows"][0]["proposed_role"])
        self.assertEqual(changed["rows"][0]["proposed_reason"], base["rows"][0]["proposed_reason"])
        self.assertIn(changed["rows"][0]["status"], ("分歧", "需人工"))

    def test_blind_guard_rejects_assignment_leak(self):
        with open(BLIND, encoding="utf-8") as handle:
            data = json.load(handle)
        data["candidates"][0]["actual_role"] = "devops"
        with tempfile.TemporaryDirectory() as tmp:
            blind_path = os.path.join(tmp, "blind.json")
            with open(blind_path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            with self.assertRaises(ValueError):
                replay(blind_path, ACTUAL)


if __name__ == "__main__":
    unittest.main()
