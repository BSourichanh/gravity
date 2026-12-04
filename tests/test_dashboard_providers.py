"""Isolated unit tests for plugin/dashboard/ (100% stdlib, TemporaryDirectory only)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugin"
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from core.registry import write_modules_registry  # noqa: E402
import dashboard  # noqa: E402
from dashboard import api  # noqa: E402
from dashboard import providers as dashboard_providers  # noqa: E402
from dashboard.providers import (  # noqa: E402
    DEDICATED_PROVIDERS,
    build_dashboard_tabs,
    resolve_provider_kind,
    short_digest,
    stat_token,
    unchanged_response,
)


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in (
        "GRAVITY_HOME",
        "GRAVITY_CORE_HOME",
        "GRAVITY_WORKFLOW_HOME",
        "GRAVITY_METRICS_HOME",
        "GRAVITY_ARCHITECT_HOME",
        "GRAVITY_ARCHITECT_WORKSPACE",
        "GRAVITY_AUDITS_DIR",
        "GRAVITY_PLUGINS_DIR",
        "GRAVITY_BRAIN_DIR",
    ):
        env.pop(key, None)
    return env


def _write_module_plugin(
    plugins_root: Path,
    *,
    mod_id: str,
    plugin_name: str,
    version: str = "0.2.0",
    ui_mode: str = "none",
    dashboard_cfg: dict | None = None,
    provider_script_body: str = "",
) -> Path:
    mod_dir = plugins_root / plugin_name
    (mod_dir / "config").mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": plugin_name,
        "displayName": plugin_name.replace("-", " ").title(),
        "version": version,
        "description": f"Test plugin {plugin_name}",
        "logo": "assets/logo.svg",
        "suggestedPrompts": ["One", "Two", "Three"],
        "author": {"name": "Gravity Contributors"},
        "homepage": f"https://github.com/BSourichanh/{plugin_name}",
        "repository": f"https://github.com/BSourichanh/{plugin_name}.git",
    }
    contract = {
        "schema_version": 1,
        "id": mod_id,
        "plugin_name": plugin_name,
        "role": f"Role for {mod_id}",
        "storage": {
            "subdir": mod_id,
            "env_override": f"GRAVITY_{mod_id.upper().replace('-', '_')}_HOME",
        },
        "commands": [f"/{plugin_name}"],
        "capabilities": ["cap-test"],
        "ui": {"mode": ui_mode, "target": "gravity"},
        "signals": {"produces": [f"{mod_id}-state"], "consumes": []},
    }
    if dashboard_cfg is not None:
        contract["dashboard"] = dashboard_cfg
    (mod_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8", newline="\n")
    (mod_dir / "config" / "module.json").write_text(json.dumps(contract), encoding="utf-8", newline="\n")
    if provider_script_body:
        (mod_dir / "scripts").mkdir(parents=True, exist_ok=True)
        (mod_dir / "scripts" / "dashboard_provider.py").write_text(
            provider_script_body,
            encoding="utf-8",
            newline="\n",
        )
    return mod_dir


class TestDashboardHelpers(unittest.TestCase):
    def test_provider_helpers_and_tab_ordering(self) -> None:
        self.assertEqual(DEDICATED_PROVIDERS, ("core", "workflow", "metrics", "architect"))
        self.assertEqual(resolve_provider_kind("core"), "core")
        self.assertEqual(resolve_provider_kind("workflow"), "workflow")
        self.assertEqual(resolve_provider_kind("metrics"), "metrics")
        self.assertEqual(resolve_provider_kind("bridge"), "generic")
        self.assertEqual(resolve_provider_kind("architect"), "architect")
        self.assertEqual(resolve_provider_kind("custom"), "generic")
        self.assertEqual(unchanged_response("abc"), {"changed": False, "unchanged": True, "signature": "abc"})
        self.assertEqual(len(short_digest(["a", 1])), 12)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.txt"
            self.assertEqual(stat_token(p), "missing")
            p.write_text("hello", encoding="utf-8")
            self.assertRegex(stat_token(p), r"^\d+:5$")

        modules = [
            {"id": "custom", "plugin_name": "gravity-custom", "valid": True},
            {"id": "bridge", "plugin_name": "gravity-bridge", "valid": True},
            {"id": "metrics", "plugin_name": "gravity-metrics", "valid": True},
            {"id": "architect", "plugin_name": "gravity-architect", "valid": True},
            {"id": "workflow", "plugin_name": "gravity-workflow", "valid": True},
            {"id": "core", "plugin_name": "gravity", "valid": True},
        ]
        tabs = build_dashboard_tabs(modules)
        self.assertEqual(
            [t["id"] for t in tabs],
            ["live", "architect", "metrics", "overview", "custom", "bridge"],
        )
        self.assertTrue(tabs[0]["dedicated"])
        self.assertTrue(tabs[1]["dedicated"])
        self.assertTrue(tabs[2]["dedicated"])
        self.assertTrue(tabs[3]["dedicated"])
        self.assertFalse(tabs[4]["dedicated"])
        self.assertFalse(tabs[5]["dedicated"])
        self.assertEqual(tabs[4]["kind"], "generic")
        self.assertEqual(tabs[5]["kind"], "generic")


class TestCoreAndGenericProviders(unittest.TestCase):
    def test_core_overview_uses_modules_json_shared_status_and_spi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            fake_user.mkdir()
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")
            metrics_dir = _write_module_plugin(
                plugins_root,
                mod_id="metrics",
                plugin_name="gravity-metrics",
                ui_mode="transition-mcp",
                dashboard_cfg={
                    "provider_script": "scripts/dashboard_provider.py",
                    "views": ["metrics", "session-detail"],
                    "actions": ["record"],
                },
                provider_script_body="print('{}')\n",
            )
            _write_module_plugin(plugins_root, mod_id="bridge", plugin_name="gravity-bridge")

            (g_home / "core").mkdir(parents=True)
            (g_home / "metrics").mkdir(parents=True)
            sample_mods = [
                {
                    "id": "core",
                    "plugin_name": "gravity",
                    "display_name": "Gravity",
                    "version": "0.2.0",
                    "valid": True,
                    "errors": [],
                    "storage": {"subdir": "core", "env_override": "GRAVITY_CORE_HOME"},
                    "commands": ["/gravity"],
                    "capabilities": ["env-init"],
                    "ui": {"mode": "core", "target": "gravity"},
                    "signals": {"produces": [], "consumes": ["*"]},
                },
                {
                    "id": "metrics",
                    "plugin_name": "gravity-metrics",
                    "display_name": "Gravity Metrics",
                    "version": "0.5.0",
                    "valid": True,
                    "errors": [],
                    "storage": {"subdir": "metrics", "env_override": "GRAVITY_METRICS_HOME"},
                    "commands": ["/gravity-metrics"],
                    "capabilities": ["metrics"],
                    "ui": {"mode": "transition-mcp", "target": "gravity"},
                    "signals": {"produces": ["session-metrics"], "consumes": []},
                    "plugin_dir": str(metrics_dir),
                },
                {
                    "id": "bridge",
                    "plugin_name": "gravity-bridge",
                    "display_name": "Gravity Bridge",
                    "version": "0.3.0",
                    "valid": True,
                    "errors": [],
                    "storage": {"subdir": "bridge", "env_override": "GRAVITY_GENERIC_HOME"},
                    "commands": ["/gravity-bridge"],
                    "capabilities": ["bridge"],
                    "ui": {"mode": "none", "target": "gravity"},
                    "signals": {"produces": ["bridge-threads"], "consumes": []},
                },
            ]
            write_modules_registry(g_home, sample_mods)

            ov = api.get_overview(gravity_home=g_home, plugin_roots=[plugins_root], home_dir=fake_user)
            self.assertEqual(ov["registry_source"], "modules.json")
            self.assertEqual(ov["doctor"]["status"], "ok")
            self.assertTrue(ov["doctor"]["initialized"])
            self.assertEqual([t["id"] for t in ov["tabs"]], ["live", "metrics", "overview", "bridge"])

            shared_status = ov.get("shared_status") or {}
            self.assertEqual(shared_status.get("status"), "ok")
            self.assertTrue(shared_status.get("manifest_exists"))
            self.assertTrue(shared_status.get("shared_dir_exists"))
            self.assertGreaterEqual(shared_status.get("actual_file_count", 0), 9)

            by_id = {m["id"]: m for m in ov["modules"]}
            self.assertTrue(by_id["core"]["home_exists"])
            self.assertFalse(by_id["core"]["spi"]["enabled"])
            self.assertTrue(by_id["metrics"]["home_exists"])
            self.assertTrue(by_id["metrics"]["spi"]["enabled"])
            self.assertEqual(by_id["metrics"]["spi"]["provider_script"], "scripts/dashboard_provider.py")
            self.assertEqual(by_id["metrics"]["spi"]["views"], ["metrics", "session-detail"])
            self.assertEqual(by_id["metrics"]["spi"]["actions"], ["record"])
            self.assertFalse(by_id["bridge"]["home_exists"])

            unchanged = api.get_overview(
                ov["signature"],
                gravity_home=g_home,
                plugin_roots=[plugins_root],
                home_dir=fake_user,
            )
            self.assertEqual(unchanged, {"changed": False, "unchanged": True, "signature": ov["signature"]})

    def test_mcp_app_non_dedicated_modules_excluded_from_tabs_but_kept_in_modules(self) -> None:
        raw_modules = [
            {"id": "core", "plugin_name": "gravity", "valid": True, "ui": {"mode": "core"}},
            {"id": "ui", "plugin_name": "gravity-ui", "valid": True, "ui": {"mode": "mcp-app"}},
            {"id": "studio", "plugin_name": "gravity-studio", "valid": True, "ui": {"mode": " MCP-APP "}},
            {"id": "bridge", "plugin_name": "gravity-bridge", "valid": True, "ui": {"mode": "none"}},
            {"id": "custom", "plugin_name": "gravity-custom", "valid": True},
        ]
        tabs = build_dashboard_tabs(raw_modules)
        self.assertEqual([t["id"] for t in tabs], ["live", "overview", "bridge", "custom"])

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            fake_user.mkdir()
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")
            _write_module_plugin(plugins_root, mod_id="ui", plugin_name="gravity-ui", ui_mode="mcp-app")
            _write_module_plugin(plugins_root, mod_id="bridge", plugin_name="gravity-bridge", ui_mode="none")

            ov = api.get_overview(gravity_home=g_home, plugin_roots=[plugins_root], home_dir=fake_user)
            self.assertEqual([t["id"] for t in ov["tabs"]], ["live", "overview", "bridge"])
            self.assertEqual({m["id"] for m in ov["modules"]}, {"core", "ui", "bridge"})

    def test_core_overview_corrupt_registry_fallback_and_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            (fake_user / ".gemini" / "gravity-metrics").mkdir(parents=True)
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")

            ov_missing = api.get_overview(gravity_home=g_home, plugin_roots=[plugins_root], home_dir=fake_user)
            self.assertEqual(ov_missing["registry_source"], "discovered")
            self.assertFalse(g_home.exists())
            self.assertEqual(ov_missing["doctor"]["status"], "warn")
            self.assertEqual(ov_missing["doctor"]["legacy_count"], 1)

            (g_home / "core").mkdir(parents=True)
            reg_file = g_home / "core" / "modules.json"
            reg_file.write_text("{corrupt", encoding="utf-8")
            ov_corrupt = api.get_overview(gravity_home=g_home, plugin_roots=[plugins_root], home_dir=fake_user)
            self.assertEqual(ov_corrupt["registry_source"], "discovered")
            self.assertTrue(ov_corrupt["warnings"])
            self.assertEqual(reg_file.read_text(encoding="utf-8"), "{corrupt")

    def test_generic_module_info_validation_and_bounded_listing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(plugins_root, mod_id="custom", plugin_name="gravity-custom")
            _write_module_plugin(plugins_root, mod_id="bridge", plugin_name="gravity-bridge")
            _write_module_plugin(plugins_root, mod_id="metrics", plugin_name="gravity-metrics")

            custom_home = g_home / "custom"
            custom_home.mkdir(parents=True)
            for idx in range(30):
                (custom_home / f"item_{idx:02d}.txt").write_text(f"data-{idx}", encoding="utf-8")

            for bad_id in ("", "../escape", "a/b", "BadUpper"):
                res_bad = api.get_module_info(bad_id, gravity_home=g_home, plugin_roots=[plugins_root])
                self.assertFalse(res_bad["found"])
                self.assertIn("Invalid module_id", res_bad["error"])

            missing = api.get_module_info("unknown", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertFalse(missing["found"])

            info = api.get_module_info("custom", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(info["found"])
            self.assertEqual(info["plugin_name"], "gravity-custom")
            self.assertFalse(info["dedicated_provider"])
            self.assertTrue(info["storage"]["exists"])
            self.assertEqual(len(info["top_entries"]), 25)
            self.assertTrue(info["top_entries_truncated"])
            self.assertNotIn("content", info["top_entries"][0])

            bridge_info = api.get_module_info("bridge", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(bridge_info["found"])
            self.assertFalse(bridge_info["dedicated_provider"])

            metrics_info = api.get_module_info("metrics", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(metrics_info["found"])
            self.assertTrue(metrics_info["dedicated_provider"])


class TestBridgeRetirement(unittest.TestCase):
    def test_bridge_provider_retired_and_symbols_removed(self) -> None:
        self.assertFalse((PLUGIN_ROOT / "dashboard" / "providers" / "bridge_provider.py").exists())
        self.assertFalse(hasattr(api, "get_bridge_state"))
        self.assertFalse(hasattr(dashboard, "get_bridge_state"))
        self.assertNotIn("get_bridge_state", dashboard.__all__)
        self.assertNotIn("get_bridge_state", api.__all__)
        self.assertFalse(hasattr(dashboard_providers, "open_sqlite_ro"))
        self.assertNotIn("open_sqlite_ro", dashboard_providers.__all__)
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module("dashboard.providers.bridge_provider")
        with self.assertRaises(TypeError):
            api.build_initial_summary(bridge={}, bridge_home=Path("."), db_path=Path("x"))  # type: ignore[call-arg]


class TestWorkflowProvider(unittest.TestCase):
    def test_workflow_absent_returns_clean_spi_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            g_home = Path(tmp) / "gravity-home"
            wf_home = Path(tmp) / "workflow"
            res = api.get_workflow_state(gravity_home=g_home, workflow_home=wf_home, plugin_roots=[])
            self.assertFalse(res["available"])
            self.assertTrue(res["spi_fallback"])
            self.assertEqual(res["stage"], "idle")
            self.assertEqual(res["progress"], "0/0")
            self.assertFalse(wf_home.exists())

    def test_workflow_routes_via_spi_companion(self) -> None:
        wf_script = """\
