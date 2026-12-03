"""Unit tests for Diaulos live transcript merge with RO _shared/diaulos_reader.py (TASK-DIA-03)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugin"
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from dashboard.providers import live_phases, live_provider  # noqa: E402


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


class TestLiveDiaulosMerge(unittest.TestCase):
    def setUp(self) -> None:
        live_provider.reset_live_cache()

    def tearDown(self) -> None:
        live_provider.reset_live_cache()

    def test_update_diaulos_acc_pending_transitions_and_zero_body_leak(self) -> None:
        acc: dict[str, object] = {}
        steps = [
            {"type": "USER_INPUT", "created_at": "2026-12-02T10:00:00Z", "content": "SECRET_HUMAN_PROMPT"},
            {"type": "USER_INPUT", "created_at": "2026-12-02T10:01:00Z", "content": '<bridge-message from="remote:pc/claude:main">SECRET_INBOUND_BODY</bridge-message>'},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-12-02T10:02:00Z", "tool_calls": [{"name": "run_command", "args": {"CommandLine": 'python3 ~/.agent-bridge/bridge.py send --reply-to m1 remote:pc/claude:main "SECRET_OUTBOUND_BODY"'}}]},
            {"type": "USER_INPUT", "created_at": "2026-12-02T10:03:00Z", "content": '<bridge-message from="claude:sub">SECRET_SECOND_BODY</bridge-message>'},
        ]
        for idx, step in enumerate(steps):
            live_phases.update_diaulos_acc(acc, step)
            if idx == 1:
                mid = live_phases.build_live_diaulos([acc], {"available": False, "peers": [], "inbox_pending": {}})
                self.assertTrue(mid["pending_reply"])
                self.assertEqual(mid["pending_peers"], ["remote:pc/claude:main"])
            elif idx == 2:
                replied = live_phases.build_live_diaulos([acc], {"available": False, "peers": [], "inbox_pending": {}})
                self.assertFalse(replied["pending_reply"])
                self.assertEqual(replied["pending_peers"], [])

        final = live_phases.build_live_diaulos([acc], {"available": False, "peers": [], "inbox_pending": {}})
        self.assertFalse(final["available"])
        self.assertEqual(final["user_turns"], 1)
        self.assertEqual(final["peer_turns_in"], 2)
        self.assertEqual(final["peer_turns_out"], 1)
        self.assertEqual(final["peer_turns_total"], 3)
        self.assertTrue(final["pending_reply"])
        self.assertEqual(final["pending_peers"], ["claude:sub"])
        dumped = json.dumps(final)
        for secret in ("SECRET_HUMAN_PROMPT", "SECRET_INBOUND_BODY", "SECRET_OUTBOUND_BODY", "SECRET_SECOND_BODY"):
            self.assertNotIn(secret, dumped)

    def test_get_live_session_state_bridge_absent_and_present_ro(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home_dir = root / "home"
            home_dir.mkdir()
            g_home = root / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            brain = root / "brain"
            cid = "11111111-2222-3333-4444-555555555555"
            tpath = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(tpath, [
                {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-02T11:00:00Z", "content": "Analyse simple"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": "2026-12-02T11:00:05Z", "model": "gemini-4-flash", "input_tokens": 100, "output_tokens": 20, "tool_calls": []},
            ])

            env_clean = {k: v for k, v in os.environ.items() if k != "AGENT_BRIDGE_HOME"}
            with mock.patch.dict(os.environ, env_clean, clear=True):
                solo = live_provider.get_live_session_state(
                    session_id=cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home,
                    workflow_home=wf_home, home_dir=home_dir, plugin_roots=[],
                )
            self.assertFalse((home_dir / ".agent-bridge").exists())
            self.assertEqual(solo["diaulos"], {
                "available": False, "user_turns": 1, "peer_turns_in": 0, "peer_turns_out": 0,
                "peer_turns_total": 0, "pending_reply": False, "pending_peers": [], "peers": [],
            })

            # Append Diaulos messages to transcript (incremental JSONL) and populate $AGENT_BRIDGE_HOME
            with tpath.open("a", encoding="utf-8") as fh:
                for row in (
                    {"step_index": 2, "type": "USER_INPUT", "created_at": "2026-12-02T11:01:00Z", "content": '<bridge-message from="remote:pc/claude:main">PRIVATE_MSG</bridge-message>'},
                    {"step_index": 3, "type": "PLANNER_RESPONSE", "created_at": "2026-12-02T11:01:10Z", "model": "gemini-4-flash", "input_tokens": 200, "output_tokens": 40, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 ~/.agent-bridge/bridge.py send remote:pc/claude:main 'SECRET_REPLY'"}}]},
                    {"step_index": 4, "type": "USER_INPUT", "created_at": "2026-12-02T11:02:00Z", "content": '<bridge-message from="remote:pc/claude:main">PRIVATE_MSG_2</bridge-message>'},
                ):
                    fh.write(json.dumps(row) + "\n")
            bridge = root / "bridge"
            (bridge / "peers").mkdir(parents=True)
            (bridge / "inbox" / f"agy-{cid}").mkdir(parents=True)
            (bridge / "peers" / "remote-pc-claude-main.json").write_text(
                json.dumps({"address": "remote:pc/claude:main", "workspace": "/repo/moonscape", "live": True, "last_seen": time.time()}),
                encoding="utf-8",
            )
            (bridge / "peers" / f"agy-{cid}.json").write_text(
                json.dumps({"address": f"agy:{cid}", "workspace": "/repo/gravity", "live": True}),
                encoding="utf-8",
            )
            (bridge / "inbox" / f"agy-{cid}" / "100-m.json").write_text('{"id":"100","body":"TOP_SECRET_INBOX"}', encoding="utf-8")

            with mock.patch.dict(os.environ, {"AGENT_BRIDGE_HOME": str(bridge)}, clear=False):
                merged = live_provider.get_live_session_state(
                    session_id=cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home,
                    workflow_home=wf_home, home_dir=home_dir, plugin_roots=[],
                )
                unchanged = live_provider.get_live_session_state(
                    session_id=cid, since_signature=merged["signature"], gravity_home=g_home, brain_dir=brain,
                    metrics_home=m_home, workflow_home=wf_home, home_dir=home_dir, plugin_roots=[],
                )
                self.assertTrue(unchanged["unchanged"])
                # Adding a peer in bridge invalidates signature
                (bridge / "peers" / "vibe-helper.json").write_text(
                    json.dumps({"address": "vibe:helper", "workspace": "/repo/vibe", "live": True}),
                    encoding="utf-8",
                )
                refreshed = live_provider.get_live_session_state(
                    session_id=cid, since_signature=merged["signature"], gravity_home=g_home, brain_dir=brain,
                    metrics_home=m_home, workflow_home=wf_home, home_dir=home_dir, plugin_roots=[],
                )
            self.assertFalse(refreshed["unchanged"])
            dia = merged["diaulos"]
            self.assertTrue(dia["available"])
            self.assertEqual(dia["user_turns"], 1)
            self.assertEqual(dia["peer_turns_in"], 2)
            self.assertEqual(dia["peer_turns_out"], 1)
            self.assertEqual(dia["peer_turns_total"], 3)
            self.assertTrue(dia["pending_reply"])
            self.assertEqual(dia["pending_peers"], ["remote:pc/claude:main"])
            self.assertEqual(len(dia["peers"]), 1)
            peer = dia["peers"][0]
            self.assertEqual(peer["address"], "remote:pc/claude:main")
            self.assertEqual(peer["kind"], "remote")
            self.assertEqual(peer["workspace"], "/repo/moonscape")
            self.assertTrue(peer["live"])
            self.assertEqual((peer["in_count"], peer["out_count"]), (2, 1))
            dumped_dia = json.dumps(refreshed["diaulos"])
            for secret in ("PRIVATE_MSG", "SECRET_REPLY", "TOP_SECRET_INBOX"):
                self.assertNotIn(secret, dumped_dia)
            dumped_all = json.dumps(refreshed)
            for secret in ("PRIVATE_MSG", "TOP_SECRET_INBOX"):
                self.assertNotIn(secret, dumped_all)

    def test_archive_only_session_projects_diaulos_and_merges_subagent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home_dir = root / "home"
            home_dir.mkdir()
            g_home = root / "gravity"
            m_home = g_home / "metrics"
            wf_home = g_home / "workflow"
            brain = root / "brain"
            root_cid = "aaaaaaaa-1111-2222-3333-444444444444"
            sub_cid = "bbbbbbbb-1111-2222-3333-444444444444"
            _write_jsonl(brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-02T12:00:00Z", "content": "Go"},
                {"step_index": 1, "type": "USER_INPUT", "created_at": "2026-12-02T12:01:00Z", "content": '<bridge-message from="claude:1">BODY</bridge-message>'},
            ])
            sub_dir = brain / root_cid / ".system_generated" / "subagents"
            sub_dir.mkdir(parents=True)
            (sub_dir / f"{sub_cid}.json").write_text(json.dumps({"conversationId": sub_cid, "state": "DONE"}), encoding="utf-8")
            _write_jsonl(brain / sub_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "created_at": "2026-12-02T12:02:00Z", "model": "gemini-4-flash", "input_tokens": 50, "output_tokens": 10, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 bridge.py send claude"}}]},
            ])

            env_clean = {k: v for k, v in os.environ.items() if k != "AGENT_BRIDGE_HOME"}
            with mock.patch.dict(os.environ, env_clean, clear=True):
                st = live_provider.get_live_session_state(
                    session_id=root_cid, gravity_home=g_home, brain_dir=brain, metrics_home=m_home,
                    workflow_home=wf_home, home_dir=home_dir, plugin_roots=[],
                )
            self.assertEqual(st["diaulos"]["user_turns"], 1)
            self.assertEqual(st["diaulos"]["peer_turns_in"], 1)
            self.assertEqual(st["diaulos"]["peer_turns_out"], 1)
            self.assertEqual(st["diaulos"]["peer_turns_total"], 2)

            # Archive-only fallback with seed_diaulos
            det_mock = {
                "found": True, "slug": "2026-12-02_arch", "conversation_id": "cccccccc-1111-2222-3333-444444444444",
                "record": {"conversation_id": "cccccccc-1111-2222-3333-444444444444", "detail_slug": "2026-12-02_arch", "status": "archived"},
                "detail": {"summary": {"input_tokens": 100, "output_tokens": 50}, "diaulos": {"user_turns": 2, "peer_turns_in": 3, "peer_turns_out": 1, "pending_peers": ["vibe:1"], "peers": [{"address": "vibe:1", "kind": "vibe", "in_count": 3, "out_count": 1}]}},
            }
            with mock.patch.dict(os.environ, env_clean, clear=True), mock.patch.object(live_provider, "invoke_dashboard_provider", return_value=det_mock):
                ao = live_provider.get_live_session_state(
                    session_id="2026-12-02_arch", gravity_home=g_home, brain_dir=brain, metrics_home=m_home,
                    workflow_home=wf_home, home_dir=home_dir, plugin_roots=[],
                )
            self.assertTrue(ao["archive_only"])
            self.assertEqual(ao["diaulos"]["peer_turns_total"], 4)
            self.assertTrue(ao["diaulos"]["pending_reply"])
            self.assertEqual(ao["diaulos"]["pending_peers"], ["vibe:1"])

    def test_build_live_diaulos_filters_stale_offline_and_caps_idle_live(self) -> None:
        fs_peers = [{"address": f"agy:dead-{i}", "kind": "agy", "live": False, "pending_count": 0} for i in range(25)]
        fs_peers += [{"address": f"agy:idle-{i:02d}", "kind": "agy", "live": True, "pending_count": 0} for i in range(15)]
        fs_peers.append({"address": "claude:live-helper", "kind": "claude", "live": True, "pending_count": 0})
        fs_peers.append({"address": "remote:pc/claude:main", "kind": "remote", "live": False, "pending_count": 0})
        acc: dict[str, object] = {}
        live_phases.update_diaulos_acc(acc, {"type": "USER_INPUT", "created_at": "2026-12-02T10:00:00Z", "content": '<bridge-message from="remote:pc/claude:main">X</bridge-message>'})
        res = live_phases.build_live_diaulos([acc], {"available": True, "peers": fs_peers, "inbox_pending": {}})
        addrs = [p["address"] for p in res["peers"]]
        self.assertNotIn("agy:dead-0", addrs)
        self.assertIn("remote:pc/claude:main", addrs)
        self.assertIn("claude:live-helper", addrs)
        self.assertEqual(len(addrs), 9)  # 1 transcript peer + 8 idle live peers max

    def test_efficiency_compactions_atelier_workspace_dedupe_and_heredoc_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home_dir = root / "home"
            home_dir.mkdir()
            g_home = root / "gravity"
            m_home, wf_home, brain = g_home / "metrics", g_home / "workflow", root / "brain"
            m_home.mkdir(parents=True)
            wf_home.mkdir(parents=True)

            workshop_dir = root / "repos" / "Moonscape-workshop"
            code_dir = root / "repos" / "moonscape-api"
            (workshop_dir / "specs").mkdir(parents=True)
            (code_dir / "src").mkdir(parents=True)

            cid_active = "dddddddd-1111-2222-3333-444444444444"
            cid_manual = "eeeeeeee-1111-2222-3333-444444444444"
            sub_cid = "ffffffff-1111-2222-3333-444444444444"

            heredoc_cmd = (
                "MSG=$(cat <<'EOF'\n"
                "It's ready\n"
                "EOF\n"
                ') && python3 ~/.agent-bridge/bridge.py send claude:main "$MSG"'
            )
            json_quoted_cmd = json.dumps('python3 ~/.agent-bridge/bridge.py send remote:pc/claude:main "done"')

            _write_jsonl(brain / cid_active / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-03T10:00:00Z", "content": '<bridge-message from="claude:main">Task A</bridge-message>'},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": "2026-12-03T10:00:05Z", "model": "gemini-4-neon", "input_tokens": 1000, "cache_read_tokens": 10000, "output_tokens": 200, "tool_calls": [
                    {"name": "edit_file", "args": {"Path": str(code_dir / "src" / "app.py")}},
                    {"name": "read_file", "args": {"Path": str(code_dir / "mock.png")}},
                    {"name": "run_command", "args": {"CommandLine": heredoc_cmd}},
                ]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": "2026-12-03T10:00:10Z", "model": "gemini-4-hydrogen", "input_tokens": 500, "cache_read_tokens": 5000, "output_tokens": 100, "tool_calls": [
                    {"name": "update_steps", "args": {}},
                ]},
                {"step_index": 3, "type": "USER_INPUT", "created_at": "2026-12-03T10:00:15Z", "content": "/compact"},
                {"step_index": 4, "type": "CHECKPOINT", "created_at": "2026-12-03T10:00:16Z"},
                {"step_index": 5, "type": "USER_INPUT", "created_at": "2026-12-03T10:01:00Z", "content": '<bridge-message from="remote:pc/claude:main">Task B</bridge-message>'},
                {"step_index": 6, "type": "CHECKPOINT", "created_at": "2026-12-03T10:01:05Z"},
                {"step_index": 7, "type": "PLANNER_RESPONSE", "created_at": "2026-12-03T10:01:10Z", "model": "gemini-4-hydrogen", "input_tokens": 7000, "cache_read_tokens": 60000, "output_tokens": 300, "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": json_quoted_cmd}},
                ]},
            ])
            (brain / cid_active / ".system_generated" / "subagents").mkdir(parents=True)
            (brain / cid_active / ".system_generated" / "subagents" / f"{sub_cid}.json").write_text(
                json.dumps({"conversationId": sub_cid, "state": "SUBAGENT_STATE_COMPLETED"}), encoding="utf-8"
            )
            _write_jsonl(brain / sub_cid / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "created_at": "2026-12-03T10:00:08Z", "model": "gemini-4-flash", "input_tokens": 800, "output_tokens": 200, "tool_calls": []},
            ])

            # Manual compact only session with custom atelier marker (projects.json) & low context
            custom_atelier = root / "repos" / "custom-hub"
            custom_atelier.mkdir(parents=True)
            (custom_atelier / "projects.json").write_text("{}", encoding="utf-8")
            _write_jsonl(brain / cid_manual / ".system_generated" / "logs" / "transcript.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-03T09:00:00Z", "content": "/compact"},
                {"step_index": 1, "type": "CHECKPOINT", "created_at": "2026-12-03T09:00:05Z"},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": "2026-12-03T09:00:10Z", "model": "gemini-4-flash", "input_tokens": 500, "cache_read_tokens": 10000, "output_tokens": 50, "tool_calls": []},
            ])

            plugins_root = root / "plugins"
            mod = plugins_root / "gravity-metrics"
            (mod / "config").mkdir(parents=True)
            (mod / "scripts").mkdir(parents=True)
            (mod / "plugin.json").write_text(json.dumps({"name": "gravity-metrics", "displayName": "M", "version": "0.1.0", "description": "M", "logo": "a.svg", "suggestedPrompts": ["1", "2", "3"], "author": {"name": "G"}, "homepage": "https://x", "repository": "https://x.git"}), encoding="utf-8")
            (mod / "config" / "module.json").write_text(json.dumps({"schema_version": 1, "id": "metrics", "plugin_name": "gravity-metrics", "role": "M", "storage": {"subdir": "metrics"}, "commands": ["/m"], "capabilities": ["spi-1"], "ui": {"mode": "none", "target": "gravity"}, "signals": {"produces": [], "consumes": []}, "dashboard": {"provider_script": "scripts/dashboard_provider.py", "views": ["metrics", "live-meta"], "actions": []}}), encoding="utf-8")
            (mod / "scripts" / "dashboard_provider.py").write_text(
                f"""import json, sys
