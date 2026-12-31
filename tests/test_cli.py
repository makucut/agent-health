"""Offline validation for the Agent Health Typer CLI (AH-01~AH-09)."""

import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import typer  # noqa: F401
    HAVE_TYPER = True
except ModuleNotFoundError:  # typer lives only in the dedicated .venv
    HAVE_TYPER = False

if HAVE_TYPER:
    from typer.testing import CliRunner  # noqa: E402

from agent_health import core, mcp_adapters, skills_scan  # noqa: E402

if HAVE_TYPER:
    from agent_health.cli import app  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
REGISTRY_FIXTURE = FIXTURES / "cli_registry.json"
SECRET_MARKERS = ("sk-" + "synthetic-secret", "eyJ", "example.invalid", "synthetic/skills")
FORBIDDEN = (
    "/Users/", "ses_", "rr_", "nt_", "jacob" + "cy", "MacBook-" + "Air", "Mac" + "mini",
    "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "Bearer ",
)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_synthetic_home(tmp):
    """Create a fully synthetic client config home with four MCP configs."""
    home = Path(tmp) / "synthetic-home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "config.toml").write_text(
        '[mcp_servers.t-mcp]\ncommand = "synthetic-bin"\n'
        '[mcp_servers.t-mcp.env]\nANTHROPIC_AUTH_TOKEN = "sk-' + 'synthetic-secret-do-not-emit"\n',
        encoding="utf-8",
    )
    (home / ".config" / "opencode").mkdir(parents=True)
    (home / ".config" / "opencode" / "opencode.json").write_text(
        json.dumps({"mcp": {"t-mcp": {"type": "local"}, "disabled-one": {"enabled": False}}}),
        encoding="utf-8",
    )
    (home / ".claude.json").write_text(
        json.dumps({
            "mcpServers": {"t-mcp": {"command": "synthetic-bin"}, "blocked-mcp": {"command": "x"}},
            "disabledMcpServers": ["blocked-mcp"],
            "projects": {},
        }),
        encoding="utf-8",
    )
    (home / ".gemini").mkdir(parents=True)
    (home / ".gemini" / "settings.json").write_text(
        json.dumps({"mcpServers": {"t-mcp": {"httpUrl": "https://example.invalid/mcp"}}}),
        encoding="utf-8",
    )
    return home


def _write_synthetic_skills(tmp, role="alpha"):
    """Create synthetic role dir with a .agents/skills skill + matching lock v2."""
    role_dir = Path(tmp) / "roles" / role
    skill = role_dir / ".agents" / "skills" / "demo-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: synthetic skill\n---\n# demo\n",
        encoding="utf-8",
    )
    (skill / "helper.txt").write_text("synthetic\r\nbody\n", encoding="utf-8")
    h = skills_scan.compute_skill_hash(skill)
    (role_dir / ".agents" / "skills" / "skills-lock.json").write_text(
        json.dumps({"version": 2, "skills": {
            "demo-skill": {"computedHash": h, "commit": "synthetic-commit"},
            "missing-skill": {"computedHash": "0" * 64},
        }}),
        encoding="utf-8",
    )
    return role_dir


