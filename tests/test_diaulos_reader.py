"""Isolated unit tests for gravity_shared.diaulos_reader (100% stdlib)."""

from __future__ import annotations

import builtins
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SHARED_ROOT = REPO_ROOT / "shared"
if str(SHARED_ROOT) not in sys.path:
    sys.path.insert(0, str(SHARED_ROOT))

from gravity_shared.diaulos_reader import (  # noqa: E402
    MAX_DIAULOS_FILES,
    MAX_PEER_FILE_BYTES,
    classify_peer_kind,
    empty_diaulos_state,
    normalize_inbox_address,
    read_diaulos_state,
    resolve_agent_bridge_home,
)


class TestDiaulosReaderHelpers(unittest.TestCase):
    def test_classify_peer_kind(self) -> None:
        self.assertEqual(classify_peer_kind("claude"), "claude")
        self.assertEqual(classify_peer_kind("claude:review"), "claude")
        self.assertEqual(classify_peer_kind("agy:1234-5678"), "agy")
        self.assertEqual(classify_peer_kind("vibe:deadbeefcafe"), "vibe")
        self.assertEqual(classify_peer_kind("remote:collegue-pc/claude:main"), "remote")
        self.assertEqual(classify_peer_kind("remote:laptop"), "remote")
        self.assertEqual(classify_peer_kind("ext:watcher"), "ext")
        self.assertEqual(classify_peer_kind("custom:thing"), "ext")

    def test_normalize_inbox_address(self) -> None:
        known = {"agy-abc-123": "agy:abc-123"}
        self.assertEqual(normalize_inbox_address("agy-abc-123", known), "agy:abc-123")
        self.assertEqual(normalize_inbox_address("claude"), "claude")
        self.assertEqual(normalize_inbox_address("claude-session-1"), "claude:session-1")
        self.assertEqual(normalize_inbox_address("remote-laptop"), "remote:laptop")
        self.assertEqual(normalize_inbox_address("vibe-1234567890ab"), "vibe:1234567890ab")
        self.assertEqual(normalize_inbox_address("agy:already-colon"), "agy:already-colon")


