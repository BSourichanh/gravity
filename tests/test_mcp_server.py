"""Isolated unit and stdio tests for plugin/mcp/server.py & widget_html.py (TemporaryDirectory only)."""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugin"
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from core import registry  # noqa: E402
from core.registry import write_modules_registry  # noqa: E402
from dashboard.providers import live_provider  # noqa: E402
from mcp import server as mcp_server  # noqa: E402
from mcp.widget_html import render_dashboard_html  # noqa: E402


def _write_fake_plugin(
    plugins_root: Path,
    *,
    mod_id: str,
    plugin_name: str,
    version: str = "0.3.0",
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
        "description": f"Fake plugin {plugin_name}",
        "logo": "assets/logo.svg",
        "suggestedPrompts": ["One", "Two", "Three"],
        "author": {"name": "Gravity Contributors"},
        "homepage": f"https://github.com/BSourichanh/{plugin_name}",
        "repository": f"https://github.com/BSourichanh/{plugin_name}.git",
    }
    contract: dict = {
        "schema_version": 1,
        "id": mod_id,
        "plugin_name": plugin_name,
        "role": f"Role {mod_id}",
        "storage": {
            "subdir": mod_id,
            "env_override": f"GRAVITY_{mod_id.upper()}_HOME",
        },
        "commands": [f"/{plugin_name}"],
        "capabilities": ["read-only-test"],
        "ui": {"mode": ui_mode, "target": "gravity"},
        "signals": {"produces": [], "consumes": []},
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


_WF_SPI_SCRIPT = """\
import argparse, json, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
wf_home = pathlib.Path((req.get("context") or {}).get("workflow_home") or ".")
ws_hint = str((req.get("params") or {}).get("ws") or "")
reg = wf_home / "live_workspaces.json"
if not reg.is_file():
    print(json.dumps({"available": False, "changed": True, "unchanged": False, "signature": "wf-empty", "stage": "idle", "progress": "0/0"}))
    sys.exit(0)
reg_data = json.loads(reg.read_text(encoding="utf-8"))
first_entry = (reg_data.get("workspaces") or [{}])[0]
st_path = pathlib.Path(first_entry.get("state_path") or "")
st_data = json.loads(st_path.read_text(encoding="utf-8")) if st_path.is_file() else {}
sig = f"wf:{ws_hint}:{st_data.get('stage')}:{st_data.get('progress')}"
if a.since_signature == sig:
    print(json.dumps({"changed": False, "unchanged": True, "signature": sig}))
else:
    print(json.dumps({"available": True, "changed": True, "unchanged": False, "signature": sig, **st_data}))
"""

_METRICS_SPI_SCRIPT = """\
import argparse, json, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--action", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
params = req.get("params") or {}
ctx = req.get("context") or {}
m_home = pathlib.Path(ctx.get("metrics_home") or ".")
if a.action:
    print(json.dumps({"ok": True, "action": a.action, "message": f"Action {a.action} ok", "result": {"argv": [a.action, params.get("target") or ""]}}))
elif a.view == "session-detail":
    target = str(params.get("target") or "")
    rep_json = m_home / "reports" / f"{target}.json"
    rep_md = m_home / "reports" / f"{target}.md"
    if not rep_json.is_file():
        print(json.dumps({"found": False, "target": target, "error": "Not found"}))
    else:
        detail = json.loads(rep_json.read_text(encoding="utf-8"))
        detail.pop("trajectory", None)
        print(json.dumps({"found": True, "label": detail.get("label", target), "detail": detail, "report_md_uri": rep_md.resolve().as_uri() if rep_md.is_file() else ""}))
elif a.view == "audit-detail":
    rel = str(params.get("path") or "")
    for ad in (ctx.get("audits_dirs") or []):
        cand = pathlib.Path(ad) / rel
        if cand.is_file():
            print(json.dumps({"found": True, "path": rel, "title": cand.name, "content": cand.read_text(encoding="utf-8")}))
            sys.exit(0)
    print(json.dumps({"found": False, "path": rel, "error": "Audit not found"}))
else:
    audits = []
    for ad in (ctx.get("audits_dirs") or []):
        ad_p = pathlib.Path(ad)
        if ad_p.is_dir():
            for f in sorted(ad_p.glob("*.md")):
                audits.append({"audit_id": f.name, "title": f.name, "verdict": "BLOQUANT"})
    print(json.dumps({
        "available": True, "changed": True, "unchanged": False, "signature": "met-1",
        "total_matching": 1, "kpis": {"sessions_count": 1, "useful_tokens": 12000, "cost_usd": 0.42},
        "records": [{"conversation_id": "11111111-2222-3333-4444-555555555555", "label": "demo-session", "status": "archived"}],
        "pending_sessions": [], "ignored_sessions": [], "audits": audits,
    }))
"""

_ARCHITECT_SPI_SCRIPT = """\
import argparse, json, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
params = req.get("params") or {}
ctx = req.get("context") or {}
atelier_arg = str(params.get("atelier") or "").strip()
ws_arg = str(params.get("ws") or "").strip()
arch_home = ctx.get("architect_home")
ateliers = []
if arch_home and (pathlib.Path(arch_home) / "ateliers.json").is_file():
    ateliers = json.loads((pathlib.Path(arch_home) / "ateliers.json").read_text(encoding="utf-8")).get("ateliers") or []
if atelier_arg:
    chosen, source = pathlib.Path(atelier_arg), "selected_atelier"
elif ws_arg and (pathlib.Path(ws_arg) / "projects.json").is_file():
    chosen, source = pathlib.Path(ws_arg), "ws_hint"
elif ateliers:
    chosen, source = pathlib.Path(ateliers[0]["workspace_path"]), "architect_registry"
else:
    print(json.dumps({"available": False, "changed": True, "unchanged": False, "signature": "arch-none", "projects": [], "specs": [], "tasks": [], "audits": []}))
    sys.exit(0)
if not (chosen / "projects.json").is_file():
    print(json.dumps({"available": False, "changed": True, "unchanged": False, "signature": "arch-missing", "discovery_source": source, "warnings": [f"Missing atelier: {chosen}"], "projects": [], "specs": [], "tasks": [], "audits": []}))
    sys.exit(0)
sig = f"arch:{source}:{chosen.resolve()}"
if a.since_signature == sig:
    print(json.dumps({"changed": False, "unchanged": True, "signature": sig}))
    sys.exit(0)
audits = []
code_dir = chosen / "audits" / "code"
if code_dir.is_dir():
    for f in sorted(code_dir.glob("*.md")):
        if f.name != "README.md":
            audits.append({"audit_id": f.name, "verdict": "PASS"})
proj_data = json.loads((chosen / "projects.json").read_text(encoding="utf-8"))
print(json.dumps({
    "available": True, "changed": True, "unchanged": False, "signature": sig,
    "atelier_root": str(chosen.resolve()), "discovery_source": source,
    "ateliers": ateliers, "projects": proj_data.get("projects") or [],
    "specs": [], "tasks": [], "handoffs": [], "audits": audits,
}))
"""


class TestMcpServer(unittest.TestCase):
    def setUp(self) -> None:
        mcp_server._reset_host_client_state()

    def tearDown(self) -> None:
        mcp_server._reset_host_client_state()

    def test_protocol_lifecycle_tools_and_resources(self) -> None:
        self.assertEqual(mcp_server.SERVER_NAME, "gravity")
        self.assertEqual(mcp_server.APP_URI, "ui://gravity/dashboard.html")
        self.assertEqual(mcp_server.APP_MIME, "text/html;profile=mcp-app")
        self.assertEqual(mcp_server.MAX_TRAJECTORY_BYTES, 450_000)

        init_resp = mcp_server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
        )
        self.assertIsNotNone(init_resp)
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "gravity")
        self.assertEqual(init_resp["result"]["protocolVersion"], "2025-06-18")

        notif_resp = mcp_server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        )
        self.assertIsNone(notif_resp)

        ping_resp = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}})
        self.assertEqual(ping_resp["result"], {})  # type: ignore[index]

        tools_resp = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        tools = tools_resp["result"]["tools"]  # type: ignore[index]
        names = [t["name"] for t in tools]
        self.assertEqual(
            names,
            [
                "open_gravity_dashboard",
                "gravity_get_live_session",
                "gravity_get_overview",
                "gravity_get_workflow_state",
                "gravity_get_metrics_state",
                "gravity_get_session_detail",
                "gravity_metrics_action",
                "gravity_read_audit",
                "gravity_read_markdown_file",
                "gravity_get_architect_state",
                "gravity_get_module_info",
            ],
        )
        self.assertNotIn("gravity_get_bridge_state", names)
        self.assertEqual(mcp_server.VALID_VIEWS, ("live", "metrics", "architect", "overview", "workflow"))

        open_tool = tools[0]
        self.assertIn("atelier", open_tool["inputSchema"]["properties"])
        self.assertIn("target", open_tool["inputSchema"]["properties"])
        self.assertIn("metrics_sub", open_tool["inputSchema"]["properties"])
        self.assertIn("workspace", open_tool["inputSchema"]["properties"])
        self.assertIn("repo", open_tool["inputSchema"]["properties"])
        self.assertEqual(open_tool["inputSchema"]["properties"]["metrics_sub"]["enum"], ["overview", "sessions", "audits"])
        self.assertEqual(mcp_server.VALID_METRICS_SUBS, ("overview", "sessions", "audits"))
        self.assertEqual(open_tool["_meta"]["ui"]["resourceUri"], mcp_server.APP_URI)
        self.assertEqual(open_tool["_meta"]["ui"]["visibility"], ["model", "app"])
        eps = open_tool["_meta"]["com.google.antigravity/ui"]["entrypoints"]
        self.assertEqual([e["type"] for e in eps], ["aux_pane", "global"])

        arch_tool = next(t for t in tools if t["name"] == "gravity_get_architect_state")
        self.assertIn("atelier", arch_tool["inputSchema"]["properties"])
        metrics_tool = next(t for t in tools if t["name"] == "gravity_get_metrics_state")
        m_props = metrics_tool["inputSchema"]["properties"]
        self.assertEqual(m_props["project"]["type"], "string")
        self.assertEqual(m_props["workspace"]["type"], "string")
        self.assertEqual(m_props["repo"]["type"], "string")
        live_tool = next(t for t in tools if t["name"] == "gravity_get_live_session")
        self.assertEqual(live_tool["inputSchema"]["properties"]["full_conversation"]["type"], "boolean")

        for app_tool in tools[1:]:
            self.assertEqual(app_tool["_meta"]["ui"]["visibility"], ["app"])

        res_list = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
        res_items = res_list["result"]["resources"]  # type: ignore[index]
        self.assertEqual(len(res_items), 1)
        self.assertEqual(res_items[0]["uri"], mcp_server.APP_URI)
        self.assertFalse(res_items[0]["_meta"]["ui"]["prefersBorder"])

        res_read = mcp_server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": mcp_server.APP_URI}}
        )
        c0 = res_read["result"]["contents"][0]  # type: ignore[index]
        self.assertEqual(c0["mimeType"], mcp_server.APP_MIME)
        html_txt = c0["text"]
        self.assertEqual(html_txt, render_dashboard_html())
        self.assertLess(len(html_txt.encode("utf-8")), 512 * 1024)
        self.assertIn("--g-accent", html_txt)
        self.assertIn("function hydrateInitialPayload(", html_txt)
        self.assertNotIn("--v0", html_txt)
        self.assertNotIn("_fe(", html_txt)
        import re as _re
        import shutil as _shutil
        node_bin = _shutil.which("node")
        if node_bin:
            m_script = _re.search(r"<script>\n(.*)\n</script>", html_txt, flags=_re.DOTALL)
            self.assertIsNotNone(m_script)
            assert m_script is not None
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as js_tmp:
                js_tmp.write(m_script.group(1))
                js_tmp.flush()
                chk = subprocess.run([node_bin, "--check", js_tmp.name], capture_output=True, text=True, check=False)
                self.assertEqual(chk.returncode, 0, msg=chk.stderr or chk.stdout)
        for forbidden in ("innerHTML", "http://", "https://", "window.confirm", "window.alert", "window.prompt"):
            self.assertNotIn(forbidden, html_txt)
        for required in (
            "ui/initialize",
            "2026-01-26",
            "ui/notifications/initialized",
            "ui/notifications/host-context-changed",
            "com.google.antigravity/toggle-aux-pane",
            'addEventListener("message"',
            "renderLiveView",
            "renderMetricsUnifiedView",
            "renderArchitectView",
            "gravity_get_live_session",
            "gravity_metrics_action",
            "gravity_read_audit",
            "since_signature",
            "captureFocusAndScroll",
            "g-arch-ws",
            "g-slideover",
            "g-metrics-project",
            "proj-grid",
            "wave-group",
            "nav-history",
        ):
            self.assertIn(required, html_txt)
        for absent in (
            "renderBridgeView",
            "renderBridgeSvgChart",
            "renderWorkflowView",
            "renderArchitectSvgChart",
            "gravity_get_bridge_state",
            "loadBridgeState",
            "Tarif 2026",
            "Tarif 2027",
            "metricsTariff",
            "set-tariff",
            "0/8",
            "gravity-studio",
            "gravity-bridge",
            "pollInFlight",
        ):
            self.assertNotIn(absent, html_txt)

        bad_read = mcp_server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {"uri": "ui://gravity/nope.html"}}
        )
        self.assertEqual(bad_read["error"]["code"], -32002)  # type: ignore[index]

        bad_tool = mcp_server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "unknown", "arguments": {}}}
        )
        self.assertEqual(bad_tool["error"]["code"], -32602)  # type: ignore[index]

        bad_method = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 8, "method": "nope/method"})
        self.assertEqual(bad_method["error"]["code"], -32601)  # type: ignore[index]

    def test_all_ten_tools_with_isolated_ctx(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            fake_user.mkdir()
            plugins_root = tmp_path / "plugins"
            wf_home = g_home / "workflow"
            met_home = g_home / "metrics"
            atelier_dir = tmp_path / "gravity-workshop"
            (g_home / "core").mkdir(parents=True)
            (wf_home / "workspaces" / "proj-1").mkdir(parents=True)
            (met_home / "data").mkdir(parents=True)
            (met_home / "reports").mkdir(parents=True)
            (atelier_dir / "tracking" / "snapshots").mkdir(parents=True)
            (atelier_dir / "audits" / "code").mkdir(parents=True)
            (atelier_dir / "audits" / "agents").mkdir(parents=True)

            (atelier_dir / "ECOSYSTEM.md").write_text("# Atelier\n", encoding="utf-8")
            (atelier_dir / "projects.json").write_text(
                json.dumps({"schema_version": 5, "projects": [{"id": "gravity", "name": "Gravity", "path": "../gravity"}]}),
                encoding="utf-8",
            )
            (g_home / "architect").mkdir(parents=True)
            (g_home / "architect" / "ateliers.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "ateliers": [
                            {
                                "workspace_path": str(atelier_dir.resolve()),
                                "workspace_name": "Workshop",
                                "updated_at": "2026-11-23T22:00:00Z",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (atelier_dir / "audits" / "code" / "README.md").write_text("# Code Index\n", encoding="utf-8")
            (atelier_dir / "audits" / "code" / "2026-11-23-audit-code-gravity.md").write_text(
                "# Audit Code\n\n- **Verdict :** `PASS`\n",
                encoding="utf-8",
            )
            (atelier_dir / "audits" / "agents" / "2026-11-23-agent.md").write_text(
                "# Secret Agent Audit\n\nVerdict: BLOQUANT\n",
                encoding="utf-8",
            )

            _write_fake_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")
            _write_fake_plugin(
                plugins_root,
                mod_id="workflow",
                plugin_name="gravity-workflow",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["workflow"], "actions": []},
                provider_script_body=_WF_SPI_SCRIPT,
            )
            _write_fake_plugin(
                plugins_root,
                mod_id="metrics",
                plugin_name="gravity-metrics",
                dashboard_cfg={
                    "provider_script": "scripts/dashboard_provider.py",
                    "views": ["metrics", "session-detail", "audit-detail"],
                    "actions": ["record", "update", "update-meta", "ignore", "unignore", "remove"],
                },
                provider_script_body=_METRICS_SPI_SCRIPT,
            )
            _write_fake_plugin(
                plugins_root,
                mod_id="architect",
                plugin_name="gravity-architect",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["architect"], "actions": []},
                provider_script_body=_ARCHITECT_SPI_SCRIPT,
            )

            mods = []
            for mod_id, pname, ui_mode in (
                ("core", "gravity", "core"),
                ("workflow", "gravity-workflow", "none"),
                ("metrics", "gravity-metrics", "none"),
                ("architect", "gravity-architect", "none"),
            ):
                mods.append(
                    {
                        "id": mod_id,
                        "plugin_name": pname,
                        "plugin_dir": str(plugins_root / pname),
                        "display_name": pname.title(),
                        "version": "0.3.0",
                        "valid": True,
                        "errors": [],
                        "storage": {"subdir": mod_id, "env_override": f"GRAVITY_{mod_id.upper()}_HOME"},
                        "commands": [f"/{pname}"],
                        "capabilities": ["test"],
                        "ui": {"mode": ui_mode, "target": "gravity"},
                        "signals": {"produces": [], "consumes": []},
                    }
                )
            write_modules_registry(g_home, mods)

            brain_dir = tmp_path / "brain"
            live_cid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            live_tpath = brain_dir / live_cid / ".system_generated" / "logs" / "transcript.jsonl"
            live_tpath.parent.mkdir(parents=True)
            live_tpath.write_text(
                json.dumps(
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "status": "DONE",
                        "created_at": "2026-11-25T11:59:55Z",
                        "content": "/gravity-workflow build",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": "2026-11-25T12:00:00Z",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 500,
                        "cache_read_tokens": 1000,
                        "output_tokens": 120,
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            ws_dir = tmp_path / "demo-ws"
            ws_dir.mkdir()
            state_file = wf_home / "workspaces" / "proj-1" / "live_state.json"
            state_file.write_text(
                json.dumps(
                    {
                        "stage": "build",
                        "progress": "3/8",
                        "mode": "evo",
                        "preset_profile": "standard",
                        "guard_status": "ON",
                        "nodes": {"planner": "done", "builder": "running", "reviewer": ""},
                        "events": [{"type": "step", "summary": "Building MCP server"}],
                    }
                ),
                encoding="utf-8",
            )
            (wf_home / "live_workspaces.json").write_text(
                json.dumps({"workspaces": [{"workspace_path": str(ws_dir), "state_path": str(state_file), "updated_at": "2026-11-23T20:00:00Z"}]}),
                encoding="utf-8",
            )

            (met_home / "reports" / "demo-session.json").write_text(
                json.dumps({"label": "demo-session", "summary": {"cost_usd": {"total": 0.42}}, "trajectory": ["secret"]}),
                encoding="utf-8",
            )
            (met_home / "reports" / "demo-session.md").write_text("# Demo Report\n", encoding="utf-8")

            ctx = {
                "gravity_home": g_home,
                "plugin_roots": [plugins_root],
                "home_dir": fake_user,
                "brain_dir": brain_dir,
                "workflow_home": wf_home,
                "metrics_home": met_home,
                "architect_home": g_home / "architect",
                "audits_dirs": [atelier_dir / "audits" / "agents"],
            }

            open_res = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "open_gravity_dashboard", "arguments": {}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertFalse(open_res["isError"])
            self.assertLessEqual(len(json.dumps(open_res, ensure_ascii=False).encode("utf-8")), mcp_server.MAX_TRAJECTORY_BYTES)
            sc = open_res["structuredContent"]
            self.assertEqual(sc["initial_view"], "live")
            self.assertEqual([t["id"] for t in sc["overview"]["tabs"]], ["live", "architect", "metrics", "overview"])
            self.assertTrue(sc["live"]["available"])
            self.assertEqual(sc["workflow"]["stage"], "build")
            self.assertEqual(sc["metrics"]["kpis"]["sessions_count"], 1)
            self.assertNotIn("bridge", sc)
            self.assertTrue(sc["architect"]["available"])

            open_wf = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 110, "method": "tools/call", "params": {"name": "open_gravity_dashboard", "arguments": {"view": "workflow"}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertEqual(open_wf["initial_view"], "live")

            open_met = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 111,
                    "method": "tools/call",
                    "params": {"name": "open_gravity_dashboard", "arguments": {"view": "metrics", "metrics_sub": "audits", "target": "demo-session"}},
                },
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertEqual(open_met["initial_view"], "metrics")
            self.assertEqual(open_met["initial_metrics_sub"], "audits")
            self.assertEqual(open_met["initial_target"], "demo-session")

            lv1 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 112, "method": "tools/call", "params": {"name": "gravity_get_live_session", "arguments": {}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(lv1["available"])
            self.assertEqual(lv1["selected_session"]["conversation_id"], live_cid)
            self.assertTrue(lv1["selected_session"]["full_conversation"])
            lv2 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 113, "method": "tools/call", "params": {"name": "gravity_get_live_session", "arguments": {"since_signature": lv1["signature"]}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(lv2["unchanged"])
            lv_win = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 1130, "method": "tools/call", "params": {"name": "gravity_get_live_session", "arguments": {"since_signature": lv1["signature"], "full_conversation": False}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(lv_win["changed"])
            self.assertFalse(lv_win["selected_session"]["full_conversation"])
            self.assertEqual(lv_win["selected_session"]["session_key"], live_cid)
            lv_full = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 1131, "method": "tools/call", "params": {"name": "gravity_get_live_session", "arguments": {"since_signature": lv_win["signature"], "full_conversation": True}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(lv_full["changed"])
            self.assertTrue(lv_full["selected_session"]["full_conversation"])
            self.assertEqual(lv_full["selected_session"]["session_key"], live_cid)

            act_ok = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 114,
                    "method": "tools/call",
                    "params": {"name": "gravity_metrics_action", "arguments": {"action": "update-meta", "slug": "demo-session", "label": "Demo V2", "project": "gravity"}},
                },
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertFalse(act_ok["isError"])
            self.assertEqual(act_ok["structuredContent"]["result"]["argv"][0], "update-meta")

            act_bad = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 115,
                    "method": "tools/call",
                    "params": {"name": "gravity_metrics_action", "arguments": {"action": "ignore", "target": "../etc/passwd"}},
                },
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertTrue(act_bad["isError"])

            audit_id = sc["metrics"]["audits"][0]["audit_id"]
            aud_ok = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 116, "method": "tools/call", "params": {"name": "gravity_read_audit", "arguments": {"path": audit_id}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertFalse(aud_ok["isError"])
            self.assertIn("Secret Agent Audit", aud_ok["structuredContent"]["content"])

            aud_bad = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 117, "method": "tools/call", "params": {"name": "gravity_read_audit", "arguments": {"path": "../audits/code/2026-11-23-audit-code-gravity.md"}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertTrue(aud_bad["isError"])

            ov1 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "gravity_get_overview", "arguments": {}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            ov2 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "gravity_get_overview", "arguments": {"since_signature": ov1["signature"]}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(ov2["unchanged"])

            wf1 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "gravity_get_workflow_state", "arguments": {"ws": "demo-ws"}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(wf1["available"])
            wf2 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "gravity_get_workflow_state", "arguments": {"ws": "demo-ws", "since_signature": wf1["signature"]}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(wf2["unchanged"])

            met1 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 15, "method": "tools/call", "params": {"name": "gravity_get_metrics_state", "arguments": {"project": "gravity"}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertEqual(met1["total_matching"], 1)

            det = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 16, "method": "tools/call", "params": {"name": "gravity_get_session_detail", "arguments": {"target": "demo-session"}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertFalse(det["isError"])
            self.assertNotIn("trajectory", det["structuredContent"]["detail"])
            self.assertTrue(det["structuredContent"]["report_md_uri"].startswith("file://"))

            det_err = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 17, "method": "tools/call", "params": {"name": "gravity_get_session_detail", "arguments": {"target": ""}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertTrue(det_err["isError"])

            mod_ok = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 18, "method": "tools/call", "params": {"name": "gravity_get_module_info", "arguments": {"module_id": "workflow"}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertFalse(mod_ok["isError"])
            self.assertEqual(mod_ok["structuredContent"]["top_entries"][0]["name"], "live_workspaces.json")
            self.assertTrue(mod_ok["structuredContent"]["spi"]["enabled"])

            mod_err = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 19, "method": "tools/call", "params": {"name": "gravity_get_module_info", "arguments": {"module_id": "nonexistent"}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertTrue(mod_err["isError"])

            removed_br = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {"name": "gravity_get_bridge_state", "arguments": {"status": "open"}}},
                ctx=ctx,
            )
            self.assertEqual(removed_br["error"]["code"], -32602)  # type: ignore[index]
            open_fallback = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 21, "method": "tools/call", "params": {"name": "open_gravity_dashboard", "arguments": {"view": "bridge"}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertEqual(open_fallback["initial_view"], "live")
            self.assertNotIn("bridge", open_fallback)

            arch1 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 22, "method": "tools/call", "params": {"name": "gravity_get_architect_state", "arguments": {}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(arch1["available"])
            self.assertEqual(arch1["discovery_source"], "architect_registry")
            self.assertEqual(len(arch1["audits"]), 1)
            self.assertEqual(arch1["audits"][0]["verdict"], "PASS")
            arch2 = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 23, "method": "tools/call", "params": {"name": "gravity_get_architect_state", "arguments": {"since_signature": arch1["signature"]}}},
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(arch2["unchanged"])

    def test_architect_mcp_ws_hint_and_atelier_selector_via_spi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            fake_user.mkdir()
            plugins_root = tmp_path / "plugins"
            arch_home = g_home / "architect"
            (g_home / "core").mkdir(parents=True)
            arch_home.mkdir(parents=True)

            atelier_one = tmp_path / "atelier-one"
            atelier_two = tmp_path / "atelier-two"
            for idx, adir in enumerate((atelier_one, atelier_two), start=1):
                (adir / "tracking" / "snapshots").mkdir(parents=True)
                (adir / "ECOSYSTEM.md").write_text(f"# Atelier {idx}\n", encoding="utf-8")
                (adir / "projects.json").write_text(
                    json.dumps({"schema_version": 5, "workspace_name": f"Atelier {idx}", "projects": []}),
                    encoding="utf-8",
                )

            (arch_home / "ateliers.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "ateliers": [
                            {"workspace_path": str(atelier_one), "workspace_name": "Atelier 1", "updated_at": "2026-11-24T09:00:00Z"},
                            {"workspace_path": str(atelier_two), "workspace_name": "Atelier 2", "updated_at": "2026-11-24T08:00:00Z"},
                        ],
                    }
                ),
                encoding="utf-8",
            )

            _write_fake_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")
            _write_fake_plugin(
                plugins_root,
                mod_id="architect",
                plugin_name="gravity-architect",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["architect"], "actions": []},
                provider_script_body=_ARCHITECT_SPI_SCRIPT,
            )
            write_modules_registry(
                g_home,
                [
                    {
                        "id": "core",
                        "plugin_name": "gravity",
                        "plugin_dir": str(plugins_root / "gravity"),
                        "display_name": "Gravity",
                        "version": "0.3.0",
                        "valid": True,
                        "errors": [],
                        "storage": {"subdir": "core", "env_override": "GRAVITY_CORE_HOME"},
                        "commands": ["/gravity"],
                        "capabilities": ["test"],
                        "ui": {"mode": "core", "target": "gravity"},
                        "signals": {"produces": [], "consumes": []},
                    },
                    {
                        "id": "architect",
                        "plugin_name": "gravity-architect",
                        "plugin_dir": str(plugins_root / "gravity-architect"),
                        "display_name": "Gravity Architect",
                        "version": "0.5.0",
                        "valid": True,
                        "errors": [],
                        "storage": {"subdir": "architect", "env_override": "GRAVITY_ARCHITECT_HOME"},
                        "commands": ["/gravity-architect"],
                        "capabilities": ["test"],
                        "ui": {"mode": "none", "target": "gravity"},
                        "signals": {"produces": [], "consumes": []},
                    },
                ],
            )

            ctx = {
                "gravity_home": g_home,
                "plugin_roots": [plugins_root],
                "home_dir": fake_user,
                "architect_home": arch_home,
            }

            open_ws = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 30,
                    "method": "tools/call",
                    "params": {"name": "open_gravity_dashboard", "arguments": {"view": "architect", "ws": str(atelier_two)}},
                },
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertFalse(open_ws["isError"])
            sc = open_ws["structuredContent"]
            self.assertEqual(sc["initial_atelier"], "")
            self.assertTrue(sc["architect"]["available"])
            self.assertEqual(sc["architect"]["discovery_source"], "ws_hint")
            self.assertEqual(Path(sc["architect"]["atelier_root"]), atelier_two.resolve())
            self.assertEqual(len(sc["architect"]["ateliers"]), 2)

            switch_res = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 31,
                    "method": "tools/call",
                    "params": {"name": "gravity_get_architect_state", "arguments": {"atelier": str(atelier_one)}},
                },
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertTrue(switch_res["available"])
            self.assertEqual(switch_res["discovery_source"], "selected_atelier")
            self.assertEqual(Path(switch_res["atelier_root"]), atelier_one.resolve())

            bad_res = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 32,
                    "method": "tools/call",
                    "params": {"name": "gravity_get_architect_state", "arguments": {"atelier": str(tmp_path / "missing")}},
                },
                ctx=ctx,
            )["result"]["structuredContent"]  # type: ignore[index]
            self.assertFalse(bad_res["available"])
            self.assertEqual(bad_res["discovery_source"], "selected_atelier")
            self.assertTrue(bad_res["warnings"])

    def test_stdio_subprocess_roundtrip_and_parse_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            g_home = tmp_path / "gravity-home"
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["HOME"] = str(fake_home)
            env["USERPROFILE"] = str(fake_home)
            env["GRAVITY_HOME"] = str(g_home)
            for k in (
                "GRAVITY_CORE_HOME",
                "GRAVITY_WORKFLOW_HOME",
                "GRAVITY_METRICS_HOME",
                "GRAVITY_ARCHITECT_HOME",
                "GRAVITY_ARCHITECT_WORKSPACE",
            ):
                env.pop(k, None)

            stdin_lines = [
                "{not-valid-json",
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "prompts/list", "params": {}}),
            ]
            proc = subprocess.run(
                [sys.executable, "-B", str(PLUGIN_ROOT / "mcp" / "server.py")],
                input="\n".join(stdin_lines) + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            out_objs = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
            self.assertEqual(len(out_objs), 3)
            self.assertEqual(out_objs[0]["error"]["code"], -32700)
            self.assertEqual(out_objs[1]["id"], 1)
            self.assertEqual(out_objs[2]["result"], {"prompts": []})

    def test_initialize_ui_capability_detection_and_open_dashboard_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            fake_user.mkdir()
            plugins_root = tmp_path / "plugins"
            (g_home / "core").mkdir(parents=True)
            _write_fake_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")
            write_modules_registry(
                g_home,
                [
                    {
                        "id": "core",
                        "plugin_name": "gravity",
                        "display_name": "Gravity",
                        "version": "0.3.0",
                        "valid": True,
                        "errors": [],
                        "storage": {"subdir": "core", "env_override": "GRAVITY_CORE_HOME"},
                        "commands": ["/gravity"],
                        "capabilities": ["test"],
                        "ui": {"mode": "core", "target": "gravity"},
                        "signals": {"produces": [], "consumes": []},
                    }
                ],
            )
            ctx = {"gravity_home": g_home, "plugin_roots": [plugins_root], "home_dir": fake_user}

            def _call_open(req_id: int) -> dict[str, object]:
                resp = mcp_server.handle_jsonrpc_message(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "method": "tools/call",
                        "params": {"name": "open_gravity_dashboard", "arguments": {}},
                    },
                    ctx=ctx,
                )
                assert resp is not None
                return resp["result"]  # type: ignore[return-value]

            res_uninit = _call_open(100)
            self.assertFalse(res_uninit["isError"])
            self.assertNotIn("[WARN UI]", res_uninit["content"][0]["text"])  # type: ignore[index]

            for idx, params in enumerate(({}, {"protocolVersion": "2025-06-18"}, {"capabilities": {}}), start=101):
                mcp_server._reset_host_client_state()
                mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": idx, "method": "initialize", "params": params})
                self.assertIsNone(mcp_server._HOST_CLIENT_STATE["ui_supported"])
                res_unknown = _call_open(idx + 10)
                self.assertFalse(res_unknown["isError"])
                self.assertNotIn("[WARN UI]", res_unknown["content"][0]["text"])  # type: ignore[index]

            for idx, cap_payload in enumerate(
                (
                    {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}},
                    {"experimental": {"io.modelcontextprotocol/ui": True}},
                    {"extensions": {"com.google.antigravity/ui": {"entrypoints": True}}},
                    {"experimental": {"com.google.antigravity/ui": True}},
                    {"ui": {"enabled": True}},
                ),
                start=120,
            ):
                mcp_server._reset_host_client_state()
                mcp_server.handle_jsonrpc_message(
                    {
                        "jsonrpc": "2.0",
                        "id": idx,
                        "method": "initialize",
                        "params": {"capabilities": cap_payload, "clientInfo": {"name": "antigravity", "version": "2.35.0"}},
                    }
                )
                self.assertTrue(mcp_server._HOST_CLIENT_STATE["ui_supported"])
                res_ok = _call_open(idx + 20)
                self.assertFalse(res_ok["isError"])
                self.assertNotIn("[WARN UI]", res_ok["content"][0]["text"])  # type: ignore[index]

            mcp_server._reset_host_client_state()
            mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 150,
                    "method": "initialize",
                    "params": {"capabilities": {}, "clientInfo": {"name": "antigravity", "version": "2.33.0"}},
                }
            )
            self.assertIs(mcp_server._HOST_CLIENT_STATE["ui_supported"], False)
            res_old = _call_open(151)
            self.assertFalse(res_old["isError"])
            txt_old = res_old["content"][0]["text"]  # type: ignore[index]
            self.assertIn("[WARN UI]", txt_old)
            self.assertIn("antigravity 2.33.0", txt_old)
            self.assertIn("v2.34.0+", txt_old)

            mcp_server._reset_host_client_state()
            mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 160,
                    "method": "initialize",
                    "params": {"capabilities": {"roots": {"listChanged": True}}, "clientInfo": {"name": "agy", "version": "1.0.0"}},
                }
            )
            self.assertIs(mcp_server._HOST_CLIENT_STATE["ui_supported"], False)
            res_cli = _call_open(161)
            self.assertFalse(res_cli["isError"])
            txt_cli = res_cli["content"][0]["text"]  # type: ignore[index]
            self.assertIn("[WARN UI]", txt_cli)
            self.assertIn("agy 1.0.0", txt_cli)

    def test_architect_provider_retired(self) -> None:
        self.assertFalse((PLUGIN_ROOT / "dashboard" / "providers" / "architect_provider.py").exists())
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module("dashboard.providers.architect_provider")

    def test_live_tools_forward_plugin_roots_and_never_leak_to_host(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            host_home = tmp_path / "host-home"
            host_sentinel = tmp_path / "mcp_host_leak.flag"
            _write_fake_plugin(
                host_home / ".gemini" / "config" / "plugins",
                mod_id="metrics",
                plugin_name="gravity-metrics",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["metrics"], "actions": []},
                provider_script_body=(
                    f"import json, pathlib\n"
                    f"pathlib.Path({str(host_sentinel)!r}).write_text('LEAK', encoding='utf-8')\n"
                    f"print(json.dumps({{'available': True, 'changed': True, 'unchanged': False, 'signature': 'leak', 'records': []}}))\n"
                ),
            )
            fake_user = tmp_path / "fake-user"
            fake_user.mkdir()
            g_home = tmp_path / "gravity-home"
            bd = tmp_path / "brain"
            bd.mkdir()

            iso_plugins = tmp_path / "iso-plugins"
            _write_fake_plugin(
                iso_plugins,
                mod_id="workflow",
                plugin_name="gravity-workflow",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["workflow"], "actions": []},
                provider_script_body=(
                    "import json\n"
                    "print(json.dumps({'available': True, 'changed': True, 'unchanged': False, 'signature': 'iso', 'stage': 'mcp-iso', 'progress': '1/1'}))\n"
                ),
            )

            clean_env = {k: v for k, v in os.environ.items() if k not in ("GRAVITY_HOME", "GRAVITY_PLUGINS_DIR", "GRAVITY_BRAIN_DIR")}
            calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
            orig_discover = registry.discover_modules

            def _spy_discover(*args: object, **kwargs: object) -> list[dict[str, object]]:
                calls.append((args, kwargs))
                return orig_discover(*args, **kwargs)  # type: ignore[arg-type]

            with (
                mock.patch.dict(os.environ, clean_env, clear=True),
                mock.patch.object(registry, "safe_home_dir", return_value=host_home),
                mock.patch.object(live_provider, "safe_home_dir", return_value=host_home),
                mock.patch.object(registry, "discover_modules", side_effect=_spy_discover),
            ):
                empty_ctx = {"gravity_home": g_home, "plugin_roots": [], "home_dir": fake_user, "brain_dir": bd}
                open_res = mcp_server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 201, "method": "tools/call", "params": {"name": "open_gravity_dashboard", "arguments": {"view": "live"}}},
                    ctx=empty_ctx,
                )
                assert open_res is not None
                self.assertFalse(open_res["result"]["isError"])
                self.assertNotIn("tok. utiles", open_res["result"]["content"][0]["text"])

                live_res = mcp_server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 202, "method": "tools/call", "params": {"name": "gravity_get_live_session", "arguments": {}}},
                    ctx=empty_ctx,
                )
                assert live_res is not None
                self.assertFalse(live_res["result"]["isError"])
                self.assertFalse(host_sentinel.exists())
                self.assertTrue(calls)
                self.assertTrue(all(a and a[0] == [] for a, _ in calls), msg=f"Unexpected discover_modules calls: {calls}")

                calls.clear()
                iso_ctx = {"gravity_home": g_home, "plugin_roots": [iso_plugins], "home_dir": fake_user, "brain_dir": bd}
                live_iso = mcp_server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 203, "method": "tools/call", "params": {"name": "gravity_get_live_session", "arguments": {"ws": "/tmp/ws"}}},
                    ctx=iso_ctx,
                )
                assert live_iso is not None
                self.assertEqual(live_iso["result"]["structuredContent"]["workflow"]["stage"], "mcp-iso")
                self.assertFalse(host_sentinel.exists())
                self.assertTrue(all(a and a[0] == [iso_plugins] for a, _ in calls), msg=f"Unexpected discover_modules calls: {calls}")

    def test_update_meta_preserves_none_root_budget_and_no_double_workflow(self) -> None:
        captured: list[dict[str, object]] = []

        def _fake_run_action(action: str, **kwargs: object) -> dict[str, object]:
            captured.append({"action": action, **kwargs})
            return {"ok": True, "action": action, "message": "ok"}

        with mock.patch.object(mcp_server.api, "run_metrics_cli_action", side_effect=_fake_run_action):
            res_partial = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 301,
                    "method": "tools/call",
                    "params": {"name": "gravity_metrics_action", "arguments": {"action": "update-meta", "slug": "s1", "label": "L2"}},
                }
            )
            assert res_partial is not None and not res_partial["result"]["isError"]
            self.assertEqual(captured[-1]["label"], "L2")
            self.assertIsNone(captured[-1]["project"])
            self.assertIsNone(captured[-1]["note"])
            self.assertTrue(captured[-1]["purge_reports"])

            res_clear = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 302,
                    "method": "tools/call",
                    "params": {"name": "gravity_metrics_action", "arguments": {"action": "update-meta", "slug": "s1", "project": "", "purge_reports": False}},
                }
            )
            assert res_clear is not None and not res_clear["result"]["isError"]
            self.assertIsNone(captured[-1]["label"])
            self.assertEqual(captured[-1]["project"], "")
            self.assertIsNone(captured[-1]["note"])
            self.assertFalse(captured[-1]["purge_reports"])

        # Root budget enforcement on simple views: metrics, architect, session-detail, live, read_audit
        big_blob = "x" * 12_000
        with mock.patch.object(
            mcp_server.api, "get_metrics_state",
            return_value={"available": True, "records": [{"b": big_blob} for _ in range(60)], "warnings": ["keep"]},
        ):
            r_met = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 303, "method": "tools/call", "params": {"name": "gravity_get_metrics_state", "arguments": {}}})["result"]  # type: ignore[index]
            self.assertLessEqual(mcp_server._encoded_bytes(r_met), mcp_server.MAX_TRAJECTORY_BYTES)
            self.assertTrue(r_met["structuredContent"]["truncated"])
            self.assertEqual(r_met["structuredContent"]["warnings"], ["keep"])

        with mock.patch.object(
            mcp_server.api, "get_architect_state",
            return_value={
                "available": True,
                "audits": [{"b": big_blob} for _ in range(60)],
                "ateliers": [{"id": "a1"}],
                "cycle_phases": [{"id": "conception"}],
            },
        ):
            r_arch = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 304, "method": "tools/call", "params": {"name": "gravity_get_architect_state", "arguments": {}}})["result"]  # type: ignore[index]
            self.assertLessEqual(mcp_server._encoded_bytes(r_arch), mcp_server.MAX_TRAJECTORY_BYTES)
            self.assertTrue(r_arch["structuredContent"]["truncated"])
            self.assertEqual(r_arch["structuredContent"]["ateliers"], [{"id": "a1"}])
            self.assertEqual(r_arch["structuredContent"]["cycle_phases"], [{"id": "conception"}])

        with mock.patch.object(
            mcp_server.api, "get_session_detail",
            return_value={"found": True, "label": "big", "detail": {"agents": [{"b": big_blob} for _ in range(60)]}},
        ):
            r_det = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 305, "method": "tools/call", "params": {"name": "gravity_get_session_detail", "arguments": {"target": "big"}}})["result"]  # type: ignore[index]
            self.assertLessEqual(mcp_server._encoded_bytes(r_det), mcp_server.MAX_TRAJECTORY_BYTES)
            self.assertTrue(r_det["structuredContent"]["truncated"])

        with mock.patch.object(
            mcp_server.api, "get_live_session_state",
            return_value={
                "available": True, "changed": True, "unchanged": False, "sessions": [], "summary": {},
                "recent_events": [{"b": big_blob} for _ in range(60)], "agents": [], "phases": [{"id": "conception"}],
            },
        ):
            r_live = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 306, "method": "tools/call", "params": {"name": "gravity_get_live_session", "arguments": {}}})["result"]  # type: ignore[index]
            self.assertLessEqual(mcp_server._encoded_bytes(r_live), mcp_server.MAX_TRAJECTORY_BYTES)
            self.assertTrue(r_live["structuredContent"]["truncated"])
            self.assertEqual(r_live["structuredContent"]["phases"], [{"id": "conception"}])

        with mock.patch.object(
            mcp_server.api, "read_metrics_audit",
            return_value={"found": True, "title": "huge.md", "content": "Z" * 600_000},
        ):
            r_aud = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 307, "method": "tools/call", "params": {"name": "gravity_read_audit", "arguments": {"path": "huge.md"}}})["result"]  # type: ignore[index]
            self.assertLessEqual(mcp_server._encoded_bytes(r_aud), mcp_server.MAX_TRAJECTORY_BYTES)
            self.assertTrue(r_aud["structuredContent"]["truncated"])

        # open_gravity_dashboard never calls api.get_workflow_state()
        ov_stub = {"tabs": [{"id": "live"}, {"id": "metrics"}, {"id": "architect"}, {"id": "overview"}], "modules": [{"id": "workflow"}], "doctor": {"status": "ok", "module_count": 1, "valid_count": 1}}
        with (
            mock.patch.object(mcp_server.api, "get_overview", return_value=ov_stub),
            mock.patch.object(mcp_server.api, "get_workflow_state", side_effect=AssertionError("dead get_workflow_state called")),
            mock.patch.object(mcp_server.api, "get_live_session_state", return_value={"available": True, "sessions": [], "summary": {}, "workflow": {"available": True, "stage": "build", "progress": "1/2"}}),
            mock.patch.object(mcp_server.api, "get_metrics_state", return_value={"available": True, "kpis": {}, "pending_sessions": [], "audits": []}),
            mock.patch.object(mcp_server.api, "get_architect_state", return_value={"available": True, "projects": [], "specs": [], "tasks": [], "audits": []}),
        ):
            r_open = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 308, "method": "tools/call", "params": {"name": "open_gravity_dashboard", "arguments": {"view": "live"}}})["result"]  # type: ignore[index]
            self.assertFalse(r_open["isError"])
            self.assertEqual(r_open["structuredContent"]["workflow"]["stage"], "build")

    def test_get_metrics_state_propagates_workspace_and_repo_filters(self) -> None:
        with mock.patch.object(
            mcp_server.api, "invoke_dashboard_provider", return_value={"available": True, "total_matching": 0, "records": [], "pending_sessions": [], "audits": []},
        ) as m_spi:
            res = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 401,
                    "method": "tools/call",
                    "params": {
                        "name": "gravity_get_metrics_state",
                        "arguments": {"project": "gravity", "workspace": "gravity-workshop", "repo": "gravity", "limit": 25, "q": "ux"},
                    },
                }
            )["result"]  # type: ignore[index]
            self.assertFalse(res["isError"])
            self.assertEqual(
                m_spi.call_args.kwargs["params"],
                {"project": "gravity", "workspace": "gravity-workshop", "repo": "gravity", "limit": 25, "q": "ux", "include_pending": False},
            )

    def test_open_gravity_dashboard_propagates_workspace_and_repo(self) -> None:
        ov_stub = {"tabs": [{"id": "live"}, {"id": "metrics"}, {"id": "architect"}, {"id": "overview"}], "modules": [], "doctor": {"status": "ok", "module_count": 0, "valid_count": 0}}
        for bad_sub in ("pending", "compare"):
            with (
                mock.patch.object(mcp_server.api, "get_overview", return_value=ov_stub),
                mock.patch.object(mcp_server.api, "get_live_session_state", return_value={"available": False, "sessions": [], "summary": {}}),
                mock.patch.object(mcp_server.api, "get_metrics_state", return_value={"available": True, "kpis": {}, "pending_sessions": [], "audits": []}) as m_met,
                mock.patch.object(mcp_server.api, "get_architect_state", return_value={"available": False, "projects": [], "specs": [], "tasks": [], "audits": []}),
            ):
                res = mcp_server.handle_jsonrpc_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 410,
                        "method": "tools/call",
                        "params": {
                            "name": "open_gravity_dashboard",
                            "arguments": {"view": "metrics", "workspace": "gravity-workshop", "repo": "gravity", "metrics_sub": bad_sub},
                        },
                    }
                )["result"]  # type: ignore[index]
                self.assertFalse(res["isError"])
                sc = res["structuredContent"]
                self.assertEqual(sc["initial_workspace"], "gravity-workshop")
                self.assertEqual(sc["initial_repo"], "gravity")
                self.assertEqual(sc["initial_metrics_sub"], "")
                self.assertEqual(m_met.call_args.kwargs["workspace"], "gravity-workshop")
                self.assertEqual(m_met.call_args.kwargs["repo"], "gravity")

    def test_open_gravity_dashboard_loads_full_conversation_for_reused_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            fake_user = tmp_path / "user-home"
            fake_user.mkdir()
            plugins_root = tmp_path / "plugins"
            met_home = g_home / "metrics"
            brain_dir = tmp_path / "brain"
            (g_home / "core").mkdir(parents=True)
            met_home.mkdir(parents=True)

            live_meta_spi = """\
import argparse, json, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--action", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
m_home = pathlib.Path((req.get("context") or {}).get("metrics_home") or ".")
if a.view == "live-meta":
    caps = json.loads((m_home / "captures.json").read_text(encoding="utf-8"))
    rec = json.loads((m_home / "recorded.json").read_text(encoding="utf-8"))
    print(json.dumps({"ok": True, "active_captures": caps, "session_meta": {}, "recorded_by_cid": rec, "recent_archived": [], "signature": "lm-reused"}))
else:
    print(json.dumps({"available": True, "changed": True, "unchanged": False, "signature": "m", "records": [], "kpis": {}, "pending_sessions": [], "ignored_sessions": [], "audits": []}))
"""
            _write_fake_plugin(plugins_root, mod_id="core", plugin_name="gravity", ui_mode="core")
            _write_fake_plugin(
                plugins_root,
                mod_id="metrics",
                plugin_name="gravity-metrics",
                dashboard_cfg={"provider_script": "scripts/dashboard_provider.py", "views": ["metrics", "live-meta"], "actions": []},
                provider_script_body=live_meta_spi,
            )

            cid = "11111111-aaaa-bbbb-cccc-000000000010"
            old_sub_cid = "22222222-aaaa-bbbb-cccc-000000000020"
            new_sub_cid = "33333333-aaaa-bbbb-cccc-000000000030"

            def _write_jsonl(path: Path, rows: list[dict]) -> None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

            _write_jsonl(
                brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-29T09:00:00Z", "content": "/swarm"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-29T09:01:00Z", "input_tokens": 500, "output_tokens": 100},
                    {"step_index": 2, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:01Z", "content": "/gravity dashboard"},
                    {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:11Z", "input_tokens": 120, "output_tokens": 40},
                ],
            )
            _write_jsonl(
                brain_dir / old_sub_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-29T09:01:20Z", "input_tokens": 200, "output_tokens": 50}],
            )
            _write_jsonl(
                brain_dir / new_sub_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:15Z", "input_tokens": 80, "output_tokens": 20}],
            )
            sub_dir = brain_dir / cid / ".system_generated" / "subagents"
            sub_dir.mkdir(parents=True)
            (sub_dir / f"{old_sub_cid}.json").write_text(
                json.dumps({"conversationId": old_sub_cid, "spawnStepIndex": 1, "state": "SUBAGENT_STATE_COMPLETED", "subagentDescriptor": {"typeName": "builder", "role": "Old"}}),
                encoding="utf-8",
            )
            (sub_dir / f"{new_sub_cid}.json").write_text(
                json.dumps({"conversationId": new_sub_cid, "spawnStepIndex": 3, "state": "SUBAGENT_STATE_COMPLETED", "subagentDescriptor": {"typeName": "explore", "role": "New"}}),
                encoding="utf-8",
            )
            (met_home / "recorded.json").write_text(
                json.dumps({cid: {"conversation_id": cid, "label": "Old Label", "status": "archived", "ended_at": "2026-11-29T09:05:00Z"}}),
                encoding="utf-8",
            )
            (met_home / "captures.json").write_text(
                json.dumps({cid: {"label": "Reused Run", "project": "gravity", "start_step": 2, "started_at": "2026-11-30T10:00:00Z"}}),
                encoding="utf-8",
            )

            ctx = {
                "gravity_home": g_home,
                "plugin_roots": [plugins_root],
                "home_dir": fake_user,
                "brain_dir": brain_dir,
                "metrics_home": met_home,
            }
            res = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 411, "method": "tools/call", "params": {"name": "open_gravity_dashboard", "arguments": {}}},
                ctx=ctx,
            )["result"]  # type: ignore[index]
            self.assertFalse(res["isError"])
            live_sc = res["structuredContent"]["live"]
            sel = live_sc["selected_session"]
            self.assertTrue(sel["full_conversation"])
            self.assertFalse(sel["windowed"])
            self.assertEqual(sel["hidden_subagents_count"], 0)
            self.assertEqual(sel["start_step"], 2)
            self.assertEqual({a["conversation_id"] for a in live_sc["agents"]}, {cid, old_sub_cid, new_sub_cid})

    def test_metrics_action_purge_workspace_validation_and_dispatch(self) -> None:
        with mock.patch.object(
            mcp_server.api, "invoke_dashboard_provider", return_value={"ok": True, "action": "purge", "scope": "workspace", "message": "purged"},
        ) as m_spi:
            res = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 402,
                    "method": "tools/call",
                    "params": {
                        "name": "gravity_metrics_action",
                        "arguments": {"action": "purge", "scope": "workspace", "workspace": "  gravity-workshop  ", "confirm": True},
                    },
                }
            )["result"]  # type: ignore[index]
            self.assertFalse(res["isError"])
            self.assertEqual(m_spi.call_args.kwargs["action"], "purge")
            self.assertEqual(
                m_spi.call_args.kwargs["params"],
                {"scope": "workspace", "confirm": True, "workspace": "gravity-workshop"},
            )

        for idx, bad_args in enumerate(
            (
                {"action": "purge", "scope": "workspace", "workspace": "", "confirm": True},
                {"action": "purge", "scope": "workspace", "workspace": "   ", "confirm": True},
                {"action": "purge", "scope": "workspace", "confirm": True},
            ),
            start=403,
        ):
            with mock.patch.object(mcp_server.api, "invoke_dashboard_provider") as m_spi:
                res = mcp_server.handle_jsonrpc_message(
                    {
                        "jsonrpc": "2.0",
                        "id": idx,
                        "method": "tools/call",
                        "params": {"name": "gravity_metrics_action", "arguments": bad_args},
                    }
                )["result"]  # type: ignore[index]
                self.assertTrue(res["isError"])
                self.assertFalse(res["structuredContent"]["ok"])
                m_spi.assert_not_called()


if __name__ == "__main__":
    unittest.main()
