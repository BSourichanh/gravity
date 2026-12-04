"""Isolated tests for scripts/ecosystem_install.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = REPO_ROOT / "scripts" / "ecosystem_install.py"
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_shared.py"
REAL_SHARED = REPO_ROOT / "shared" / "gravity_shared"

ALL_REPOS = (
    "gravity",
    "gravity-workflow",
    "gravity-metrics",
    "gravity-architect",
    "gravity-ui",
)


def _isolated_env(fake_home: Path, gravity_home: Path, log_file: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["HOME"] = str(fake_home)
    env["USERPROFILE"] = str(fake_home)
    env["GRAVITY_HOME"] = str(gravity_home)
    env["GRAVITY_TEST_EXEC_LOG"] = str(log_file)
    for var in (
        "GRAVITY_CORE_HOME",
        "GRAVITY_WORKFLOW_HOME",
        "GRAVITY_METRICS_HOME",
        "GRAVITY_ARCHITECT_HOME",
        "GRAVITY_UI_HOME",
    ):
        env.pop(var, None)
    return env


def _create_stub_repos(
    repos_root: Path,
    repos: tuple[str, ...] = ALL_REPOS,
    *,
    fail_on: str | None = None,
    include_init_env: bool = True,
) -> None:
    stub_installer = (
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "repo = Path(__file__).resolve().parent.name\n"
        "log_path = Path(os.environ['GRAVITY_TEST_EXEC_LOG'])\n"
        "with log_path.open('a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps({'repo': repo, 'args': sys.argv[1:]}) + '\\n')\n"
        "print(f'stub:{repo}:' + ' '.join(sys.argv[1:]))\n"
        f"if repo == {fail_on!r}:\n"
        "    print(f'forced failure on {repo}', file=sys.stderr)\n"
        "    raise SystemExit(1)\n"
    )
    for name in repos:
        repo_dir = repos_root / name
        repo_dir.mkdir(parents=True, exist_ok=True)
        (repo_dir / "install.py").write_text(stub_installer, encoding="utf-8", newline="\n")

    if include_init_env and "gravity" in repos:
        init_dir = repos_root / "gravity" / "plugin" / "scripts"
        init_dir.mkdir(parents=True, exist_ok=True)
        stub_init = (
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "gh = Path(os.environ['GRAVITY_HOME'])\n"
            "mode = 'status' if '--status' in sys.argv else 'init'\n"
            "reg = gh / 'core' / 'modules.json'\n"
            "if mode == 'init':\n"
            "    reg.parent.mkdir(parents=True, exist_ok=True)\n"
            "    reg.write_text(json.dumps({'ok': True, 'modules': []}) + '\\n', encoding='utf-8')\n"
            "print(json.dumps({'ok': True, 'mode': mode, 'registry_path': str(reg), 'module_count': 5, 'valid_count': 5}))\n"
        )
        (init_dir / "init_env.py").write_text(stub_init, encoding="utf-8", newline="\n")


def _read_exec_log(log_file: Path) -> list[dict]:
    if not log_file.is_file():
        return []
    return [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]


def _run_orchestrator(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(ORCHESTRATOR), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=20,
        check=False,
    )


class TestEcosystemInstall(unittest.TestCase):
    def test_default_check_and_install_follow_topological_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            gravity_home = tmp_path / "gravity-home"
            repos_root = tmp_path / "repos"
            _create_stub_repos(repos_root)

            # Default action (no verb) -> --check in topological order, no modules.json created
            check_log = tmp_path / "check.log"
            p_check = _run_orchestrator(
                ["--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, check_log),
            )
            self.assertEqual(p_check.returncode, 0, msg=p_check.stderr or p_check.stdout)
            out_check = json.loads(p_check.stdout)
            self.assertTrue(out_check["ok"])
            self.assertEqual(out_check["action"], "check")
            self.assertEqual(out_check["ordered_repos"], list(ALL_REPOS))
            entries = _read_exec_log(check_log)
            self.assertEqual([e["repo"] for e in entries], list(ALL_REPOS))
            self.assertTrue(all(e["args"] == ["--check"] for e in entries))
            self.assertFalse((gravity_home / "core" / "modules.json").exists())

            # --install -> topological order + refreshes core/modules.json
            inst_log = tmp_path / "install.log"
            p_inst = _run_orchestrator(
                ["--install", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, inst_log),
            )
            self.assertEqual(p_inst.returncode, 0, msg=p_inst.stderr or p_inst.stdout)
            out_inst = json.loads(p_inst.stdout)
            self.assertTrue(out_inst["ok"])
            self.assertEqual([e["repo"] for e in _read_exec_log(inst_log)], list(ALL_REPOS))
            self.assertEqual(out_inst["registry"]["mode"], "refresh")
            self.assertTrue((gravity_home / "core" / "modules.json").is_file())

    def test_uninstall_reverses_order_and_skips_registry_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            gravity_home = tmp_path / "gravity-home"
            repos_root = tmp_path / "repos"
            _create_stub_repos(repos_root)
            log_file = tmp_path / "uninstall.log"

            proc = _run_orchestrator(
                ["--uninstall", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, log_file),
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            out = json.loads(proc.stdout)
            expected_rev = list(reversed(ALL_REPOS))
            self.assertEqual(out["ordered_repos"], expected_rev)
            entries = _read_exec_log(log_file)
            self.assertEqual([e["repo"] for e in entries], expected_rev)
            self.assertTrue(all(e["args"] == ["--uninstall"] for e in entries))
            self.assertEqual(out["registry"]["status"], "skipped")
            self.assertFalse((gravity_home / "core" / "modules.json").exists())

    def test_tiers_modules_and_update_force_propagation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            gravity_home = tmp_path / "gravity-home"
            repos_root = tmp_path / "repos"
            _create_stub_repos(repos_root)

            tier_expectations = {
                1: ["gravity", "gravity-workflow"],
                2: ["gravity", "gravity-workflow", "gravity-metrics"],
                3: list(ALL_REPOS),
            }
            for tier, expected in tier_expectations.items():
                log_file = tmp_path / f"tier{tier}.log"
                proc = _run_orchestrator(
                    ["--check", "--tier", str(tier), "--repos-root", str(repos_root), "--json"],
                    _isolated_env(fake_home, gravity_home, log_file),
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
                self.assertEqual([e["repo"] for e in _read_exec_log(log_file)], expected)

            # --modules reorders according to topological order and --update injects --force
            upd_log = tmp_path / "update.log"
            ws = tmp_path / "ws"
            ws.mkdir()
            p_upd = _run_orchestrator(
                [
                    "--update",
                    "--modules",
                    "gravity-ui,gravity-architect,gravity",
                    "--repos-root",
                    str(repos_root),
                    "--scope",
                    "workspace",
                    "--workspace",
                    str(ws),
                    "--method",
                    "copy",
                    "--strict",
                    "--skip-validate",
                    "--dry-run",
                    "--json",
                ],
                _isolated_env(fake_home, gravity_home, upd_log),
            )
            self.assertEqual(p_upd.returncode, 0, msg=p_upd.stderr or p_upd.stdout)
            entries = _read_exec_log(upd_log)
            self.assertEqual([e["repo"] for e in entries], ["gravity", "gravity-architect", "gravity-ui"])
            for entry in entries:
                self.assertIn("--force", entry["args"])
                self.assertIn("--dry-run", entry["args"])
                self.assertIn("--strict", entry["args"])
                self.assertIn("--skip-validate", entry["args"])
                self.assertIn("--scope", entry["args"])
                self.assertIn("workspace", entry["args"])
                self.assertIn("--workspace", entry["args"])
                self.assertIn(str(ws), entry["args"])
                self.assertIn("--method", entry["args"])
            self.assertFalse((gravity_home / "core" / "modules.json").exists())

            # Mutual exclusion --tier + --modules
            p_mut = _run_orchestrator(
                ["--tier", "1", "--modules", "gravity", "--repos-root", str(repos_root)],
                _isolated_env(fake_home, gravity_home, tmp_path / "mut.log"),
            )
            self.assertNotEqual(p_mut.returncode, 0)

    def test_fail_closed_missing_repo_or_installer_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            gravity_home = tmp_path / "gravity-home"
            repos_root = tmp_path / "repos"
            # Only 4 of 5 repos present (missing gravity-ui)
            _create_stub_repos(repos_root, repos=ALL_REPOS[:4])

            miss_log = tmp_path / "miss.log"
            p_miss = _run_orchestrator(
                ["--install", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, miss_log),
            )
            self.assertNotEqual(p_miss.returncode, 0)
            out_miss = json.loads(p_miss.stdout)
            self.assertFalse(out_miss["ok"])
            self.assertEqual(out_miss["missing"][0]["repo"], "gravity-ui")
            self.assertEqual(_read_exec_log(miss_log), [])
            self.assertFalse((gravity_home / "core" / "modules.json").exists())

            # Missing install.py inside present repo directory
            (repos_root / "gravity-ui").mkdir()
            p_no_inst = _run_orchestrator(
                ["--check", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, miss_log),
            )
            self.assertNotEqual(p_no_inst.returncode, 0)
            out_no_inst = json.loads(p_no_inst.stdout)
            self.assertEqual(out_no_inst["missing"][0]["reason"], "install.py not found in repository")

            # Mid-run installer failure aborts remaining repos and skips modules.json refresh
            repos_fail = tmp_path / "repos-fail"
            _create_stub_repos(repos_fail, fail_on="gravity-metrics")
            fail_log = tmp_path / "fail.log"
            p_fail = _run_orchestrator(
                ["--install", "--repos-root", str(repos_fail), "--json"],
                _isolated_env(fake_home, gravity_home, fail_log),
            )
            self.assertNotEqual(p_fail.returncode, 0)
            out_fail = json.loads(p_fail.stdout)
            self.assertFalse(out_fail["ok"])
            self.assertEqual(out_fail["failed_repo"], "gravity-metrics")
            self.assertEqual(
                [e["repo"] for e in _read_exec_log(fail_log)],
                ["gravity", "gravity-workflow", "gravity-metrics"],
            )
            self.assertFalse((gravity_home / "core" / "modules.json").exists())

            # Unknown or retired module name in --modules fails closed
            for bad_mods in ("gravity,unknown-mod", "gravity,gravity-bridge"):
                p_unk = _run_orchestrator(
                    ["--modules", bad_mods, "--repos-root", str(repos_root), "--json"],
                    _isolated_env(fake_home, gravity_home, miss_log),
                )
                self.assertNotEqual(p_unk.returncode, 0)
                self.assertFalse(json.loads(p_unk.stdout)["ok"])

    def test_pull_rejects_check_uninstall_and_handles_clean_vs_dirty(self) -> None:
        def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
            env = dict(os.environ)
            env["GIT_TERMINAL_PROMPT"] = "0"
            return subprocess.run(
                ["git", "-C", str(cwd), *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=15, check=True,
            )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            gravity_home = tmp_path / "gravity-home"
            repos_root = tmp_path / "repos"
            _create_stub_repos(repos_root)

            for combo in (["--pull"], ["--check", "--pull"], ["--uninstall", "--pull"]):
                p_bad = _run_orchestrator(
                    [*combo, "--repos-root", str(repos_root), "--json"],
                    _isolated_env(fake_home, gravity_home, tmp_path / "bad.log"),
                )
                self.assertEqual(p_bad.returncode, 2, msg=p_bad.stdout or p_bad.stderr)
                self.assertFalse(json.loads(p_bad.stdout)["ok"])

            remotes_dir = tmp_path / "remotes"
            remotes_dir.mkdir()
            for name in ("gravity", "gravity-workflow"):
                repo_dir = repos_root / name
                bare_dir = remotes_dir / f"{name}.git"
                subprocess.run(["git", "init", "--bare", str(bare_dir)], check=True, capture_output=True, text=True)
                _git(repo_dir, "init", "-b", "dev")
                _git(repo_dir, "config", "user.email", "test@example.com")
                _git(repo_dir, "config", "user.name", "Test")
                _git(repo_dir, "add", ".")
                _git(repo_dir, "commit", "-m", "init")
                _git(repo_dir, "remote", "add", "origin", str(bare_dir))
                _git(repo_dir, "push", "-u", "origin", "dev")

            pusher = tmp_path / "pusher"
            subprocess.run(
                ["git", "clone", "-b", "dev", str(remotes_dir / "gravity.git"), str(pusher)],
                check=True, capture_output=True, text=True,
            )
            _git(pusher, "config", "user.email", "test@example.com")
            _git(pusher, "config", "user.name", "Test")
            (pusher / "CHANGELOG.md").write_text("# updated\n", encoding="utf-8")
            _git(pusher, "add", "CHANGELOG.md")
            _git(pusher, "commit", "-m", "remote update")
            _git(pusher, "push", "origin", "dev")

            (repos_root / "gravity-workflow" / "dirty.txt").write_text("untracked\n", encoding="utf-8")

            dry_log = tmp_path / "pull_dry.log"
            p_dry = _run_orchestrator(
                ["--update", "--pull", "--dry-run", "--modules", "gravity,gravity-workflow", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, dry_log),
            )
            self.assertEqual(p_dry.returncode, 0, msg=p_dry.stderr or p_dry.stdout)
            out_dry = json.loads(p_dry.stdout)
            self.assertEqual([r["status"] for r in out_dry["pull_results"]], ["dry_run", "dry_run"])
            self.assertFalse((repos_root / "gravity" / "CHANGELOG.md").exists())

            pull_log = tmp_path / "pull_real.log"
            p_pull = _run_orchestrator(
                ["--update", "--pull", "--modules", "gravity,gravity-workflow", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, pull_log),
            )
            self.assertEqual(p_pull.returncode, 0, msg=p_pull.stderr or p_pull.stdout)
            out_pull = json.loads(p_pull.stdout)
            self.assertTrue(out_pull["ok"])
            by_repo = {item["repo"]: item for item in out_pull["pull_results"]}
            self.assertEqual(by_repo["gravity"]["status"], "pulled")
            self.assertEqual(by_repo["gravity-workflow"]["status"], "skipped")
            self.assertEqual(by_repo["gravity-workflow"]["reason"], "dirty")
            self.assertTrue((repos_root / "gravity" / "CHANGELOG.md").is_file())

    def test_sync_shared_preflight_passes_when_aligned_and_aborts_fail_closed_on_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            gravity_home = tmp_path / "gravity-home"
            repos_root = tmp_path / "repos"
            _create_stub_repos(repos_root)

            # Copy real gravity/shared/gravity_shared and scripts/sync_shared.py into temp repos_root
            shutil.copytree(REAL_SHARED, repos_root / "gravity" / "shared" / "gravity_shared", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            sync_dst = repos_root / "gravity" / "scripts" / "sync_shared.py"
            sync_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SYNC_SCRIPT, sync_dst)
            for name in ALL_REPOS:
                (repos_root / name / "plugin").mkdir(parents=True, exist_ok=True)

            # Project SSOT cleanly across all 5 repos
            apply_proc = subprocess.run(
                [sys.executable, "-B", str(sync_dst), "--apply", "--repos-root", str(repos_root), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(apply_proc.returncode, 0, msg=apply_proc.stdout + apply_proc.stderr)

            ok_log = tmp_path / "sync_ok.log"
            p_ok = _run_orchestrator(
                ["--install", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, ok_log),
            )
            self.assertEqual(p_ok.returncode, 0, msg=p_ok.stderr or p_ok.stdout)
            out_ok = json.loads(p_ok.stdout)
            self.assertTrue(out_ok["ok"])
            self.assertTrue(out_ok["shared_sync"]["ok"])
            self.assertEqual([e["repo"] for e in _read_exec_log(ok_log)], list(ALL_REPOS))

            # Introduce drift in gravity-workflow/plugin/_shared -> fail-closed BEFORE any installer runs
            (repos_root / "gravity-workflow" / "plugin" / "_shared" / "atomic_io.py").write_text("# drifted\n", encoding="utf-8")
            drift_log = tmp_path / "sync_drift.log"
            p_drift = _run_orchestrator(
                ["--install", "--repos-root", str(repos_root), "--json"],
                _isolated_env(fake_home, gravity_home, drift_log),
            )
            self.assertEqual(p_drift.returncode, 1)
            out_drift = json.loads(p_drift.stdout)
            self.assertFalse(out_drift["ok"])
            self.assertIn("sync_shared.py --check", out_drift["error"])
            self.assertFalse(out_drift["shared_sync"]["ok"])
            self.assertEqual(_read_exec_log(drift_log), [])

    def test_timeout_expired_handling_in_orchestrator_and_installer_core(self) -> None:
        if str(REPO_ROOT / "scripts") not in sys.path:
            sys.path.insert(0, str(REPO_ROOT / "scripts"))
        if str(REPO_ROOT / "shared") not in sys.path:
            sys.path.insert(0, str(REPO_ROOT / "shared"))
        import ecosystem_install as ei  # noqa: E402
        from gravity_shared import installer_core as ic  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repos_root = tmp_path / "repos"
            _create_stub_repos(repos_root, repos=("gravity",))
            (repos_root / "gravity" / "shared" / "gravity_shared").mkdir(parents=True)
            (repos_root / "gravity" / "scripts").mkdir(parents=True)
            (repos_root / "gravity" / "scripts" / "sync_shared.py").write_text("print('{}')\n", encoding="utf-8")

            # Preflight TimeoutExpired returns clean failure
            with mock.patch.object(ei, "run_subprocess_no_shell", side_effect=subprocess.TimeoutExpired(cmd=["sync"], timeout=30)) as m_pre:
                pre_rep, pre_ok = ei._run_sync_shared_preflight(repos_root, ("gravity",))
            self.assertFalse(pre_ok)
            self.assertEqual(pre_rep["returncode"], 124)
            self.assertEqual(m_pre.call_args.kwargs["timeout"], ei.PREFLIGHT_TIMEOUT_S)

            # Registry post-step TimeoutExpired returns clean error dict
            with mock.patch.object(ei, "run_subprocess_no_shell", side_effect=subprocess.TimeoutExpired(cmd=["init"], timeout=30)) as m_reg:
                reg_rep, reg_ok = ei._run_registry_post_step(repos_root=repos_root, action="install", dry_run=False, effective_scope="global")
            self.assertFalse(reg_ok)
            self.assertEqual(reg_rep["returncode"], 124)
            self.assertIn("timed out", reg_rep["stderr"])
            self.assertEqual(m_reg.call_args.kwargs["timeout"], ei.REGISTRY_TIMEOUT_S)

            # Orchestrator installer TimeoutExpired aborts fail-closed with exit 1 and rc 124
            with (
                mock.patch.object(ei, "_run_sync_shared_preflight", return_value=({"ok": True}, True)),
                mock.patch.object(ei, "run_subprocess_no_shell", side_effect=subprocess.TimeoutExpired(cmd=["install"], timeout=120)) as m_inst,
            ):
                payload, code = ei.orchestrate(action="install", modules_csv="gravity", repos_root=repos_root)
            self.assertEqual(code, 1)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["results"][0]["returncode"], 124)
            self.assertEqual(m_inst.call_args.kwargs["timeout"], ei.INSTALLER_TIMEOUT_S)

            # installer_core._run_subprocess / install_agy / uninstall_plugin handle TimeoutExpired cleanly
            with mock.patch.object(ic.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd=["agy"], timeout=5, output=b"out", stderr=b"err")) as m_sub:
                proc = ic._run_subprocess(["agy", "status"], timeout=5)
            self.assertEqual(proc.returncode, 124)
            self.assertIn("timed out", proc.stderr)
            self.assertEqual(m_sub.call_args.kwargs["timeout"], 5)

            spec = ic.InstallSpec(plugin_name="gravity", plugin_source=repos_root / "gravity" / "plugin")
            with (
                mock.patch("shutil.which", return_value="/usr/bin/agy"),
                mock.patch.object(ic.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd=["agy"], timeout=120)),
            ):
                self.assertEqual(ic.install_agy(spec), 1)
                self.assertEqual(ic.uninstall_plugin(spec, None, method="agy"), 1)


if __name__ == "__main__":
    unittest.main()
