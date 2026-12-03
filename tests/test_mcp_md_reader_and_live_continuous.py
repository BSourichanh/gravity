"""Unit tests for `gravity_read_markdown_file`, continuous mode (`live_phases.py`), and `last_context_tokens`."""

from __future__ import annotations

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

from dashboard import api  # noqa: E402
from dashboard.providers import live_phases, live_provider  # noqa: E402
from mcp import server as mcp_server  # noqa: E402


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


def _write_metrics_stub(plugins_root: Path) -> None:
    mod_dir = plugins_root / "gravity-metrics"
    (mod_dir / "config").mkdir(parents=True, exist_ok=True)
    (mod_dir / "scripts").mkdir(parents=True, exist_ok=True)
    (mod_dir / "plugin.json").write_text(
        json.dumps({"name": "gravity-metrics", "version": "0.3.0", "displayName": "Gravity Metrics"}),
        encoding="utf-8",
    )
    (mod_dir / "config" / "module.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "id": "metrics",
                "plugin_name": "gravity-metrics",
                "role": "Metrics",
                "storage": {"subdir": "metrics", "env_override": "GRAVITY_METRICS_HOME"},
                "commands": ["/gravity-metrics"],
                "capabilities": ["spi-1"],
                "ui": {"mode": "none", "target": "gravity"},
                "signals": {"produces": [], "consumes": []},
                "dashboard": {"provider_script": "scripts/dashboard_provider.py", "views": ["live-meta", "session-detail"], "actions": []},
            }
        ),
        encoding="utf-8",
    )
    script = """\
import argparse, json, os, pathlib, sys
p = argparse.ArgumentParser()
p.add_argument("--view", default="")
p.add_argument("--since-signature", default="")
p.add_argument("--json", action="store_true")
a = p.parse_args()
req = json.loads(sys.stdin.read() or "{}")
ctx = req.get("context") or {}
m_home = pathlib.Path(ctx.get("metrics_home") or os.environ.get("GRAVITY_METRICS_HOME") or ".")
meta_f = m_home / "stub_live_meta.json"
if a.view == "live-meta" and meta_f.is_file():
    print(json.dumps({"ok": True, "signature": "meta-1", **json.loads(meta_f.read_text(encoding="utf-8"))}))
else:
    print(json.dumps({"ok": True, "signature": "meta-empty", "active_captures": {}, "session_meta": {}, "recorded_by_cid": {}, "recent_archived": []}))
"""
    (mod_dir / "scripts" / "dashboard_provider.py").write_text(script, encoding="utf-8", newline="\n")