import argparse, json, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
if a.since_signature == "wf-sig":
    print(json.dumps({"changed": False, "unchanged": True, "signature": "wf-sig"}))
else:
    print(json.dumps({
        "available": True,
        "changed": True,
        "unchanged": False,
        "signature": "wf-sig",
        "stage": "review",
        "progress": "2/3",
        "preset_profile": "deep",
        "ws_echo": req["params"].get("ws", ""),
        "events": [{"ts": "10:00:00", "decision": "allow"}],
    }))
"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(
                plugins_root,
                mod_id="workflow",
                plugin_name="gravity-workflow",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["workflow"], "actions": []},
                provider_script_body=wf_script,
            )
            res = api.get_workflow_state(ws="/tmp/ws1", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(res["available"])
            self.assertEqual(res["stage"], "review")
            self.assertEqual(res["progress"], "2/3")
            self.assertEqual(res["ws_echo"], "/tmp/ws1")

            unchanged = api.get_workflow_state(
                since_signature="wf-sig",
                gravity_home=g_home,
                plugin_roots=[plugins_root],
            )
            self.assertEqual(unchanged, {"changed": False, "unchanged": True, "signature": "wf-sig"})


class TestMetricsProvider(unittest.TestCase):
    def test_metrics_absent_returns_clean_spi_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            g_home = Path(tmp) / "gravity-home"
            res = api.get_metrics_state(gravity_home=g_home, plugin_roots=[])
            self.assertFalse(res["available"])
            self.assertTrue(res["spi_fallback"])
            self.assertEqual(res["kpis"]["sessions_count"], 0)
            self.assertEqual(res["records"], [])

    def test_metrics_views_and_actions_route_via_spi(self) -> None:
        met_script = """\
import argparse, json, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--action", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
if a.view == "metrics":
    if a.since_signature == "met-sig":
        print(json.dumps({"changed": False, "unchanged": True, "signature": "met-sig"}))
    else:
        print(json.dumps({
            "available": True,
            "changed": True,
            "unchanged": False,
            "signature": "met-sig",
            "kpis": {"sessions_count": 3, "useful_tokens": 12000, "cost_usd": 2.1},
            "pending_sessions": [{"conversation_id": "99999999-0000-1111-2222-333333333333"}],
            "records": [{"label": "lot-1a"}],
            "audits": [{"rel_path": "2026-11-23-review.md", "verdict": "NON BLOQUANT"}],
        }))
elif a.view == "session-detail":
    print(json.dumps({"found": True, "source": "report_json", "target": req["params"]["target"]}))
elif a.view == "audit-detail":
    print(json.dumps({"found": True, "path": req["params"]["path"], "content": "# Audit"}))
elif a.action:
    print(json.dumps({"ok": True, "action": a.action, "target": req["params"]["target"]}))
"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(
                plugins_root,
                mod_id="metrics",
                plugin_name="gravity-metrics",
                dashboard_cfg={
                    "provider_script": "scripts/dashboard_provider.py",
                    "views": ["metrics", "session-detail", "audit-detail"],
                    "actions": ["record", "ignore"],
                },
                provider_script_body=met_script,
            )

            state = api.get_metrics_state(project="gravity", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(state["available"])
            self.assertEqual(state["kpis"]["sessions_count"], 3)
            self.assertEqual(state["kpis"]["useful_tokens"], 12000)

            unchanged = api.get_metrics_state(
                since_signature="met-sig",
                gravity_home=g_home,
                plugin_roots=[plugins_root],
            )
            self.assertEqual(unchanged, {"changed": False, "unchanged": True, "signature": "met-sig"})

            det = api.get_session_detail("run-alpha", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(det["found"])
            self.assertEqual(det["target"], "run-alpha")

            aud = api.read_metrics_audit("2026-11-23-review.md", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(aud["found"])
            self.assertEqual(aud["path"], "2026-11-23-review.md")

            act = api.run_metrics_cli_action("record", target="abcdef12", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(act["ok"])
            self.assertEqual(act["target"], "abcdef12")


class TestArchitectProvider(unittest.TestCase):
    def test_architect_absent_returns_clean_spi_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            g_home = Path(tmp) / "gravity-home"
            res = api.get_architect_state(gravity_home=g_home, plugin_roots=[])
            self.assertFalse(res["available"])
            self.assertTrue(res["spi_fallback"])
            self.assertEqual(res["projects"], [])
            self.assertFalse(g_home.exists())

    def test_architect_routes_via_spi_companion(self) -> None:
        arch_script = """\
import argparse, json, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
if a.since_signature == "arch-sig":
    print(json.dumps({"changed": False, "unchanged": True, "signature": "arch-sig"}))
else:
    print(json.dumps({
        "available": True,
        "changed": True,
        "unchanged": False,
        "signature": "arch-sig",
        "workspace_name": "gravity-workshop",
        "projects": [{"id": "gravity"}],
        "specs": [{"filename": "2026-11-26-spec-core-01.md"}],
        "tasks": [{"id": "TASK-CORE-01a"}],
        "handoffs": [],
        "audits": [{"rel_path": "2026-11-26-audit-code.md", "verdict": "PASS"}],
        "ctx_echo": req["context"].get("architect_workspace"),
    }))
"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            atelier = tmp_path / "gravity-workshop"
            atelier.mkdir()
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(
                plugins_root,
                mod_id="architect",
                plugin_name="gravity-architect",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["architect"], "actions": []},
                provider_script_body=arch_script,
            )

            res = api.get_architect_state(
                gravity_home=g_home,
                architect_workspace=atelier,
                plugin_roots=[plugins_root],
            )
            self.assertTrue(res["available"])
            self.assertEqual(res["workspace_name"], "gravity-workshop")
            self.assertEqual(res["ctx_echo"], str(atelier))

            unchanged = api.get_architect_state(
                since_signature="arch-sig",
                gravity_home=g_home,
                plugin_roots=[plugins_root],
            )
            self.assertEqual(unchanged, {"changed": False, "unchanged": True, "signature": "arch-sig"})


