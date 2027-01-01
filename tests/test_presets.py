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

    def _begin(self, model="new/provider"):
        return begin_handoff(self.root, "writer", objective="write", task="T-1",
                             progress="draft", side_effects="none", blockers="none",
                             next_step="review", model=model)

    def test_handoff_two_phase_backup_and_rollback(self):
        role_config = self.root / "roles/writer/model.json"
        role_config.parent.mkdir(parents=True)
        role_config.write_text('{"client":"opencode","model":"example/primary"}\n')
        state = self._begin()
        self.assertEqual(state["status"], "awaiting_old_stop")
        self.assertEqual(json.loads(role_config.read_text())["model"], "example/primary")
        state = confirm_old_stop(self.root, "writer")
        self.assertEqual(state["status"], "awaiting_new_resume")
        backup = self.root / state["backup_path"]
        self.assertTrue(backup.is_file())
        self.assertEqual(json.loads(backup.read_text())["model"], "example/primary")
        state = confirm_new_resume(self.root, "writer", continuation="read draft")
        self.assertEqual(state["status"], "complete")
        self.assertTrue(state["new_resume_confirmed"])
        result = rollback(self.root, "writer")
        self.assertTrue(result["restored"])
        self.assertEqual(result["handoff_id"], state["handoff_id"])
        self.assertEqual(json.loads(role_config.read_text())["model"], "example/primary")

    def test_initial_absent_config_rolls_back_to_absence(self):
        role_config = self.root / "roles/writer/model.json"
        state = self._begin()
        state = confirm_old_stop(self.root, "writer")
        self.assertFalse(state["baseline_exists"])
        self.assertFalse(role_config.with_suffix(".json.bak").exists())
        result = rollback(self.root, "writer")
        self.assertEqual(result["action"], "removed_created_config")
        self.assertFalse(role_config.exists())

    def test_two_completed_handoffs_keep_independent_backup_history(self):
        role_config = self.root / "roles/writer/model.json"
        role_config.parent.mkdir(parents=True)
        role_config.write_text('{"client":"opencode","model":"example/primary"}\n')
        first = self._begin("next/one")
        first = confirm_old_stop(self.root, "writer")
        confirm_new_resume(self.root, "writer", continuation="first continuation")
        second = self._begin("next/two")
        second = confirm_old_stop(self.root, "writer")
        confirm_new_resume(self.root, "writer", continuation="second continuation")
        self.assertNotEqual(first["handoff_id"], second["handoff_id"])
        history = self.root / "handoffs/writer"
        self.assertTrue((history / f"{first['handoff_id']}.json").is_file())
        self.assertTrue((history / f"{second['handoff_id']}.json").is_file())
        self.assertTrue((self.root / first["backup_path"]).is_file())
        self.assertTrue((self.root / second["backup_path"]).is_file())
        rollback(self.root, "writer")
        self.assertEqual(json.loads(role_config.read_text())["model"], "next/one")

    def test_previous_completed_single_record_is_archived(self):
        handoff = self.root / "handoffs/writer.json"
        handoff.parent.mkdir(parents=True)
        handoff.write_text(json.dumps({"schema": 1, "role": "writer", "status": "complete"}))
        self._begin()
        legacy = list((self.root / "handoffs/writer").glob("legacy-*.json"))
        self.assertEqual(len(legacy), 1)
        self.assertEqual(json.loads(legacy[0].read_text())["status"], "complete")

    def test_rollback_refuses_concurrent_config_change(self):
        role_config = self.root / "roles/writer/model.json"
        role_config.parent.mkdir(parents=True)
        role_config.write_text('{"client":"opencode","model":"example/primary"}\n')
        self._begin()
        confirm_old_stop(self.root, "writer")
        role_config.write_text('{"client":"opencode","model":"external/change"}\n')
        with self.assertRaisesRegex(ValueError, "changed since this handoff"):
            rollback(self.root, "writer")
        self.assertEqual(json.loads(role_config.read_text())["model"], "external/change")

    def test_rollback_refuses_missing_or_corrupt_backup_and_state_mismatch(self):
        for failure in ("missing", "corrupt", "mismatch"):
            with self.subTest(failure=failure):
                temp = tempfile.TemporaryDirectory()
                root = Path(temp.name)
                (root / "index").mkdir()
                (root / "index/model-presets.json").write_text(
                    '{"schema":1,"roles":{"writer":{"client":"opencode","model":"example/primary"}}}')
                config = root / "roles/writer/model.json"
                config.parent.mkdir(parents=True)
                config.write_text('{"client":"opencode","model":"example/primary"}\n')
                begin_handoff(root, "writer", objective="write", task="T", progress="draft",
                              side_effects="none", blockers="none", next_step="review",
                              model="new/provider")
                state = confirm_old_stop(root, "writer")
                backup = root / state["backup_path"]
                if failure == "missing":
                    backup.unlink()
                elif failure == "corrupt":
                    backup.write_text("corrupt")
                else:
                    history = root / "handoffs/writer" / f"{state['handoff_id']}.json"
                    changed = json.loads(history.read_text())
                    changed["status"] = "complete"
                    history.write_text(json.dumps(changed))
                with self.assertRaises(ValueError):
                    rollback(root, "writer")
                self.assertEqual(json.loads(config.read_text())["model"], "new/provider")
                temp.cleanup()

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
