"""Isolated unit tests for TASK-UX-20: MCP purge action, SPI live cache invalidation, history.jsonl watch, and live watermark filtering."""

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

from core.registry import write_modules_registry  # noqa: E402
from dashboard import api  # noqa: E402
from dashboard.providers import live_provider, live_sessions  # noqa: E402
from mcp import server as mcp_server  # noqa: E402
from mcp.tools_schema import build_tool_definitions  # noqa: E402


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


def _write_gravity_transcript(brain_dir: Path, cid: str, epoch_s: float, prompt: str = "/gravity-workflow build") -> Path:
    tpath = brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
    tpath.parent.mkdir(parents=True, exist_ok=True)
    ts_iso = datetime.fromtimestamp(epoch_s, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tpath.write_text(
        json.dumps({"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": ts_iso, "content": prompt}) + "\n"
        + json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": ts_iso}) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    ns = int(epoch_s * 1_000_000_000)
    os.utime(tpath, ns=(ns, ns))
    os.utime(brain_dir / cid, ns=(ns, ns))
    return tpath


class TestPurgeApiAndSchema(unittest.TestCase):
    def test_run_metrics_cli_action_purge_validation_and_dispatch(self) -> None:
        self.assertIn("purge", api.ALLOWED_METRICS_ACTIONS)
        self.assertIn("reopen", api.ALLOWED_METRICS_ACTIONS)
        self.assertEqual(api.ALLOWED_PURGE_SCOPES, ("all", "history", "pending", "ignored", "workspace"))

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            g_home = Path(tmp) / "gravity-home"
            for bad_kwargs in (
                {"scope": "all"},
                {"scope": "all", "confirm": False},
                {"scope": "all", "confirm": "true"},
                {"scope": "all", "confirm": 1},
                {"scope": "", "confirm": True},
                {"scope": "unknown", "confirm": True},
            ):
                with mock.patch("dashboard.api.invoke_dashboard_provider") as m_inv:
                    res = api.run_metrics_cli_action("purge", gravity_home=g_home, **bad_kwargs)
                self.assertFalse(res["ok"], f"Expected fail-closed rejection for {bad_kwargs!r}")
                m_inv.assert_not_called()

            captured: list[dict[str, object]] = []
            for raw_scope, expected_scope in (
                ("all", "all"),
                (" History ", "history"),
                ("pending", "pending"),
                ("ignored", "ignored"),
            ):
                with mock.patch(
                    "dashboard.api.invoke_dashboard_provider",
                    side_effect=lambda mod, **kw: captured.append({"mod": mod, **kw}) or {"ok": True, "action": "purge"},
                ):
                    res = api.run_metrics_cli_action(
                        "purge",
                        scope=raw_scope,
                        confirm=True,
                        gravity_home=g_home,
                        plugin_roots=[],
                    )
                self.assertTrue(res["ok"])
                self.assertEqual(captured[-1]["mod"], "metrics")
                self.assertEqual(captured[-1]["action"], "purge")
                self.assertEqual(captured[-1]["params"], {"scope": expected_scope, "confirm": True})

    def test_tools_schema_and_server_handle_metrics_action_purge(self) -> None:
        defs = build_tool_definitions(("live", "metrics", "architect", "overview"), "ui://gravity/dashboard")
        self.assertEqual(len(defs), 11)
        tool = next(t for t in defs if t["name"] == "gravity_metrics_action")
        props = tool["inputSchema"]["properties"]
        self.assertIn("purge", props["action"]["enum"])
        self.assertIn("reopen", props["action"]["enum"])
        self.assertEqual(props["scope"]["enum"], ["all", "history", "pending", "ignored", "workspace"])
        self.assertEqual(props["confirm"]["type"], "boolean")
        self.assertEqual(tool["_meta"]["ui"]["visibility"], ["app"])

        calls: list[tuple[str, dict[str, object]]] = []

        def _fake_action(act: str, **kw: object) -> dict[str, object]:
            calls.append((act, dict(kw)))
            if not kw.get("confirm"):
                return {"ok": False, "error": "confirm required", "message": "confirm required"}
            return {"ok": True, "action": act, "scope": kw.get("scope"), "message": "purged"}

        with mock.patch.object(mcp_server.api, "run_metrics_cli_action", side_effect=_fake_action):
            err = mcp_server._handle_metrics_action({"action": "purge", "scope": "history", "confirm": "true"}, {})
            self.assertTrue(err["isError"])
            self.assertFalse(calls[-1][1]["confirm"])

            ok = mcp_server._handle_metrics_action({"action": "purge", "scope": " Pending ", "confirm": True}, {})
            self.assertFalse(ok["isError"])
            self.assertEqual(calls[-1][0], "purge")
            self.assertEqual(calls[-1][1]["scope"], "pending")
            self.assertTrue(calls[-1][1]["confirm"])

    def test_successful_mutation_invalidates_only_metrics_spi_cache(self) -> None:
        live_provider.reset_live_cache()
        with live_provider._CACHE_LOCK:
            live_provider._SPI_VIEW_CACHE[("metrics", "live-meta", "{}", "{}", "", None, "")] = ("sig-m", {"ok": True}, 100.0, ())
            live_provider._SPI_VIEW_CACHE[("workflow", "workflow", "{}", "{}", "", None, "")] = ("sig-w", {"available": True}, 100.0, ())
            live_provider._TRANSCRIPT_CACHE["dummy.jsonl"] = {"size": 10}

        with mock.patch("dashboard.api.invoke_dashboard_provider", return_value={"ok": False, "error": "boom"}):
            api.run_metrics_cli_action("purge", scope="all", confirm=True)
        with live_provider._CACHE_LOCK:
            self.assertEqual(len(live_provider._SPI_VIEW_CACHE), 2)

        with mock.patch("dashboard.api.invoke_dashboard_provider", return_value={"ok": True, "action": "purge"}):
            res = api.run_metrics_cli_action("purge", scope="all", confirm=True)
        self.assertTrue(res["ok"])
        with live_provider._CACHE_LOCK:
            keys = list(live_provider._SPI_VIEW_CACHE.keys())
            self.assertEqual(len(keys), 1)
            self.assertEqual(keys[0][0], "workflow")
            self.assertIn("dummy.jsonl", live_provider._TRANSCRIPT_CACHE)


class TestLiveWatermarkAndHistoryWatch(unittest.TestCase):
    def test_discover_brain_sessions_filters_cleared_before_and_suppressed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            now_s = 1_760_000_000.0
            cid_old = "11111111-1111-1111-1111-111111111111"
            cid_new = "22222222-2222-2222-2222-222222222222"
            cid_sup = "33333333-3333-3333-3333-333333333333"
            cid_act = "44444444-4444-4444-4444-444444444444"
            cid_arch = "55555555-5555-5555-5555-555555555555"

            _write_gravity_transcript(brain, cid_old, now_s - 200.0)
            _write_gravity_transcript(brain, cid_new, now_s - 20.0)
            _write_gravity_transcript(brain, cid_sup, now_s - 50.0)
            _write_gravity_transcript(brain, cid_act, now_s - 300.0)
            _write_gravity_transcript(brain, cid_arch, now_s - 400.0)

            active_captures = {cid_act: {"conversation_id": cid_act, "label": "Active"}}
            recent_archived = [
                {
                    "conversation_id": cid_arch,
                    "detail_slug": "arch-sup",
                    "ended_at": "2026-12-01T00:00:00Z",
                    "prompt": "/gravity-workflow build",
                }
            ]
            archived_map = {cid_arch: ("archived", now_s - 400.0)}

            roots, selected = live_sessions.discover_brain_sessions(
                brain,
                active_captures,
                {},
                archived_map,
                recent_archived=recent_archived,
                cleared_before_epoch=now_s - 100.0,
                suppressed_cids={cid_sup: now_s - 40.0, cid_arch: now_s - 40.0},
                now_s=now_s,
            )
            cids = [r["cid"] for r in roots]
            self.assertEqual(cids, [cid_act, cid_new])
            self.assertIsNotNone(selected)
            self.assertEqual(selected["cid"], cid_act)

            # Explicit selection still resolves masked or suppressed sessions
            roots_exp, sel_exp = live_sessions.discover_brain_sessions(
                brain,
                active_captures,
                {},
                archived_map,
                recent_archived=recent_archived,
                explicit_cid=cid_old[:8],
                cleared_before_epoch=now_s - 100.0,
                suppressed_cids={cid_sup: now_s - 40.0, cid_arch: now_s - 40.0},
                now_s=now_s,
            )
            self.assertIsNotNone(sel_exp)
            self.assertEqual(sel_exp["cid"], cid_old)
            self.assertIn(cid_old, [r["cid"] for r in roots_exp])

            roots_arch_exp, sel_arch_exp = live_sessions.discover_brain_sessions(
                brain,
                active_captures,
                {},
                archived_map,
                recent_archived=recent_archived,
                explicit_cid=cid_arch,
                cleared_before_epoch=now_s - 100.0,
                suppressed_cids={cid_arch: now_s - 40.0},
                now_s=now_s,
            )
            self.assertIsNotNone(sel_arch_exp)
            self.assertEqual(sel_arch_exp["cid"], cid_arch)
            self.assertIn(cid_arch, [r["cid"] for r in roots_arch_exp])

    def test_live_provider_watches_history_jsonl_and_applies_live_meta_watermarks(self) -> None:
        live_provider.reset_live_cache()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, _clean_env(), clear=True):
            tmp_path = Path(tmp)
            g_home = tmp_path / "gravity-home"
            m_home = g_home / "metrics"
            (m_home / "data").mkdir(parents=True)
            brain = tmp_path / "brain"
            now_s = datetime.now(timezone.utc).timestamp()
            cid_masked = "aaaaaaaa-1111-2222-3333-444444444444"
            cid_post = "bbbbbbbb-1111-2222-3333-444444444444"
            _write_gravity_transcript(brain, cid_masked, now_s - 120.0)
            _write_gravity_transcript(brain, cid_post, now_s - 10.0)

            history_path = m_home / "data" / "history.jsonl"
            history_path.write_text('{"conversation_id": "x"}\n', encoding="utf-8", newline="\n")

            meta_calls: list[str] = []
            meta_state = {
                "cleared_before_epoch": now_s - 60.0,
                "suppressed_cids": {},
                "sig": "lm-1",
            }

            def _fake_invoke(mod_id: str, *, view: str = "", since_signature: str = "", **_: object) -> dict[str, object]:
                if view == "live-meta":
                    meta_calls.append(since_signature)
                    return {
                        "ok": True,
                        "active_captures": {},
                        "session_meta": {},
                        "recorded_by_cid": {},
                        "recent_archived": [],
                        "cleared_before_epoch": meta_state["cleared_before_epoch"],
                        "suppressed_cids": meta_state["suppressed_cids"],
                        "signature": meta_state["sig"],
                    }
                if view == "workflow":
                    return {"available": False, "stage": "idle", "progress": "0/0", "signature": "wf-0"}
                return {"spi_fallback": True}

            clock = [500.0]
            with (
                mock.patch("dashboard.providers.live_provider.invoke_dashboard_provider", side_effect=_fake_invoke),
                mock.patch("dashboard.providers.live_provider.time.monotonic", side_effect=lambda: clock[0]),
            ):
                s1 = api.get_live_session_state(gravity_home=g_home, metrics_home=m_home, brain_dir=brain, plugin_roots=[])
                self.assertEqual([s["conversation_id"] for s in s1["sessions"]], [cid_post])
                self.assertEqual(len(meta_calls), 1)

                # Within 5s TTL with unchanged history.jsonl -> cache hit
                clock[0] = 501.0
                s2 = api.get_live_session_state(
                    since_signature=s1["signature"],
                    gravity_home=g_home,
                    metrics_home=m_home,
                    brain_dir=brain,
                    plugin_roots=[],
                )
                self.assertTrue(s2["unchanged"])
                self.assertEqual(len(meta_calls), 1)

                # Mutating data/history.jsonl within TTL invalidates live-meta watch token immediately
                clock[0] = 502.0
                history_path.write_text("", encoding="utf-8", newline="\n")
                new_ns = int((now_s + 5.0) * 1_000_000_000)
                os.utime(history_path, ns=(new_ns, new_ns))
                meta_state["suppressed_cids"] = {cid_post: now_s}
                meta_state["sig"] = "lm-2"

                s3 = api.get_live_session_state(
                    since_signature=s1["signature"],
                    gravity_home=g_home,
                    metrics_home=m_home,
                    brain_dir=brain,
                    plugin_roots=[],
                )
                self.assertEqual(len(meta_calls), 2)
                self.assertTrue(s3["changed"])
                self.assertEqual(s3["sessions"], [])
                self.assertIsNone(s3["selected_session"])

            # Smoke test with registry file on disk (no live-meta errors)
            write_modules_registry(g_home, [])


if __name__ == "__main__":
    unittest.main()