class TestMcpMarkdownReader(unittest.TestCase):
    def setUp(self) -> None:
        mcp_server._reset_host_client_state()

    def test_tool_schema_is_app_only(self) -> None:
        tools_resp = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = tools_resp["result"]["tools"]  # type: ignore[index]
        md_tool = next((t for t in tools if t["name"] == "gravity_read_markdown_file"), None)
        self.assertIsNotNone(md_tool)
        assert md_tool is not None
        self.assertEqual(md_tool["_meta"]["ui"]["visibility"], ["app"])
        self.assertIn("uri", md_tool["inputSchema"]["properties"])

    def test_whitelist_read_and_fail_closed_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            m_home = g_home / "metrics"
            arch_home = g_home / "architect"
            atelier = tmp_path / "atelier"
            outside = tmp_path / "outside"
            for d in (
                m_home / "reports",
                m_home / "data",
                arch_home,
                atelier / "specs",
                atelier / "tasks",
                atelier / "tracking" / "snapshots",
                atelier / "audits" / "code",
                atelier / "src",
                outside,
            ):
                d.mkdir(parents=True, exist_ok=True)

            (atelier / "projects.json").write_text(json.dumps({"schema_version": 5, "projects": []}), encoding="utf-8")
            (atelier / "ECOSYSTEM.md").write_text("# Ecosystem Root\n\nBody\n", encoding="utf-8")
            (atelier / "README.md").write_text("# Not whitelisted root md\n", encoding="utf-8")
            (atelier / "src" / "notes.md").write_text("# Code dir md\n", encoding="utf-8")
            spec_f = atelier / "specs" / "2026-12-02-spec.md"
            spec_f.write_text("# Spec Title\n\nSpec content\n", encoding="utf-8")
            task_f = atelier / "tasks" / "2026-12-02-task.md"
            task_f.write_text("# Task Title\n\nTask content\n", encoding="utf-8")
            track_f = atelier / "tracking" / "snapshots" / "delta.md"
            track_f.write_text("# Delta\n", encoding="utf-8")
            audit_f = atelier / "audits" / "code" / "audit.md"
            audit_f.write_text("# Audit Code\n", encoding="utf-8")
            rep_f = m_home / "reports" / "session-1.md"
            rep_f.write_text("# Report One\n", encoding="utf-8")
            (m_home / "data" / "internal.md").write_text("# Not reports\n", encoding="utf-8")
            out_md = outside / "secret.md"
            out_md.write_text("# Secret\n", encoding="utf-8")

            (arch_home / "ateliers.json").write_text(
                json.dumps({"schema_version": 1, "ateliers": [{"workspace_path": str(atelier.resolve())}]}),
                encoding="utf-8",
            )

            # Symlink attack inside whitelisted directory
            sym_file = atelier / "specs" / "evil_link.md"
            sym_dir = atelier / "tasks" / "evil_dir"
            try:
                sym_file.symlink_to(out_md)
                sym_dir.symlink_to(outside)
                symlinks_ok = True
            except OSError:
                symlinks_ok = False

            ctx = {"gravity_home": g_home, "metrics_home": m_home, "architect_home": arch_home}

            # Allowed reads via file:// URI and direct path
            for target_arg, exp_title in (
                ({"uri": spec_f.resolve().as_uri()}, "Spec Title"),
                ({"path": str(task_f.resolve())}, "Task Title"),
                ({"uri": (atelier / "ECOSYSTEM.md").resolve().as_uri()}, "Ecosystem Root"),
                ({"uri": track_f.resolve().as_uri()}, "Delta"),
                ({"uri": audit_f.resolve().as_uri()}, "Audit Code"),
                ({"uri": rep_f.resolve().as_uri()}, "Report One"),
            ):
                res = mcp_server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "gravity_read_markdown_file", "arguments": target_arg}},
                    ctx=ctx,
                )["result"]  # type: ignore[index]
                self.assertFalse(res["isError"], msg=res)
                sc = res["structuredContent"]
                self.assertTrue(sc["found"])
                self.assertEqual(sc["title"], exp_title)
                self.assertFalse(sc["truncated"])

            # Rejected reads (fail-closed)
            bad_targets = [
                "",
                "relative/spec.md",
                str(atelier / "projects.json"),
                str(atelier / "README.md"),
                str(atelier / "src" / "notes.md"),
                str(m_home / "data" / "internal.md"),
                str(out_md),
                f"{atelier}/specs/../../outside/secret.md",
                "https://example.com/test.md",
                "file://evil-host/share/test.md",
                str(atelier / "specs" / "missing.md"),
            ]
            if symlinks_ok:
                bad_targets.extend([str(sym_file), str(sym_dir / "secret.md")])

            for bad in bad_targets:
                res = mcp_server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "gravity_read_markdown_file", "arguments": {"uri": bad}}},
                    ctx=ctx,
                )["result"]  # type: ignore[index]
                self.assertTrue(res["isError"], msg=f"Expected rejection for {bad!r}, got {res!r}")

    def test_128kib_utf8_cap_and_multibyte_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            m_home = g_home / "metrics"
            reports = m_home / "reports"
            reports.mkdir(parents=True)

            # Build > 128 KiB file with multi-byte UTF-8 character straddling the 128 KiB boundary
            header = "# Big Report\n"
            pad = "a" * (128 * 1024 - len(header.encode("utf-8")) - 1)
            big_f = reports / "big.md"
            big_f.write_text(header + pad + "é" + ("z" * 1024), encoding="utf-8")

            res = mcp_server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {"name": "gravity_read_markdown_file", "arguments": {"uri": big_f.resolve().as_uri()}}},
                ctx={"gravity_home": g_home, "metrics_home": m_home},
            )["result"]  # type: ignore[index]
            self.assertFalse(res["isError"], msg=res)
            sc = res["structuredContent"]
            self.assertTrue(sc["truncated"])
            self.assertEqual(sc["title"], "Big Report")
            self.assertLessEqual(len(sc["content"].encode("utf-8")), 128 * 1024)