req = json.loads(sys.stdin.read() or "{{}}")
print(json.dumps({{
    "ok": True, "signature": "lm-dedupe",
    "active_captures": {{"{cid_active}": {{"label": "Live Atelier", "project": "Moonscape-workshop"}}}},
    "session_meta": {{
        "{cid_active}": {{"cwd": {json.dumps(str(workshop_dir))}, "project": "Moonscape-workshop"}},
        "{cid_manual}": {{"cwd": {json.dumps(str(custom_atelier))}, "project": "custom-hub"}}
    }},
    "recorded_by_cid": {{"{cid_active}": {{"conversation_id": "{cid_active}", "label": "Old Slice", "project": "Moonscape-workshop", "status": "archived", "detail_slug": "old-slice", "ended_at": "2026-12-03T09:30:00Z"}}}},
    "recent_archived": [{{"conversation_id": "{cid_active}", "label": "Old Slice", "project": "Moonscape-workshop", "status": "archived", "detail_slug": "old-slice", "ended_at": "2026-12-03T09:30:00Z"}}]
}}))
""",
                encoding="utf-8",
            )

            env_clean = {k: v for k, v in os.environ.items() if k != "AGENT_BRIDGE_HOME"}
            with mock.patch.dict(os.environ, env_clean, clear=True):
                st = live_provider.get_live_session_state(
                    session_id=cid_active, gravity_home=g_home, brain_dir=brain, metrics_home=m_home,
                    workflow_home=wf_home, home_dir=home_dir, plugin_roots=[plugins_root],
                )
                st_man = live_provider.get_live_session_state(
                    session_id=cid_manual, gravity_home=g_home, brain_dir=brain, metrics_home=m_home,
                    workflow_home=wf_home, home_dir=home_dir, plugin_roots=[plugins_root],
                )

            # Strict sessions_list deduplication by conversation_id keeping active capture
            cids = [s["conversation_id"] for s in st["sessions"]]
            self.assertEqual(len(cids), len(set(cids)))
            self.assertEqual(cids.count(cid_active), 1)
            active_item = next(s for s in st["sessions"] if s["conversation_id"] == cid_active)
            self.assertTrue(active_item["captured"])
            self.assertFalse(active_item["archived"])

            # selected_session.workspace_kind reflects atelier while root agent reflects code repo
            self.assertEqual(st["selected_session"]["workspace_kind"], "atelier")
            self.assertEqual(st["agents"][0]["workspace"], "moonscape-api")
            self.assertEqual(st["agents"][0]["workspace_kind"], "code")
            self.assertEqual({p["id"]: p["status"] for p in st["phases"]}, {"conception": "idle", "planification": "active", "production": "active", "validation": "idle"})
            self.assertTrue(all(p["status"] in ("active", "idle") for p in st["phases"]))

            # 100% Diaulos outbound extraction (heredoc + JSON double-quoted)
            self.assertEqual(st["diaulos"]["peer_turns_in"], 2)
            self.assertEqual(st["diaulos"]["peer_turns_out"], 2)
            self.assertFalse(st["diaulos"]["pending_reply"])

            # auto_compact_count triggers compact_recommended even when last_context_tokens == 67_000 < 250_000
            self.assertEqual(st["last_context_tokens"], 67_000)
            self.assertTrue(st["compact_recommended"])
            self.assertTrue(st["summary"]["compact_recommended"])
            self.assertTrue(st["selected_session"]["compact_recommended"])
            for container in (st, st["summary"], st["selected_session"]):
                self.assertEqual(container["auto_compact_count"], 1)
                self.assertEqual(container["manual_compact_count"], 1)
                self.assertEqual(container["compaction_count"], 2)
                eff = container["efficiency"]
                self.assertEqual(eff["mutation_count"], 1)
                self.assertEqual(eff["image_reads_root_count"], 1)
                self.assertEqual(eff["model_switch_count"], 1)
                self.assertEqual(eff["meta_new_tokens"], 600)
                self.assertEqual(eff["productive_new_tokens"], 8500)
                self.assertEqual(eff["root_token_share_pct"], 90.1)

            # Custom atelier marker (projects.json) & manual compact only does NOT set compact_recommended
            self.assertEqual(st_man["selected_session"]["workspace_kind"], "atelier")
            self.assertEqual(st_man["summary"]["manual_compact_count"], 1)
            self.assertEqual(st_man["summary"]["auto_compact_count"], 0)
            self.assertFalse(st_man["compact_recommended"])
            self.assertFalse(st_man["summary"]["compact_recommended"])


if __name__ == "__main__":
    unittest.main()