class TestReadDiaulosState(unittest.TestCase):
    def test_missing_home_returns_unavailable_without_creating_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "user-home"
            fake_home.mkdir()
            missing_bridge = Path(tmp) / "does-not-exist"

            # Explicit missing path
            res1 = read_diaulos_state(missing_bridge)
            self.assertEqual(res1, empty_diaulos_state())
            self.assertFalse(missing_bridge.exists())

            # Via $AGENT_BRIDGE_HOME
            with mock.patch.dict(os.environ, {"AGENT_BRIDGE_HOME": str(missing_bridge)}, clear=False):
                res2 = read_diaulos_state()
                self.assertEqual(res2, {"available": False, "peers": [], "inbox_pending": {}})
                self.assertFalse(missing_bridge.exists())

            # Default ~/.agent-bridge absent
            env = {k: v for k, v in os.environ.items() if k != "AGENT_BRIDGE_HOME"}
            env["HOME"] = str(fake_home)
            env["USERPROFILE"] = str(fake_home)
            with mock.patch.dict(os.environ, env, clear=True):
                resolved = resolve_agent_bridge_home()
                self.assertEqual(resolved, fake_home / ".agent-bridge")
                res3 = read_diaulos_state()
                self.assertEqual(res3, {"available": False, "peers": [], "inbox_pending": {}})
                self.assertFalse((fake_home / ".agent-bridge").exists())

    def test_non_dir_symlink_and_unreadable_return_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file_path = root / "not-a-dir"
            file_path.write_text("x", encoding="utf-8")
            self.assertEqual(read_diaulos_state(file_path), empty_diaulos_state())

            real_dir = root / "real-bridge"
            real_dir.mkdir()
            link_dir = root / "link-bridge"
            try:
                link_dir.symlink_to(real_dir, target_is_directory=True)
            except OSError:
                link_dir = None
            if link_dir is not None:
                self.assertEqual(read_diaulos_state(link_dir), empty_diaulos_state())

            if os.name != "nt" and os.geteuid() != 0:
                locked = root / "locked-bridge"
                locked.mkdir()
                locked.chmod(0o000)
                try:
                    self.assertEqual(read_diaulos_state(locked), empty_diaulos_state())
                finally:
                    locked.chmod(0o700)

    def test_reads_peers_and_inbox_metadata_strictly_ro(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Path(tmp) / ".agent-bridge"
            peers_dir = bridge / "peers"
            inbox_dir = bridge / "inbox"
            peers_dir.mkdir(parents=True)
            inbox_dir.mkdir(parents=True)

            now = time.time()
            # 1. Live agy peer using current pid
            (peers_dir / "agy-conv-1.json").write_text(
                json.dumps({
                    "address": "agy:conv-1",
                    "workspace": "/repo/gravity",
                    "relay_pid": os.getpid(),
                    "last_seen": now,
                }),
                encoding="utf-8",
            )
            # 2. Live claude peer via fresh last_seen (no pid)
            (peers_dir / "claude-main.json").write_text(
                json.dumps({
                    "address": "claude:main",
                    "workspace": "/repo/gravity-metrics",
                    "last_seen": now - 30,
                }),
                encoding="utf-8",
            )
            # 3. Dead peer (gone=True)
            (peers_dir / "vibe-old123.json").write_text(
                json.dumps({
                    "address": "vibe:old123",
                    "workspace": "/repo/old",
                    "gone": True,
                    "last_seen": now,
                }),
                encoding="utf-8",
            )
            # 4. Missed heartbeat peer -> not live
            (peers_dir / "ext-watch.json").write_text(
                json.dumps({
                    "address": "ext:watch",
                    "workspace": "/repo/ext",
                    "beat": 5,
                    "last_seen": now - 100,
                }),
                encoding="utf-8",
            )
            # 5. Malformed & oversized peer files ignored cleanly
            (peers_dir / "broken.json").write_text("{bad json", encoding="utf-8")
            (peers_dir / "huge.json").write_bytes(b"{}" + b" " * (MAX_PEER_FILE_BYTES + 10))

            # Inbox messages (must ignore .tmp and non-.json)
            agy_inbox = inbox_dir / "agy-conv-1"
            agy_inbox.mkdir()
            (agy_inbox / "100-a.json").write_text('{"id":"a","body":"SECRET_A"}', encoding="utf-8")
            (agy_inbox / "101-b.json").write_text('{"id":"b","body":"SECRET_B"}', encoding="utf-8")
            (agy_inbox / ".102-c.json.tmp").write_text('{"id":"c"}', encoding="utf-8")
            (agy_inbox / "README.txt").write_text("ignore", encoding="utf-8")

            remote_inbox = inbox_dir / "remote-collegue-pc"
            remote_inbox.mkdir()
            (remote_inbox / "200-r.json").write_text('{"id":"r","body":"SECRET_R"}', encoding="utf-8")

            empty_inbox = inbox_dir / "claude-main"
            empty_inbox.mkdir()

            before_entries = sorted(p.relative_to(bridge).as_posix() for p in bridge.rglob("*"))
            state = read_diaulos_state(bridge)
            after_entries = sorted(p.relative_to(bridge).as_posix() for p in bridge.rglob("*"))
            self.assertEqual(before_entries, after_entries)

            self.assertTrue(state["available"])
            self.assertEqual(state["inbox_pending"], {"agy:conv-1": 2, "remote:collegue-pc": 1})

            by_addr = {p["address"]: p for p in state["peers"]}
            self.assertEqual(
                set(by_addr.keys()),
                {"agy:conv-1", "claude:main", "ext:watch", "vibe:old123"},
            )
            self.assertEqual(
                by_addr["agy:conv-1"],
                {
                    "address": "agy:conv-1",
                    "kind": "agy",
                    "workspace": "/repo/gravity",
                    "live": True,
                    "pending_count": 2,
                },
            )
            self.assertEqual(by_addr["claude:main"]["kind"], "claude")
            self.assertTrue(by_addr["claude:main"]["live"])
            self.assertEqual(by_addr["claude:main"]["pending_count"], 0)
            self.assertFalse(by_addr["vibe:old123"]["live"])
            self.assertFalse(by_addr["ext:watch"]["live"])

    def test_never_reads_inbox_bodies_or_exposes_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Path(tmp) / ".agent-bridge"
            peers_dir = bridge / "peers"
            inbox_dir = bridge / "inbox" / "claude-secret"
            peers_dir.mkdir(parents=True)
            inbox_dir.mkdir(parents=True)

            (peers_dir / "claude-secret.json").write_text(
                json.dumps({
                    "address": "claude:secret",
                    "workspace": "/repo/demo",
                    "last_seen": time.time(),
                    "body": "LEAK_PEER_BODY_SENTINEL",
                    "secret": "LEAK_SECRET_SENTINEL",
                    "token": "sk-secret-token-value",
                    "message": "LEAK_MESSAGE_SENTINEL",
                }),
                encoding="utf-8",
            )
            msg_file = inbox_dir / "1-msg.json"
            msg_file.write_text(
                json.dumps({
                    "id": "1",
                    "from": "agy:x",
                    "to": "claude:secret",
                    "body": "TOP_SECRET_INBOX_BODY",
                    "api_key": "KEY_SENTINEL",
                }),
                encoding="utf-8",
            )

            opened_paths: list[str] = []
            real_open = builtins.open

            def _tracking_open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
                opened_paths.append(os.fspath(file))
                return real_open(file, *args, **kwargs)

            with mock.patch("builtins.open", side_effect=_tracking_open):
                state = read_diaulos_state(bridge)

            self.assertTrue(state["available"])
            self.assertEqual(state["inbox_pending"], {"claude:secret": 1})
            self.assertEqual(state["peers"][0]["pending_count"], 1)
            self.assertEqual(
                set(state["peers"][0].keys()),
                {"address", "kind", "workspace", "live", "pending_count"},
            )
            # Inbox message files must NEVER be opened
            self.assertFalse(any("inbox" in p for p in opened_paths), f"Unexpected inbox open: {opened_paths}")

            serialized = json.dumps(state)
            for sentinel in (
                "LEAK_PEER_BODY_SENTINEL",
                "LEAK_SECRET_SENTINEL",
                "sk-secret-token-value",
                "LEAK_MESSAGE_SENTINEL",
                "TOP_SECRET_INBOX_BODY",
                "KEY_SENTINEL",
            ):
                self.assertNotIn(sentinel, serialized)

    def test_bounded_to_max_200_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bridge = Path(tmp) / ".agent-bridge"
            peers_dir = bridge / "peers"
            inbox_a = bridge / "inbox" / "agy-a"
            inbox_b = bridge / "inbox" / "claude-b"
            peers_dir.mkdir(parents=True)
            inbox_a.mkdir(parents=True)
            inbox_b.mkdir(parents=True)

            for i in range(10):
                (peers_dir / f"agy-p{i:02d}.json").write_text(
                    json.dumps({"address": f"agy:p{i:02d}", "last_seen": time.time()}),
                    encoding="utf-8",
                )
            for i in range(150):
                (inbox_a / f"{i:04d}.json").write_text("{}", encoding="utf-8")
            for i in range(120):
                (inbox_b / f"{i:04d}.json").write_text("{}", encoding="utf-8")

            # Passing max_files > 200 must still cap at MAX_DIAULOS_FILES (200)
            state = read_diaulos_state(bridge, max_files=999)
            self.assertTrue(state["available"])
            total_inbox = sum(state["inbox_pending"].values())
            self.assertEqual(len(state["peers"]), 10)
            self.assertEqual(total_inbox, MAX_DIAULOS_FILES - 10)
            self.assertEqual(len(state["peers"]) + total_inbox, MAX_DIAULOS_FILES)

            # Custom smaller bound also respected
            state_small = read_diaulos_state(bridge, max_files=15)
            self.assertEqual(len(state_small["peers"]) + sum(state_small["inbox_pending"].values()), 15)

    def test_plugin_shared_projection_matches_ssot(self) -> None:
        ssot_file = REPO_ROOT / "shared" / "gravity_shared" / "diaulos_reader.py"
        proj_file = REPO_ROOT / "plugin" / "_shared" / "diaulos_reader.py"
        self.assertTrue(ssot_file.is_file())
        self.assertTrue(proj_file.is_file())
        self.assertEqual(ssot_file.read_bytes(), proj_file.read_bytes())


if __name__ == "__main__":
    unittest.main()