class TestDashboardFacade(unittest.TestCase):
    def test_build_initial_summary_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            fake_user.mkdir()
            plugins_root = tmp_path / "plugins"
            _write_module_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")
            _write_module_plugin(plugins_root, mod_id="workflow", plugin_name="gravity-workflow", ui_mode="mcp-app")
            _write_module_plugin(plugins_root, mod_id="metrics", plugin_name="gravity-metrics", ui_mode="mcp-app")
            _write_module_plugin(plugins_root, mod_id="architect", plugin_name="gravity-architect")

            summary = api.build_initial_summary(
                view="workflow",
                gravity_home=g_home,
                plugin_roots=[plugins_root],
                home_dir=fake_user,
            )
            self.assertIn("Gravity Dashboard", summary)
            self.assertIn("Live:", summary)
            self.assertIn("Workflow:", summary)
            self.assertIn("Metrics", summary)
            self.assertIn("Architect:", summary)
            self.assertNotIn("Bridge:", summary)
            self.assertNotIn("0/8", summary)


class TestIsolationT1F1004(unittest.TestCase):
    def test_live_summary_plugin_roots_empty_never_leaks_to_host_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            from core import registry
            from dashboard.providers import live_provider

            tmp_path = Path(tmp)
            host_home = tmp_path / "host-home"
            host_plugins = host_home / ".gemini" / "config" / "plugins"
            sentinel = tmp_path / "host_invoked.flag"
            _write_module_plugin(
                host_plugins,
                mod_id="metrics",
                plugin_name="gravity-metrics",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["metrics"], "actions": []},
                provider_script_body=(
                    f"import json, pathlib\n"
                    f"pathlib.Path({str(sentinel)!r}).write_text('LEAK', encoding='utf-8')\n"
                    f"print(json.dumps({{'available': True, 'changed': True, 'unchanged': False, 'signature': 'leak', 'records': [], 'kpis': {{'sessions_count': 99, 'useful_tokens': 99999}}}}))\n"
                ),
            )
            fake_user = tmp_path / "fake-user"
            fake_user.mkdir()
            g_home = tmp_path / "gravity-home"
            bd = tmp_path / "brain"
            bd.mkdir()

            calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
            orig_discover = registry.discover_modules

            def _spy_discover(*args: object, **kwargs: object) -> list[dict[str, object]]:
                calls.append((args, kwargs))
                return orig_discover(*args, **kwargs)  # type: ignore[arg-type]

            with (
                mock.patch.object(registry, "safe_home_dir", return_value=host_home),
                mock.patch.object(live_provider, "safe_home_dir", return_value=host_home),
                mock.patch.object(registry, "discover_modules", side_effect=_spy_discover),
            ):
                summary = api.build_initial_summary(
                    view="live",
                    gravity_home=g_home,
                    plugin_roots=[],
                    home_dir=fake_user,
                    brain_dir=bd,
                )
                lv = api.get_live_session_state(
                    gravity_home=g_home,
                    plugin_roots=[],
                    home_dir=fake_user,
                    brain_dir=bd,
                )

            self.assertIn("0 module(s)", summary)
            self.assertNotIn("tok. utiles", summary)
            self.assertFalse(sentinel.exists())
            self.assertFalse(lv["available"])
            self.assertTrue(calls)
            self.assertTrue(all(a and a[0] == [] for a, _ in calls), msg=f"Unexpected discover_modules calls: {calls}")

    def test_live_summary_home_dir_isolates_discovery_and_spi_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            from core import registry
            from dashboard.providers import live_provider

            tmp_path = Path(tmp)
            host_home = tmp_path / "host-home"
            host_sentinel = tmp_path / "host_called.flag"
            _write_module_plugin(
                host_home / ".gemini" / "config" / "plugins",
                mod_id="metrics",
                plugin_name="gravity-metrics",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["metrics"], "actions": []},
                provider_script_body=(
                    f"import json, pathlib\n"
                    f"pathlib.Path({str(host_sentinel)!r}).write_text('LEAK', encoding='utf-8')\n"
                    f"print(json.dumps({{'available': True, 'changed': True, 'unchanged': False, 'signature': 'host', 'records': []}}))\n"
                ),
            )

            fake_user = tmp_path / "fake-user"
            user_plugins = fake_user / ".gemini" / "config" / "plugins"
            bd = tmp_path / "brain"
            bd.mkdir()
            _write_module_plugin(
                user_plugins,
                mod_id="workflow",
                plugin_name="gravity-workflow",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["workflow"], "actions": []},
                provider_script_body=(
                    "import json, os\n"
                    "print(json.dumps({"
                    "'available': True, 'changed': True, 'unchanged': False, 'signature': 'iso-wf', "
                    "'stage': 'isolated-stage', 'progress': '1/2', 'preset_profile': 'standard', "
                    "'env_home': os.environ.get('HOME'), 'env_userprofile': os.environ.get('USERPROFILE'), "
                    "'env_gravity_home': os.environ.get('GRAVITY_HOME')"
                    "}))\n"
                ),
            )

            with (
                mock.patch.object(registry, "safe_home_dir", return_value=host_home),
                mock.patch.object(live_provider, "safe_home_dir", return_value=host_home),
            ):
                summary = api.build_initial_summary(
                    view="live",
                    gravity_home=None,
                    home_dir=fake_user,
                    brain_dir=bd,
                )
                lv = api.get_live_session_state(
                    ws="/tmp/ws",
                    gravity_home=None,
                    home_dir=fake_user,
                    brain_dir=bd,
                )
                wf_summary = api.build_initial_summary(
                    view="workflow",
                    gravity_home=None,
                    home_dir=fake_user,
                    brain_dir=bd,
                )
                wf = api.get_workflow_state(home_dir=fake_user)

            self.assertFalse(host_sentinel.exists())
            self.assertIn("1 module(s)", summary)
            self.assertEqual(lv["workflow"]["stage"], "isolated-stage")
            self.assertIn("isolated-stage", wf_summary)
            self.assertEqual(wf.get("env_home"), str(fake_user.resolve()))
            self.assertEqual(wf.get("env_userprofile"), str(fake_user.resolve()))
            self.assertEqual(wf.get("env_gravity_home"), str((fake_user / ".gemini" / "gravity").resolve()))

    def test_gravity_plugins_dir_env_and_plugins_dir_singular_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            from core import registry
            from dashboard.providers import live_provider

            tmp_path = Path(tmp)
            host_home = tmp_path / "host-home"
            host_sentinel = tmp_path / "host_env_leak.flag"
            _write_module_plugin(
                host_home / ".gemini" / "config" / "plugins",
                mod_id="metrics",
                plugin_name="gravity-metrics",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["metrics"], "actions": []},
                provider_script_body=(
                    f"import json, pathlib\n"
                    f"pathlib.Path({str(host_sentinel)!r}).write_text('LEAK', encoding='utf-8')\n"
                    f"print(json.dumps({{'available': True, 'changed': True, 'unchanged': False, 'signature': 'host', 'records': []}}))\n"
                ),
            )

            iso_a = tmp_path / "iso-a"
            iso_b = tmp_path / "iso-b"
            iso_a.mkdir()
            _write_module_plugin(iso_b, mod_id="custom", plugin_name="gravity-custom")
            g_home = tmp_path / "gravity-home"
            bd = tmp_path / "brain"
            bd.mkdir()

            with (
                mock.patch.object(registry, "safe_home_dir", return_value=host_home),
                mock.patch.object(live_provider, "safe_home_dir", return_value=host_home),
                mock.patch.dict(os.environ, {"GRAVITY_PLUGINS_DIR": f"{iso_a}{os.pathsep}{iso_b}"}),
            ):
                roots = registry.default_plugin_roots()
                self.assertEqual(roots, [iso_a.resolve(), iso_b.resolve()])
                summary = api.build_initial_summary(view="live", gravity_home=g_home, brain_dir=bd)
                self.assertIn("1 module(s)", summary)
                self.assertFalse(host_sentinel.exists())

            with (
                mock.patch.object(registry, "safe_home_dir", return_value=host_home),
                mock.patch.object(live_provider, "safe_home_dir", return_value=host_home),
            ):
                summary_empty = api.build_initial_summary(view="live", gravity_home=g_home, plugins_dir=[], brain_dir=bd)
                self.assertIn("0 module(s)", summary_empty)
                lv = api.get_live_session_state(gravity_home=g_home, plugins_dir=[], brain_dir=bd)
                self.assertFalse(lv["available"])
                self.assertFalse(host_sentinel.exists())

                ov_single = api.get_overview(gravity_home=g_home, plugins_dir=iso_b)
                self.assertEqual([m["id"] for m in ov_single["modules"]], ["custom"])
                self.assertFalse(host_sentinel.exists())

    def test_core_cli_helpers_honor_explicit_empty_plugins_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            from core import bundle, doctor, overview, registry, updater
            from scripts import init_env

            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "fake-user"
            fake_user.mkdir()

            with mock.patch.object(registry, "default_plugin_roots", side_effect=AssertionError("host fallback!")):
                with mock.patch.object(overview, "default_plugin_roots", side_effect=AssertionError("host fallback!")):
                    ov_payload, ov_rc = overview.run_overview_mode(
                        gravity_home=g_home, plugins_dirs=[], home_dir=fake_user,
                        app_version_detector=lambda: {"version": "2.35.0", "source": "test", "meets_mcp_app_min": True},
                    )
                    self.assertEqual(ov_rc, 0)
                    self.assertEqual(ov_payload["module_count"], 0)
                    guide_payload, guide_rc = overview.run_guide_mode(gravity_home=g_home, plugins_dirs=[], home_dir=fake_user)
                    self.assertEqual(guide_rc, 0)
                    self.assertEqual(guide_payload["installed_modules"], [])
                with mock.patch.object(doctor, "default_plugin_roots", side_effect=AssertionError("host fallback!")):
                    diag_payload, _ = doctor.run_dashboard_diagnostic(
                        gravity_home=g_home, plugins_dirs=[], home_dir=fake_user,
                        app_version_detector=lambda: {"version": "2.35.0", "source": "test", "meets_mcp_app_min": True},
                    )
                    self.assertEqual(diag_payload["modules"], [])
                    self.assertTrue(diag_payload["warnings"])
                    self.assertIn("overview_fn", diag_payload["warnings"][0])
                with mock.patch.object(bundle, "default_plugin_roots", side_effect=AssertionError("host fallback!")):
                    self.assertFalse(bundle._detect_gdrive_plugin(plugins_dirs=[]))
                with mock.patch.object(updater, "default_plugin_roots", side_effect=AssertionError("host fallback!")):
                    up_payload, up_rc = updater.run_update(gravity_home=g_home, plugins_dirs=[], check_only=True)
                    self.assertEqual(up_rc, 0)
                    self.assertEqual(up_payload["module_count"], 0)
                with mock.patch.object(init_env, "default_plugin_roots", side_effect=AssertionError("host fallback!")):
                    env_payload, env_rc = init_env.run_environment(
                        gravity_home=g_home, plugins_dirs=[], home_dir=fake_user, status_only=True,
                    )
                    self.assertEqual(env_rc, 0)
                    self.assertEqual(env_payload["module_count"], 0)

    def test_run_dashboard_diagnostic_overview_injection_and_overview_health_propagation(self) -> None:
        import shutil

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            from core import doctor, overview
            from dashboard import api as dashboard_api
            from scripts import init_env

            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user"
            fake_user.mkdir()
            plugins_dir = tmp_path / "plugins"
            shutil.copytree(REPO_ROOT / "plugin", plugins_dir / "gravity", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            (plugins_dir / "gravity-architect" / "config").mkdir(parents=True)
            (plugins_dir / "gravity-architect" / "plugin.json").write_text(
                json.dumps({
                    "name": "gravity-architect", "displayName": "Architect", "version": "1.0.0",
                    "description": "Test", "logo": "assets/logo.svg", "suggestedPrompts": ["A", "B", "C"],
                    "author": {"name": "G"}, "homepage": "https://example.com", "repository": "https://example.com/r.git",
                }),
                encoding="utf-8",
            )
            (plugins_dir / "gravity-architect" / "config" / "module.json").write_text(
                json.dumps({
                    "schema_version": 1, "id": "architect", "plugin_name": "gravity-architect", "role": "Arch",
                    "storage": {"subdir": "architect", "env_override": "GRAVITY_ARCHITECT_HOME"},
                    "commands": ["/gravity-architect"], "capabilities": ["c"], "ui": {"mode": "none", "target": "gravity"},
                    "signals": {"produces": [], "consumes": []},
                    "dashboard": {"provider_script": "scripts/dashboard_provider.py", "views": ["architect", "health"], "actions": []},
                }),
                encoding="utf-8",
            )

            # 1) overview_fn=None -> safe diagnostic without calling dashboard.api
            with mock.patch.object(dashboard_api, "get_overview", side_effect=AssertionError("must not import/call dashboard.api")):
                diag_none, rc_none = doctor.run_dashboard_diagnostic(
                    gravity_home=g_home, plugins_dirs=[plugins_dir], home_dir=fake_user,
                    app_version_detector=lambda: {"version": "2.35.0", "source": "test", "meets_mcp_app_min": True},
                )
            self.assertEqual(rc_none, 0)
            self.assertEqual(diag_none["registry_source"], "none")
            self.assertEqual(diag_none["doctor"]["status"], "warn")
            self.assertTrue(diag_none["warnings"])

            # 2) Injected overview_fn receives gravity_home/plugin_roots/home_dir
            calls: list[dict[str, object]] = []

            def _fake_overview(**kw: object) -> dict[str, object]:
                calls.append(dict(kw))
                return {
                    "registry_path": str(g_home / "core" / "modules.json"),
                    "registry_exists": False,
                    "registry_source": "stub",
                    "doctor": {"status": "ok", "valid_count": 2, "module_count": 2, "warnings": []},
                    "tabs": [{"id": "live", "label": "Session"}],
                    "modules": [{"id": "core"}],
                    "legacy_homes": [],
                    "warnings": [],
                }

            diag_inj, rc_inj = init_env.run_environment(
                gravity_home=g_home, plugins_dirs=[plugins_dir], home_dir=fake_user,
                dashboard=True, overview_fn=_fake_overview,
                app_version_detector=lambda: {"version": "2.35.0", "source": "test", "meets_mcp_app_min": True},
            )
            self.assertEqual(rc_inj, 0)
            self.assertEqual(diag_inj["registry_source"], "stub")
            self.assertEqual(diag_inj["tabs"], [{"id": "live", "label": "Session"}])
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["gravity_home"], g_home.resolve())
            self.assertEqual(calls[0]["home_dir"], fake_user)

            # 3) overview.run_overview_mode invokes health_provider_fn once per companion declaring "health"
            health_calls: list[tuple[str, dict[str, object]]] = []

            def _fake_health(mod_id: str, **kw: object) -> dict[str, object]:
                health_calls.append((mod_id, dict(kw)))
                return {"ok": True, "status": "WARN", "summary": "0 atelier", "warnings": ["Module 'architect' : stub"]}

            ov_payload, ov_rc = overview.run_overview_mode(
                gravity_home=g_home, plugins_dirs=[plugins_dir], home_dir=fake_user,
                app_version_detector=lambda: {"version": "2.35.0", "source": "test", "meets_mcp_app_min": True},
                health_provider_fn=_fake_health,
            )
            self.assertEqual(ov_rc, 0)
            self.assertEqual(len(health_calls), 1)
            self.assertEqual(health_calls[0][0], "architect")
            self.assertEqual(health_calls[0][1]["gravity_home"], g_home.resolve())
            self.assertEqual(health_calls[0][1]["home_dir"], fake_user)
            self.assertIn("Module 'architect' : stub", ov_payload["warnings"])


