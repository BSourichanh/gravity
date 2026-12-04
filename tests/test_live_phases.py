"""Unit tests for 4-phase Live tracking (`build_live_phases`, agent phase assignment, and live payload)."""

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
from dashboard import api  # noqa: E402
from dashboard.providers import live_phases, live_progress, live_provider  # noqa: E402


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
    path.write_text("".join(json.dumps(it) + "\n" for it in items), encoding="utf-8", newline="\n")


def _write_wf_spi_plugin(plugins_root: Path) -> Path:
    mod_dir = plugins_root / "gravity-workflow"
    (mod_dir / "config").mkdir(parents=True, exist_ok=True)
    (mod_dir / "scripts").mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": "gravity-workflow",
        "displayName": "Gravity Workflow",
        "version": "0.3.0",
        "description": "Workflow stub for live phases tests",
        "logo": "assets/logo.svg",
        "suggestedPrompts": ["One", "Two", "Three"],
        "author": {"name": "Gravity Contributors"},
        "homepage": "https://github.com/BSourichanh/gravity-workflow",
        "repository": "https://github.com/BSourichanh/gravity-workflow.git",
    }
    contract = {
        "schema_version": 1,
        "id": "workflow",
        "plugin_name": "gravity-workflow",
        "role": "Workflow engine",
        "storage": {"subdir": "workflow", "env_override": "GRAVITY_WORKFLOW_HOME"},
        "commands": ["/gravity-workflow"],
        "capabilities": ["spi-1"],
        "ui": {"mode": "none", "target": "gravity"},
        "signals": {"produces": [], "consumes": []},
        "dashboard": {"provider_script": "scripts/dashboard_provider.py", "views": ["workflow"], "actions": []},
    }
    script = """\
import argparse, json, os, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
ctx = req.get("context") or {}
wf_home = pathlib.Path(ctx.get("workflow_home") or os.environ.get("GRAVITY_WORKFLOW_HOME") or ".")
state_f = wf_home / "stub_wf.json"
if state_f.is_file():
    st = json.loads(state_f.read_text(encoding="utf-8"))
    print(json.dumps({"available": True, "changed": True, "unchanged": False, "signature": f"wf:{st.get('stage')}", **st}))
else:
    print(json.dumps({"available": False, "changed": True, "unchanged": False, "signature": "wf-idle", "stage": "idle", "progress": "0/0", "tasks": [], "events": []}))
"""
    (mod_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8", newline="\n")
    (mod_dir / "config" / "module.json").write_text(json.dumps(contract), encoding="utf-8", newline="\n")
    (mod_dir / "scripts" / "dashboard_provider.py").write_text(script, encoding="utf-8", newline="\n")
    return mod_dir


class TestLivePhases(unittest.TestCase):
    def setUp(self) -> None:
        live_provider.reset_live_cache()

    def test_build_live_progress_default_preserved(self) -> None:
        self.assertEqual(
            live_progress.build_live_progress(None),
            {"label": "0/0", "done": 0, "total": 0, "pct": 0, "waves": [], "tasks": []},
        )
        self.assertEqual(live_progress.build_live_progress({})["label"], "0/0")
        self.assertEqual(live_progress.build_live_progress({"stage": "idle"})["label"], "0/0")

    def test_build_live_phases_ordered_defaults_and_workflow_stages(self) -> None:
        idle = live_progress.build_live_phases(None)
        self.assertEqual(idle["current_phase"], "conception")
        self.assertEqual([p["id"] for p in idle["phases"]], ["conception", "planification", "production", "validation"])
        self.assertEqual([p["status"] for p in idle["phases"]], ["pending", "pending", "pending", "pending"])
        for ph in idle["phases"]:
            self.assertEqual((ph["tokens"], ph["useful_tokens"], ph["agents"], ph["duration_s"]), (0, 0, 0, 0.0))

        plan_res = live_progress.build_live_phases({"available": True, "stage": "workflow:planning", "nodes": {"planner": "running"}})
        self.assertEqual(plan_res["current_phase"], "planification")
        self.assertEqual([p["status"] for p in plan_res["phases"]], ["done", "active", "pending", "pending"])

        prod_res = live_progress.build_live_phases(
            {"available": True, "stage": "workflow:building", "nodes": {"planner": "done", "builder": "running"}},
            agents=[
                {"id": "coord", "depth": 0, "source": "root", "status": "waiting", "useful_tokens": 1000, "cache_read_tokens": 2000, "duration_s": 12.4},
                {"id": "scout", "depth": 1, "source": "subagent", "type_name": "explore", "status": "done", "useful_tokens": 500, "cache_read_tokens": 500, "duration_s": 4.2},
                {"id": "w1", "depth": 1, "source": "swarm", "role": "worker", "phase": "production", "status": "active", "useful_tokens": 3000, "cache_read_tokens": 4000, "duration_s": 18.1},
            ],
        )
        self.assertEqual(prod_res["current_phase"], "production")
        by_id = {p["id"]: p for p in prod_res["phases"]}
        self.assertEqual([prod_res["phases"][i]["status"] for i in range(4)], ["done", "done", "active", "pending"])
        self.assertEqual((by_id["conception"]["agents"], by_id["conception"]["useful_tokens"], by_id["conception"]["tokens"], by_id["conception"]["duration_s"]), (1, 500, 1000, 4.2))
        self.assertEqual((by_id["planification"]["agents"], by_id["planification"]["tokens"]), (0, 0))
        self.assertEqual((by_id["production"]["agents"], by_id["production"]["useful_tokens"], by_id["production"]["tokens"], by_id["production"]["duration_s"]), (2, 4000, 10000, 30.5))

        val_err = live_progress.build_live_phases({"available": True, "stage": "workflow:refused"})
        self.assertEqual(val_err["current_phase"], "validation")
        self.assertEqual([p["status"] for p in val_err["phases"]], ["done", "done", "done", "error"])

        arch_done = live_progress.build_live_phases(
            architect_state={
                "available": True,
                "current_phase": "validation",
                "cycle_phases": [
                    {"id": "conception", "status": "done"},
                    {"id": "planification", "status": "done"},
                    {"id": "production", "status": "done"},
                    {"id": "validation", "status": "active"},
                ],
            },
            is_archived=True,
        )
        self.assertEqual(arch_done["current_phase"], "validation")
        self.assertEqual([p["status"] for p in arch_done["phases"]], ["done", "done", "done", "done"])

    def test_classify_agent_phase_and_build_agent_entry(self) -> None:
        self.assertEqual(live_progress.classify_agent_phase({"type_name": "explore", "role": "Reader"}), "conception")
        self.assertEqual(live_progress.classify_agent_phase({"type_name": "research", "role": "Anchor & Budget Verifier"}), "conception")
        self.assertEqual(live_progress.classify_agent_phase({"type_name": "explorer", "role": "Code Auditor & Verifier"}), "conception")
        self.assertEqual(live_progress.classify_agent_phase({"type_name": "planner", "role": "Wave Planner"}), "planification")
        self.assertEqual(live_progress.classify_agent_phase({"id": "verifier-w1", "role": "worker"}), "validation")
        self.assertEqual(live_progress.classify_agent_phase({"type_name": "code_review", "role": "Review"}), "validation")
        self.assertEqual(
            live_progress.classify_agent_phase({"source": "swarm", "id": "reviewer-gravity", "role": "Swarm Worker (reviewer-gravity)"}),
            "production",
        )
        self.assertEqual(
            live_progress.classify_agent_phase({"source": "swarm", "id": "verifier-reviewer", "role": "Swarm Worker (verifier-reviewer)"}),
            "validation",
        )
        res_swarm_rev = live_progress.resolve_session_phases(
            None,
            agents=[
                {"id": "coordinator", "depth": 0, "source": "root", "status": "active"},
                {"id": "reviewer-gravity", "depth": 1, "source": "swarm", "role": "Swarm Worker (reviewer-gravity)", "status": "active", "useful_tokens": 120},
            ],
            signals={"has_session": True, "conception": True, "production": True, "last_phase": "production"},
        )
        self.assertEqual(res_swarm_rev["current_phase"], "production")
        self.assertEqual([p["status"] for p in res_swarm_rev["phases"]], ["done", "done", "active", "pending"])
        self.assertEqual(
            live_progress.classify_agent_phase({
                "id": "w2", "type_name": "worker", "role": "worker",
                "phase_signals": {"production": True, "validation": True, "last_phase": "validation"},
            }),
            "production",
        )

        acc = live_provider._new_transcript_acc()
        live_provider._apply_transcript_obj(acc, {
            "step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-11-27T10:00:00Z", "input_tokens": 200, "cache_read_tokens": 800, "output_tokens": 50,
            "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/repo/plugin/app.py"}}],
        }, "w-prod")
        entry = live_provider._build_agent_entry(
            agent_id="w-prod", cid="11111111-1111-1111-1111-111111111111", role="worker", type_name="worker",
            status="done", acc=acc, model_hint="gemini-pro", workspace="gravity", workspace_kind="code",
            task_title="Implémenter tests et validation", depth=1, source="swarm",
        )
        self.assertEqual(entry["phase"], "production")

    def test_get_live_session_state_phases_signature_and_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            g_home = tmp_path / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            plugins_root = tmp_path / "plugins"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)
            _write_wf_spi_plugin(plugins_root)

            # 0. No session -> phases pending, current_phase=conception
            st_empty = api.get_live_session_state(
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertFalse(st_empty["available"])
            self.assertEqual(st_empty["current_phase"], "conception")
            self.assertEqual([p["status"] for p in st_empty["phases"]], ["pending", "pending", "pending", "pending"])

            root_cid = "aaaaaaaa-1111-2222-3333-444444444444"
            explore_cid = "bbbbbbbb-1111-2222-3333-444444444444"
            worker_cid = "cccccccc-1111-2222-3333-444444444444"
            verifier_cid = "dddddddd-1111-2222-3333-444444444444"

            t_root = brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(t_root, [
                {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-27T12:00:00Z", "content": "<USER_REQUEST>/gravity-architect \"feature\"</USER_REQUEST>"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-27T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 500, "cache_read_tokens": 1000, "output_tokens": 100, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/specs/spec.md"}}]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-27T12:00:10Z", "model": "gemini-4-neon-high", "input_tokens": 400, "cache_read_tokens": 1000, "output_tokens": 100, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/tasks/task.md"}}]},
            ])
            _write_jsonl(brain / explore_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-27T12:00:02Z", "input_tokens": 300, "cache_read_tokens": 700, "output_tokens": 50},
            ])
            _write_jsonl(brain / worker_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-27T12:00:15Z", "input_tokens": 800, "cache_read_tokens": 1200, "output_tokens": 200, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/gravity/plugin/mod.py"}}]},
            ])
            _write_jsonl(brain / verifier_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "RUNNING", "created_at": "2026-11-27T12:00:25Z", "input_tokens": 250, "cache_read_tokens": 500, "output_tokens": 50, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 plugin/scripts/validate.py --strict"}}]},
            ])

            sg_root = brain / root_cid / ".system_generated"
            (sg_root / "subagents").mkdir(parents=True)
            (sg_root / "swarm").mkdir(parents=True)
            (sg_root / "subagents" / f"{explore_cid}.json").write_text(
                json.dumps({"conversationId": explore_cid, "state": "SUBAGENT_STATE_COMPLETED", "subagentDescriptor": {"typeName": "explore", "role": "Spec Explorer"}}),
                encoding="utf-8",
            )
            (sg_root / "swarm" / "members.json").write_text(
                json.dumps({
                    "title": "Wave 2",
                    "members": {
                        "coordinator": {"conversation_id": root_cid, "role": "coordinator", "phase": "RUNNING", "wake_mode": "mentions"},
                        "w1-builder": {"conversation_id": worker_cid, "role": "worker", "phase": "STOPPED", "desired_state": "STOPPED", "killed": True},
                        "verifier-w2": {"conversation_id": verifier_cid, "role": "worker", "phase": "RUNNING", "wake_mode": "working"},
                    },
                }),
                encoding="utf-8",
            )
            (wf_home / "stub_wf.json").write_text(json.dumps({"stage": "workflow:building", "progress": "1/2"}), encoding="utf-8")

            st1 = api.get_live_session_state(
                session_id=root_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertEqual(st1["current_phase"], "validation")
            self.assertEqual(st1["selected_session"]["current_phase"], "validation")
            self.assertEqual(st1["phases"], st1["selected_session"]["phases"])
            self.assertEqual([p["id"] for p in st1["phases"]], ["conception", "planification", "production", "validation"])
            self.assertEqual([p["status"] for p in st1["phases"]], ["done", "done", "done", "active"])

            by_id = {a["id"]: a for a in st1["agents"]}
            self.assertEqual(by_id[f"sub-{explore_cid[:8]}"]["phase"], "conception")
            self.assertEqual(by_id["w1-builder"]["phase"], "production")
            self.assertEqual(by_id["verifier-w2"]["phase"], "validation")
            self.assertEqual(by_id["coordinator"]["phase"], "validation")

            p_map = {p["id"]: p for p in st1["phases"]}
            self.assertEqual(p_map["conception"]["agents"], 2)
            self.assertEqual(p_map["conception"]["useful_tokens"], 950)
            self.assertEqual(p_map["planification"]["agents"], 1)
            self.assertEqual(p_map["planification"]["useful_tokens"], 500)
            self.assertEqual(p_map["production"]["agents"], 1)
            self.assertEqual(p_map["production"]["useful_tokens"], 1000)
            self.assertEqual(p_map["validation"]["agents"], 1)
            self.assertEqual(p_map["validation"]["useful_tokens"], 300)
            self.assertEqual(sum(p["useful_tokens"] for p in st1["phases"]), st1["summary"]["useful_tokens"])

            bytes_first = live_provider.get_live_cache_stats()["bytes_read"]
            st_unchanged = api.get_live_session_state(
                session_id=root_cid, since_signature=st1["signature"], gravity_home=g_home, brain_dir=brain,
                metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root],
            )
            self.assertTrue(st_unchanged["unchanged"])
            self.assertEqual(live_provider.get_live_cache_stats()["bytes_read"], bytes_first)

            # Workflow stage change invalidates signature (validation stays active while verifier-w2 is still running)
            (wf_home / "stub_wf.json").write_text(json.dumps({"stage": "workflow:done", "progress": "2/2"}), encoding="utf-8")
            st2 = api.get_live_session_state(
                session_id=root_cid, since_signature=st1["signature"], gravity_home=g_home, brain_dir=brain,
                metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root],
            )
            self.assertTrue(st2["changed"])
            self.assertEqual([p["status"] for p in st2["phases"]], ["done", "done", "done", "active"])

            # Finish verifier-w2 -> workflow:done completes all 4 phases
            with (brain / verifier_cid / ".system_generated" / "logs" / "transcript.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-27T12:00:30Z"}) + "\n")
            st2b = api.get_live_session_state(
                session_id=root_cid, since_signature=st2["signature"], gravity_home=g_home, brain_dir=brain,
                metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root],
            )
            self.assertTrue(st2b["changed"])
            self.assertEqual([p["status"] for p in st2b["phases"]], ["done", "done", "done", "done"])

            # Archived via signal_bus (even if workflow returns to idle) -> all 4 phases done
            (wf_home / "stub_wf.json").unlink()
            ended_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            publish_signal(
                "session-metrics", "archive-index", "gravity-metrics",
                {"archived_cids": {root_cid: {"status": "archived", "ended_at": ended_iso}}},
                sample_count=1, window_size=1, gravity_home=g_home,
            )
            st3 = api.get_live_session_state(
                session_id=root_cid, since_signature=st2b["signature"], gravity_home=g_home, brain_dir=brain,
                metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root],
            )
            self.assertTrue(st3["changed"])
            self.assertEqual([p["status"] for p in st3["phases"]], ["done", "done", "done", "done"])

            # Payload budget <= MAX_PAYLOAD_BYTES even under heavy agents/events
            big_cid = "eeeeeeee-1111-2222-3333-444444444444"
            heavy_steps = [
                {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-27T12:09:55Z", "content": '/gravity-architect "heavy"'},
                *[
                    {
                        "step_index": i,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": "2026-11-27T12:10:00Z",
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "tool_calls": [{"name": "edit_file", "args": {"Path": f"/tmp/repo/f{i}.py", "Blob": "x" * 200}}],
                    }
                    for i in range(1, 61)
                ],
            ]
            _write_jsonl(brain / big_cid / ".system_generated" / "logs" / "transcript.jsonl", heavy_steps)
            st_big = api.get_live_session_state(
                session_id=big_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            encoded_len = len(json.dumps(st_big, ensure_ascii=False).encode("utf-8"))
            self.assertLess(encoded_len, live_provider.MAX_PAYLOAD_BYTES)
            self.assertEqual(len(st_big["phases"]), 4)
            self.assertEqual(st_big["current_phase"], "production")

    def test_reused_conversation_start_step_window_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain, g_home = tmp_path / "brain", tmp_path / "gravity"
            m_home, wf_home, plugins_root = g_home / "metrics", g_home / "workflow", tmp_path / "plugins"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)
            _write_wf_spi_plugin(plugins_root)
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
if a.view == "live-meta":
    caps = json.loads((m_home / "captures.json").read_text(encoding="utf-8"))
    rec = json.loads((m_home / "recorded.json").read_text(encoding="utf-8"))
    print(json.dumps({"ok": True, "active_captures": caps, "session_meta": {}, "recorded_by_cid": rec, "recent_archived": [], "signature": "lm"}))
else:
    print(json.dumps({"available": True, "changed": True, "unchanged": False, "signature": "m", "records": []}))
"""
            mod_dir = plugins_root / "gravity-metrics"
            (mod_dir / "config").mkdir(parents=True)
            (mod_dir / "scripts").mkdir(parents=True)
            (mod_dir / "plugin.json").write_text(json.dumps({"name": "gravity-metrics", "displayName": "M", "version": "0.1.0", "description": "M", "logo": "a.svg", "suggestedPrompts": ["1", "2", "3"], "author": {"name": "G"}, "homepage": "https://x", "repository": "https://x.git"}), encoding="utf-8")
            (mod_dir / "config" / "module.json").write_text(json.dumps({"schema_version": 1, "id": "metrics", "plugin_name": "gravity-metrics", "role": "M", "storage": {"subdir": "metrics"}, "commands": ["/m"], "capabilities": ["spi-1"], "ui": {"mode": "none", "target": "gravity"}, "signals": {"produces": [], "consumes": []}, "dashboard": {"provider_script": "scripts/dashboard_provider.py", "views": ["metrics", "live-meta"], "actions": []}}), encoding="utf-8")
            (mod_dir / "scripts" / "dashboard_provider.py").write_text(spi_script, encoding="utf-8")

            cid = "11111111-aaaa-bbbb-cccc-000000000001"
            old_w_cid = "22222222-aaaa-bbbb-cccc-000000000002"
            old_sub_cid = "33333333-aaaa-bbbb-cccc-000000000003"
            new_sub_cid = "44444444-aaaa-bbbb-cccc-000000000004"

            _write_jsonl(brain / cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-29T09:00:00Z", "content": "/swarm"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-29T09:01:00Z", "input_tokens": 900, "cache_read_tokens": 2000, "output_tokens": 300, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/gravity/plugin/old.py"}}]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-29T09:02:00Z", "input_tokens": 200, "cache_read_tokens": 500, "output_tokens": 50, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 plugin/scripts/validate.py --strict"}}]},
                {"step_index": 3, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:01Z", "content": "<USER_REQUEST>/gravity-architect \"nouvelle spec\"</USER_REQUEST>"},
                {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:11Z", "input_tokens": 120, "cache_read_tokens": 300, "output_tokens": 40, "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]},
            ])
            _write_jsonl(brain / old_w_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-29T09:01:10Z", "input_tokens": 500, "output_tokens": 100},
            ])
            _write_jsonl(brain / old_sub_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-29T09:01:20Z", "input_tokens": 400, "output_tokens": 80},
            ])
            _write_jsonl(brain / new_sub_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:15Z", "input_tokens": 80, "cache_read_tokens": 100, "output_tokens": 20},
            ])
            sg = brain / cid / ".system_generated"
            (sg / "subagents").mkdir(parents=True)
            (sg / "swarm").mkdir(parents=True)
            (sg / "subagents" / f"{old_sub_cid}.json").write_text(json.dumps({"conversationId": old_sub_cid, "spawnStepIndex": 1, "state": "SUBAGENT_STATE_COMPLETED", "subagentDescriptor": {"typeName": "builder", "role": "Old"}}), encoding="utf-8")
            (sg / "subagents" / f"{new_sub_cid}.json").write_text(json.dumps({"conversationId": new_sub_cid, "spawnStepIndex": 4, "state": "SUBAGENT_STATE_COMPLETED", "subagentDescriptor": {"typeName": "explore", "role": "New Reader"}}), encoding="utf-8")
            (sg / "swarm" / "members.json").write_text(json.dumps({"title": "Old Wave", "members": {"coordinator": {"conversation_id": cid, "role": "coordinator"}, "old-worker": {"conversation_id": old_w_cid, "role": "worker"}}}), encoding="utf-8")
            (sg / "swarm" / "plan.json").write_text(json.dumps({"goal": {"title": "Old Goal"}}), encoding="utf-8")

            (m_home / "recorded.json").write_text(json.dumps({cid: {"conversation_id": cid, "label": "Old Label", "status": "archived", "detail_slug": "old-slug", "ended_at": "2026-11-29T09:05:00Z"}}), encoding="utf-8")
            (m_home / "captures.json").write_text(json.dumps({cid: {"label": "New Run", "project": "gravity", "start_step": 0, "started_at": "2026-11-30T10:00:00Z"}}), encoding="utf-8")

            st_zero = api.get_live_session_state(session_id=cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            (m_home / "captures.json").write_text(json.dumps({cid: {"label": "New Run", "project": "gravity", "start_step": 3, "started_at": "2026-11-30T10:00:00Z"}}), encoding="utf-8")
            st_win = api.get_live_session_state(session_id=cid, since_signature=st_zero["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])

            self.assertTrue(st_win["changed"])
            self.assertNotEqual(st_win["signature"], st_zero["signature"])
            self.assertEqual(st_win["current_phase"], "conception")
            self.assertEqual([p["status"] for p in st_win["phases"]], ["active", "pending", "pending", "pending"])
            self.assertEqual([a["conversation_id"] for a in st_win["agents"]], [cid, new_sub_cid])
            self.assertEqual(st_win["agents"][1]["spawn_step"], 4)
            sel = st_win["selected_session"]
            self.assertEqual((sel["detail_slug"], sel["recorded"], sel["swarm_title"], sel["goal_title"], sel["label"], sel["start_step"]), ("", False, "", "", "New Run", 3))
            self.assertEqual((sel["session_key"], sel["hidden_subagents_count"], sel["windowed"], sel["full_conversation"]), (cid, 2, True, False))
            self.assertEqual(st_win["summary"]["useful_tokens"], 260)
            self.assertTrue(api.get_live_session_state(session_id=cid, since_signature=st_win["signature"], gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])["unchanged"])

            # Toggle full_conversation=True exposes all prior swarm/subagent steps and keeps start_step for UI toggle-back
            st_full = api.get_live_session_state(
                session_id=cid, since_signature=st_win["signature"], full_conversation=True,
                gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root],
            )
            self.assertTrue(st_full["changed"])
            self.assertNotEqual(st_full["signature"], st_win["signature"])
            sel_full = st_full["selected_session"]
            self.assertEqual((sel_full["full_conversation"], sel_full["windowed"], sel_full["hidden_subagents_count"], sel_full["start_step"]), (True, False, 0, 3))
            self.assertEqual((sel_full["swarm_title"], sel_full["goal_title"]), ("Old Wave", "Old Goal"))
            self.assertEqual({a["conversation_id"] for a in st_full["agents"]}, {cid, old_w_cid, old_sub_cid, new_sub_cid})
            self.assertEqual(st_full["summary"]["useful_tokens"], 2790)
            self.assertTrue(api.get_live_session_state(session_id=cid, since_signature=st_full["signature"], full_conversation=True, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])["unchanged"])
            st_back = api.get_live_session_state(session_id=cid, since_signature=st_full["signature"], full_conversation=False, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root])
            self.assertTrue(st_back["changed"])
            self.assertEqual([a["conversation_id"] for a in st_back["agents"]], [cid, new_sub_cid])
            self.assertEqual(st_back["selected_session"]["hidden_subagents_count"], 2)

    def test_diagnostic_validation_guard_and_four_phase_ventilation(self) -> None:
        self.assertEqual(live_phases.classify_user_input_phase({"content": "<USER_REQUEST>/gravity-architect \"analyser bug\"</USER_REQUEST>"}), "conception")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-workflow \"lancer cycle\""}), "production")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-workflow quick"}), "production")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-workflow evo \"feat\""}), "production")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-workflow"}), "")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-workflow status"}), "")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-workflow quick status"}), "")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-workflow --no-verify"}), "")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/grill-me"}), "")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-architect"}), "")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-architect status"}), "")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/gravity-architect task"}), "planification")
        self.assertEqual(live_phases.classify_user_input_phase({"content": "/plan"}), "planification")
        self.assertEqual(live_phases.classify_write_phase("/tmp/ws/specs/spec.md"), "")
        self.assertEqual(live_phases.classify_tool_phase("exit_plan_mode", {}), "planification")
        self.assertEqual(live_phases.classify_tool_phase("update_steps", {}), "planification")
        self.assertEqual(live_phases.classify_tool_phase("ask_question", {}), "")
        self.assertEqual(live_phases.classify_tool_phase("run_command", {"CommandLine": "python3 waves.py --check-waves"}), "planification")

        # Anti-jump guard: diagnostic validate.py after exit_plan_mode does NOT jump to validation
        acc_diag = live_provider._new_transcript_acc()
        for obj in (
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:00Z", "content": "<USER_REQUEST>/gravity-architect \"diag\"</USER_REQUEST>"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:05Z", "input_tokens": 100, "output_tokens": 20, "tool_calls": [{"name": "exit_plan_mode", "args": {}}]},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:10Z", "input_tokens": 150, "output_tokens": 30, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 plugin/scripts/validate.py --strict"}}]},
        ):
            live_provider._apply_transcript_obj(acc_diag, obj, "root-diag", is_root=True)
        self.assertFalse(acc_diag["phase_signals"]["validation"])
        self.assertEqual(acc_diag["phase_signals"]["last_phase"], "planification")
        res_diag = live_progress.resolve_session_phases(
            None,
            agents=[live_provider._build_agent_entry(agent_id="root-diag", cid="d1", role="Session racine", type_name="root", status="active", acc=acc_diag, model_hint="m", workspace="gravity", workspace_kind="code", task_title="", depth=0, source="root")],
            signals=acc_diag["phase_signals"],
            root_phase_metrics=acc_diag["phase_metrics"],
        )
        self.assertEqual(res_diag["current_phase"], "planification")
        self.assertEqual([p["status"] for p in res_diag["phases"]], ["done", "active", "pending", "pending"])

        # --ack-editorial explicitly unlocks validation even without production
        acc_ack = live_provider._new_transcript_acc()
        live_provider._apply_transcript_obj(acc_ack, {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:00Z", "content": "/gravity-architect \"editorial\""}, "root-ack", is_root=True)
        live_provider._apply_transcript_obj(acc_ack, {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:05Z", "input_tokens": 50, "output_tokens": 10, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 sync_tracking.py --ack-editorial"}}]}, "root-ack", is_root=True)
        self.assertTrue(acc_ack["phase_signals"]["validation"])

        # has_swarm_activity: /gravity-workflow does NOT set it, <USER_REQUEST>/swarm and swarm tool DO
        acc_wf_sw = live_provider._new_transcript_acc()
        live_provider._apply_transcript_obj(acc_wf_sw, {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:00Z", "content": "/gravity-workflow \"lancer cycle\""}, "root-wf", is_root=True)
        self.assertFalse(acc_wf_sw["has_swarm_activity"])
        live_provider._apply_transcript_obj(acc_wf_sw, {"step_index": 1, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:05Z", "content": "<USER_REQUEST>/swarm go</USER_REQUEST>"}, "root-wf", is_root=True)
        self.assertTrue(acc_wf_sw["has_swarm_activity"])

        # Anti-regression & validation -> production remediation
        acc_reg = live_provider._new_transcript_acc()
        for obj in (
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:00Z", "content": "/gravity-architect \"monotone\""},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:05Z", "input_tokens": 50, "output_tokens": 10, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/a.py"}}]},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:10Z", "input_tokens": 50, "output_tokens": 10, "tool_calls": [{"name": "update_steps", "args": {}}]},
        ):
            live_provider._apply_transcript_obj(acc_reg, obj, "root-reg", is_root=True)
        self.assertEqual(acc_reg["phase_signals"]["last_phase"], "production")
        self.assertFalse(acc_reg["phase_signals"]["planification"])
        live_provider._apply_transcript_obj(acc_reg, {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:15Z", "input_tokens": 50, "output_tokens": 10, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 -m unittest discover -s tests"}}]}, "root-reg", is_root=True)
        self.assertEqual(acc_reg["phase_signals"]["last_phase"], "validation")
        live_provider._apply_transcript_obj(acc_reg, {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:20Z", "input_tokens": 50, "output_tokens": 10, "tool_calls": [{"name": "update_steps", "args": {}}]}, "root-reg", is_root=True)
        self.assertEqual(acc_reg["phase_signals"]["last_phase"], "validation")
        live_provider._apply_transcript_obj(acc_reg, {"step_index": 5, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:25Z", "input_tokens": 50, "output_tokens": 10, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/fix.py"}}]}, "root-reg", is_root=True)
        self.assertEqual(acc_reg["phase_signals"]["last_phase"], "production")
        res_rem = live_progress.resolve_session_phases(
            None,
            agents=[live_provider._build_agent_entry(agent_id="root-reg", cid="r1", role="Session racine", type_name="root", status="active", acc=acc_reg, model_hint="m", workspace="gravity", workspace_kind="code", task_title="", depth=0, source="root")],
            signals=acc_reg["phase_signals"],
            root_phase_metrics=acc_reg["phase_metrics"],
        )
        self.assertEqual(res_rem["current_phase"], "production")
        self.assertEqual([p["status"] for p in res_rem["phases"]], ["done", "done", "active", "pending"])

        # Full 4-phase ventilation preserves Conception/Planification tokens & caps duration deltas at 120s
        acc_full = live_provider._new_transcript_acc()
        for obj in (
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-11-30T10:00:00Z", "content": "/gravity-architect \"feature\""},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:00:05Z", "input_tokens": 300, "cache_read_tokens": 700, "output_tokens": 100, "tool_calls": [{"name": "ask_question", "args": {}}]},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:10:05Z", "input_tokens": 200, "cache_read_tokens": 500, "output_tokens": 50, "tool_calls": [{"name": "update_steps", "args": {}}]},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:10:20Z", "input_tokens": 500, "cache_read_tokens": 1000, "output_tokens": 150, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/gravity/plugin/mod.py"}}]},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-11-30T10:10:30Z", "input_tokens": 100, "cache_read_tokens": 400, "output_tokens": 50, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 -m unittest discover -s tests"}}]},
        ):
            live_provider._apply_transcript_obj(acc_full, obj, "root-full", is_root=True)
        root_ag = live_provider._build_agent_entry(agent_id="root-full", cid="f1", role="Session racine", type_name="root", status="done", acc=acc_full, model_hint="m", workspace="gravity", workspace_kind="code", task_title="", depth=0, source="root")
        res_full = live_progress.resolve_session_phases(None, agents=[root_ag], signals=acc_full["phase_signals"], root_phase_metrics=acc_full["phase_metrics"])
        self.assertEqual(res_full["current_phase"], "validation")
        self.assertEqual(root_ag["phases"], ["conception", "planification", "production", "validation"])
        by_id = {p["id"]: p for p in res_full["phases"]}
        self.assertEqual((by_id["conception"]["useful_tokens"], by_id["conception"]["duration_s"], by_id["conception"]["agents"]), (400, 5.0, 1))
        self.assertEqual((by_id["planification"]["useful_tokens"], by_id["planification"]["duration_s"], by_id["planification"]["agents"]), (250, 120.0, 1))
        self.assertEqual((by_id["production"]["useful_tokens"], by_id["production"]["duration_s"], by_id["production"]["agents"]), (650, 15.0, 1))
        self.assertEqual((by_id["validation"]["useful_tokens"], by_id["validation"]["duration_s"], by_id["validation"]["agents"]), (150, 10.0, 1))
        self.assertEqual(sum(p["useful_tokens"] for p in res_full["phases"]), root_ag["useful_tokens"])

        # Backward compatibility when root_phase_metrics=None
        res_compat = live_progress.build_live_phases(None, agents=[root_ag], signals=acc_full["phase_signals"])
        self.assertEqual({p["id"]: p["useful_tokens"] for p in res_compat["phases"]}, {"conception": 0, "planification": 0, "production": 0, "validation": 1450})

    def test_cas_b_lock_without_conception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain, g_home = tmp_path / "brain", tmp_path / "gravity"
            m_home, wf_home, plugins_root = g_home / "metrics", g_home / "workflow", tmp_path / "plugins"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)
            _write_wf_spi_plugin(plugins_root)
            (wf_home / "stub_wf.json").write_text(json.dumps({"stage": "workflow:building", "progress": "1/2"}), encoding="utf-8")

            cid = "ffffffff-1111-2222-3333-444444444444"
            _write_jsonl(brain / cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T09:00:00Z", "content": '/gravity-workflow "lancer cycle"'},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T09:00:10Z", "input_tokens": 300, "output_tokens": 60, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/specs/spec.md"}}]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T09:00:20Z", "input_tokens": 250, "output_tokens": 50, "tool_calls": [{"name": "update_steps", "args": {}}]},
                {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T09:00:30Z", "input_tokens": 400, "output_tokens": 80, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/plugin/mod.py"}}]},
                {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T09:00:40Z", "input_tokens": 150, "output_tokens": 30, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 plugin/scripts/validate.py --strict"}}]},
            ])
            st = api.get_live_session_state(
                session_id=cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, workflow_home=wf_home, plugin_roots=[plugins_root]
            )
            self.assertEqual(st["current_phase"], "conception")
            self.assertEqual([p["status"] for p in st["phases"]], ["pending", "pending", "pending", "pending"])
            for ph in st["phases"]:
                self.assertEqual((ph["tokens"], ph["useful_tokens"], ph["agents"], ph["duration_s"]), (0, 0, 0, 0.0))

    def test_active_step_gap_intervals_and_root_phase_duration_exclusion(self) -> None:
        self.assertFalse(live_phases.is_active_step_gap("USER_INPUT", "hello"))
        self.assertFalse(live_phases.is_active_step_gap("SYSTEM_MESSAGE", "[Message] sender=system content=wake"))
        self.assertFalse(live_phases.is_active_step_gap("SYSTEM_MESSAGE", "[Message] sender=ba97a7b3-4693-41b7-b92f-2de319a00fd7 content=done"))
        self.assertTrue(live_phases.is_active_step_gap("SYSTEM_MESSAGE", "[Message] sender=ba97a7b3-4693-41b7-b92f-2de319a00fd7/task-12 content=done"))
        self.assertTrue(live_phases.is_active_step_gap("SYSTEM_MESSAGE", 'Task id "conv/task-3" finished'))
        self.assertTrue(live_phases.is_active_step_gap("PLANNER_RESPONSE", ""))
        self.assertTrue(live_phases.is_active_step_gap("GENERIC", "output"))

        ivs: list[tuple[float, float]] = []
        live_phases.append_active_interval(ivs, 100.0, 110.0)
        live_phases.append_active_interval(ivs, 110.0, 125.0)
        live_phases.append_active_interval(ivs, 120.0, 130.0)
        live_phases.append_active_interval(ivs, 150.0, 160.0)
        live_phases.append_active_interval(ivs, 95.0, 102.0)  # out-of-order overlap
        live_phases.append_active_interval(ivs, 200.0, 200.0)  # empty ignored
        self.assertEqual(ivs, [(95.0, 130.0), (150.0, 160.0)])
        self.assertEqual(live_phases.intervals_duration_s(ivs), 45.0)
        merged = live_phases.merge_active_intervals([ivs, [(125.0, 155.0), (170.0, 180.0)]])
        self.assertEqual(merged, [(95.0, 160.0), (170.0, 180.0)])
        self.assertEqual(live_phases.intervals_duration_s(merged), 75.0)

        acc = live_provider._new_transcript_acc()
        steps = [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:00:00Z", "content": "/gravity-architect \"feat\""},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:10Z", "input_tokens": 100, "output_tokens": 20, "tool_calls": [{"name": "ask_question", "args": {}}]},
            # 10 min human pause before USER_INPUT -> excluded
            {"step_index": 2, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:10:10Z", "content": "ok"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:10:25Z", "input_tokens": 100, "output_tokens": 20, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/repo/a.py"}}]},
            # 5 min subagent wake SYSTEM_MESSAGE -> excluded
            {"step_index": 4, "type": "SYSTEM_MESSAGE", "status": "DONE", "created_at": "2026-12-01T10:15:25Z", "content": "[Message] sender=11111111-2222-3333-4444-555555555555 content=done"},
            # 200s own background task SYSTEM_MESSAGE -> included and capped at 120s
            {"step_index": 5, "type": "SYSTEM_MESSAGE", "status": "DONE", "created_at": "2026-12-01T10:18:45Z", "content": "[Message] sender=aaaaaaaa/task-4 finished"},
            # Non-monotonic timestamp -> 0s (never negative)
            {"step_index": 6, "type": "GENERIC", "status": "DONE", "created_at": "2026-12-01T10:18:40Z", "content": "skew"},
        ]
        for st in steps:
            live_provider._apply_transcript_obj(acc, st, "root-gap")
        self.assertEqual(acc["phase_metrics"]["conception"]["duration_s"], 10.0)
        self.assertEqual(acc["phase_metrics"]["production"]["duration_s"], 135.0)
        ag = live_provider._build_agent_entry(
            agent_id="root-gap", cid="c-gap", role="Session racine", type_name="root",
            status="done", acc=acc, model_hint="m", workspace="gravity", workspace_kind="code", task_title="",
        )
        self.assertEqual(ag["active_s"], 145.0)
        self.assertEqual(ag["duration_s"], 145.0)
        self.assertEqual(ag["lifespan_s"], 1120.0)
        self.assertEqual(ag["idle_gap_s"], 975.0)

    def test_validation_phase_blocked_without_production_and_research_priority(self) -> None:
        # research/explorer subagent with Verifier role stays conception and never triggers validation
        res_research = live_progress.build_live_phases(
            None,
            agents=[
                {"id": "coord", "depth": 0, "source": "root", "status": "active"},
                {"id": "res-1", "depth": 1, "source": "subagent", "type_name": "research", "role": "Anchor & Budget Verifier", "status": "active", "useful_tokens": 120},
            ],
            signals={"has_session": True, "conception": True, "last_phase": "conception"},
        )
        self.assertEqual(res_research["current_phase"], "conception")
        self.assertEqual([p["status"] for p in res_research["phases"]], ["active", "pending", "pending", "pending"])

        # Even if a verifier agent, signal, workflow review or architect state reports validation without production, validation stays blocked
        res_blocked = live_progress.build_live_phases(
            {"available": True, "stage": "workflow:review", "nodes": {"planner": "done", "reviewer": "running"}},
            architect_state={"current_phase": "validation", "cycle_phases": [{"id": "conception", "status": "done"}, {"id": "validation", "status": "active"}]},
            agents=[
                {"id": "coord", "depth": 0, "source": "root", "status": "active"},
                {"id": "ver-1", "depth": 1, "source": "subagent", "type_name": "verifier", "role": "Verifier", "status": "error", "useful_tokens": 80},
            ],
            signals={"has_session": True, "conception": True, "planification": True, "validation": True, "last_phase": "validation"},
        )
        self.assertEqual(res_blocked["current_phase"], "planification")
        self.assertEqual([p["status"] for p in res_blocked["phases"]], ["done", "active", "pending", "pending"])

        # Once production is reached, validation unlocks normally
        res_ok = live_progress.build_live_phases(
            None,
            agents=[
                {"id": "coord", "depth": 0, "source": "root", "status": "active"},
                {"id": "b-1", "depth": 1, "source": "swarm", "role": "builder", "status": "done", "useful_tokens": 200},
                {"id": "v-1", "depth": 1, "source": "swarm", "role": "verifier", "status": "active", "useful_tokens": 100},
            ],
            signals={"has_session": True, "conception": True, "production": True, "validation": True, "last_phase": "validation"},
        )
        self.assertEqual(res_ok["current_phase"], "validation")
        self.assertEqual([p["status"] for p in res_ok["phases"]], ["done", "done", "done", "active"])

    def test_extract_bridge_send_targets_json_quoted_heredocs_and_continuous_neutral_status(self) -> None:
        # JSON double-quoted CommandLine (1 and 2 levels)
        single_json = json.dumps('python3 ~/.agent-bridge/bridge.py send claude:main "hello world"')
        self.assertEqual(live_phases._extract_bridge_send_targets(single_json), ["claude:main"])
        double_json = json.dumps(single_json)
        self.assertEqual(live_phases._extract_bridge_send_targets(double_json), ["claude:main"])

        # Heredoc with unmatched quote causing shlex ValueError
        heredoc_cmd = (
            "MSG=$(cat <<'EOF'\n"
            "Don't break on single quote!\n"
            "EOF\n"
            ') && /usr/bin/python3 /home/user/.agent-bridge/bridge.py send remote:pc/claude:main "$MSG"'
        )
        self.assertEqual(live_phases._extract_bridge_send_targets(heredoc_cmd), ["remote:pc/claude:main"])

        # Heredoc with --reply-to flag after send & inline subshell heredoc
        heredoc_flag = (
            'python3 ~/.agent-bridge/bridge.py send --reply-to m-42 agy:sub "$(cat <<\'EOF\'\n'
            "it's ok\n"
            'EOF\n)"'
        )
        self.assertEqual(live_phases._extract_bridge_send_targets(heredoc_flag), ["agy:sub"])

        # Quoted bridge.py inside bash -c
        bash_c = '''bash -c "python3 ~/.agent-bridge/bridge.py send vibe:helper 'ok'"'''
        self.assertEqual(live_phases._extract_bridge_send_targets(bash_c), ["vibe:helper"])

        # Non-send bridge calls remain empty
        self.assertEqual(live_phases._extract_bridge_send_targets("python3 ~/.agent-bridge/bridge.py list"), [])
        self.assertEqual(live_phases._extract_bridge_send_targets("python3 ~/.agent-bridge/bridge.py send"), [])

        # build_continuous_phases emits only "active" / "idle" (no "done" / "pending")
        pm = {
            "conception": {"useful_tokens": 200, "tokens": 500, "llm_calls": 1, "duration_s": 5.0},
            "planification": {"useful_tokens": 0, "tokens": 0, "llm_calls": 0, "duration_s": 0.0},
            "production": {"useful_tokens": 400, "tokens": 900, "llm_calls": 1, "duration_s": 10.0},
            "validation": {"useful_tokens": 0, "tokens": 0, "llm_calls": 0, "duration_s": 0.0},
        }
        for archived in (False, True):
            cont = live_phases.build_continuous_phases(
                agents=[{"id": "root-1", "depth": 0, "source": "root", "useful_tokens": 600, "duration_s": 15.0}],
                signals={"last_phase": "conception"},
                is_archived=archived,
                root_phase_metrics=pm,
            )
            by_id = {p["id"]: p["status"] for p in cont["phases"]}
            self.assertEqual(by_id, {"conception": "active", "planification": "idle", "production": "active", "validation": "idle"})
            self.assertFalse(any(s in ("done", "pending") for s in by_id.values()))

    def test_compact_active_spans_and_live_provider_active_spans(self) -> None:
        self.assertEqual(live_phases.compact_active_spans([], origin_s=100.0), [])
        self.assertEqual(live_phases.compact_active_spans([(100.0, 105.0)], origin_s=100.0, max_spans=0), [])
        # Unsorted, overlapping, pre-origin clamp, completely-before-origin dropped
        spans = live_phases.compact_active_spans(
            [(110.24, 115.66), (80.0, 90.0), (95.0, 102.04), (101.0, 104.06)],
            origin_s=100.0,
        )
        self.assertEqual(spans, [[0.0, 4.1], [10.2, 15.7]])

        # Smallest gaps merged when count > max_spans (26 spans -> 24 spans)
        many = [(100.0 + i * 10.0, 100.0 + i * 10.0 + 2.0) for i in range(26)]
        # Make gap between 3 & 4 = 0.5s and gap between 12 & 13 = 1.0s (other gaps = 8.0s)
        many[4] = (many[3][1] + 0.5, many[3][1] + 2.5)
        many[13] = (many[12][1] + 1.0, many[12][1] + 3.0)
        compacted = live_phases.compact_active_spans(many, origin_s=100.0)
        self.assertEqual(len(compacted), 24)
        self.assertEqual(compacted[3], [30.0, 34.5])
        self.assertEqual(compacted[11], [120.0, 125.0])

        # Direct _build_agent_entry falls back to agent t0
        acc = live_provider._new_transcript_acc()
        live_provider._apply_transcript_obj(acc, {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:00:00Z", "content": "go"}, "ag-1")
        live_provider._apply_transcript_obj(acc, {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:12Z"}, "ag-1")
        ag = live_provider._build_agent_entry(
            agent_id="ag-1", cid="c-1", role="worker", type_name="worker", status="done",
            acc=acc, model_hint="m", workspace="gravity", workspace_kind="code", task_title="",
        )
        self.assertEqual(ag["active_spans"], [[0.0, 12.0]])

        # End-to-end get_live_session_state emits active_spans relative to session origin
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain, g_home, plugins_root = tmp_path / "brain", tmp_path / "gravity", tmp_path / "plugins"
            (g_home / "metrics").mkdir(parents=True)
            (g_home / "workflow").mkdir(parents=True)
            _write_wf_spi_plugin(plugins_root)
            r_cid = "eeeeeeee-1111-2222-3333-444444444444"
            c_cid = "ffffffff-1111-2222-3333-444444444444"
            _write_jsonl(brain / r_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:00:00Z", "content": "/gravity-workflow build"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:10Z"},
                {"step_index": 2, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:01:00Z", "content": "next"},
                {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:01:20Z"},
            ])
            _write_jsonl(brain / c_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-01T10:00:30Z", "content": "sub"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-01T10:00:45Z"},
            ])
            sub_dir = brain / r_cid / ".system_generated" / "subagents"
            sub_dir.mkdir(parents=True)
            (sub_dir / f"{c_cid}.json").write_text(json.dumps({"conversationId": c_cid, "state": "SUBAGENT_STATE_COMPLETED", "subagentDescriptor": {"typeName": "worker", "role": "Worker"}}), encoding="utf-8")
            st = api.get_live_session_state(
                session_id=r_cid, gravity_home=g_home, brain_dir=brain, metrics_home=g_home / "metrics", workflow_home=g_home / "workflow", plugin_roots=[plugins_root],
            )
            by_id = {a["id"]: a for a in st["agents"]}
            self.assertEqual(by_id[f"root-{r_cid[:8]}"]["active_spans"], [[0.0, 10.0], [60.0, 80.0]])
            self.assertEqual(by_id[f"sub-{c_cid[:8]}"]["active_spans"], [[30.0, 45.0]])


if __name__ == "__main__":
    unittest.main()
