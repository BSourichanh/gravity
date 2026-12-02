"""Isolated unit tests for live_provider, live_progress, generic_provider SPI-1, and metrics SPI-1 actions/audits."""

from __future__ import annotations

from datetime import datetime, timezone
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

from _shared.signal_bus import publish_signal  # noqa: E402
from core.registry import write_modules_registry  # noqa: E402
from dashboard import api  # noqa: E402
from dashboard.providers import generic_provider, live_progress, live_provider  # noqa: E402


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
        "GRAVITY_BRAIN_DIR",
    ):
        env.pop(key, None)
    return env


def _write_jsonl(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(it) + "\n" for it in items), encoding="utf-8")


def _write_spi_plugin(
    plugins_root: Path,
    *,
    mod_id: str,
    plugin_name: str,
    script_body: str,
    views: list[str],
    actions: list[str],
) -> Path:
    mod_dir = plugins_root / plugin_name
    (mod_dir / "config").mkdir(parents=True, exist_ok=True)
    (mod_dir / "scripts").mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": plugin_name,
        "displayName": plugin_name.replace("-", " ").title(),
        "version": "0.3.0",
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
        "role": f"Role {mod_id}",
        "storage": {"subdir": mod_id, "env_override": f"GRAVITY_{mod_id.upper()}_HOME"},
        "commands": [f"/{plugin_name}"],
        "capabilities": ["spi-1"],
        "ui": {"mode": "mcp-app", "target": "gravity"},
        "signals": {"produces": [], "consumes": []},
        "dashboard": {
            "provider_script": "scripts/dashboard_provider.py",
            "views": views,
            "actions": actions,
        },
    }
    (mod_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8", newline="\n")
    (mod_dir / "config" / "module.json").write_text(json.dumps(contract), encoding="utf-8", newline="\n")
    (mod_dir / "scripts" / "dashboard_provider.py").write_text(script_body, encoding="utf-8", newline="\n")
    return mod_dir


_LIVE_META_SPI_SCRIPT = """\
import argparse, hashlib, json, os, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
ctx = req.get("context") or {}
if a.view == "live-meta":
    m_raw = ctx.get("metrics_home") or os.environ.get("GRAVITY_METRICS_HOME") or ""
    if not m_raw:
        g_raw = os.environ.get("GRAVITY_HOME") or ""
        m_raw = str(pathlib.Path(g_raw) / "metrics") if g_raw else "."
    m_home = pathlib.Path(m_raw)
    cap_f, meta_f = m_home / "active_captures.json", m_home / "session_meta.json"
    caps = json.loads(cap_f.read_text(encoding="utf-8")).get("captures", {}) if cap_f.is_file() else {}
    meta = json.loads(meta_f.read_text(encoding="utf-8")).get("sessions", {}) if meta_f.is_file() else {}
    sig = hashlib.sha256(json.dumps({"c": caps, "m": meta}, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    print(json.dumps({"ok": True, "active_captures": caps, "session_meta": meta, "signature": sig}))
else:
    print(json.dumps({"available": True, "changed": True, "unchanged": False, "signature": "met-stub", "records": []}))
"""

_WF_LIVE_SPI_SCRIPT = """\
import argparse, json, os, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
ctx = req.get("context") or {}
ws = str((req.get("params") or {}).get("ws") or "").strip()
wf_raw = ctx.get("workflow_home") or os.environ.get("GRAVITY_WORKFLOW_HOME") or ""
if not wf_raw:
    g_raw = os.environ.get("GRAVITY_HOME") or ""
    wf_raw = str(pathlib.Path(g_raw) / "workflow") if g_raw else "."
wf_home = pathlib.Path(wf_raw)
reg_f = wf_home / "live_workspaces.json"
if reg_f.is_file():
    entries = json.loads(reg_f.read_text(encoding="utf-8")).get("workspaces") or []
    for entry in entries:
        wp = str(entry.get("workspace_path") or "")
        sp = pathlib.Path(str(entry.get("state_path") or ""))
        if sp.is_file() and (not ws or wp == ws or pathlib.Path(wp).name == ws):
            st = json.loads(sp.read_text(encoding="utf-8"))
            print(json.dumps({"available": True, "changed": True, "unchanged": False, "signature": f"wf:{st.get('stage')}:{st.get('progress')}", **st}))
            sys.exit(0)
print(json.dumps({"available": False, "changed": True, "unchanged": False, "signature": "wf-idle", "stage": "idle", "progress": "0/0", "tasks": [], "events": []}))
"""


class TestLiveProvider(unittest.TestCase):
    def setUp(self) -> None:
        live_provider.reset_live_cache()

    def test_incremental_offset_read_and_since_signature(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "11111111-2222-3333-4444-555555555555"
            tpath = brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl"
            initial_steps = [
                {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T10:00:00Z", "content": "/gravity-workflow go"},
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "created_at": "2026-11-25T10:00:02Z",
                    "model": "gemini-4-neon-high",
                    "input_tokens": 1000,
                    "cache_read_tokens": 3000,
                    "output_tokens": 200,
                    "thinking": "x" * 80,
                    "tool_calls": [{"name": "read_file", "args": {"Path": "README.md"}}],
                },
            ]
            _write_jsonl(tpath, initial_steps)

            st1 = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
            self.assertTrue(st1["available"])
            self.assertTrue(st1["changed"])
            self.assertEqual(st1["summary"]["llm_calls"], 1)
            self.assertEqual(st1["summary"]["thinking_est_tokens"], 20)
            self.assertEqual(st1["workflow"]["progress"], "0/0")
            bytes_first = live_provider.get_live_cache_stats()["bytes_read"]
            self.assertGreater(bytes_first, 0)

            unchanged = api.get_live_session_state(
                since_signature=st1["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home
            )
            self.assertEqual(unchanged, {"changed": False, "unchanged": True, "signature": st1["signature"]})
            self.assertEqual(live_provider.get_live_cache_stats()["bytes_read"], bytes_first)

            extra_line = (
                json.dumps(
                    {
                        "step_index": 2,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": "2026-11-25T10:00:05Z",
                        "model": "gemini-4-neon-high",
                        "input_tokens": 500,
                        "cache_read_tokens": 4000,
                        "output_tokens": 100,
                        "thinking": "y" * 40,
                        "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/a.py"}}],
                    }
                )
                + "\n"
            )
            with tpath.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(extra_line)

            st2 = api.get_live_session_state(
                since_signature=st1["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home
            )
            self.assertTrue(st2["changed"])
            self.assertEqual(st2["summary"]["llm_calls"], 2)
            self.assertEqual(st2["summary"]["thinking_est_tokens"], 30)
            bytes_second = live_provider.get_live_cache_stats()["bytes_read"]
            self.assertEqual(bytes_second - bytes_first, len(extra_line.encode("utf-8")))

    def test_swarm_subagents_workspace_normalization_and_workflow_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            atelier = tmp_path / "gravity-workshop"
            (atelier / "specs").mkdir(parents=True)
            (atelier / "projects.json").write_text("{}", encoding="utf-8")

            root_cid = "aaaaaaaa-1111-2222-3333-444444444444"
            worker_cid = "bbbbbbbb-1111-2222-3333-444444444444"
            rev_cid = "cccccccc-1111-2222-3333-444444444444"

            m_home.mkdir(parents=True)
            (m_home / "session_meta.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "sessions": {
                            root_cid: {"cwd": str(atelier), "project": "gravity-workshop"},
                            worker_cid: {"cwd": str(atelier), "project": "gravity-workshop"},
                        },
                    }
                ),
                encoding="utf-8",
            )
            (m_home / "active_captures.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "captures": {root_cid: {"label": "live-cap", "project": "gravity-workshop", "start_step": 0}},
                    }
                ),
                encoding="utf-8",
            )

            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T11:00:00Z", "model": "gemini-4-hydrogen-high", "input_tokens": 1000, "cache_read_tokens": 2000, "output_tokens": 100}],
            )
            _write_jsonl(
                brain / worker_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{
                    "step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T11:00:10Z",
                    "model": "gemini-4-hydrogen-high", "input_tokens": 800, "cache_read_tokens": 1200, "output_tokens": 300,
                    "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/gravity-worktrees/gravity-w1/plugin/dashboard/api.py"}}],
                }],
            )
            _write_jsonl(
                brain / rev_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{
                    "step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T11:00:20Z",
                    "model": "gemini-4-neon-high", "input_tokens": 400, "cache_read_tokens": 600, "output_tokens": 50,
                    "tool_calls": [{"name": "read_file", "args": {"Path": "/tmp/gravity-metrics/plugin/scripts/cli.py"}}],
                }],
            )

            sg_root = brain / root_cid / ".system_generated"
            (sg_root / "swarm").mkdir(parents=True)
            (sg_root / "subagents").mkdir(parents=True)
            (sg_root / "swarm" / "members.json").write_text(
                json.dumps(
                    {
                        "title": "Wave 1",
                        "members": {
                            "coordinator": {"conversation_id": root_cid, "role": "coordinator", "phase": "RUNNING", "wake_mode": "mentions", "model": "gemini-4-hydrogen-high"},
                            "core-w1": {"conversation_id": worker_cid, "role": "worker", "phase": "RUNNING", "wake_mode": "working", "model": "gemini-4-hydrogen-high"},
                        },
                    }
                ),
                encoding="utf-8",
            )
            (sg_root / "swarm" / "plan.json").write_text(
                json.dumps({"goal": {"title": "Unified Dashboard"}, "tasks": {"core-w1": "Implement live provider"}}),
                encoding="utf-8",
            )
            _write_jsonl(
                sg_root / "swarm" / "board.jsonl",
                [{"seq": 1, "agent": "core-w1", "text": "Working on live_provider", "time": "2026-11-25 11:00:15", "kind": "update"}],
            )
            (sg_root / "subagents" / f"{worker_cid}.json").write_text(
                json.dumps({"conversationId": worker_cid, "subagentDescriptor": {"typeName": "worker", "role": "Swarm Worker (core-w1)"}, "state": "SUBAGENT_STATE_ALIVE", "workspaceUris": [atelier.as_uri()]}),
                encoding="utf-8",
            )
            (sg_root / "subagents" / f"{rev_cid}.json").write_text(
                json.dumps({"conversationId": rev_cid, "subagentDescriptor": {"typeName": "explore", "role": "CLI Reader"}, "state": "SUBAGENT_STATE_COMPLETED", "workspaceUris": [atelier.as_uri()]}),
                encoding="utf-8",
            )

            wf_home.mkdir(parents=True)
            ws_state_file = wf_home / "workspaces" / "gravity-workshop" / "live_state.json"
            ws_state_file.parent.mkdir(parents=True)
            ws_state_file.write_text(
                json.dumps({"stage": "build", "progress": "4/8", "preset_profile": "standard"}),
                encoding="utf-8",
            )
            (wf_home / "live_workspaces.json").write_text(
                json.dumps({"workspaces": [{"workspace_path": str(atelier), "state_path": str(ws_state_file), "updated_at": "2026-11-25T11:00:25Z"}]}),
                encoding="utf-8",
            )
            plugins_root = tmp_path / "plugins"
            _write_spi_plugin(
                plugins_root, mod_id="metrics", plugin_name="gravity-metrics",
                script_body=_LIVE_META_SPI_SCRIPT, views=["metrics", "live-meta"], actions=[],
            )
            _write_spi_plugin(
                plugins_root, mod_id="workflow", plugin_name="gravity-workflow",
                script_body=_WF_LIVE_SPI_SCRIPT, views=["workflow"], actions=[],
            )

            state = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertEqual([s["conversation_id"] for s in state["sessions"]], [root_cid])
            self.assertEqual(state["workflow"]["stage"], "build")
            self.assertEqual(state["workflow"]["progress"], "4/8")
            self.assertTrue(state["workflow"]["is_active"])
            self.assertEqual(state["selected_session"]["session_started_at"], "2026-11-25T11:00:00Z")
            self.assertEqual(state["selected_session"]["session_last_ts"], "2026-11-25T11:00:20Z")

            by_id = {a["id"]: a for a in state["agents"]}
            self.assertEqual(set(by_id.keys()), {"coordinator", "core-w1", f"sub-{rev_cid[:8]}"})
            self.assertEqual(by_id["coordinator"]["started_at"], "2026-11-25T11:00:00Z")
            self.assertEqual(by_id["coordinator"]["workspace"], "gravity-workshop")
            self.assertEqual(by_id["coordinator"]["workspace_kind"], "atelier")
            self.assertEqual(by_id["core-w1"]["status"], "active")
            self.assertEqual(by_id["core-w1"]["workspace"], "gravity")
            self.assertEqual(by_id["core-w1"]["workspace_kind"], "code")
            self.assertEqual(by_id["core-w1"]["task_title"], "Implement live provider")
            self.assertEqual(by_id[f"sub-{rev_cid[:8]}"]["status"], "done")
            self.assertEqual(by_id[f"sub-{rev_cid[:8]}"]["workspace"], "gravity-metrics")
            self.assertTrue(any(ev["kind"] == "board" for ev in state["recent_events"]))

    def test_excludes_run_workflow_children_without_bytes_read_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "11111111-aaaa-bbbb-cccc-111111111111"
            wf_task_cid = "33333333-aaaa-bbbb-cccc-333333333333"
            wf_msg_cid = "44444444-aaaa-bbbb-cccc-444444444444"
            read_json_cid = "55555555-aaaa-bbbb-cccc-555555555555"

            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T10:00:00Z", "content": "/gravity-workflow Orchestrate wave"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 200, "cache_read_tokens": 0, "output_tokens": 50},
                ],
            )
            _write_jsonl(
                brain / wf_task_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T10:02:00Z", "content": "wf task child"}],
            )
            _write_jsonl(
                brain / wf_msg_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T10:03:00Z", "content": "wf msg child"}],
            )
            _write_jsonl(
                brain / read_json_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T10:04:00Z", "content": "/gravity-workflow independent session"}],
            )

            sg_root = brain / root_cid / ".system_generated"
            (sg_root / "tasks").mkdir(parents=True)
            (sg_root / "tasks" / "task-1.log").write_text(f"[agent:builder] started ({wf_task_cid})\n", encoding="utf-8")
            (sg_root / "messages").mkdir(parents=True)
            (sg_root / "messages" / "m1.json").write_text(
                json.dumps({"tool": "run_workflow", "content": f"[agent:reviewer] done ({wf_msg_cid})"}), encoding="utf-8"
            )
            (sg_root / "messages" / "read.json").write_text(
                json.dumps({"tool": "run_workflow", "content": f"[agent:ignored] ({read_json_cid})"}), encoding="utf-8"
            )

            st = api.get_live_session_state(
                session_id=root_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home
            )
            self.assertEqual({s["conversation_id"] for s in st["sessions"]}, {read_json_cid, root_cid})
            self.assertEqual(st["selected_session"]["conversation_id"], root_cid)
            agent_cids = {a["conversation_id"] for a in st["agents"]}
            self.assertEqual(agent_cids, {root_cid, wf_task_cid, wf_msg_cid})
            self.assertNotIn(read_json_cid, agent_cids)
            self.assertFalse(hasattr(live_provider, "_BRIDGE_SNIFF_CACHE"))
            self.assertGreater(len(live_provider._WF_CHILD_CACHE), 0)

            st_auto = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
            auto_cids = [s["conversation_id"] for s in st_auto["sessions"]]
            self.assertEqual(set(auto_cids), {read_json_cid, root_cid})
            self.assertNotIn(wf_task_cid, auto_cids)
            self.assertNotIn(wf_msg_cid, auto_cids)

            bytes_before = live_provider.get_live_cache_stats()["bytes_read"]
            tpath = brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl"
            extra = json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "input_tokens": 10}) + "\n"
            with tpath.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(extra)
            api.get_live_session_state(
                session_id=root_cid, since_signature=st["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home
            )
            bytes_after = live_provider.get_live_cache_stats()["bytes_read"]
            self.assertEqual(bytes_after - bytes_before, len(extra.encode("utf-8")))

            live_provider.reset_live_cache()
            self.assertEqual(live_provider._WF_CHILD_CACHE, {})

    def test_freshness_filtering_archived_via_signal_bus_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            fresh_cid = "11111111-0000-0000-0000-000000000001"
            arch_cid = "22222222-0000-0000-0000-000000000002"
            stale_cid = "33333333-0000-0000-0000-000000000003"
            cap_stale_cid = "44444444-0000-0000-0000-000000000004"

            for cid in (fresh_cid, arch_cid, stale_cid, cap_stale_cid):
                _write_jsonl(
                    brain / cid / ".system_generated" / "logs" / "transcript.jsonl",
                    [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2020-01-01T00:00:00Z", "content": f"/gravity-workflow {cid}"}],
                )

            now_ns = int((brain / fresh_cid / ".system_generated" / "logs" / "transcript.jsonl").stat().st_mtime_ns)
            old_ns = now_ns - int(8 * 3600 * 1e9)
            for cid in (stale_cid, cap_stale_cid):
                tp = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
                os.utime(tp, ns=(old_ns, old_ns))
                os.utime(brain / cid, ns=(old_ns, old_ns))

            ended_iso = datetime.fromtimestamp((now_ns / 1e9) + 10, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            publish_signal(
                "session-metrics",
                "archive-index",
                "gravity-metrics",
                {"archived_cids": {arch_cid: {"status": "archived", "ended_at": ended_iso}}},
                sample_count=1,
                window_size=1,
                gravity_home=g_home,
            )
            (m_home / "active_captures.json").write_text(
                json.dumps({"schema_version": 1, "captures": {cap_stale_cid: {"label": "cap-stale", "start_step": 0}}}),
                encoding="utf-8",
            )
            plugins_root = tmp_path / "plugins"
            _write_spi_plugin(
                plugins_root, mod_id="metrics", plugin_name="gravity-metrics",
                script_body=_LIVE_META_SPI_SCRIPT, views=["metrics", "live-meta"], actions=[],
            )

            st1 = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertEqual([s["conversation_id"] for s in st1["sessions"]], [cap_stale_cid, fresh_cid, arch_cid])
            self.assertEqual([s["category"] for s in st1["sessions"]], ["active", "recent", "archived"])
            self.assertFalse(st1["sessions"][0]["archived"])
            self.assertFalse(st1["sessions"][1]["archived"])
            self.assertTrue(st1["sessions"][2]["archived"])

            (m_home / "active_captures.json").write_text(json.dumps({"schema_version": 1, "captures": {}}), encoding="utf-8")
            st_fresh = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertEqual([s["conversation_id"] for s in st_fresh["sessions"]], [fresh_cid, arch_cid])
            self.assertFalse(st_fresh["sessions"][0]["archived"])
            self.assertTrue(st_fresh["sessions"][1]["archived"])

            st_exp = api.get_live_session_state(
                session_id=arch_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertEqual([s["conversation_id"] for s in st_exp["sessions"]], [fresh_cid, arch_cid])
            self.assertEqual(st_exp["selected_session"]["conversation_id"], arch_cid)
            self.assertTrue(st_exp["selected_session"]["archived"])
            self.assertTrue(st_exp["selected_session"]["recorded"])
            self.assertFalse(st_exp["selected_session"]["is_live"])

            for cid_age in (fresh_cid, arch_cid):
                os.utime(brain / cid_age / ".system_generated" / "logs" / "transcript.jsonl", ns=(old_ns, old_ns))
                os.utime(brain / cid_age, ns=(old_ns, old_ns))
            st_none = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertFalse(st_none["available"])
            self.assertEqual(st_none["sessions"], [])

    def test_multi_category_selection_archive_only_wf_isolation_and_zero_metrics_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            active_cid = "11111111-aaaa-0000-0000-000000000001"
            recent_cid = "22222222-aaaa-0000-0000-000000000002"
            arch_disk_cid = "33333333-aaaa-0000-0000-000000000003"
            purged_cid = "44444444-aaaa-0000-0000-000000000004"
            purged_child_cid = "55555555-aaaa-0000-0000-000000000005"
            summary_only_cid = "66666666-aaaa-0000-0000-000000000006"

            for cid, path_arg in (
                (active_cid, "/tmp/gravity/plugin/app.py"),
                (recent_cid, "/tmp/gravity/plugin/other.py"),
                (arch_disk_cid, "/tmp/gravity/plugin/archived_work.py"),
            ):
                _write_jsonl(
                    brain / cid / ".system_generated" / "logs" / "transcript.jsonl",
                    [
                        {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-27T08:59:00Z", "content": f"/gravity-architect spec {cid}"},
                        {"step_index": 1, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-27T09:00:00Z", "content": f"/gravity-workflow {cid}"},
                        {
                            "step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-27T09:05:00Z",
                            "model": "gemini-4-neon-high", "input_tokens": 300, "cache_read_tokens": 700, "output_tokens": 100,
                            "tool_calls": [{"name": "edit_file", "args": {"Path": path_arg}}],
                        },
                    ],
                )
            arch_tp = brain / arch_disk_cid / ".system_generated" / "logs" / "transcript.jsonl"
            arch_mtime_s = arch_tp.stat().st_mtime_ns / 1e9
            # ended_at older than mtime - 120s, archived_at >= mtime -> must use max(ended_at, archived_at)
            ended_old = datetime.fromtimestamp(arch_mtime_s - 300, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            archived_now = datetime.fromtimestamp(arch_mtime_s + 5, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            purged_ts = datetime.fromtimestamp(arch_mtime_s - 120, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            (m_home / "active_captures.json").write_text(
                json.dumps({"schema_version": 1, "captures": {active_cid: {"label": "Active Run", "project": "gravity", "updated_at": archived_now}}}),
                encoding="utf-8",
            )
            (m_home / "session_meta.json").write_text(
                json.dumps({"schema_version": 1, "sessions": {active_cid: {"cwd": "/tmp/gravity", "project": "gravity"}, recent_cid: {"cwd": "/tmp/gravity", "project": "gravity"}}}),
                encoding="utf-8",
            )
            (m_home / "live_index.json").write_text(
                json.dumps({
                    "recorded_by_cid": {
                        arch_disk_cid: {
                            "conversation_id": arch_disk_cid, "label": "Arch Disk", "project": "gravity", "status": "archived",
                            "detail_slug": "arch-disk", "ended_at": ended_old, "archived_at": archived_now,
                            "total_tokens": 1100, "useful_tokens": 400, "agents": 1, "primary_model": "gemini-4-neon-high", "current_phase": "production",
                        },
                        purged_cid: {
                            "conversation_id": purged_cid, "label": "Purged Run", "project": "gravity", "status": "archived",
                            "detail_slug": "purged-run", "ended_at": purged_ts, "archived_at": purged_ts,
                            "total_tokens": 2000, "useful_tokens": 800, "agents": 2, "primary_model": "gemini-4-neon-high", "current_phase": "validation",
                        },
                        summary_only_cid: {
                            "conversation_id": summary_only_cid, "label": "Summary Only", "project": "gravity", "status": "archived",
                            "detail_slug": "summary-only", "ended_at": ended_old, "archived_at": ended_old,
                            "total_tokens": 500, "useful_tokens": 200, "agents": 1, "primary_model": "gemini-4-hydrogen-high", "current_phase": "conception",
                        },
                    },
                    "recent_archived": [
                        {
                            "conversation_id": arch_disk_cid, "label": "Arch Disk", "project": "gravity", "status": "archived",
                            "detail_slug": "arch-disk", "ended_at": ended_old, "archived_at": archived_now,
                        },
                        {
                            "conversation_id": purged_cid, "label": "Purged Run", "project": "gravity", "status": "archived",
                            "detail_slug": "purged-run", "ended_at": purged_ts, "archived_at": purged_ts,
                        },
                    ],
                    "details": {
                        purged_cid: {
                            "found": True, "source": "report_json", "summary_only": False, "slug": "purged-run",
                            "conversation_id": purged_cid, "label": "Purged Run",
                            "record": {"conversation_id": purged_cid, "label": "Purged Run", "project": "gravity", "detail_slug": "purged-run", "archived_at": purged_ts},
                            "detail": {
                                "root_conversation_id": purged_cid, "label": "Purged Run", "project": "gravity",
                                "summary": {"first_ts": "2026-11-26T10:00:00Z", "last_ts": "2026-11-26T10:05:00Z", "wall_clock_s": 300.0},
                                "agents": [
                                    {"conversation_id": purged_child_cid, "agent_id": "sub-rev", "role": "Reviewer", "type_name": "reviewer", "depth": 1, "parent_id": purged_cid, "source": "subagent", "input_tokens": 200, "cache_read_tokens": 400, "output_tokens": 50, "llm_calls": 1, "tool_calls_total": 1, "clean_termination": True, "first_ts": "2026-11-26T10:02:00Z", "last_ts": "2026-11-26T10:05:00Z", "lifespan_s": 180.0, "by_model": {"gemini-4-neon-high": {"calls": 1}}},
                                    {"conversation_id": purged_cid, "agent_id": "coordinator", "role": "Coordinator", "type_name": "coordinator", "category": "build", "depth": 0, "source": "root", "input_tokens": 400, "cache_read_tokens": 800, "output_tokens": 150, "llm_calls": 2, "tool_calls_total": 3, "clean_termination": True, "first_ts": "2026-11-26T10:00:00Z", "last_ts": "2026-11-26T10:04:00Z", "lifespan_s": 240.0, "by_model": {"gemini-4-neon-high": {"calls": 2}}},
                                ],
                            },
                            "warnings": [],
                        },
                        summary_only_cid: {
                            "found": True, "source": "history_fallback", "summary_only": True, "slug": "summary-only",
                            "conversation_id": summary_only_cid, "label": "Summary Only",
                            "record": {"conversation_id": summary_only_cid, "label": "Summary Only", "project": "gravity", "detail_slug": "summary-only", "total_tokens": 500, "useful_tokens": 200, "primary_model": "gemini-4-hydrogen-high", "current_phase": "conception", "ended_at": ended_old, "archived_at": ended_old},
                            "detail": {"conversation_id": summary_only_cid, "label": "Summary Only", "project": "gravity"},
                            "warnings": ["Rapport JSON détaillé absent ; résumé history_fallback."],
                        },
                    },
                }),
                encoding="utf-8",
            )

            wf_state_file = wf_home / "workspaces" / "gravity" / "live_state.json"
            wf_state_file.parent.mkdir(parents=True)
            wf_state_file.write_text(json.dumps({"stage": "build", "progress": "2/4"}), encoding="utf-8")
            (wf_home / "live_workspaces.json").write_text(
                json.dumps({"workspaces": [{"workspace_path": "/tmp/gravity", "state_path": str(wf_state_file)}]}),
                encoding="utf-8",
            )

            spi_script = """\
import argparse, json, os, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
ctx = req.get("context") or {}
m_home = pathlib.Path(ctx.get("metrics_home") or os.environ.get("GRAVITY_METRICS_HOME") or ".")
with (m_home / "views_called.log").open("a", encoding="utf-8") as fh:
    fh.write(a.view + "\\n")
idx = json.loads((m_home / "live_index.json").read_text(encoding="utf-8"))
if a.view == "live-meta":
    cap_f, meta_f = m_home / "active_captures.json", m_home / "session_meta.json"
    caps = json.loads(cap_f.read_text(encoding="utf-8")).get("captures", {}) if cap_f.is_file() else {}
    meta = json.loads(meta_f.read_text(encoding="utf-8")).get("sessions", {}) if meta_f.is_file() else {}
    print(json.dumps({"ok": True, "active_captures": caps, "session_meta": meta, "recorded_by_cid": idx["recorded_by_cid"], "recent_archived": idx["recent_archived"], "signature": "lm-1"}))
elif a.view == "session-detail":
    target = str((req.get("params") or {}).get("target") or "").strip()
    det = idx["details"].get(target)
    print(json.dumps(det if det else {"found": False, "target": target, "error": "not found"}))
else:
    print(json.dumps({"error": f"unexpected view {a.view}"}))
"""
            plugins_root = tmp_path / "plugins"
            _write_spi_plugin(plugins_root, mod_id="metrics", plugin_name="gravity-metrics", script_body=spi_script, views=["metrics", "live-meta", "session-detail"], actions=[])
            _write_spi_plugin(plugins_root, mod_id="workflow", plugin_name="gravity-workflow", script_body=_WF_LIVE_SPI_SCRIPT, views=["workflow"], actions=[])

            # 1. Default selection -> active_cid gets workflow state, full 4-session list, 0 view="metrics"
            st_def = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertEqual([s["conversation_id"] for s in st_def["sessions"]], [active_cid, recent_cid, arch_disk_cid, purged_cid])
            self.assertEqual(st_def["selected_session"]["conversation_id"], active_cid)
            self.assertEqual(st_def["selected_session"]["category"], "active")
            self.assertTrue(st_def["selected_session"]["is_live"])
            self.assertEqual(st_def["workflow"]["stage"], "build")

            # 2. Explicit recent_cid -> keeps all 4 sessions, isolates wf_state from active_cid
            st_rec = api.get_live_session_state(session_id=recent_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertEqual([s["conversation_id"] for s in st_rec["sessions"]], [active_cid, recent_cid, arch_disk_cid, purged_cid])
            self.assertEqual(st_rec["selected_session"]["conversation_id"], recent_cid)
            self.assertEqual(st_rec["selected_session"]["category"], "recent")
            self.assertFalse(st_rec["workflow"]["available"])
            self.assertEqual(st_rec["workflow"]["stage"], "idle")

            # 3. Explicit archived on disk -> metadata complete, wf_state isolated, root phase NOT overwritten to validation
            st_arch = api.get_live_session_state(session_id=arch_disk_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertEqual(len(st_arch["sessions"]), 4)
            sel_arch = st_arch["selected_session"]
            self.assertEqual((sel_arch["archived"], sel_arch["recorded"], sel_arch["detail_slug"], sel_arch["is_live"], sel_arch["archive_only"], sel_arch["category"], sel_arch["label"], sel_arch["project"]), (True, True, "arch-disk", False, False, "archived", "Arch Disk", "gravity"))
            self.assertEqual(sel_arch["updated_at"], archived_now)
            self.assertFalse(st_arch["workflow"]["available"])
            self.assertEqual(st_arch["agents"][0]["phase"], "production")

            # 4. Purged session (brain/<cid> absent) -> SPI-1 session-detail projection with archive_only=True
            st_ao = api.get_live_session_state(session_id=purged_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertTrue(st_ao["available"])
            self.assertTrue(st_ao["archive_only"])
            self.assertEqual(len(st_ao["sessions"]), 4)
            sel_ao = st_ao["selected_session"]
            self.assertEqual((sel_ao["archived"], sel_ao["recorded"], sel_ao["detail_slug"], sel_ao["is_live"], sel_ao["archive_only"], sel_ao["category"]), (True, True, "purged-run", False, True, "archived"))
            self.assertEqual(st_ao["agents"][0]["conversation_id"], purged_cid)
            self.assertEqual(st_ao["agents"][0]["phase"], "production")
            self.assertEqual(st_ao["agents"][1]["phase"], "validation")
            self.assertFalse(st_ao["workflow"]["available"])
            self.assertTrue(api.get_live_session_state(session_id=purged_cid, since_signature=st_ao["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])["unchanged"])

            # 5. Summary-only history_fallback via recorded_by_cid (beyond recent_archived)
            st_sum = api.get_live_session_state(session_id=summary_only_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertTrue(st_sum["available"])
            self.assertTrue(st_sum["selected_session"]["archive_only"])
            self.assertTrue(st_sum["selected_session"]["summary_only"])
            self.assertEqual(st_sum["agents"][0]["phase"], "conception")
            self.assertEqual(len(st_sum["sessions"]), 5)

            # 6. Unknown session_id -> non-blocking warning while preserving all discovered sessions
            st_miss = api.get_live_session_state(session_id="99999999-missing", gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertFalse(st_miss["available"])
            self.assertIsNone(st_miss["selected_session"])
            self.assertEqual(len(st_miss["sessions"]), 4)
            self.assertTrue(st_miss.get("warnings"))

            # 7. Path-traversal session_id rejected in api.py
            st_bad = api.get_live_session_state(session_id="../etc/passwd", gravity_home=g_home, brain_dir=brain, plugin_roots=[plugins_root])
            self.assertFalse(st_bad["available"])
            self.assertTrue(st_bad.get("warnings"))

            # 8. Assert ZERO view="metrics" calls were ever made
            called_views = (m_home / "views_called.log").read_text(encoding="utf-8").splitlines()
            self.assertNotIn("metrics", called_views)
            self.assertIn("live-meta", called_views)

    def test_wf_child_cache_lru_and_archived_phases_preservation(self) -> None:
        live_provider.reset_live_cache()
        for i in range(live_provider.MAX_CACHE_ENTRIES):
            live_provider._cache_put(live_provider._WF_CHILD_CACHE, f"k{i}", i)
        # Touch k0 so k1 becomes least recently used
        live_provider._cache_put(live_provider._WF_CHILD_CACHE, "k0", 0)
        live_provider._cache_put(live_provider._WF_CHILD_CACHE, "k_new", 999)
        self.assertIn("k0", live_provider._WF_CHILD_CACHE)
        self.assertNotIn("k1", live_provider._WF_CHILD_CACHE)
        self.assertIn("k_new", live_provider._WF_CHILD_CACHE)

        agents = [
            {"id": "root-1", "depth": 0, "source": "root", "phase": "production", "status": "done", "useful_tokens": 500, "cache_read_tokens": 500, "duration_s": 5.0},
        ]
        res = live_progress.resolve_session_phases(None, agents=agents, signals={"has_session": True}, is_archived=True)
        self.assertEqual(agents[0]["phase"], "production")
        self.assertEqual([p["status"] for p in res["phases"]], ["done", "done", "done", "done"])
        by_id = {p["id"]: p for p in res["phases"]}
        self.assertEqual(by_id["production"]["agents"], 1)
        self.assertEqual(by_id["validation"]["agents"], 0)

    def test_subagent_alive_clean_termination_and_coordinator_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "aaaaaaaa-aaaa-1111-1111-111111111111"
            sub_done_cid = "bbbbbbbb-bbbb-1111-1111-111111111111"
            sub_run_cid = "cccccccc-cccc-1111-1111-111111111111"
            w1_cid = "dddddddd-dddd-1111-1111-111111111111"

            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:00Z", "tool_calls": [{"name": "swarm_wait", "args": {}}]},
                    {"step_index": 1, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:01Z", "content": "Swarm wake"},
                ],
            )
            _write_jsonl(
                brain / sub_done_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:02Z"}],
            )
            _write_jsonl(
                brain / sub_run_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "RUNNING", "created_at": "2026-11-25T10:00:03Z"}],
            )
            _write_jsonl(
                brain / w1_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:04Z", "tool_calls": [{"name": "finish", "args": {}}]},
                    {"step_index": 1, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:05Z", "content": "done"},
                ],
            )

            sg_root = brain / root_cid / ".system_generated"
            (sg_root / "subagents").mkdir(parents=True)
            (sg_root / "swarm").mkdir(parents=True)
            (sg_root / "subagents" / f"{sub_done_cid}.json").write_text(
                json.dumps({"conversationId": sub_done_cid, "state": "SUBAGENT_STATE_ALIVE", "subagentDescriptor": {"typeName": "explore", "role": "Done Subagent"}}),
                encoding="utf-8",
            )
            (sg_root / "subagents" / f"{sub_run_cid}.json").write_text(
                json.dumps({"conversationId": sub_run_cid, "state": "SUBAGENT_STATE_ALIVE", "subagentDescriptor": {"typeName": "builder", "role": "Running Subagent"}}),
                encoding="utf-8",
            )
            (sg_root / "swarm" / "members.json").write_text(
                json.dumps({
                    "title": "Swarm",
                    "members": {
                        "coordinator": {"conversation_id": root_cid, "role": "coordinator", "phase": "RUNNING", "wake_mode": "mentions"},
                        "w1": {"conversation_id": w1_cid, "role": "worker", "phase": "STOPPED", "desired_state": "STOPPED", "killed": True},
                    },
                }),
                encoding="utf-8",
            )

            st1 = api.get_live_session_state(session_id=root_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
            by_id1 = {a["id"]: a for a in st1["agents"]}
            self.assertEqual(by_id1[f"sub-{sub_done_cid[:8]}"]["status"], "done")
            self.assertTrue(by_id1[f"sub-{sub_done_cid[:8]}"]["clean_termination"])
            self.assertEqual(by_id1[f"sub-{sub_run_cid[:8]}"]["status"], "active")
            self.assertEqual(by_id1["w1"]["status"], "done")
            self.assertEqual(by_id1["coordinator"]["status"], "waiting")

            with (brain / sub_run_cid / ".system_generated" / "logs" / "transcript.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:10Z"}) + "\n")
            st2 = api.get_live_session_state(
                session_id=root_cid, since_signature=st1["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home
            )
            self.assertTrue(st2["changed"])
            by_id2 = {a["id"]: a for a in st2["agents"]}
            self.assertEqual(by_id2[f"sub-{sub_run_cid[:8]}"]["status"], "done")
            self.assertEqual(by_id2["coordinator"]["status"], "done")

    def test_recursive_run_workflow_depth2_anti_cycle_and_signature(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "10000000-1111-2222-3333-444444444444"
            wf1_cid = "20000000-1111-2222-3333-444444444444"
            wf2_cid = "30000000-1111-2222-3333-444444444444"

            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T09:59:55Z", "content": "/gravity-workflow run"},
                    {"step_index": 3, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:00Z", "content": f"[agent:builder] Builder W1: running ({wf1_cid})"},
                ],
            )
            _write_jsonl(
                brain / wf1_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:05Z"}],
            )
            _write_jsonl(
                brain / wf2_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "RUNNING", "created_at": "2026-11-25T10:00:08Z"}],
            )
            (brain / wf1_cid / ".system_generated" / "messages").mkdir(parents=True)
            (brain / wf1_cid / ".system_generated" / "messages" / "m1.json").write_text(
                json.dumps({"content": f"[agent:reviewer] Code Reviewer: running ({wf2_cid})"}), encoding="utf-8"
            )
            (brain / wf2_cid / ".system_generated" / "messages").mkdir(parents=True)
            (brain / wf2_cid / ".system_generated" / "messages" / "loop.json").write_text(
                json.dumps({"content": f"[agent:root] Loop ({root_cid})"}), encoding="utf-8"
            )

            st1 = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
            self.assertEqual([s["conversation_id"] for s in st1["sessions"]], [root_cid])
            self.assertEqual(len(st1["agents"]), 3)
            by_cid = {a["conversation_id"]: a for a in st1["agents"]}
            self.assertEqual(by_cid[root_cid]["depth"], 0)
            self.assertEqual(by_cid[root_cid]["children_count"], 1)
            self.assertEqual(by_cid[wf1_cid]["depth"], 1)
            self.assertEqual(by_cid[wf1_cid]["spawn_step"], 3)
            self.assertEqual(by_cid[wf1_cid]["status"], "active")
            self.assertEqual(by_cid[wf2_cid]["depth"], 2)
            self.assertEqual(by_cid[wf2_cid]["parent_name"], "Builder W1")
            self.assertEqual(by_cid[wf2_cid]["status"], "active")

            bytes_before = live_provider.get_live_cache_stats()["bytes_read"]
            extra_wf2 = json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:12Z"}) + "\n"
            with (brain / wf2_cid / ".system_generated" / "logs" / "transcript.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(extra_wf2)
            st2 = api.get_live_session_state(
                since_signature=st1["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home
            )
            self.assertTrue(st2["changed"])
            self.assertEqual(live_provider.get_live_cache_stats()["bytes_read"] - bytes_before, len(extra_wf2.encode("utf-8")))
            by_cid2 = {a["conversation_id"]: a for a in st2["agents"]}
            self.assertEqual(by_cid2[wf2_cid]["status"], "done")
            self.assertEqual(by_cid2[wf1_cid]["status"], "done")

            (brain / wf1_cid / ".system_generated" / "messages" / "m2.json").write_text(json.dumps({"content": "update"}), encoding="utf-8")
            st3 = api.get_live_session_state(
                since_signature=st2["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home
            )
            self.assertTrue(st3["changed"])

    def test_terminal_errors_shell_nonzero_and_showing_lines_exclusion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "40000000-1111-2222-3333-444444444444"
            err_cid = "50000000-1111-2222-3333-444444444444"
            ok_cid = "60000000-1111-2222-3333-444444444444"

            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:00Z"}],
            )
            _write_jsonl(
                brain / err_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:01Z", "content": "Command exited with code 2\nCommand output:\nboom"}],
            )
            _write_jsonl(
                brain / ok_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:01Z", "tool_calls": [{"name": "finish", "args": {}}]},
                    {"step_index": 1, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:02Z", "content": "Showing lines 1-5 of 10\nCommand exited with code 2"},
                ],
            )
            sg_root = brain / root_cid / ".system_generated"
            (sg_root / "subagents").mkdir(parents=True)
            for scid in (err_cid, ok_cid):
                (sg_root / "subagents" / f"{scid}.json").write_text(
                    json.dumps({"conversationId": scid, "state": "SUBAGENT_STATE_ALIVE"}), encoding="utf-8"
                )

            st = api.get_live_session_state(session_id=root_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
            by_cid = {a["conversation_id"]: a for a in st["agents"]}
            self.assertEqual(by_cid[err_cid]["status"], "error")
            self.assertEqual(by_cid[err_cid]["error_steps"], 1)
            self.assertFalse(by_cid[err_cid]["clean_termination"])
            self.assertEqual(by_cid[ok_cid]["status"], "done")
            self.assertTrue(by_cid[ok_cid]["clean_termination"])

    def test_workflow_transcript_ignores_tool_outputs_and_non_system_steps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            brain = tmp_path / "brain"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "aaaaaaaa-1111-2222-3333-444444444444"
            fake_read_cid = "bbbbbbbb-1111-2222-3333-444444444444"
            fake_cmd_cid = "cccccccc-1111-2222-3333-444444444444"
            fake_planner_cid = "dddddddd-1111-2222-3333-444444444444"
            fake_user_cid = "eeeeeeee-1111-2222-3333-444444444444"
            real_generic_cid = "f1111111-1111-2222-3333-444444444444"
            real_sys_cid = "f2222222-1111-2222-3333-444444444444"

            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T10:00:00Z", "content": f"- [agent:builder] User paste: done ({fake_user_cid})"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:01Z", "thinking": f"- [agent:reviewer] Thought: done ({fake_planner_cid})"},
                    {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:02Z", "content": f"Created At: 2026-11-25T10:00:02Z\nShowing lines 1-3 of 3\n1: - [agent:builder] Read file leak: done ({fake_read_cid})"},
                    {"step_index": 3, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:03Z", "content": f"Created At: 2026-11-25T10:00:03Z\nCommand exited with code 0.\n\nCommand output:\n- [agent:reviewer] Shell grep leak: error ({fake_cmd_cid})"},
                    {"step_index": 4, "type": "GENERIC", "status": "DONE", "created_at": "2026-11-25T10:00:04Z", "content": f"Created At: 2026-11-25T10:00:04Z\nTask: {root_cid}/task-4\nLogs:\n- [agent:builder] Real Generic WF: done ({real_generic_cid})\nOutput:\nok"},
                    {"step_index": 5, "type": "SYSTEM_MESSAGE", "status": "DONE", "created_at": "2026-11-25T10:00:05Z", "content": f"<SYSTEM_MESSAGE>\nTask id {root_cid}/task-5 finished.\n- [agent:reviewer] Real System WF: done ({real_sys_cid})\n</SYSTEM_MESSAGE>"},
                    {"step_index": 6, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:06Z"},
                ],
            )
            (brain / root_cid / ".system_generated" / "subagents").mkdir(parents=True)
            (brain / root_cid / ".system_generated" / "subagents" / f"{fake_read_cid}.json").write_text("[]", encoding="utf-8")
            for child_cid in (fake_read_cid, fake_cmd_cid, fake_planner_cid, fake_user_cid, real_generic_cid, real_sys_cid):
                _write_jsonl(
                    brain / child_cid / ".system_generated" / "logs" / "transcript.jsonl",
                    [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:06Z"}],
                )

            st = api.get_live_session_state(session_id=root_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
            cids = {a["conversation_id"] for a in st["agents"]}
            self.assertEqual(cids, {root_cid, real_generic_cid, real_sys_cid})
            self.assertEqual(st["summary"]["total_agents"], 3)
            self.assertEqual(st["summary"]["done_agents"], 3)
            self.assertEqual(st["summary"]["error_agents"], 0)

    def test_windows_repo_normalization_arbitrary_root_code_and_session_workflow_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_parent = Path("D:/Neko/Documents/GitHub")
            self.assertEqual(
                live_provider._normalize_repo_name("d:\\neko\\documents\\github\\gravity-workshop\\tracking\\projects\\gravity.md", root_parent=root_parent),
                "gravity-workshop",
            )
            self.assertEqual(
                live_provider._normalize_repo_name("C:/Users/Test/gravity-workshop/templates/repo-standard.md"),
                "gravity-workshop",
            )
            self.assertEqual(
                live_provider._normalize_repo_name("C:/Users/Test/gravity/dashboard/providers/live_provider.py"),
                "gravity",
            )
            self.assertEqual(live_provider._classify_workspace_kind("my-product", root_ws="my-product"), "code")
            self.assertEqual(live_provider._classify_workspace_kind("gravity-workshop", root_ws="gravity"), "atelier")
            atelier_disk = tmp_path / "custom-ws"
            (atelier_disk / "specs").mkdir(parents=True)
            self.assertEqual(live_provider._classify_workspace_kind("custom-ws", str(atelier_disk), root_ws="custom-ws"), "atelier")

            product_repo = tmp_path / "repos" / "gravity"
            product_repo.mkdir(parents=True)
            other_repo = tmp_path / "repos" / "other-ws"
            other_repo.mkdir(parents=True)
            other_state = wf_home / "workspaces" / "other-ws" / "live_state.json"
            other_state.parent.mkdir(parents=True)
            other_state.write_text(json.dumps({"stage": "build", "progress": "2/8"}), encoding="utf-8")
            (wf_home / "live_workspaces.json").write_text(
                json.dumps({"workspaces": [{"workspace_path": str(other_repo), "state_path": str(other_state), "updated_at": "2026-11-26T00:00:00Z"}]}),
                encoding="utf-8",
            )

            root_cid = "77777777-aaaa-bbbb-cccc-111111111111"
            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-26T00:00:55Z", "content": "/gravity-workflow run"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-26T00:01:00Z"},
                ],
            )
            (m_home / "session_meta.json").write_text(
                json.dumps({"schema_version": 1, "sessions": {root_cid: {"cwd": str(product_repo), "project": "gravity"}}}),
                encoding="utf-8",
            )
            plugins_root = tmp_path / "plugins"
            _write_spi_plugin(
                plugins_root, mod_id="metrics", plugin_name="gravity-metrics",
                script_body=_LIVE_META_SPI_SCRIPT, views=["metrics", "live-meta"], actions=[],
            )
            _write_spi_plugin(
                plugins_root, mod_id="workflow", plugin_name="gravity-workflow",
                script_body=_WF_LIVE_SPI_SCRIPT, views=["workflow"], actions=[],
            )
            st = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertEqual(live_provider.MAX_RECENT_EVENTS, 80)
            self.assertEqual(st["selected_session"]["project"], "gravity")
            self.assertEqual(st["selected_session"]["workspace_kind"], "code")
            self.assertFalse(st["workflow"]["is_active"])
            self.assertEqual(st["workflow"]["stage"], "idle")
            self.assertEqual(st["workflow"]["progress"], "0/0")

    def test_spi_live_meta_decoupling_neutral_fallback_and_dead_code_removed(self) -> None:
        from dashboard import providers as providers_pkg

        for removed_prog in ("read_workflow_live_c8_ro", "_workspace_slug_hash", "_norm_ws_key", "_select_c8_workspace", "MAX_WORKFLOW_EVENTS"):
            self.assertFalse(hasattr(live_progress, removed_prog), f"{removed_prog} should be removed from live_progress")
        for removed_md in ("classify_verdict_tone", "clean_md_inline", "extract_md_excerpt", "extract_md_title", "extract_md_verdict"):
            self.assertFalse(hasattr(providers_pkg, removed_md), f"{removed_md} should be removed from dashboard.providers")

        for rel in ("plugin/dashboard/providers/live_provider.py", "plugin/dashboard/providers/live_progress.py"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            for forbidden in ("active_captures.json", "session_meta.json", "live_workspaces.json", "live_state.json", "resolve_module_home"):
                self.assertNotIn(forbidden, src, f"{forbidden} must not appear in {rel}")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "88888888-aaaa-bbbb-cccc-111111111111"
            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-27T09:59:55Z", "content": "/gravity-architect check"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-27T10:00:00Z"},
                ],
            )
            (m_home / "active_captures.json").write_text(
                json.dumps({"schema_version": 1, "captures": {root_cid: {"label": "leaked-cap", "project": "leaked-proj"}}}),
                encoding="utf-8",
            )
            (m_home / "session_meta.json").write_text(
                json.dumps({"schema_version": 1, "sessions": {root_cid: {"cwd": "/tmp/leaked-ws", "project": "leaked-proj"}}}),
                encoding="utf-8",
            )
            ws_state = wf_home / "workspaces" / "leaked" / "live_state.json"
            ws_state.parent.mkdir(parents=True)
            ws_state.write_text(json.dumps({"stage": "build", "progress": "7/8"}), encoding="utf-8")
            (wf_home / "live_workspaces.json").write_text(
                json.dumps({"workspaces": [{"workspace_path": "/tmp/leaked-ws", "state_path": str(ws_state)}]}),
                encoding="utf-8",
            )

            st_no_spi = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[]
            )
            self.assertTrue(st_no_spi["available"])
            self.assertFalse(st_no_spi["selected_session"]["captured"])
            self.assertEqual(st_no_spi["selected_session"]["project"], "workspace")
            self.assertFalse(st_no_spi["workflow"]["available"])
            self.assertEqual(st_no_spi["workflow"]["stage"], "idle")
            self.assertEqual(st_no_spi["workflow"]["progress"], "0/0")
            self.assertFalse(st_no_spi["workflow"]["is_active"])

            plugins_root = tmp_path / "plugins"
            err_script = (
                "import argparse, json\n"
                "p = argparse.ArgumentParser()\n"
                "p.add_argument('--view', default='')\n"
                "p.add_argument('--since-signature', default='')\n"
                "p.add_argument('--json', action='store_true')\n"
                "p.parse_args()\n"
                "print(json.dumps({'ok': False, 'error': 'simulated failure'}))\n"
            )
            _write_spi_plugin(
                plugins_root, mod_id="metrics", plugin_name="gravity-metrics",
                script_body=err_script, views=["metrics", "live-meta"], actions=[],
            )
            st_err = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertFalse(st_err["selected_session"]["captured"])
            self.assertEqual(st_err["selected_session"]["project"], "workspace")

            _write_spi_plugin(
                plugins_root, mod_id="metrics", plugin_name="gravity-metrics",
                script_body=_LIVE_META_SPI_SCRIPT, views=["metrics", "live-meta"], actions=[],
            )
            st_v1 = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertTrue(st_v1["selected_session"]["captured"])
            self.assertEqual(st_v1["selected_session"]["label"], "leaked-cap")
            self.assertTrue(
                api.get_live_session_state(
                    since_signature=st_v1["signature"], gravity_home=g_home, brain_dir=brain,
                    metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root],
                )["unchanged"]
            )
            (m_home / "active_captures.json").write_text(
                json.dumps({"schema_version": 1, "captures": {root_cid: {"label": "updated-cap", "project": "leaked-proj"}}}),
                encoding="utf-8",
            )
            st_v2 = api.get_live_session_state(
                since_signature=st_v1["signature"], gravity_home=g_home, brain_dir=brain,
                metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root],
            )
            self.assertTrue(st_v2["changed"])
            self.assertEqual(st_v2["selected_session"]["label"], "updated-cap")

    def test_collision_archives_48h_multi_agent_and_gravity_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home, wf_home, plugins_root = g_home / "metrics", g_home / "workflow", tmp_path / "plugins"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            # 1) Collision archives on reused conversation_id + distinct detail_slug
            live_cid = "11111111-1111-1111-1111-111111111111"
            purged_cid = "22222222-2222-2222-2222-222222222222"
            _write_jsonl(
                brain / live_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 5, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:00Z", "input_tokens": 100, "output_tokens": 20}],
            )
            (m_home / "live_index.json").write_text(
                json.dumps({
                    "active_captures": {live_cid: {"label": "New Live Run", "project": "gravity", "start_step": 5, "updated_at": "2026-12-01T10:01:00Z"}},
                    "session_meta": {},
                    "recorded_by_cid": {
                        live_cid: {"conversation_id": live_cid, "label": "Old Run 2", "project": "gravity", "status": "archived", "detail_slug": "old-run-2", "ended_at": "2026-12-01T09:00:00Z"},
                        purged_cid: {"conversation_id": purged_cid, "label": "Purged", "project": "gravity", "status": "archived", "detail_slug": "purged-run", "ended_at": "2026-12-01T08:00:00Z"},
                    },
                    "recent_archived": [
                        {"conversation_id": live_cid, "label": "Old Run 2", "project": "gravity", "status": "archived", "detail_slug": "old-run-2", "ended_at": "2026-12-01T09:00:00Z"},
                        {"conversation_id": live_cid, "label": "Old Run 1", "project": "gravity", "status": "archived", "detail_slug": "old-run-1", "ended_at": "2026-12-01T08:30:00Z"},
                        {"conversation_id": live_cid, "label": "No Slug", "project": "gravity", "status": "archived", "detail_slug": "", "ended_at": "2026-12-01T07:00:00Z"},
                        {"conversation_id": purged_cid, "label": "Purged", "project": "gravity", "status": "archived", "detail_slug": "purged-run", "ended_at": "2026-12-01T08:00:00Z"},
                    ],
                    "details": {
                        "old-run-1": {
                            "found": True, "source": "report_json", "summary_only": False, "slug": "old-run-1",
                            "conversation_id": live_cid, "label": "Old Run 1",
                            "record": {"conversation_id": live_cid, "label": "Old Run 1", "project": "gravity", "detail_slug": "old-run-1", "ended_at": "2026-12-01T08:30:00Z"},
                            "detail": {"root_conversation_id": live_cid, "label": "Old Run 1", "project": "gravity", "agents": [{"conversation_id": live_cid, "agent_id": "coordinator", "depth": 0, "input_tokens": 300, "output_tokens": 50}]},
                        },
                        "old-run-2": {
                            "found": True, "source": "report_json", "summary_only": False, "slug": "old-run-2",
                            "conversation_id": live_cid, "label": "Old Run 2",
                            "record": {"conversation_id": live_cid, "label": "Old Run 2", "project": "gravity", "detail_slug": "old-run-2", "ended_at": "2026-12-01T09:00:00Z"},
                            "detail": {"root_conversation_id": live_cid, "label": "Old Run 2", "project": "gravity", "agents": [{"conversation_id": live_cid, "agent_id": "coordinator", "depth": 0, "input_tokens": 500, "output_tokens": 80}]},
                        },
                        purged_cid: {
                            "found": True, "source": "report_json", "summary_only": False, "slug": "purged-run",
                            "conversation_id": purged_cid, "label": "Purged",
                            "record": {"conversation_id": purged_cid, "label": "Purged", "project": "gravity", "detail_slug": "purged-run", "ended_at": "2026-12-01T08:00:00Z"},
                            "detail": {"root_conversation_id": purged_cid, "label": "Purged", "project": "gravity", "agents": [{"conversation_id": purged_cid, "agent_id": "root-p", "depth": 0, "input_tokens": 100, "output_tokens": 10}]},
                        },
                    },
                }),
                encoding="utf-8",
            )
            coll_spi = """\
import argparse, json, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
m_home = pathlib.Path((req.get("context") or {}).get("metrics_home") or ".")
idx = json.loads((m_home / "live_index.json").read_text(encoding="utf-8"))
if a.view == "live-meta":
    print(json.dumps({"ok": True, "active_captures": idx["active_captures"], "session_meta": idx["session_meta"], "recorded_by_cid": idx["recorded_by_cid"], "recent_archived": idx["recent_archived"], "signature": "lm-coll"}))
elif a.view == "session-detail":
    target = str((req.get("params") or {}).get("target") or "").strip()
    (m_home / "detail_targets.log").open("a", encoding="utf-8").write(target + "\\n")
    print(json.dumps(idx["details"].get(target) or {"found": False, "target": target}))
"""
            _write_spi_plugin(plugins_root, mod_id="metrics", plugin_name="gravity-metrics", script_body=coll_spi, views=["metrics", "live-meta", "session-detail"], actions=[])

            st_def = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertEqual([s["session_key"] for s in st_def["sessions"]], [live_cid, "old-run-2", "old-run-1", purged_cid])
            by_key = {s["session_key"]: s for s in st_def["sessions"]}
            self.assertTrue(by_key[live_cid]["is_live"])
            self.assertTrue(by_key[live_cid]["captured"])
            self.assertEqual((by_key["old-run-1"]["conversation_id"], by_key["old-run-1"]["archive_only"], by_key["old-run-1"]["archived"], by_key["old-run-1"]["captured"], by_key["old-run-1"]["label"]), (live_cid, True, True, False, "Old Run 1"))
            self.assertEqual((by_key["old-run-2"]["conversation_id"], by_key["old-run-2"]["archive_only"], by_key["old-run-2"]["label"]), (live_cid, True, "Old Run 2"))

            st_old1 = api.get_live_session_state(session_id="old-run-1", since_signature=st_def["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertTrue(st_old1["changed"])
            self.assertTrue(st_old1["archive_only"])
            self.assertEqual((st_old1["selected_session"]["session_key"], st_old1["selected_session"]["conversation_id"], st_old1["selected_session"]["label"]), ("old-run-1", live_cid, "Old Run 1"))
            self.assertEqual(st_old1["summary"]["useful_tokens"], 350)

            st_live = api.get_live_session_state(session_id=live_cid, since_signature=st_old1["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertTrue(st_live["changed"])
            self.assertFalse(st_live["archive_only"])
            self.assertEqual((st_live["selected_session"]["session_key"], st_live["selected_session"]["label"]), (live_cid, "New Live Run"))

            st_old2 = api.get_live_session_state(session_id="old-run-2", since_signature=st_live["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertEqual((st_old2["selected_session"]["session_key"], st_old2["summary"]["useful_tokens"]), ("old-run-2", 580))
            called_targets = (m_home / "detail_targets.log").read_text(encoding="utf-8").splitlines()
            self.assertEqual(called_targets, ["old-run-1", "old-run-2"])

            # 2) 48h multi-agent eligibility + <6h Gravity signal prioritization
            live_provider.reset_live_cache()
            brain2 = tmp_path / "brain2"
            m_home2 = tmp_path / "metrics2"
            m_home2.mkdir()
            bare_fresh_cid = "aaaaaaaa-0000-0000-0000-000000000001"
            gravity_meta_cid = "bbbbbbbb-0000-0000-0000-000000000002"
            multi_sub_18h_cid = "cccccccc-0000-0000-0000-000000000003"
            multi_swarm_30h_cid = "dddddddd-0000-0000-0000-000000000004"
            simple_10h_cid = "eeeeeeee-0000-0000-0000-000000000005"
            arch_multi_12h_cid = "ffffffff-0000-0000-0000-000000000006"
            too_old_multi_60h_cid = "99999999-0000-0000-0000-000000000007"
            worker_18h_cid = "12121212-0000-0000-0000-000000000008"
            worker_30h_cid = "13131313-0000-0000-0000-000000000009"
            multi_nongrav_10h_cid = "14141414-0000-0000-0000-000000000010"
            multi_nongrav_child_cid = "15151515-0000-0000-0000-000000000011"
            consult_status_cid = "16161616-0000-0000-0000-000000000012"
            consult_metrics_cid = "17171717-0000-0000-0000-000000000013"
            meta_only_cid = "18181818-0000-0000-0000-000000000014"

            gravity_prompts = {
                gravity_meta_cid: "/gravity-workflow build",
                multi_sub_18h_cid: "/gravity-architect spec",
                multi_swarm_30h_cid: "/gravity-workflow swarm",
                simple_10h_cid: "/gravity-workflow simple",
                too_old_multi_60h_cid: "/gravity-architect old",
                consult_status_cid: "/gravity status",
                consult_metrics_cid: "/gravity-metrics pending",
            }
            for cid_i in (
                bare_fresh_cid, gravity_meta_cid, multi_sub_18h_cid, multi_swarm_30h_cid, simple_10h_cid,
                arch_multi_12h_cid, too_old_multi_60h_cid, worker_18h_cid, worker_30h_cid,
                multi_nongrav_10h_cid, multi_nongrav_child_cid, consult_status_cid, consult_metrics_cid, meta_only_cid,
            ):
                steps = [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T00:00:00Z"}]
                if cid_i in gravity_prompts:
                    steps.insert(0, {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T23:59:55Z", "content": gravity_prompts[cid_i]})
                    steps[1]["step_index"] = 1
                _write_jsonl(brain2 / cid_i / ".system_generated" / "logs" / "transcript.jsonl", steps)
            (brain2 / multi_sub_18h_cid / ".system_generated" / "subagents").mkdir(parents=True)
            (brain2 / multi_sub_18h_cid / ".system_generated" / "subagents" / f"{worker_18h_cid}.json").write_text(json.dumps({"conversationId": worker_18h_cid, "state": "SUBAGENT_STATE_COMPLETED"}), encoding="utf-8")
            (brain2 / multi_swarm_30h_cid / ".system_generated" / "swarm").mkdir(parents=True)
            (brain2 / multi_swarm_30h_cid / ".system_generated" / "swarm" / "members.json").write_text(json.dumps({"members": {"coordinator": {"conversation_id": multi_swarm_30h_cid}, "w1": {"conversation_id": worker_30h_cid}}}), encoding="utf-8")
            (brain2 / arch_multi_12h_cid / ".system_generated" / "subagents").mkdir(parents=True)
            (brain2 / arch_multi_12h_cid / ".system_generated" / "subagents" / "sub-a.json").write_text(json.dumps({"conversationId": "a1a1a1a1-0000-0000-0000-000000000000"}), encoding="utf-8")
            (brain2 / too_old_multi_60h_cid / ".system_generated" / "subagents").mkdir(parents=True)
            (brain2 / too_old_multi_60h_cid / ".system_generated" / "subagents" / "sub-old.json").write_text(json.dumps({"conversationId": "b1b1b1b1-0000-0000-0000-000000000000"}), encoding="utf-8")
            (brain2 / multi_nongrav_10h_cid / ".system_generated" / "subagents").mkdir(parents=True)
            (brain2 / multi_nongrav_10h_cid / ".system_generated" / "subagents" / f"{multi_nongrav_child_cid}.json").write_text(json.dumps({"conversationId": multi_nongrav_child_cid, "state": "SUBAGENT_STATE_COMPLETED"}), encoding="utf-8")

            now_ns = int((brain2 / bare_fresh_cid / ".system_generated" / "logs" / "transcript.jsonl").stat().st_mtime_ns)
            ages_h = {
                bare_fresh_cid: 0.02, gravity_meta_cid: 0.5, multi_sub_18h_cid: 18, worker_18h_cid: 18,
                multi_swarm_30h_cid: 30, worker_30h_cid: 30, simple_10h_cid: 10, arch_multi_12h_cid: 12, too_old_multi_60h_cid: 60,
                multi_nongrav_10h_cid: 10, multi_nongrav_child_cid: 10, consult_status_cid: 0.1, consult_metrics_cid: 0.15, meta_only_cid: 0.2,
            }
            for cid_i, h in ages_h.items():
                t_ns = now_ns - int(h * 3600 * 1e9)
                for p in (brain2 / cid_i / ".system_generated" / "logs" / "transcript.jsonl", brain2 / cid_i / ".system_generated" / "swarm" / "members.json", brain2 / cid_i):
                    if p.exists():
                        os.utime(p, ns=(t_ns, t_ns))

            g_home2 = tmp_path / "gravity2"
            plugins_root2 = tmp_path / "plugins2"
            _write_spi_plugin(plugins_root2, mod_id="metrics", plugin_name="gravity-metrics", script_body=_LIVE_META_SPI_SCRIPT, views=["metrics", "live-meta"], actions=[])
            (m_home2 / "active_captures.json").write_text(json.dumps({"schema_version": 1, "captures": {}}), encoding="utf-8")
            (m_home2 / "session_meta.json").write_text(
                json.dumps({"schema_version": 1, "sessions": {gravity_meta_cid: {"cwd": "/tmp/gravity", "project": "gravity"}, meta_only_cid: {"cwd": "/tmp/other", "project": "other"}}}),
                encoding="utf-8",
            )
            ended_12h = datetime.fromtimestamp((now_ns / 1e9) - 11 * 3600, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            publish_signal("session-metrics", "archive-index", "gravity-metrics", {"archived_cids": {arch_multi_12h_cid: {"status": "archived", "ended_at": ended_12h}}}, sample_count=1, window_size=1, gravity_home=g_home2)

            st_prio = api.get_live_session_state(gravity_home=g_home2, brain_dir=brain2, metrics_home=m_home2, workflow_home=g_home2 / "workflow", plugin_roots=[plugins_root2])
            self.assertEqual([s["conversation_id"] for s in st_prio["sessions"]], [gravity_meta_cid, multi_sub_18h_cid, multi_swarm_30h_cid])
            self.assertEqual(st_prio["selected_session"]["conversation_id"], gravity_meta_cid)
            self.assertTrue(all(s["category"] == "recent" and s["is_live"] for s in st_prio["sessions"]))

    def test_gravity_only_live_filtering_prompt_classifier_cache_and_explicit_hit(self) -> None:
        from dashboard.providers import live_sessions

        for pos in (
            "<USER_REQUEST>/gravity-workflow quick</USER_REQUEST>",
            "/gravity-architect:gravity-architect spec",
            "/gravity-bridge send",
            "/gravity init",
        ):
            self.assertTrue(live_sessions.is_gravity_session_prompt(pos), f"Expected True for {pos!r}")
        for neg in (
            "", "/gravity", "/gravity status", "/gravity doctor", "/gravity dashboard",
            "/gravity modules", "/gravity help", "/gravity overview", "/gravity-metrics",
            "/gravity-metrics pending", "/caveman", "/swarm", "hello normal chat",
        ):
            self.assertFalse(live_sessions.is_gravity_session_prompt(neg), f"Expected False for {neg!r}")

        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain, g_home = tmp_path / "brain", tmp_path / "gravity"
            m_home, wf_home = g_home / "metrics", g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            plain_cid = "aaaaaaaa-2222-3333-4444-555555555555"
            plain_tpath = brain / plain_cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(
                plain_tpath,
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:00:00Z", "content": "just a normal chat"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:05Z", "input_tokens": 50, "output_tokens": 10},
                ],
            )

            st_default = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[])
            self.assertFalse(st_default["available"])
            self.assertEqual(st_default["sessions"], [])
            self.assertEqual(live_provider.get_live_cache_stats()["bytes_read"], 0)
            self.assertIn(str(plain_tpath), live_provider._GRAVITY_SESSION_CACHE)
            self.assertFalse(live_provider._GRAVITY_SESSION_CACHE[str(plain_tpath)][3])

            st_explicit = api.get_live_session_state(session_id=plain_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[])
            self.assertTrue(st_explicit["available"])
            self.assertEqual(st_explicit["selected_session"]["conversation_id"], plain_cid)

            with plain_tpath.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "input_tokens": 20}) + "\n")
            bytes_before_cache_only = live_provider.get_live_cache_stats()["bytes_read"]
            self.assertFalse(live_provider._has_gravity_cmd_cached(plain_tpath))
            self.assertEqual(live_provider.get_live_cache_stats()["bytes_read"], bytes_before_cache_only)

            with plain_tpath.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"step_index": 3, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:01:00Z", "content": "/gravity-workflow resume"}) + "\n")
            st_promoted = api.get_live_session_state(gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[])
            self.assertTrue(st_promoted["available"])
            self.assertEqual([s["conversation_id"] for s in st_promoted["sessions"]], [plain_cid])
            self.assertTrue(live_provider._GRAVITY_SESSION_CACHE[str(plain_tpath)][3])

            with plain_tpath.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "input_tokens": 15}) + "\n")
            bytes_before_sc = live_provider.get_live_cache_stats()["bytes_read"]
            with mock.patch.object(Path, "open", side_effect=AssertionError("short-circuit must not reopen file")):
                self.assertTrue(live_provider._has_gravity_cmd_cached(plain_tpath))
            self.assertEqual(live_provider.get_live_cache_stats()["bytes_read"], bytes_before_sc)

            live_provider.reset_live_cache()
            self.assertEqual(live_provider._GRAVITY_SESSION_CACHE, {})

    def test_hardening_consultative_subagent_archive_and_reopen_guards(self) -> None:
        from dashboard.providers import live_sessions

        # AC-1: consultative /gravity-architect & /gravity-workflow excluded; workflows/bridge/init preserved
        for pos in (
            "/gravity-workflow quick",
            "/gravity-workflow standard",
            "/gravity-workflow deep",
            "/gravity-workflow evo",
            "/gravity-workflow quick --no-verify",
            "/gravity-workflow:gravity-workflow evo",
            "/gravity-workflow quick build feature",
            "/gravity-bridge",
            "/gravity-bridge send",
            "/gravity-bridge:gravity-bridge status",
            "/gravity init",
            "/gravity-architect spec",
        ):
            self.assertTrue(live_sessions.is_gravity_session_prompt(pos), f"Expected True for {pos!r}")
        for neg in (
            "/gravity-architect",
            "/gravity-architect:gravity-architect",
            "/gravity-architect init",
            "/gravity-architect add repo",
            "/gravity-architect sync",
            "/gravity-architect status",
            "/gravity-architect archive",
            "/gravity-architect audit",
            "/gravity-architect help",
            "/gravity-workflow",
            "/gravity-workflow:gravity-workflow",
            "/gravity-workflow status",
            "/gravity-workflow evals",
            "/gravity-workflow init",
            "/gravity-workflow help",
            "/gravity-workflow quick status",
            "/gravity-workflow evo evals",
            "/gravity-workflow standard --no-verify init",
            "/gravity-workflow deep unsafe slow fast help",
            "/gravity-workflow --no-verify status",
            "/gravity-workflow --no-verify",
        ):
            self.assertFalse(live_sessions.is_gravity_session_prompt(neg), f"Expected False for {neg!r}")

        # AC-2: is_archived_record_gravity
        self.assertTrue(live_sessions.is_archived_record_gravity({}))
        self.assertTrue(live_sessions.is_archived_record_gravity({"conversation_id": "c0", "status": "archived"}))
        self.assertTrue(live_sessions.is_archived_record_gravity({"user_inputs": 1, "features_used": ["gravity"], "window_mode": "full_conversation"}))
        self.assertTrue(live_sessions.is_archived_record_gravity({"user_inputs": 1, "features_used": [], "window_mode": "gravity_session"}))
        self.assertFalse(live_sessions.is_archived_record_gravity({"user_inputs": 0, "features_used": ["gravity"], "window_mode": "gravity_session"}))
        self.assertFalse(live_sessions.is_archived_record_gravity({"user_inputs": 2, "features_used": [], "window_mode": "full_conversation"}))
        self.assertFalse(live_sessions.is_archived_record_gravity({"user_inputs": 2, "features_used": ["caveman"], "window_mode": "full_conversation"}))

        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain, g_home = tmp_path / "brain", tmp_path / "gravity"
            m_home, wf_home, plugins_root = g_home / "metrics", g_home / "workflow", tmp_path / "plugins"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            nongrav_parent = "10101010-0000-0000-0000-000000000001"
            sub_of_nongrav = "10101010-0000-0000-0000-000000000002"
            old_parent = "20202020-0000-0000-0000-000000000003"
            swarm_of_old = "20202020-0000-0000-0000-000000000004"
            nongrav_arch_cid = "30303030-0000-0000-0000-000000000005"
            reopen_arch_cid = "40404040-0000-0000-0000-000000000006"

            _write_jsonl(
                brain / nongrav_parent / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T08:00:00Z", "content": "/gravity-architect status"}],
            )
            (brain / nongrav_parent / ".system_generated" / "subagents").mkdir(parents=True)
            (brain / nongrav_parent / ".system_generated" / "subagents" / f"{sub_of_nongrav}.json").write_text(
                json.dumps({"conversationId": sub_of_nongrav, "state": "SUBAGENT_STATE_COMPLETED"}), encoding="utf-8"
            )
            _write_jsonl(
                brain / sub_of_nongrav / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T08:01:00Z"}],
            )
            _write_jsonl(
                brain / old_parent / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-25T08:00:00Z", "content": "/gravity-workflow build"}],
            )
            (brain / old_parent / ".system_generated" / "swarm").mkdir(parents=True)
            (brain / old_parent / ".system_generated" / "swarm" / "members.json").write_text(
                json.dumps({"members": {"coordinator": {"conversation_id": old_parent}, "w1": {"conversation_id": swarm_of_old}}}), encoding="utf-8"
            )
            _write_jsonl(
                brain / swarm_of_old / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T08:05:00Z"}],
            )
            _write_jsonl(
                brain / nongrav_arch_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T07:00:00Z", "content": "just chatting"}],
            )
            reopen_tpath = brain / reopen_arch_cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(
                reopen_tpath,
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T06:00:00Z", "content": "/gravity-workflow build"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T06:01:00Z"},
                    {"step_index": 2, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T09:00:00Z", "content": "regular follow-up question"},
                ],
            )

            now_s = float(reopen_tpath.stat().st_mtime_ns) / 1e9
            arch_ep = now_s - 600.0
            arch_iso = datetime.fromtimestamp(arch_ep, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            old_ns = int((now_s - 72 * 3600) * 1e9)
            for p in (brain / old_parent / ".system_generated" / "logs" / "transcript.jsonl", brain / old_parent / ".system_generated" / "swarm" / "members.json", brain / old_parent):
                os.utime(p, ns=(old_ns, old_ns))

            self.assertFalse(live_sessions.transcript_has_gravity_cmd_after(reopen_tpath, after_epoch=arch_ep, after_step=1))
            self.assertFalse(live_sessions.transcript_has_gravity_cmd_after(reopen_tpath, after_epoch=datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc).timestamp(), after_step=None))

            (m_home / "active_captures.json").write_text(json.dumps({"schema_version": 1, "captures": {}}), encoding="utf-8")
            (m_home / "session_meta.json").write_text(json.dumps({"schema_version": 1, "sessions": {}}), encoding="utf-8")
            _write_spi_plugin(plugins_root, mod_id="metrics", plugin_name="gravity-metrics", script_body=_LIVE_META_SPI_SCRIPT, views=["metrics", "live-meta"], actions=[])

            archived_map = {
                sub_of_nongrav: ("archived", arch_ep),
                swarm_of_old: ("archived", arch_ep),
                nongrav_arch_cid: ("archived", arch_ep),
                reopen_arch_cid: ("archived", arch_ep),
            }
            recent_archived = [
                {"conversation_id": sub_of_nongrav, "status": "archived", "ended_at": arch_iso, "user_inputs": 0},
                {"conversation_id": swarm_of_old, "status": "archived", "ended_at": arch_iso},
                {"conversation_id": nongrav_arch_cid, "status": "archived", "ended_at": arch_iso, "window_mode": "full_conversation", "features_used": ["normal"], "user_inputs": 1},
                {"conversation_id": reopen_arch_cid, "status": "archived", "ended_at": arch_iso, "window_mode": "gravity_session", "features_used": ["gravity"], "user_inputs": 1, "root_last_step_index": 1},
            ]
            recorded_by_cid = {e["conversation_id"]: e for e in recent_archived}
            roots, sel = live_sessions.discover_brain_sessions(
                brain, {}, {}, archived_map,
                recent_archived=recent_archived, recorded_by_cid=recorded_by_cid, now_s=now_s,
            )
            self.assertEqual([(r["cid"], r["category"], r["archived"]) for r in roots], [(reopen_arch_cid, "archived", True)])
            self.assertEqual(sel["cid"], reopen_arch_cid)

            # Appending a Gravity USER_INPUT after archive promotes reopened session to recent
            with reopen_tpath.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"step_index": 3, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T09:05:00Z", "content": "/gravity-workflow resume"}) + "\n")
            new_now_s = float(reopen_tpath.stat().st_mtime_ns) / 1e9
            self.assertTrue(live_sessions.transcript_has_gravity_cmd_after(reopen_tpath, after_epoch=arch_ep, after_step=1))
            roots2, _ = live_sessions.discover_brain_sessions(
                brain, {}, {}, archived_map,
                recent_archived=recent_archived, recorded_by_cid=recorded_by_cid, now_s=new_now_s,
            )
            self.assertEqual([(r["cid"], r["category"], r["archived"]) for r in roots2], [(reopen_arch_cid, "recent", False)])
            self.assertEqual(len(live_provider._GRAVITY_SESSION_CACHE), 0)



class TestLiveProgressAndGenericSpi(unittest.TestCase):
    def test_build_live_progress_structured_and_default(self) -> None:
        self.assertEqual(live_progress.build_live_progress(None)["label"], "0/0")
        self.assertEqual(live_progress.build_live_progress({})["label"], "0/0")
        self.assertEqual(live_progress.build_live_progress({"progress": "3/5"}), {"label": "3/5", "done": 3, "total": 5, "pct": 60, "waves": [], "tasks": []})
        tasks_prog = live_progress.build_live_progress({"tasks": [{"status": "done"}, {"status": "running"}, {"done": True}]})
        self.assertEqual((tasks_prog["label"], tasks_prog["done"], tasks_prog["total"], tasks_prog["pct"]), ("2/3", 2, 3, 67))
        waves_prog = live_progress.build_live_progress({"waves": [{"done": 2, "total": 2}, {"tasks": [{"status": "done"}, {"status": "todo"}]}]})
        self.assertEqual((waves_prog["label"], waves_prog["done"], waves_prog["total"], waves_prog["pct"]), ("3/4", 3, 4, 75))

    def test_generic_provider_spi_and_fallback(self) -> None:
        custom_script = """\
import argparse, json, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
print(json.dumps({"available": True, "changed": True, "unchanged": False, "view": a.view, "echo": req.get("params")}))
"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            plugins_root = tmp_path / "plugins"
            _write_spi_plugin(
                plugins_root, mod_id="custom", plugin_name="gravity-custom",
                script_body=custom_script, views=["overview", "detail"], actions=[],
            )
            info = generic_provider.get_module_info("custom", gravity_home=g_home, plugin_roots=[plugins_root])
            self.assertTrue(info["found"])
            self.assertTrue(info["spi"]["enabled"])
            self.assertEqual(info["spi"]["views"], ["overview", "detail"])

            res = generic_provider.get_generic_view(
                "custom", view="detail", params={"item": 42}, gravity_home=g_home, plugin_roots=[plugins_root]
            )
            self.assertTrue(res["available"])
            self.assertEqual(res["view"], "detail")
            self.assertEqual(res["echo"]["item"], 42)


class TestMetricsSpiActionsAndAudits(unittest.TestCase):
    def test_spi_metrics_actions_audits_and_fail_closed(self) -> None:
        met_script = """\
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
if a.action:
    print(json.dumps({"ok": True, "action": a.action, "message": f"{a.action} ok", "target": params.get("target")}))
elif a.view == "audit-detail":
    rel = str(params.get("path") or "")
    for ad in (ctx.get("audits_dirs") or []):
        cand = pathlib.Path(ad) / rel
        if cand.is_file() and not rel.startswith("_"):
            print(json.dumps({"found": True, "path": rel, "content": cand.read_text(encoding="utf-8")}))
            sys.exit(0)
    print(json.dumps({"found": False, "path": rel, "error": "Audit not found"}))
"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            plugins_root = tmp_path / "plugins"
            audits_agents = tmp_path / "gravity-workshop" / "audits" / "agents"
            audits_code = tmp_path / "gravity-workshop" / "audits" / "code"
            audits_agents.mkdir(parents=True)
            audits_code.mkdir(parents=True)
            (audits_agents / "2026-11-25-ok.md").write_text("# Audit OK\n\nVerdict: PASS\n\nDetails here.\n", encoding="utf-8")
            (audits_agents / "_TEMPLATE.md").write_text("# Template\n", encoding="utf-8")
            (audits_code / "secret.md").write_text("# Code Audit\n", encoding="utf-8")

            missing = api.run_metrics_cli_action(
                "record", conversation_id="11111111-2222-3333-4444-555555555555", gravity_home=g_home, plugin_roots=[plugins_root]
            )
            self.assertFalse(missing["ok"])
            self.assertTrue(missing["spi_fallback"])

            m_plugin = _write_spi_plugin(
                plugins_root, mod_id="metrics", plugin_name="gravity-metrics", script_body=met_script,
                views=["metrics", "session-detail", "audit-detail"],
                actions=["record", "update", "update-meta", "ignore", "unignore", "remove"],
            )
            write_modules_registry(g_home, [{"id": "metrics", "plugin_name": "gravity-metrics", "plugin_dir": str(m_plugin)}])

            cid = "11111111-2222-3333-4444-555555555555"
            for act in ("record", "update", "update-meta", "ignore", "unignore", "remove"):
                res = api.run_metrics_cli_action(act, target="wave-1" if act != "update" else cid, gravity_home=g_home)
                self.assertTrue(res["ok"], f"Action {act} failed: {res}")
                self.assertEqual(res["action"], act)

            self.assertFalse(api.run_metrics_cli_action("drop-all", target=cid, gravity_home=g_home)["ok"])
            self.assertFalse(api.run_metrics_cli_action("ignore", target="../etc/passwd", gravity_home=g_home)["ok"])

            fallback_cid = api.run_metrics_cli_action(
                "remove",
                target="Session avec espaces",
                conversation_id=cid,
                slug="session-avec-espaces",
                gravity_home=g_home,
            )
            self.assertTrue(fallback_cid["ok"])
            self.assertEqual(fallback_cid["target"], cid)

            fallback_slug = api.run_metrics_cli_action(
                "update-meta",
                target="feat/label invalide",
                conversation_id="",
                slug="feat-label-invalide",
                gravity_home=g_home,
            )
            self.assertTrue(fallback_slug["ok"])
            self.assertEqual(fallback_slug["target"], "feat-label-invalide")

            invalid_all = api.run_metrics_cli_action(
                "remove",
                target="../escape",
                conversation_id="bad id",
                slug="bad/slug",
                gravity_home=g_home,
            )
            self.assertFalse(invalid_all["ok"])
            self.assertIn("../escape", invalid_all["error"])

            aud_ok = api.read_metrics_audit("2026-11-25-ok.md", gravity_home=g_home, audits_dirs=[audits_agents])
            self.assertTrue(aud_ok["found"])
            self.assertIn("Details here.", aud_ok["content"])
            self.assertFalse(api.read_metrics_audit("../outside.md", gravity_home=g_home, audits_dirs=[audits_agents])["found"])
            self.assertFalse(api.read_metrics_audit("_TEMPLATE.md", gravity_home=g_home, audits_dirs=[audits_agents])["found"])
            self.assertFalse(api.read_metrics_audit("code/secret.md", gravity_home=g_home, audits_dirs=[audits_agents])["found"])
            self.assertFalse(api.read_metrics_audit("audits/code/secret.md", gravity_home=g_home, audits_dirs=[audits_agents])["found"])

    def test_cache_hit_pct_start_step_none_temporal_bucket_and_multilevel_archive_only(self) -> None:
        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            plugins_root = tmp_path / "plugins"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            # 1) summary.cache_hit_pct uses input_tokens + cache_read_tokens (ignoring output_tokens)
            cid_hit = "11111111-1111-1111-1111-111111111111"
            _write_jsonl(
                brain / cid_hit / ".system_generated" / "logs" / "transcript.jsonl",
                [{
                    "step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-25T10:00:00Z",
                    "input_tokens": 1000, "output_tokens": 2000, "cache_read_tokens": 3000,
                }],
            )
            st_hit = api.get_live_session_state(session_id=cid_hit, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
            self.assertEqual(st_hit["summary"]["useful_tokens"], 3000)
            self.assertEqual(st_hit["summary"]["cache_hit_pct"], 75.0)
            self.assertEqual(st_hit["agents"][0]["cache_hit_pct"], 75.0)

            # 2) start_step=None on reused capture isolates old steps using started_at
            cid_reuse = "22222222-2222-2222-2222-222222222222"
            _write_jsonl(
                brain / cid_reuse / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-29T08:00:00Z", "input_tokens": 5000, "output_tokens": 500, "cache_read_tokens": 0},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:05:00Z", "input_tokens": 200, "output_tokens": 50, "cache_read_tokens": 200},
                ],
            )
            reuse_spi = """\
import argparse, json, os, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
m_home = pathlib.Path((req.get("context") or {}).get("metrics_home") or ".")
if a.view == "live-meta":
    caps = json.loads((m_home / "caps.json").read_text(encoding="utf-8")) if (m_home / "caps.json").is_file() else {}
    rec = json.loads((m_home / "rec.json").read_text(encoding="utf-8")) if (m_home / "rec.json").is_file() else {}
    print(json.dumps({"ok": True, "active_captures": caps, "session_meta": {}, "recorded_by_cid": rec, "recent_archived": [], "signature": "lm-r"}))
elif a.view == "session-detail":
    print(json.dumps({
        "found": True, "conversation_id": "33333333-3333-3333-3333-333333333333", "label": "Arch Multi",
        "detail": {"project": "gravity", "agents": [
            {"conversation_id": "33333333-3333-3333-3333-333333333333", "agent_id": "coordinator", "type_name": "coordinator", "depth": 0, "input_tokens": 1000, "output_tokens": 1000, "cache_read_tokens": 3000},
            {"conversation_id": "44444444-4444-4444-4444-444444444444", "agent_id": "w1", "parent_id": "coordinator", "depth": 1, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0},
            {"conversation_id": "55555555-5555-5555-5555-555555555555", "agent_id": "helper-1", "parent_id": "w1", "depth": 2, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0},
        ]},
    }))
else:
    print(json.dumps({"available": True, "changed": True, "unchanged": False, "signature": "m", "records": []}))
"""
            _write_spi_plugin(plugins_root, mod_id="metrics", plugin_name="gravity-metrics", script_body=reuse_spi, views=["metrics", "live-meta", "session-detail"], actions=[])
            (m_home / "rec.json").write_text(json.dumps({cid_reuse: {"conversation_id": cid_reuse, "label": "Old", "status": "archived", "ended_at": "2026-11-29T09:00:00Z"}}), encoding="utf-8")
            (m_home / "caps.json").write_text(json.dumps({cid_reuse: {"label": "Reuse", "project": "gravity", "start_step": None, "started_at": "2026-11-30T10:00:00Z"}}), encoding="utf-8")
            st_reuse = api.get_live_session_state(session_id=cid_reuse, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertEqual(st_reuse["summary"]["useful_tokens"], 250)
            self.assertEqual(st_reuse["summary"]["cache_hit_pct"], 50.0)

            # 3) Multi-level archive_only resolves parent_id by agent_id as well as conversation_id
            st_arch = api.get_live_session_state(session_id="33333333-3333-3333-3333-333333333333", gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertTrue(st_arch["archive_only"])
            self.assertEqual(st_arch["summary"]["cache_hit_pct"], 75.0)
            arch_by_id = {a["id"]: a for a in st_arch["agents"]}
            self.assertEqual(arch_by_id["w1"]["parent_id"], "coordinator")
            self.assertEqual(arch_by_id["helper-1"]["parent_id"], "w1")
            self.assertEqual(arch_by_id["w1"]["children_count"], 1)

            # 4) Temporal bucket invalidates signature when active agent ages past 300s -> waiting
            t_base = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)
            cid_t = "66666666-6666-6666-6666-666666666666"
            _write_jsonl(
                brain / cid_t / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T11:59:50Z", "tool_calls": [{"name": "read_file", "args": {"Path": "a.py"}}]}],
            )
            fake_now = [t_base]
            with (
                mock.patch("dashboard.providers.live_provider.datetime", wraps=datetime) as dt_prov,
                mock.patch("dashboard.providers.live_progress.datetime", wraps=datetime) as dt_prog,
            ):
                dt_prov.now.side_effect = lambda tz=None: fake_now[0]
                dt_prog.now.side_effect = lambda tz=None: fake_now[0]
                st_t1 = api.get_live_session_state(session_id=cid_t, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
                self.assertEqual(st_t1["agents"][0]["status"], "active")
                fake_now[0] = datetime(2026, 11, 30, 12, 6, 0, tzinfo=timezone.utc)
                st_t2 = api.get_live_session_state(session_id=cid_t, since_signature=st_t1["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home)
                self.assertTrue(st_t2["changed"])
                self.assertEqual(st_t2["agents"][0]["status"], "waiting")

    def test_live_session_active_interval_union_window_and_archive_projection(self) -> None:
        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain, g_home = tmp_path / "brain", tmp_path / "gravity"
            m_home, wf_home = g_home / "metrics", g_home / "workflow"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            root_cid = "77777777-1111-2222-3333-444444444444"
            w1_cid = "88888888-1111-2222-3333-444444444444"
            w2_cid = "99999999-1111-2222-3333-444444444444"

            # Root: prior window step at 09:00, then current run 10:00:00 -> 10:12:00 with human pause & subagent wake
            _write_jsonl(brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T09:00:00Z", "input_tokens": 999},
                {"step_index": 1, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:00:00Z", "content": "/swarm"},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:20Z", "input_tokens": 100, "output_tokens": 20},
                # 5 min wait while workers execute (wakes via SYSTEM_MESSAGE without /task-) -> excluded
                {"step_index": 3, "type": "SYSTEM_MESSAGE", "status": "DONE", "created_at": "2026-12-01T10:05:20Z", "content": "[Message] sender=88888888-1111-2222-3333-444444444444 content=done"},
                # 60s own task notification -> included
                {"step_index": 4, "type": "SYSTEM_MESSAGE", "status": "DONE", "created_at": "2026-12-01T10:06:20Z", "content": 'Task id "77777777/task-2" finished'},
                # 340s human pause before USER_INPUT -> excluded
                {"step_index": 5, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:12:00Z", "content": "close"},
            ])
            # Worker 1 active [10:00:10, 10:01:10] (60s, overlaps root [10:00:00, 10:00:20] by 10s)
            _write_jsonl(brain / w1_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:10Z", "input_tokens": 50},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:01:10Z", "input_tokens": 50},
            ])
            # Worker 2 active [10:00:30, 10:01:30] (60s, overlaps w1 by 40s)
            _write_jsonl(brain / w2_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:30Z", "input_tokens": 50},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:01:30Z", "input_tokens": 50},
            ])
            sg = brain / root_cid / ".system_generated"
            (sg / "swarm").mkdir(parents=True)
            (sg / "swarm" / "members.json").write_text(json.dumps({
                "title": "Wave Active",
                "members": {
                    "coordinator": {"conversation_id": root_cid, "role": "coordinator"},
                    "w1": {"conversation_id": w1_cid, "role": "worker"},
                    "w2": {"conversation_id": w2_cid, "role": "worker"},
                },
            }), encoding="utf-8")

            plugins_root = tmp_path / "plugins"
            spi_script = """\
import argparse, json, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
m_home = pathlib.Path((req.get("context") or {}).get("metrics_home") or ".")
if a.view == "live-meta":
    caps = json.loads((m_home / "caps.json").read_text(encoding="utf-8"))
    print(json.dumps({"ok": True, "active_captures": caps, "session_meta": {}, "recorded_by_cid": {}, "recent_archived": [], "signature": "lm-act"}))
else:
    print(json.dumps({"found": False}))
"""
            _write_spi_plugin(plugins_root, mod_id="metrics", plugin_name="gravity-metrics", script_body=spi_script, views=["live-meta", "session-detail"], actions=[])
            (m_home / "caps.json").write_text(json.dumps({root_cid: {"label": "Win Run", "project": "gravity", "start_step": 1, "started_at": "2026-12-01T10:00:00Z"}}), encoding="utf-8")

            st = api.get_live_session_state(session_id=root_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            by_id = {a["id"]: a for a in st["agents"]}
            # Root: [10:00:00, 10:00:20] (20s) + [10:05:20, 10:06:20] (60s) = 80s active, lifespan 720s
            self.assertEqual((by_id["coordinator"]["active_s"], by_id["coordinator"]["duration_s"], by_id["coordinator"]["lifespan_s"], by_id["coordinator"]["idle_gap_s"]), (80.0, 80.0, 720.0, 640.0))
            self.assertEqual((by_id["w1"]["active_s"], by_id["w2"]["active_s"]), (60.0, 60.0))
            # Union: [10:00:00, 10:01:30] (90s) + [10:05:20, 10:06:20] (60s) = 150s < sum(200s) <= wall_clock_s(720s)
            self.assertEqual(st["summary"]["active_s"], 150.0)
            self.assertEqual(st["summary"]["duration_s"], 150.0)
            self.assertEqual(st["summary"]["wall_clock_s"], 720.0)
            self.assertEqual(st["summary"]["sum_agent_active_s"], 200.0)
            self.assertLessEqual(st["summary"]["active_s"], st["summary"]["wall_clock_s"])

            # Archive projection: modern active_s vs legacy fallback
            proj_modern = live_progress.project_session_detail_to_live({
                "found": True, "conversation_id": "aaaa", "label": "Modern",
                "record": {"conversation_id": "aaaa", "active_s": 55.0, "wall_clock_s": 400.0},
                "detail": {
                    "project": "gravity",
                    "summary": {"first_ts": "2026-12-01T10:00:00Z", "last_ts": "2026-12-01T10:06:40Z", "active_s": 45.0, "wall_clock_s": 400.0},
                    "agents": [{"conversation_id": "aaaa", "agent_id": "root", "depth": 0, "active_s": 45.0, "lifespan_s": 400.0}],
                },
            })
            self.assertEqual((proj_modern["summary"]["duration_s"], proj_modern["summary"]["active_s"], proj_modern["summary"]["wall_clock_s"]), (45.0, 45.0, 400.0))
            self.assertEqual((proj_modern["agents"][0]["duration_s"], proj_modern["agents"][0]["active_s"], proj_modern["agents"][0]["lifespan_s"]), (45.0, 45.0, 400.0))

            proj_legacy = live_progress.project_session_detail_to_live({
                "found": True, "conversation_id": "bbbb", "label": "Legacy",
                "detail": {
                    "project": "gravity",
                    "summary": {"first_ts": "2026-12-01T10:00:00Z", "last_ts": "2026-12-01T10:05:00Z", "wall_clock_s": 300.0},
                    "agents": [{"conversation_id": "bbbb", "agent_id": "root", "depth": 0, "lifespan_s": 240.0}],
                },
            })
            self.assertEqual((proj_legacy["summary"]["duration_s"], proj_legacy["summary"]["active_s"], proj_legacy["summary"]["wall_clock_s"]), (300.0, 300.0, 300.0))
            self.assertEqual((proj_legacy["agents"][0]["duration_s"], proj_legacy["agents"][0]["lifespan_s"]), (240.0, 240.0))


if __name__ == "__main__":
    unittest.main()
