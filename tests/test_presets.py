import json
import tempfile
import unittest
from datetime import datetime, timezone
from datetime import timedelta
from pathlib import Path

from agent_health.presets import (
    apply_preview, begin_handoff, confirm_new_resume, confirm_old_stop,
    export_presets, list_presets, rollback, set_preset, validate,
)
from agent_health.quota import diagnose_file, normalize


class PresetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "index").mkdir()
        (self.root / "index/model-presets.json").write_text(json.dumps({
            "schema": 1, "roles": {
                "writer": {"client": "opencode", "model": "example/primary",
                           "fallback": ["other/backup"]},
                "editor": {"client": "claude", "model": "sonnet", "fallback": []},
            }
        }))

    def tearDown(self):
        self.temp.cleanup()

    def test_validate_list_preview_export(self):
        self.assertTrue(validate(self.root)["valid"])
        self.assertEqual(len(list_presets(self.root)), 2)
        preview = apply_preview(self.root, "writer", model="new/provider")
        self.assertEqual(preview["from"]["model"], "example/primary")
        self.assertEqual(preview["to"]["model"], "new/provider")
        self.assertFalse(preview["writes"])
        destination = self.root / "export.json"
        self.assertEqual(export_presets(self.root, destination)["roles"], 2)
        with self.assertRaises(ValueError):
            export_presets(self.root, destination)

    def test_save_preset_is_not_runtime_change(self):
        result = set_preset(self.root, "writer", "opencode", "new/provider",
                            ["backup/provider"])
        self.assertFalse(result["runtime_changed"])
        self.assertFalse((self.root / "roles/writer/model.json").exists())

    def test_handoff_two_phase_config_backup_and_rollback(self):
        role_config = self.root / "roles/writer/model.json"
        role_config.parent.mkdir(parents=True)
        role_config.write_text('{"client":"opencode","model":"example/primary"}\n')
        state = begin_handoff(self.root, "writer", objective="write", task="T-1",
                              progress="draft", side_effects="none", blockers="none",
                              next_step="review", model="new/provider")
        self.assertEqual(state["status"], "awaiting_old_stop")
        self.assertEqual(json.loads(role_config.read_text())["model"], "example/primary")
        state = confirm_old_stop(self.root, "writer")
        self.assertEqual(state["status"], "awaiting_new_resume")
        self.assertTrue(role_config.with_suffix(".json.bak").is_file())
        state = confirm_new_resume(self.root, "writer", continuation="read draft")
        self.assertEqual(state["status"], "complete")
        self.assertTrue(state["new_resume_confirmed"])
        self.assertTrue(rollback(self.root, "writer")["restored"])
        self.assertEqual(json.loads(role_config.read_text())["model"], "example/primary")

    def test_no_guessing_or_invalid_fallback(self):
        with self.assertRaises(ValueError):
            apply_preview(self.root, "writer", model="missing-provider-format")


class QuotaTests(unittest.TestCase):
    def test_offline_fixture_files(self):
        fixtures = Path(__file__).parent / "fixtures/quota"
        for source in ("agy", "codex", "opencode", "claude"):
            with self.subTest(source=source):
                payload = json.loads((fixtures / f"{source}.json").read_text())
                payload["observed_at"] = datetime.now(timezone.utc).isoformat()
                self.assertEqual(normalize(source, payload)["status"], "observed")
        self.assertEqual(diagnose_file("codex", fixtures / "unknown.json")["status"], "unknown")

    def test_agy_keeps_groups_and_pools_separate(self):
        observed = datetime.now(timezone.utc).isoformat()
        result = normalize("agy", {"observed_at": observed, "buckets": [
            {"group": "standard", "pools": [{"pool": "five-hour", "remaining_percent": 44,
                                               "reset_at": "2027-01-01T05:00:00Z"}]},
            {"group": "priority", "pools": [{"pool": "weekly", "remaining": 8, "total": 10,
                                               "unit": "requests", "reset_at": "2027-01-07T00:00:00Z"}]},
        ]})
        self.assertEqual(result["status"], "observed")
        self.assertEqual([p["group"] for p in result["pools"]], ["standard", "priority"])
        self.assertEqual(result["pools"][1]["percent_remaining"], 80)

    def test_codex_opencode_claude_and_unknown(self):
        observed = datetime.now(timezone.utc).isoformat()
        cases = [
            ("codex", {"observed_at": observed, "account": "acct-local", "rate_limits": [
                {"name": "primary", "remaining_percent": 50, "reset_at": "later"}]}),
            ("opencode", {"observed_at": observed, "account_scope": "local-account", "limits": [
                {"remaining": 12, "total": 20, "reset_at": "later"}]}),
            ("claude", {"observed_at": observed, "redacted": True, "rate_limits": [
                {"remaining_percent": 9, "reset_at": "later"}]}),
        ]
        for source, payload in cases:
            with self.subTest(source=source):
                self.assertEqual(normalize(source, payload)["status"], "observed")
        self.assertEqual(normalize("zhipu", {})["status"], "unknown")
        self.assertEqual(normalize("codex", {"status_code": 429})["status"], "unknown")
        self.assertEqual(normalize("codex", {})["status"], "unknown")
        stale = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        self.assertEqual(normalize("codex", {"observed_at": stale, "account": "a",
                         "rate_limits": [{"remaining": 0, "reset_at": "x"}]})["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