class TestAuditColonCodeAndLiveSpiCache(unittest.TestCase):
    def test_read_metrics_audit_blocks_scoped_code_and_preserves_none_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            g_home = Path(tmp) / "gravity-home"
            plugins_root = Path(tmp) / "plugins"
            for bad in ("root0:code/secret.md", "root0:audits/code/secret.md", "root0:code", "code/secret.md"):
                res = api.read_metrics_audit(bad, gravity_home=g_home, plugin_roots=[plugins_root])
                self.assertFalse(res["found"], f"Expected rejection for {bad!r}")
                self.assertIn("forbidden", res["error"].lower())

            captured_params: list[dict[str, object]] = []
            with mock.patch("dashboard.api.invoke_dashboard_provider", side_effect=lambda *a, **kw: captured_params.append(dict(kw["params"])) or {"ok": True}):
                api.run_metrics_cli_action("update-meta", slug="s1", label="OnlyLabel", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertEqual(captured_params[-1]["label"], "OnlyLabel")
            self.assertIsNone(captured_params[-1]["project"])
            self.assertIsNone(captured_params[-1]["note"])
            self.assertTrue(captured_params[-1]["purge_reports"])

    def test_live_meta_and_workflow_ttl_and_since_signature_cache(self) -> None:
        from dashboard.providers import live_provider

        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            brain = tmp_path / "brain"
            cid = "11111111-2222-3333-4444-555555555555"
            tpath = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            tpath.parent.mkdir(parents=True)
            tpath.write_text(
                json.dumps({"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T09:59:55Z", "content": "/gravity-workflow build"}) + "\n"
                + json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:00Z"}) + "\n",
                encoding="utf-8",
            )

            calls: list[tuple[str, str, str]] = []
            clock = [100.0]

            def _fake_invoke(mod_id: str, *, view: str = "", since_signature: str = "", **_: object) -> dict[str, object]:
                calls.append((mod_id, view, since_signature))
                if view == "live-meta":
                    if since_signature == "lm-1":
                        return {"changed": False, "unchanged": True, "signature": "lm-1"}
                    return {"ok": True, "active_captures": {}, "session_meta": {}, "recorded_by_cid": {}, "recent_archived": [], "signature": "lm-1"}
                if view == "workflow":
                    if since_signature == "wf-1":
                        return {"changed": False, "unchanged": True, "signature": "wf-1"}
                    return {"available": True, "changed": True, "unchanged": False, "signature": "wf-1", "stage": "build", "progress": "1/2"}
                return {"spi_fallback": True}

            with (
                mock.patch("dashboard.providers.live_provider.invoke_dashboard_provider", side_effect=_fake_invoke),
                mock.patch("dashboard.providers.live_provider.time.monotonic", side_effect=lambda: clock[0]),
            ):
                s1 = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, plugin_roots=[])
                self.assertEqual(s1["workflow"]["stage"], "build")
                self.assertEqual(calls, [("metrics", "live-meta", ""), ("workflow", "workflow", "")])

                # Within 5s TTL -> 0 SPI subprocess invocations
                clock[0] = 102.5
                s2 = api.get_live_session_state(since_signature=s1["signature"], gravity_home=g_home, brain_dir=brain, plugin_roots=[])
                self.assertTrue(s2["unchanged"])
                self.assertEqual(len(calls), 2)

                # Past 5s TTL -> passes since_signature and reuses cached data on unchanged=True
                clock[0] = 106.0
                s3 = api.get_live_session_state(since_signature=s1["signature"], gravity_home=g_home, brain_dir=brain, plugin_roots=[])
                self.assertTrue(s3["unchanged"])
                self.assertEqual(calls[2:], [("metrics", "live-meta", "lm-1"), ("workflow", "workflow", "wf-1")])

    def test_live_selected_none_without_ws_skips_workflow_spi(self) -> None:
        from dashboard.providers import live_provider

        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            brain = tmp_path / "brain"
            brain.mkdir()
            calls: list[tuple[str, str, dict[str, object]]] = []

            def _fake_invoke(mod_id: str, *, view: str = "", params: dict[str, object] | None = None, **_: object) -> dict[str, object]:
                calls.append((mod_id, view, dict(params or {})))
                if view == "live-meta":
                    return {"ok": True, "active_captures": {}, "session_meta": {}, "recorded_by_cid": {}, "recent_archived": [], "signature": "lm-empty"}
                if view == "workflow":
                    return {"available": True, "changed": True, "unchanged": False, "signature": "wf-leak", "stage": "build", "progress": "1/2"}
                return {"spi_fallback": True}

            with mock.patch("dashboard.providers.live_provider.invoke_dashboard_provider", side_effect=_fake_invoke):
                st_no_ws = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, plugin_roots=[])
                self.assertFalse(st_no_ws["available"])
                self.assertIsNone(st_no_ws["selected_session"])
                self.assertFalse(st_no_ws["workflow"]["available"])
                self.assertEqual(st_no_ws["workflow"]["stage"], "idle")
                self.assertEqual(calls, [("metrics", "live-meta", {})])

                calls.clear()
                live_provider.reset_live_cache()
                st_with_ws = api.get_live_session_state(ws="/tmp/my-ws", gravity_home=g_home, brain_dir=brain, plugin_roots=[])
                self.assertEqual(st_with_ws["workflow"]["stage"], "build")
                self.assertEqual(calls, [("metrics", "live-meta", {}), ("workflow", "workflow", {"ws": "/tmp/my-ws"})])

    def test_project_session_detail_active_duration_priority_and_summary_only_fallback(self) -> None:
        from dashboard.providers import live_progress

        # Explicit active_s=0.0 is NOT shadowed by lifespan_s or duration_s
        ag_zero = live_progress._project_detail_agent(
            {"conversation_id": "c1", "active_s": 0.0, "duration_s": 12.0, "lifespan_s": 90.0},
            0, "c1", "gravity", "m",
        )
        self.assertEqual((ag_zero["duration_s"], ag_zero["active_s"], ag_zero["lifespan_s"]), (0.0, 0.0, 90.0))

        # duration_s is prioritized before lifespan_s when active_s is absent
        ag_dur = live_progress._project_detail_agent(
            {"conversation_id": "c2", "duration_s": 25.0, "lifespan_s": 90.0},
            0, "c2", "gravity", "m",
        )
        self.assertEqual((ag_dur["duration_s"], ag_dur["active_s"], ag_dur["lifespan_s"]), (25.0, 25.0, 90.0))

        # summary_only: record.active_s takes precedence while preserving wall_clock_s
        sum_modern = live_progress.project_session_detail_to_live({
            "found": True, "summary_only": True, "conversation_id": "c3",
            "record": {"conversation_id": "c3", "active_s": 33.5, "wall_clock_s": 210.0},
            "detail": {"project": "gravity"},
        })
        self.assertEqual((sum_modern["summary"]["duration_s"], sum_modern["summary"]["active_s"], sum_modern["summary"]["wall_clock_s"]), (33.5, 33.5, 210.0))
        self.assertEqual((sum_modern["agents"][0]["duration_s"], sum_modern["agents"][0]["lifespan_s"]), (33.5, 210.0))

        # summary_only legacy: record without active_s falls back cleanly to wall_clock_s
        sum_legacy = live_progress.project_session_detail_to_live({
            "found": True, "summary_only": True, "conversation_id": "c4",
            "record": {"conversation_id": "c4", "wall_clock_s": 180.0},
            "detail": {"project": "gravity"},
        })
        self.assertEqual((sum_legacy["summary"]["duration_s"], sum_legacy["summary"]["active_s"], sum_legacy["summary"]["wall_clock_s"]), (180.0, 180.0, 180.0))
        self.assertEqual((sum_legacy["agents"][0]["duration_s"], sum_legacy["agents"][0]["lifespan_s"]), (180.0, 180.0))