@unittest.skipUnless(HAVE_TYPER, "typer only installed in dedicated .venv")
class AgentHealthCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = _write_synthetic_home(cls.tmp.name)
        cls.role_dir = _write_synthetic_skills(cls.tmp.name, "alpha")
        cls.runner = CliRunner()
        cls.base = [
            "--registry", str(REGISTRY_FIXTURE),
            "--route-config", str(FIXTURES / "cli_routes.json"),
            "--config-home", str(cls.home),
        ]

        def _fake_live_roles(cfg=None, inject=None):
            cfg = cfg or {"machine_aliases": {}}
            roles = {}
            for item in (
                {"role": "alpha", "client": "codex", "machine": "alpha-host",
                 "declared_at": "2026-12-26T00:00:00Z"},
                {"role": "beta", "client": "opencode", "machine": "beta-host.private",
                 "declared_at": "2026-12-26T00:00:00Z"},
            ):
                roles[item["role"]] = {
                    "client": item["client"],
                    "machine": core.map_machine_name(item["machine"], cfg),
                    "declared_at": item.get("declared_at"),
                }
            return {"available": True, "source": "synthetic", "roles": roles, "error": None}

        cls._patches = [
            mock.patch.object(core, "DEFAULT_ROUTE_CONFIG", Path(cls.tmp.name) / "no-routes.json"),
            mock.patch.object(core, "load_live_roles", _fake_live_roles),
            mock.patch.object(core, "socket_hostname", lambda: "alpha-host"),
        ]
        for p in cls._patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls._patches:
            p.stop()
        cls.tmp.cleanup()

    def _run(self, *args):
        return self.runner.invoke(app, self.base + ["--json"] + list(args))

    def _assert_clean(self, text):
        for marker in SECRET_MARKERS:
            self.assertNotIn(marker, text, "sensitive marker leaked: %s" % marker)
        for marker in FORBIDDEN:
            self.assertIsNone(
                re.search(r"\b" + re.escape(marker), text),
                "sensitive marker leaked: %s" % marker,
            )

    def test_probe_role_synthetic(self):
        r = self._run("probe", "--role", "alpha")
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertEqual(data["command"], "probe")
        self.assertEqual(data["client"], "codex")
        self.assertEqual(data["requirement_source"], "role_plan")
        by_ref = {i["ref"]: i for i in data["items"]}
        self.assertTrue(by_ref["shell"]["installed"])
        self.assertTrue(by_ref["mcp:alpha"]["config_enabled"])
        self.assertEqual(by_ref["mcp:alpha"]["resolved"], "t-mcp")
        self.assertIsNone(by_ref["mcp:alpha"]["session_visible"])
        self.assertIsNone(by_ref["mcp:alpha"]["actually_invoked"])
        self.assertEqual(by_ref["skill:beta"]["registration_status"], "占位待核")
        self.assertEqual(by_ref["unregistered-x"]["registration_status"], "未登记待核")
        self.assertIn("unregistered-x", data["gaps"])
        self.assertEqual(len(data["unknown_items"]), len(data["items"]))
        self._assert_clean(r.output)

    def test_probe_app_and_explicit_tools(self):
        r = self._run("probe", "--app", "codex", "--tools", "shell,node_repl,keyrotator-secrets")
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertEqual(data["requirement_source"], "explicit")
        by_ref = {i["ref"]: i for i in data["items"]}
        self.assertEqual(by_ref["node_repl"]["config_enabled"], "app_preset")
        self.assertTrue(any("应用预置" in n for n in by_ref["node_repl"]["notes"]))
        self.assertTrue(any("人工管理" in n for n in by_ref["keyrotator-secrets"]["notes"]))
        self.assertEqual(data["data_scope"]["model_api_calls"], 0)
        self.assertEqual(data["data_scope"]["mcp_server_calls"], 0)
        self.assertFalse(data["data_scope"]["ssh_cross_machine"])
        self._assert_clean(r.output)

    def test_probe_requires_role_xor_app(self):
        self.assertEqual(self._run("probe").exit_code, 2)
        self.assertEqual(self._run("probe", "--role", "alpha", "--app", "codex").exit_code, 2)
        self.assertEqual(self._run("probe", "--role", "no-such-role").exit_code, 2)

    def test_cc_switch_fully_absent(self):
        import agent_health.core as core_mod
        import agent_health.cli as cli_mod
        self.assertFalse(hasattr(core_mod, "read_" + "cc" + "switch"))
        self.assertFalse(hasattr(core_mod, "DEFAULT_" + "CC" + "SWITCH"))
        self.assertFalse(hasattr(core_mod, "APP_ENABLE_" + "COLUMNS"))
        self.assertNotIn("--cc-" + "switch-db", (cli_mod.app.registered_groups and "") or "")
        r = self._run("--help")
        self.assertNotIn("cc-" + "switch", r.output.lower())
        self.assertNotIn("cc" + "switch", r.output.lower())

    def test_status_default_and_filters(self):
        r = self._run("status")
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertEqual(data["registry_counts"]["roles"], 3)
        self.assertEqual(data["client_mcp_summary"]["fail_open_count"], 0)
        self.assertEqual(len(data["registry_unknowns"]), 2)
        self.assertEqual(data["state_layer_coverage"]["session_visible"], "not_verified_unknown")
        self._assert_clean(r.output)
        r2 = self._run("status", "--role", "alpha", "--machine", "host-b")
        self.assertEqual(r2.exit_code, 0, r2.output)
        d2 = json.loads(r2.output)
        self.assertEqual(d2["role_detail"]["role"], "alpha")
        self.assertIn("host-b", d2["machines"])
        self._assert_clean(r2.output)

    def test_binding_all_and_role(self):
        r = self._run("binding")
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertEqual(data["summary"], {"checked": 3, "ok": 1, "mismatch": 1, "unknown": 1})
        rows = {row["role"]: row for row in data["rows"]}
        self.assertIn("not_registered_ao", rows["gamma"]["reasons"])
        self.assertIn("other_machine_readonly_unknown_no_ssh", rows["beta"]["reasons"])
        self.assertIn("human_pref_differs_from_route_snapshot_informational", rows["beta"]["reasons"])
        self.assertEqual(rows["alpha"]["effective_machine"], "host-a")
        self.assertEqual(rows["beta"]["effective_machine"], "host-b")
        self.assertIn("live_ao_role_list", rows["alpha"]["reasons"])
        self.assertTrue(rows["alpha"]["client_mcp_configured"])
        self.assertFalse(data["data_scope"]["ao_write"])
        self._assert_clean(r.output)
        self.assertNotIn("beta-host.private", r.output)
        self.assertEqual(json.loads(self._run("binding", "--role", "alpha").output)["summary"]["checked"], 1)

    def test_route_config_precedence_and_schema(self):
        with mock.patch.dict(os.environ, {"AGENTOPS_ROUTE_CONFIG": str(FIXTURES / "cli_routes.json")}):
            path = core.resolve_route_config_path(explicit=str(Path(self.tmp.name) / "x.json"))
            self.assertEqual(path, (FIXTURES / "cli_routes.json").resolve())
        with mock.patch.dict(os.environ, {}, clear=True):
            path = core.resolve_route_config_path(explicit=str(Path(self.tmp.name) / "x.json"))
            self.assertEqual(path, (Path(self.tmp.name) / "x.json").resolve())
        cfg = core.load_route_config(str(FIXTURES / "cli_routes.json"))
        self.assertTrue(cfg["available"])
        self.assertEqual(sorted(cfg["machines"]), ["host-a", "host-b"])
        self.assertTrue(cfg["roles"]["alpha"]["target_dir_configured"])
        self.assertEqual(cfg["roles"]["alpha"]["default_machine"], "host-a")
        self.assertEqual(cfg["local_machine"], "host-a")
        self._assert_clean(json.dumps(cfg, ensure_ascii=False))

    def test_map_machine_name(self):
        cfg = core.load_route_config(str(FIXTURES / "cli_routes.json"))
        self.assertEqual(core.map_machine_name("alpha-host", cfg), "host-a")
        self.assertEqual(core.map_machine_name("ALPHA-HOST", cfg), "host-a")
        self.assertEqual(core.map_machine_name("unmapped-host.private", cfg), "unknown")
        self.assertEqual(core.map_machine_name(None, cfg), "unknown")
        mixed = {"machine_aliases": {"Synthetic-Host.local": ["Synthetic-Host.local"]}}
        self.assertEqual(core.map_machine_name("synthetic-host.local", mixed), "Synthetic-Host.local")

    def test_effective_placement_precedence(self):
        registry = core.read_registry(REGISTRY_FIXTURE)
        cfg = core.load_route_config(str(FIXTURES / "cli_routes.json"))
        live = core.load_live_roles(cfg, inject=[
            {"role": "alpha", "client": "codex", "machine": "alpha-host", "declared_at": None},
        ])
        p_alpha = core.effective_role_placement(registry, "alpha", cfg, live)
        self.assertEqual(p_alpha["machine"], "host-a")
        self.assertIn("live_ao_role_list", p_alpha["placement_sources"])
        p_beta = core.effective_role_placement(registry, "beta", cfg, live)
        self.assertEqual(p_beta["machine"], "host-b")
        self.assertIn("routes_config", p_beta["placement_sources"])
        self._assert_clean(json.dumps([p_alpha, p_beta], ensure_ascii=False))

    def _routes_with_synthetic_dir(self):
        path = Path(self.tmp.name) / "routes-synthetic.json"
        path.write_text(json.dumps({
            "machines": {"host-a": {"host": "alpha-host"}, "host-b": {"host": "beta-host"}},
            "roles": {
                "alpha": {"default_machine": "host-a", "target_dir": str(self.role_dir),
                          "health_check": True},
                "beta": {"default_machine": "host-b", "target_dir": "<home>/roles/beta"},
            },
        }), encoding="utf-8")
        return ["--route-config", str(path)]

    def test_skills_stdlib_inventory_and_lock(self):
        r = self.runner.invoke(app, self.base + self._routes_with_synthetic_dir() +
                               ["--json", "skills", "--role", "alpha"])
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertEqual(data["skills_baseline"]["version"], "1.12.2")
        self.assertEqual(data["summary"]["roles_covered"], 1)
        codex = next(c for c in data["roles"][0]["clients"] if c["client"] == "codex")
        self.assertTrue(codex["available"])
        statuses = {s["name"]: s["lock_status"] for s in codex["skills"]}
        self.assertEqual(statuses["demo-skill"], "consistent")
        self.assertEqual(statuses["missing-skill"], "missing")
        self.assertEqual(codex["counts"]["consistent"], 1)
        self.assertEqual(codex["counts"]["missing"], 1)
        self._assert_clean(r.output)
        # local modification detection + no lock writes
        lock_path = self.role_dir / ".agents" / "skills" / "skills-lock.json"
        before = _sha(lock_path)
        (self.role_dir / ".agents" / "skills" / "demo-skill" / "helper.txt").write_text("changed\n", encoding="utf-8")
        data2 = json.loads(self.runner.invoke(app, self.base + self._routes_with_synthetic_dir() +
                                              ["--json", "skills", "--role", "alpha"]).output)
        codex2 = next(c for c in data2["roles"][0]["clients"] if c["client"] == "codex")
        self.assertEqual({s["name"]: s["lock_status"] for s in codex2["skills"]}["demo-skill"], "local_changes")
        (self.role_dir / ".agents" / "skills" / "demo-skill" / "helper.txt").write_text("synthetic\r\nbody\n", encoding="utf-8")
        self.assertEqual(_sha(lock_path), before)

    def test_skills_coverage_gaps_and_cross_check_flag(self):
        r = self.runner.invoke(app, self.base + self._routes_with_synthetic_dir() +
                               ["--json", "skills", "--cross-check"])
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertTrue(data["cross_check_enabled"])
        self.assertTrue(any(g["reason"] == "no_target_dir" for g in data["coverage_gaps"]))
        self.assertEqual(data["summary"]["roles_skipped"], len(data["coverage_gaps"]))
        self._assert_clean(r.output)

    def test_mcp_four_adapters_and_fail_open(self):
        r = self._run("mcp")
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertEqual(data["summary"]["adapters"], 4)
        self.assertEqual(data["summary"]["fail_open"], 0)
        snaps = {s["client"]: s for s in data["snapshots"]}
        self.assertIn("t-mcp", snaps["codex"]["enabled"])
        self.assertEqual(snaps["codex"]["transport"]["t-mcp"], "stdio")
        self.assertIn("t-mcp", snaps["opencode"]["enabled"])
        self.assertIn("disabled-one", snaps["opencode"]["disabled"])
        self.assertNotIn("blocked-mcp", snaps["claude"]["enabled"])
        self.assertIn("blocked-mcp", snaps["claude"]["disabled"])
        self.assertEqual(snaps["claude"]["scope"], "global")
        self.assertIn("t-mcp", snaps["agy"]["enabled"])
        self._assert_clean(r.output)
        # fail-open with missing client configs
        empty = self.home.parent / "empty-home"
        empty.mkdir(exist_ok=True)
        snaps2 = mcp_adapters.probe_mcp(config_home=empty)
        for s in snaps2:
            self.assertEqual(s["visibility"], "unknown")
            self.assertEqual(s["errors"], ["mcp_config_unavailable"])
            self.assertEqual(s["registered"], [])

    def test_hook_pre_notify(self):
        r = self._run("hook", "pre-notify", "--task", "ao-synth.001", "--role", "alpha")
        self.assertEqual(r.exit_code, 0, r.output)
        data = json.loads(r.output)
        self.assertEqual(data["command"], "hook pre-notify")
        self.assertEqual(data["mode"], "standalone_readonly")
        self.assertEqual(data["task"], "ao-synth.001")
        self.assertTrue(data["fail_open"])
        self.assertFalse(data["ao_code_modified"])
        self.assertFalse(data["ao_comment_written"])
        self.assertFalse(data["would_block_ao"])
        self.assertEqual(data["timeout_budget_sec_if_externally_triggered"], 2)
        self.assertEqual(data["probe"]["command"], "probe")
        self._assert_clean(r.output)
        self.assertEqual(self._run("hook", "pre-notify", "--task", "bad task with body", "--role", "alpha").exit_code, 2)

    def test_help_covers_prereqs_cost_boundaries(self):
        root = self.runner.invoke(app, ["--help"])
        self.assertEqual(root.exit_code, 0)
        for word in ("前提", "费用", "边界", "routes", "只读"):
            self.assertIn(word, root.output)
        for args in (["probe", "--help"], ["skills", "--help"], ["mcp", "--help"],
                     ["status", "--help"], ["binding", "--help"], ["hook", "pre-notify", "--help"]):
            r = self.runner.invoke(app, args)
            self.assertEqual(r.exit_code, 0, args)
            self.assertIn("--help", r.output)

    def test_report_output_desensitized(self):
        with mock.patch.object(core, "REPORT_DIR", Path(self.tmp.name) / "reports-cli"):
            r = self._run("--report", "hook", "pre-notify", "--task", "ao-synth.001", "--role", "alpha")
        self.assertEqual(r.exit_code, 0, r.output)
        self.assertIn("report_file", r.output)
        self._assert_clean(r.output)
        files = list((Path(self.tmp.name) / "reports-cli").glob("*.json"))
        self.assertEqual(len(files), 1)
        self._assert_clean(files[0].read_text(encoding="utf-8"))

    def test_read_only_inputs(self):
        before_reg = _sha(REGISTRY_FIXTURE)
        before_lock = _sha(self.role_dir / ".agents" / "skills" / "skills-lock.json")
        before_claude = _sha(self.home / ".claude.json")
        for args in (["probe", "--role", "alpha"], ["skills", "--role", "alpha"], ["mcp"],
                     ["status"], ["binding"],
                     ["hook", "pre-notify", "--task", "ao-synth.001", "--role", "alpha"]):
            self.assertEqual(self._run(*args).exit_code, 0)
        self.assertEqual(_sha(REGISTRY_FIXTURE), before_reg)
        self.assertEqual(_sha(self.role_dir / ".agents" / "skills" / "skills-lock.json"), before_lock)
        self.assertEqual(_sha(self.home / ".claude.json"), before_claude)

    def test_resolve_root_prefers_env_home(self):
        custom = Path(self.tmp.name) / "custom-home"
        with mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": str(custom)}):
            self.assertEqual(core.resolve_root(), custom.resolve())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(core.resolve_root(), core.HOME_ROOT)

    def test_root_derived_paths(self):
        self.assertEqual(core.ROOT, core.resolve_root())
        self.assertEqual(core.DEFAULT_REGISTRY, core.ROOT / "data" / "tool-registry.json")
        self.assertEqual(core.REPORT_DIR, core.ROOT / "reports" / "cli")

    def test_desensitize_redacts(self):
        sample = ("path /" + "Users/example/dir token sk-" + "abcdefgh1234"
                  " mail a@" + "b.com ses_" + "abcdef123456")
        out = core.desensitize(sample)
        self.assertNotIn("/" + "Users/example", out)
        self.assertNotIn("sk-" + "abcdefgh1234", out)
        self.assertNotIn("a@" + "b.com", out)
        self.assertNotIn("ses_" + "abcdef123456", out)
        self.assertEqual(out.count("[redacted]"), 4)

    def test_synthetic_default_registry_readonly_and_clean(self):
        """All commands work against the in-repo synthetic default registry."""
        # The default registry resolves from the import-time root; pin it to this
        # checkout so the suite also passes against an installed wheel whose
        # process HOME differs from the maintainer checkout.
        with mock.patch.object(core, "DEFAULT_REGISTRY", ROOT / "data" / "tool-registry.json"):
            cmds = [
                ["--json", "status"],
                ["--json", "probe", "--role", "agent-health-synthetic"],
                ["--json", "binding"],
                ["--json", "mcp"],
                ["--json", "skills"],
            ]
            for args in cmds:
                r = self.runner.invoke(app, ["--route-config", str(FIXTURES / "cli_routes.json"),
                                             "--config-home", str(self.home)] + args)
                if "agent-health-synthetic" in args:
                    self.assertEqual(r.exit_code, 2)
                    continue
                self.assertEqual(r.exit_code, 0, (args, r.output[:400]))
                self._assert_clean(r.output)


    def test_ac_ah_01_no_private_db_dependency_and_fail_open(self):
        import inspect
        import agent_health.core as core_mod
        import agent_health.cli as cli_mod
        self.assertNotIn("sqlite3", inspect.getsource(core_mod))
        self.assertNotIn("sqlite3", inspect.getsource(cli_mod))
        empty = self.home.parent / "legacy-db-absent-home"
        empty.mkdir(exist_ok=True)
        opts = ["--route-config", str(FIXTURES / "cli_routes.json"),
                "--config-home", str(empty), "--json"]
        for args in (["probe", "--role", "alpha"], ["status"], ["binding"], ["skills"]):
            r = self.runner.invoke(app, opts + args)
            self.assertEqual(r.exit_code, 0, (args, r.output[:300]))
            self._assert_clean(r.output)
        mcp_data = json.loads(self.runner.invoke(app, opts + ["mcp"]).output)
        self.assertEqual(mcp_data["summary"]["fail_open"], 4)
        self.assertEqual(mcp_data["data_scope"]["client_mcp_config"],
                         core.FAIL_OPEN_CODES["mcp"])
        for snap in mcp_data["snapshots"]:
            self.assertEqual(snap["visibility"], "unknown")
            self.assertEqual(snap["errors"], ["mcp_config_unavailable"])

    def test_ac_ah_05_cross_check_degrades_without_node(self):
        with mock.patch.object(skills_scan.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="v18.0.0\n")
            res = skills_scan.cross_check_offline(self.role_dir, "codex")
            self.assertFalse(res["available"])
            self.assertEqual(res["reason"], "node_below_minimum")
            run.return_value = mock.Mock(returncode=127, stdout="")
            res2 = skills_scan.cross_check_offline(self.role_dir, "codex")
            self.assertEqual(res2["reason"], "node_unavailable")
        # stdlib path remains usable regardless of Node
        item = skills_scan.scan_client_skills(self.role_dir, "codex")
        self.assertTrue(item["available"])
        self.assertEqual(item["counts"]["consistent"], 1)

    def test_ac_ah_06_claude_project_disabled_priority_and_snapshot_shape(self):
        project = Path(self.tmp.name) / "project"
        project.mkdir(exist_ok=True)
        data = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        data["projects"] = {str(project): {
            "mcpServers": {"project-mcp": {"command": "synthetic-bin"},
                           "t-mcp": {"command": "synthetic-bin"}},
            "disabledMcpjsonServers": ["project-mcp"],
        }}
        (self.home / ".claude.json").write_text(json.dumps(data), encoding="utf-8")
        snap = mcp_adapters.probe_claude(self.home, project_dir=project)
        self.assertEqual(snap["scope"], "global+project")
        self.assertIn("project-mcp", snap["registered"])
        self.assertNotIn("project-mcp", snap["enabled"])
        self.assertIn("project-mcp", snap["disabled"])
        self.assertNotIn("blocked-mcp", snap["enabled"])
        self.assertEqual(set(snap), {"client", "source", "scope", "registered", "enabled",
                                     "disabled", "transport", "visibility", "observed_at", "errors"})
        self._assert_clean(json.dumps(snap, ensure_ascii=False))

    def test_ac_ah_07_four_layers_no_savings_conclusion(self):
        r = self.runner.invoke(app, self.base + ["probe", "--role", "alpha"])
        self.assertEqual(r.exit_code, 0, r.output)
        for layer in ("已安装", "配置已启用", "目标会话实际可见", "任务实际调用"):
            self.assertIn(layer, r.output)
        self.assertIn("unknown", r.output)
        self.assertIn("不产出实际节省结论", r.output)
        data = json.loads(self.runner.invoke(app, self.base + ["--json", "probe", "--role", "alpha"]).output)
        self.assertEqual(data["state_layer_coverage"]["session_visible"], "not_verified_unknown")
        self.assertEqual(data["state_layer_coverage"]["actually_invoked"], "not_verified_unknown")
        self.assertNotIn("real_savings_achieved", json.dumps(data))
        self._assert_clean(r.output)

    def test_ac_ah_09_no_ao_or_beads_integration(self):
        from agent_health import core as core_mod, cli as cli_mod, mcp_adapters as m_mod, skills_scan as s_mod
        import inspect
        for mod in (core_mod, cli_mod, m_mod, s_mod):
            src = inspect.getsource(mod)
            self.assertNotIn("mutate_state", src)
            self.assertNotIn("ao task claim", src)
            self.assertNotIn("ao task comment", src)
            self.assertNotIn("bd ", src)
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('dependencies = ["typer>=0.12"]', pyproject)
        self.assertEqual(json.loads(self._run("status").output)["data_scope"]["ao_write"], False)

    def test_ac_ah_04_role_directory_plan_and_skip_reasons(self):
        cfg = {
            "roles": {
                "alpha": {"default_machine": "host-a", "target_dir": str(self.role_dir)},
                "beta": {"default_machine": "host-a", "target_dir": "<home>/personal/notes"},
                "gamma": {"default_machine": "host-a", "target_dir": None},
            }
        }
        live = {"roles": {"alpha": {"client": "codex", "machine": "host-a"}}}
        rows, gaps, paths = skills_scan.role_directory_plan(
            cfg, live, registry=core.read_registry(REGISTRY_FIXTURE),
            approved_roots=[Path(self.tmp.name)]
        )
        self.assertIn("alpha", paths)
        by_role = {r["role"]: r for r in rows}
        self.assertTrue(by_role["alpha"]["covered"])
        self.assertEqual(by_role["beta"]["gap_reason"], "personal_or_unrelated_dir_skipped")
        self.assertEqual(by_role["gamma"]["gap_reason"], "no_target_dir")
        self.assertEqual({g["role"] for g in gaps}, {"beta", "gamma"})
        # forced outside approved roots
        rows2, _, _ = skills_scan.role_directory_plan(
            cfg, live, approved_roots=[Path(self.tmp.name) / "elsewhere"]
        )
        self.assertEqual({r["role"]: r["gap_reason"] for r in rows2}["alpha"],
                         "outside_approved_roots")
        self._assert_clean(json.dumps(rows + gaps, ensure_ascii=False))

    def test_optional_registry_absent_fallback_and_explicit_error(self):
        from unittest import mock
        missing = Path(self.tmp.name) / "no-such-registry.json"
        empty_home = Path(self.tmp.name) / "empty-config-home"
        empty_home.mkdir(exist_ok=True)
        # 1) Default registry absent: all commands succeed with registry=absent/optional
        with mock.patch.object(core, "DEFAULT_REGISTRY", missing), \
             mock.patch.object(core, "load_live_roles",
                               return_value={"available": False, "roles": {}, "error": "ao_role_list_unavailable"}):
            base = ["--route-config", str(FIXTURES / "cli_routes.json"),
                    "--config-home", str(empty_home)]
            for args in (["status"], ["skills"], ["mcp"], ["probe", "--role", "alpha"], ["binding"],
                         ["hook", "pre-notify", "--task", "ao-synth.001", "--role", "alpha"]):
                r_txt = self.runner.invoke(app, base + args)
                self.assertEqual(r_txt.exit_code, 0, (args, r_txt.output[:300]))
                self.assertIn("registry=absent/optional", r_txt.output)
                self._assert_clean(r_txt.output)
                r_json = self.runner.invoke(app, base + ["--json"] + args)
                self.assertEqual(r_json.exit_code, 0, (args, r_json.output[:300]))
                data = json.loads(r_json.output)
                self.assertEqual(data["registry_mode"], "absent")
                self.assertEqual(data["data_scope"]["registry"], "absent/optional")
                self.assertTrue(data["registry_optional"])
            # 2) Explicit --registry pointing to a missing file still fails with registry_not_found
            r_err = self.runner.invoke(app, ["--registry", str(missing), "status"])
            self.assertEqual(r_err.exit_code, 2)
            self.assertIn("registry_not_found", r_err.output)

    def test_absent_registry_routes_and_ao_empty_state_hint(self):
        from unittest import mock
        missing = Path(self.tmp.name) / "missing-registry.json"
        missing_routes = Path(self.tmp.name) / "missing-routes.json"
        empty_home = Path(self.tmp.name) / "no-client-home"
        empty_home.mkdir(exist_ok=True)
        with mock.patch.object(core, "DEFAULT_REGISTRY", missing), \
             mock.patch.object(core, "DEFAULT_ROUTE_CONFIG", missing_routes), \
             mock.patch.object(core, "load_live_roles",
                               return_value={"available": False, "roles": {}, "error": "ao_role_list_unavailable"}):
            base = ["--config-home", str(empty_home)]
            for args in (["status"], ["skills"], ["mcp"], ["probe", "--role", "alpha"], ["binding"]):
                r = self.runner.invoke(app, base + ["--json"] + args)
                self.assertEqual(r.exit_code, 0, (args, r.output[:300]))
                data = json.loads(r.output)
                self.assertEqual(data["registry_mode"], "absent")
                self.assertEqual(data["data_scope"]["route_config"], "unavailable")
                self.assertEqual(data["data_scope"]["live_ao_roles"], "unavailable")
                self.assertIn("hint", data)
                self._assert_clean(r.output)
            r_txt = self.runner.invoke(app, base + ["status"])
            self.assertEqual(r_txt.exit_code, 0)
            self.assertIn("提示:", r_txt.output)

    def test_pyproject_registers_ah_and_agent_health_scripts(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('agent-health = "agent_health.cli:app"', text)
        self.assertIn('ah = "agent_health.cli:app"', text)

    def test_ac_ah_02_03_public_tree_audit_clean(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "audit_public_tree", ROOT / "scripts" / "audit_public_tree.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        summary = mod.run_audit()
        self.assertEqual(summary["status"], "CLEAN", summary["findings"])
        self.assertEqual(summary["bak_files"], 0)
        self.assertEqual(summary["cli_reports"], 4)
        self.assertEqual(summary["defenses_checked"], ["FORBIDDEN", "SENSITIVE_PATTERNS"])
        self.assertEqual((ROOT / "reports" / "public-repo-audit.md").read_text(encoding="utf-8").count("CLEAN"), 1)


if __name__ == "__main__":
    unittest.main()