class TestLiveContinuousAndContextAlert(unittest.TestCase):
    def setUp(self) -> None:
        live_provider.reset_live_cache()

    def test_continuous_mode_disables_monotone_lock_and_preserves_cycle(self) -> None:
        # Cycle mode still locks validation -> planification backtrack
        acc_cycle = live_provider._new_transcript_acc()
        steps_cycle = [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-02T10:00:00Z", "content": '/gravity-architect "feature"'},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:00:10Z", "input_tokens": 100, "output_tokens": 20, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/a.py"}}]},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:00:20Z", "input_tokens": 100, "output_tokens": 20, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 -m unittest"}}]},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:00:30Z", "input_tokens": 100, "output_tokens": 20, "tool_calls": [{"name": "update_steps", "args": {}}]},
        ]
        prev = ""
        for obj in steps_cycle:
            live_phases.update_root_phase_acc(acc_cycle, obj, prev_ts=prev, cur_ts=obj["created_at"], require_conception=True)
            prev = obj["created_at"]
        self.assertEqual(acc_cycle["phase_signals"]["last_phase"], "validation")
        self.assertEqual(live_phases.resolve_session_mode("", acc=acc_cycle), "cycle")

        # Continuous mode ventilates step-by-step without monotone lock
        acc_cont = live_provider._new_transcript_acc()
        steps_cont = [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-02T10:00:00Z", "content": "/goal Continuer refactorisation"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:00:10Z", "input_tokens": 200, "output_tokens": 50, "tool_calls": [{"name": "read_file", "args": {"Path": "/tmp/ws/a.py"}}]},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:00:25Z", "input_tokens": 300, "output_tokens": 100, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/a.py"}}]},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:00:35Z", "input_tokens": 150, "output_tokens": 50, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 -m unittest"}}]},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:00:50Z", "input_tokens": 100, "output_tokens": 25, "tool_calls": [{"name": "grep_search", "args": {"Query": "foo"}}]},
            {"step_index": 5, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T10:01:00Z", "input_tokens": 80, "output_tokens": 20, "tool_calls": [{"name": "update_steps", "args": {}}]},
        ]
        prev = ""
        for obj in steps_cont:
            live_phases.update_root_phase_acc(acc_cont, obj, prev_ts=prev, cur_ts=obj["created_at"], require_conception=True, session_mode="continuous")
            prev = obj["created_at"]

        self.assertEqual(live_phases.resolve_session_mode("", acc=acc_cont), "continuous")
        self.assertEqual(acc_cont["phase_signals"]["last_phase"], "planification")
        pm = acc_cont["phase_metrics"]
        self.assertEqual(pm["conception"]["useful_tokens"], 250 + 125)
        self.assertEqual(pm["production"]["useful_tokens"], 400)
        self.assertEqual(pm["validation"]["useful_tokens"], 200)
        self.assertEqual(pm["planification"]["useful_tokens"], 100)

    def test_live_provider_continuous_detection_bridge_and_context_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            brain, g_home = tmp_path / "brain", tmp_path / "gravity"
            m_home, plugins_root = g_home / "metrics", tmp_path / "plugins"
            m_home.mkdir(parents=True)
            _write_metrics_stub(plugins_root)

            # Session 1: Diaulos <bridge-message> auto-detects continuous & last_context_tokens >= 250_000
            cid1 = "aaaaaaaa-1111-2222-3333-444444444444"
            _write_jsonl(
                brain / cid1 / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-02T11:00:00Z", "content": "<bridge-message from=\"claude\">Check bug</bridge-message>"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T11:00:10Z", "input_tokens": 50_000, "cache_read_tokens": 210_000, "output_tokens": 500, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/a.py"}}]},
                    {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T11:00:20Z", "input_tokens": 10_000, "cache_read_tokens": 240_000, "output_tokens": 200, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 -m unittest"}}]},
                    {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T11:00:30Z", "input_tokens": 5_000, "cache_read_tokens": 245_000, "output_tokens": 100, "tool_calls": [{"name": "read_file", "args": {"Path": "/tmp/ws/b.py"}}]},
                ],
            )
            st1 = api.get_live_session_state(
                session_id=cid1, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, plugin_roots=[plugins_root]
            )
            self.assertEqual(st1["session_mode"], "continuous")
            self.assertEqual(st1["selected_session"]["session_mode"], "continuous")
            self.assertEqual(st1["summary"]["session_mode"], "continuous")
            self.assertEqual(st1["current_phase"], "conception")
            self.assertEqual(st1["last_context_tokens"], 250_000)
            self.assertTrue(st1["compact_recommended"])
            self.assertTrue(st1["summary"]["compact_recommended"])
            self.assertTrue(st1["selected_session"]["compact_recommended"])
            by_id = {p["id"]: p for p in st1["phases"]}
            self.assertEqual(by_id["planification"]["status"], "idle")
            self.assertEqual(by_id["production"]["status"], "active")
            self.assertEqual(by_id["validation"]["status"], "active")
            self.assertEqual(by_id["conception"]["status"], "active")
            self.assertTrue(all(p["status"] in ("active", "idle") for p in st1["phases"]))
            self.assertAlmostEqual(sum(p["pct_duration"] for p in st1["phases"]), 100.0, delta=0.2)
            self.assertAlmostEqual(sum(p["pct_tokens"] for p in st1["phases"]), 100.0, delta=0.2)

            # Session 2: below threshold (249_999) even if earlier call was >= 250_000 (last call wins!)
            cid2 = "bbbbbbbb-1111-2222-3333-444444444444"
            _write_jsonl(
                brain / cid2 / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-02T12:00:00Z", "content": '/gravity-architect "lot"'},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T12:00:10Z", "input_tokens": 100_000, "cache_read_tokens": 200_000, "output_tokens": 300, "tool_calls": [{"name": "ask_question", "args": {}}]},
                    {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-02T12:00:20Z", "input_tokens": 49_999, "cache_read_tokens": 200_000, "output_tokens": 200, "tool_calls": [{"name": "edit_file", "args": {"Path": "/tmp/ws/c.py"}}]},
                ],
            )
            st2 = api.get_live_session_state(
                session_id=cid2, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, plugin_roots=[plugins_root]
            )
            self.assertEqual(st2["session_mode"], "cycle")
            self.assertEqual(st2["last_context_tokens"], 249_999)
            self.assertEqual(st2["summary"]["max_context_tokens"], 300_000)
            self.assertFalse(st2["compact_recommended"])

            # Session 3: explicit session_mode="continuous" from active_captures overrides cycle prompt
            (m_home / "stub_live_meta.json").write_text(
                json.dumps(
                    {
                        "active_captures": {
                            cid2: {"conversation_id": cid2, "label": "forced-cont", "project": "gravity", "session_mode": "continuous"}
                        },
                        "session_meta": {},
                        "recorded_by_cid": {},
                        "recent_archived": [],
                    }
                ),
                encoding="utf-8",
            )
            live_provider.reset_live_cache()
            st3 = api.get_live_session_state(
                session_id=cid2, gravity_home=g_home, brain_dir=brain, metrics_home=m_home, plugin_roots=[plugins_root]
            )
            self.assertEqual(st3["session_mode"], "continuous")
            self.assertTrue(all(p["status"] in ("active", "idle") for p in st3["phases"]))
            self.assertEqual(st3["summary"]["auto_compact_count"], 0)
            self.assertEqual(st3["summary"]["manual_compact_count"], 0)
            self.assertEqual(st3["summary"]["compaction_count"], 0)
            self.assertIsInstance(st3["summary"]["efficiency"], dict)
            self.assertIsInstance(st3["selected_session"]["efficiency"], dict)


if __name__ == "__main__":
    unittest.main()