class TestTaskAud10LiveCachesAndIncludePending(unittest.TestCase):
    def test_transcript_has_gravity_cmd_after_lru_cache_hit_and_invalidation(self) -> None:
        from dashboard.providers import live_provider, live_sessions

        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp) / "transcript.jsonl"
            tpath.write_text(
                json.dumps({"step_index": 2, "type": "USER_INPUT", "created_at": "2026-12-01T10:00:00Z", "content": "/gravity-workflow build"}) + "\n",
                encoding="utf-8",
            )
            orig_read_bytes = Path.read_bytes
            read_calls = 0

            def _counting_read_bytes(self_path: Path) -> bytes:
                nonlocal read_calls
                read_calls += 1
                return orig_read_bytes(self_path)

            with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=_counting_read_bytes):
                self.assertTrue(live_sessions.transcript_has_gravity_cmd_after(tpath, after_step=1))
                self.assertEqual(read_calls, 1)
                self.assertTrue(live_sessions.transcript_has_gravity_cmd_after(tpath, after_step=1))
                self.assertEqual(read_calls, 1)
                self.assertFalse(live_sessions.transcript_has_gravity_cmd_after(tpath, after_step=2))
                self.assertEqual(read_calls, 2)
                self.assertFalse(live_sessions.transcript_has_gravity_cmd_after(tpath, after_step=2))
                self.assertEqual(read_calls, 2)

                with tpath.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"step_index": 4, "type": "USER_INPUT", "created_at": "2026-12-01T10:05:00Z", "content": "/gravity-workflow fix"}) + "\n")
                self.assertTrue(live_sessions.transcript_has_gravity_cmd_after(tpath, after_step=2))
                self.assertEqual(read_calls, 3)

                live_provider.reset_live_cache()
                self.assertTrue(live_sessions.transcript_has_gravity_cmd_after(tpath, after_step=2))
                self.assertEqual(read_calls, 4)

    def test_live_provider_caches_thread_safety(self) -> None:
        from dashboard.providers import live_provider

        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            brain = tmp_path / "brain"
            cid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            sg = brain / cid / ".system_generated"
            (sg / "logs").mkdir(parents=True)
            (sg / "swarm").mkdir(parents=True)
            (sg / "tasks").mkdir(parents=True)
            tpath = sg / "logs" / "transcript.jsonl"
            tpath.write_text(
                json.dumps({"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T09:00:00Z", "content": "/gravity-workflow build"}) + "\n"
                + json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T09:00:05Z", "input_tokens": 100, "output_tokens": 50}) + "\n",
                encoding="utf-8",
            )
            members_p = sg / "swarm" / "members.json"
            members_p.write_text(json.dumps({"title": "Swarm", "members": {"coordinator": {"conversation_id": cid}}}), encoding="utf-8")
            board_p = sg / "swarm" / "board.jsonl"
            board_p.write_text(json.dumps({"time": "2026-12-01T09:00:06Z", "agent": "coordinator", "kind": "post", "text": "ok"}) + "\n", encoding="utf-8")
            task_log = sg / "tasks" / "task-01.log"
            task_log.write_text("[agent:11111111-2222-3333-4444-555555555555]", encoding="utf-8")

            def _fake_invoke(mod_id: str, *, view: str = "", **_: object) -> dict[str, object]:
                if view == "live-meta":
                    return {"ok": True, "active_captures": {}, "session_meta": {}, "recorded_by_cid": {}, "recent_archived": [], "signature": "lm-conc"}
                return {"available": True, "signature": "wf-conc", "stage": "build", "progress": "1/1", "tasks": [], "events": []}

            def _worker(idx: int) -> tuple[bool, int]:
                live_provider._read_json_cached(members_p)
                live_provider._collect_wf_children_from_file(task_log, cid, is_msg_json=False)
                live_provider._collect_wf_children_from_transcript(tpath, cid)
                has_cmd = live_provider._has_gravity_cmd_cached(tpath)
                live_provider._read_first_transcript_ts(brain, cid)
                live_provider._read_board_events(board_p, sg / "swarm" / "board.json")
                live_provider._read_windowed_transcript(tpath, f"ag-{idx % 3}", parent_cid=cid, start_step=idx % 2)
                st = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, plugin_roots=[])
                stats = live_provider.get_live_cache_stats()
                return has_cmd and bool(st["available"]), int(stats["cache_hits"])

            with mock.patch("dashboard.providers.live_provider.invoke_dashboard_provider", side_effect=_fake_invoke):
                with ThreadPoolExecutor(max_workers=8) as pool:
                    results = list(pool.map(_worker, range(32)))
            self.assertEqual(len(results), 32)
            self.assertTrue(all(ok for ok, _ in results))
            self.assertGreater(live_provider.get_live_cache_stats()["cache_hits"], 0)

    def test_get_metrics_state_forwards_include_pending_flag(self) -> None:
        captured: list[dict[str, object]] = []
        with mock.patch("dashboard.api.invoke_dashboard_provider", side_effect=lambda *a, **kw: captured.append(dict(kw["params"])) or {"available": True}):
            api.get_metrics_state(project="gravity", workspace="gravity-workshop", repo="gravity")
            api.get_metrics_state(project="gravity", include_pending=True)
        self.assertFalse(captured[0]["include_pending"])
        self.assertTrue(captured[1]["include_pending"])


if __name__ == "__main__":
    unittest.main()
