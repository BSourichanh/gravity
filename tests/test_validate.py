"""Isolated tests for plugin/scripts/validate.py."""

from __future__ import annotations

import io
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
PLUGIN_ROOT = REPO_ROOT / "plugin"
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate as plugin_validator  # noqa: E402
from _shared import validator_core as vc  # noqa: E402


class TestValidate(unittest.TestCase):
    def _validate_copy(self, plugin_dir: Path) -> plugin_validator.Report:
        report = plugin_validator.Report()
        plugin_validator.validate_plugin(plugin_dir, report)
        return report

    def test_repo_plugin_passes_strict_and_json_cli(self) -> None:
        rc = plugin_validator.main(["--plugin-root", str(PLUGIN_ROOT), "--strict"])
        self.assertEqual(rc, 0)

        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc_json = plugin_validator.main(["--plugin-root", str(PLUGIN_ROOT), "--strict", "--json"])
        self.assertEqual(rc_json, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["strict"])
        self.assertEqual(payload["errors"], [])

    def test_expected_mcp_tools_is_10_without_bridge(self) -> None:
        self.assertEqual(len(plugin_validator.EXPECTED_MCP_TOOLS), 11)
        self.assertNotIn("gravity_get_bridge_state", plugin_validator.EXPECTED_MCP_TOOLS)
        self.assertIn("gravity_get_live_session", plugin_validator.EXPECTED_MCP_TOOLS)
        self.assertIn("gravity_metrics_action", plugin_validator.EXPECTED_MCP_TOOLS)
        self.assertIn("gravity_read_audit", plugin_validator.EXPECTED_MCP_TOOLS)
        self.assertIn("gravity_read_markdown_file", plugin_validator.EXPECTED_MCP_TOOLS)

    def test_rejects_extra_manifest_field_and_bom_and_bad_prompts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))

            manifest_path = copy_dir / "plugin.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["$schema"] = "https://example.com/schema.json"
            data["suggestedPrompts"] = ["Only one"]
            data["description"] = "x" * 161
            manifest_path.write_bytes(b"\xef\xbb\xbf" + json.dumps(data).encode("utf-8"))

            report = self._validate_copy(copy_dir)
            self.assertFalse(report.ok(strict=True))
            joined = "\n".join(report.errors)
            self.assertIn("BOM UTF-8", joined)
            self.assertIn("champs non officiels", joined)
            self.assertIn("suggestedPrompts", joined)
            self.assertIn("160", joined)

    def test_rejects_bad_svg_rules_skill_and_non_stdlib(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))

            (copy_dir / "assets" / "logo.svg").write_text(
                '<svg viewBox="0 0 128 64"></svg>\n', encoding="utf-8"
            )
            (copy_dir / "rules" / "AGENTS.md").write_text(
                "---\nfoo: bar\n---\n" + ("a" * 2100), encoding="utf-8"
            )
            (copy_dir / "skills" / "gravity" / "SKILL.md").write_text(
                f"---\nname: gravity\ndescription: {'z' * 165}\n---\n# Body\n",
                encoding="utf-8",
            )
            (copy_dir / "core" / "extra_dep.py").write_text(
                "import requests\n", encoding="utf-8"
            )
            (copy_dir / "dashboard" / "bad_dep.py").write_text(
                "import httpx\n", encoding="utf-8"
            )
            (copy_dir / "config" / "module.json").write_text(
                '{"schema_version": 2}', encoding="utf-8"
            )

            report = self._validate_copy(copy_dir)
            self.assertFalse(report.ok(strict=True))
            joined = "\n".join(report.errors)
            self.assertIn("viewBox carré", joined)
            self.assertIn("1000", joined)
            self.assertIn("frontmatter", joined)
            self.assertIn("160", joined)
            self.assertIn("requests", joined)
            self.assertIn("httpx", joined)
            self.assertIn("schema_version", joined)

    def test_rejects_missing_dashboard_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.rmtree(copy_dir / "dashboard")

            report = self._validate_copy(copy_dir)
            self.assertFalse(report.ok(strict=True))
            self.assertTrue(any("dashboard/" in err for err in report.errors))

    def test_rules_agents_md_d4_thresholds_and_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            rules_path = copy_dir / "rules" / "AGENTS.md"

            rules_path.write_bytes(b"# Regle\n" + (b"a" * 700) + b"\n")
            report_mid = self._validate_copy(copy_dir)
            self.assertTrue(report_mid.ok(strict=False))
            self.assertFalse(report_mid.ok(strict=True))
            self.assertTrue(any("600" in warn for warn in report_mid.warnings))

            rules_path.write_bytes(b"# Regle\n" + (b"b" * 1005) + b"\n")
            report_over = self._validate_copy(copy_dir)
            self.assertFalse(report_over.ok(strict=True))
            self.assertTrue(any("1000" in err for err in report_over.errors))

            rules_path.write_bytes(b"\xef\xbb\xbf# Regle\r\n- item\r\n")
            report_enc = self._validate_copy(copy_dir)
            self.assertFalse(report_enc.ok(strict=True))
            joined_enc = "\n".join(report_enc.errors)
            self.assertIn("BOM UTF-8", joined_enc)
            self.assertIn("CRLF", joined_enc)

    def test_skill_md_budget_and_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            skill_path = copy_dir / "skills" / "gravity" / "SKILL.md"
            base = (
                "---\nname: gravity\ndescription: \"Skill test\"\n---\n"
                "init status modules doctor dashboard update export import help\n"
            )

            skill_path.write_bytes((base + ("x" * 6000) + "\n").encode("utf-8"))
            report_over = self._validate_copy(copy_dir)
            self.assertFalse(report_over.ok(strict=True))
            self.assertTrue(any("6000" in err for err in report_over.errors))

            skill_path.write_bytes(b"\xef\xbb\xbf" + base.replace("\n", "\r\n").encode("utf-8"))
            report_enc = self._validate_copy(copy_dir)
            self.assertFalse(report_enc.ok(strict=True))
            joined_enc = "\n".join(report_enc.errors)
            self.assertIn("BOM UTF-8", joined_enc)
            self.assertIn("CRLF", joined_enc)

            for missing in ("help", "export", "import"):
                kept = " ".join(
                    c for c in ("init", "status", "modules", "doctor", "dashboard", "update", "export", "import", "help")
                    if c != missing
                )
                skill_path.write_text(
                    f"---\nname: gravity\ndescription: \"Skill test\"\n---\n{kept}\n",
                    encoding="utf-8",
                )
                rep_missing = self._validate_copy(copy_dir)
                self.assertFalse(rep_missing.ok(strict=True))
                self.assertTrue(any(missing in err for err in rep_missing.errors), msg=rep_missing.errors)

    def test_repo_root_agents_md_budget_and_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            copy_dir = repo_dir / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            root_agents = repo_dir / "AGENTS.md"

            root_agents.write_bytes(b"# Repo\n\n- ok\n")
            report_ok = self._validate_copy(copy_dir)
            self.assertTrue(report_ok.ok(strict=True))

            root_agents.write_bytes(b"\xef\xbb\xbf# Repo\r\n" + (b"x" * 2550) + b"\r\n")
            report_bad = self._validate_copy(copy_dir)
            self.assertFalse(report_bad.ok(strict=True))
            joined_bad = "\n".join(report_bad.errors)
            self.assertIn("AGENTS.md", joined_bad)
            self.assertIn("BOM UTF-8", joined_bad)
            self.assertIn("CRLF", joined_bad)
            self.assertIn("2500", joined_bad)

    def test_rejects_forbidden_jargon_personal_paths_and_legacy_studio(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))

            (copy_dir / "README.md").write_text(
                "Mod" + "ule 01 at C:\\Users\\alice\\repo and gravity-" + "studio\n",
                encoding="utf-8",
            )
            report = self._validate_copy(copy_dir)
            self.assertFalse(report.ok(strict=True))
            joined = "\n".join(report.errors)
            self.assertIn("Jargon interdit", joined)
            self.assertIn("Chemin personnel", joined)
            self.assertIn("atelier", joined)

    def test_hooks_mcp_config_validation_and_fix_python_cmd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))

            # Windows portable python3 info on mcp_config.json (never warn)
            class _FakeNtOs:
                name = "nt"

                def __getattr__(self, attr: str) -> object:
                    return getattr(os, attr)

            with (
                mock.patch("_shared.validator_core.os", _FakeNtOs()),
                mock.patch("_shared.validator_core.has_real_python3", return_value=False),
            ):
                rep_info = plugin_validator.Report()
                vc.validate_mcp_config(copy_dir, rep_info)
                self.assertTrue(rep_info.ok(strict=True), msg=rep_info.errors)
                self.assertTrue(any("python3" in msg for msg in rep_info.infos))

            # fix_python_cmd adapts BOTH hooks.json and mcp_config.json on copy
            with (
                mock.patch("_shared.validator_core.has_real_python3", return_value=False),
                mock.patch("_shared.validator_core._detect_portable_python_cmd", return_value="python"),
            ):
                rc = plugin_validator.main(["--plugin-root", str(copy_dir), "--fix-python-cmd"])
                self.assertEqual(rc, 0)
            fixed_hooks = json.loads((copy_dir / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(
                fixed_hooks["gravity-core-command"]["PreInvocation"][0]["command"],
                "python hooks/pre_invocation_gravity.py",
            )
            fixed = json.loads((copy_dir / "mcp_config.json").read_text(encoding="utf-8"))
            self.assertEqual(fixed["mcpServers"]["dashboard"]["command"], "python")

            # Missing server path & BOM in mcp_config.json are rejected
            bad_cfg = {"mcpServers": {"dashboard": {"command": "python3", "args": ["${PLUGIN_ROOT}/mcp/missing.py"]}}}
            (copy_dir / "mcp_config.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(bad_cfg).encode("utf-8"))
            rep_bad = plugin_validator.Report()
            vc.validate_mcp_config(copy_dir, rep_bad)
            self.assertFalse(rep_bad.ok(strict=True))
            joined = "\n".join(rep_bad.errors)
            self.assertIn("BOM UTF-8", joined)
            self.assertIn("introuvable", joined)

            # Invalid hooks.json (CRLF + missing script) is rejected
            (copy_dir / "hooks.json").write_bytes(
                b'{"g": {"PreInvocation": [{"type": "command", "command": "python3 hooks/missing.py"}]}}\r\n'
            )
            rep_hooks = plugin_validator.Report()
            vc.validate_hooks_config(copy_dir / "hooks.json", rep_hooks, plugin_root=copy_dir)
            self.assertFalse(rep_hooks.ok(strict=True))
            joined_hooks = "\n".join(rep_hooks.errors)
            self.assertIn("CRLF", joined_hooks)
            self.assertIn("hooks/missing.py", joined_hooks)

    def test_mcp_dry_run_rejects_innerhtml_and_external_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            (copy_dir / "mcp" / "widget_html.py").write_text(
                'def render_dashboard_html():\n    return "<script>x.innerHTML=1; // https://bad</script>"\n',
                encoding="utf-8",
            )
            rep = plugin_validator.Report()
            plugin_validator._run_mcp_dry_run(copy_dir, rep)
            self.assertFalse(rep.ok(strict=True))
            joined = "\n".join(rep.errors)
            self.assertIn("innerHTML", joined)
            self.assertIn("https://", joined)

    def test_mcp_dry_run_rejects_extended_xss_budget_and_tool_visibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            (copy_dir / "mcp" / "widget_html.py").write_text(
                (
                    "def render_dashboard_html():\n"
                    '    return "<div onclick=\\"x()\\"><script>'
                    "x.outerHTML=1;x.insertAdjacentHTML('beforeend','a');"
                    "document.write(1);eval('1');new Function('return 1');"
                    "location='javascript:void(0)';"
                    + ("a" * (512 * 1024 + 100))
                    + '</script></div>"\n'
                ),
                encoding="utf-8",
            )
            tools_src = (copy_dir / "mcp" / "tools_schema.py").read_text(encoding="utf-8")
            # Change visibility on gravity_metrics_action and gravity_read_audit from ["app"] to ["model", "app"]
            tools_mut = tools_src.replace('"_meta": {"ui": {"visibility": ["app"]}},', '"_meta": {"ui": {"visibility": ["model", "app"]}},')
            (copy_dir / "mcp" / "tools_schema.py").write_text(tools_mut, encoding="utf-8")

            rep = plugin_validator.Report()
            plugin_validator._run_mcp_dry_run(copy_dir, rep)
            self.assertFalse(rep.ok(strict=True))
            joined = "\n".join(rep.errors)
            for token in (
                "outerHTML",
                "insertAdjacentHTML",
                "document.write",
                "eval(",
                "new Function",
                "javascript:",
                "on*=",
                "gravity_metrics_action",
                "gravity_read_audit",
                "gravity_get_overview",
            ):
                self.assertIn(token, joined)
            self.assertTrue(any(str(512 * 1024) in w for w in rep.warnings), msg=rep.warnings)

    def test_mcp_html_budget_512k_advisory_non_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            widget = copy_dir / "mcp" / "widget_html.py"

            # Under 512 KiB (e.g. 300 KiB > old 150 KiB cap): 0 errors, 0 warnings
            widget.write_text(
                'def render_dashboard_html():\n    return "<div>' + ("a" * (300 * 1024)) + '</div>"\n',
                encoding="utf-8",
            )
            rep_ok = plugin_validator.Report()
            plugin_validator._run_mcp_dry_run(copy_dir, rep_ok)
            self.assertTrue(rep_ok.ok(strict=True), msg=(rep_ok.errors, rep_ok.warnings))

            # Over 512 KiB: non-blocking warning (0 errors)
            widget.write_text(
                'def render_dashboard_html():\n    return "<div>' + ("a" * (513 * 1024)) + '</div>"\n',
                encoding="utf-8",
            )
            rep_warn = plugin_validator.Report()
            plugin_validator._run_mcp_dry_run(copy_dir, rep_warn)
            self.assertEqual(rep_warn.errors, [])
            self.assertTrue(rep_warn.ok(strict=False))
            self.assertTrue(any(str(512 * 1024) in w for w in rep_warn.warnings), msg=rep_warn.warnings)

            # Empty HTML remains blocking error
            widget.write_text('def render_dashboard_html():\n    return "   "\n', encoding="utf-8")
            rep_empty = plugin_validator.Report()
            plugin_validator._run_mcp_dry_run(copy_dir, rep_empty)
            self.assertFalse(rep_empty.ok(strict=False))
            self.assertTrue(any("vide" in e.lower() for e in rep_empty.errors), msg=rep_empty.errors)

    def test_suggested_prompts_ux_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            manifest_path = copy_dir / "plugin.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))

            # Valid prompts using '-', '—', and plain text <= 100 chars
            data["suggestedPrompts"] = [
                "/gravity init - Initialiser Gravity",
                "/gravity doctor — Auditer les modules",
                "Explorer l'architecture Gravity",
            ]
            manifest_path.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
            rep_ok = plugin_validator.Report()
            vc.validate_plugin_manifest(copy_dir, rep_ok)
            self.assertTrue(rep_ok.ok(strict=True), msg=rep_ok.errors)

            # Invalid: >100 chars, missing separator, empty summary
            data["suggestedPrompts"] = [
                "/gravity init — " + ("x" * 90),
                "/gravity status",
                "/gravity doctor —   ",
            ]
            manifest_path.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
            rep_bad = plugin_validator.Report()
            vc.validate_plugin_manifest(copy_dir, rep_bad)
            self.assertFalse(rep_bad.ok(strict=True))
            self.assertEqual(len(rep_bad.errors), 3)

    def test_markdown_links_and_ux_guides_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            copy_dir = repo_dir / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            docs_dir = repo_dir / "docs"
            docs_dir.mkdir(parents=True)
            for name in plugin_validator.UX_GUIDE_FILES:
                (docs_dir / name).write_bytes(
                    (
                        "# Guide\n\n"
                        "Voir [Accueil](../README.md), [Section](#sec), "
                        "[Web](https://example.com), [Mail](mailto:test@example.com), "
                        "[Custom](customization://open).\n\n"
                        "```markdown\n[Ignore](missing-in-fence.md)\n```\n"
                        "`[IgnoreInline](missing-inline.md)`\n"
                    ).encode("utf-8")
                )
            (repo_dir / "README.md").write_bytes(
                b"# Repo\n\n[Start](docs/getting-started.md)\n"
            )

            rep_ok = plugin_validator.Report()
            plugin_validator._validate_markdown_links(copy_dir, rep_ok)
            self.assertTrue(rep_ok.ok(strict=True), msg=rep_ok.errors)

            # Broken relative links + missing guide + oversized guide + personal path in docs
            (copy_dir / "README.md").write_text("[Broken](no-such-file.md)\n", encoding="utf-8")
            (docs_dir / "user-journey.md").unlink()
            (docs_dir / "getting-started.md").write_bytes(b"# Guide\nC:\\Users\\alice\\secret\n" + (b"a" * 15400) + b"\n")
            (repo_dir / "README.md").write_text("[BrokenRoot](docs/absent.md)\n", encoding="utf-8")

            rep_bad = plugin_validator.Report()
            plugin_validator._validate_markdown_links(copy_dir, rep_bad)
            self.assertFalse(rep_bad.ok(strict=True))
            joined = "\n".join(rep_bad.errors)
            self.assertIn("no-such-file.md", joined)
            self.assertIn("docs/user-journey.md", joined)
            self.assertIn("15360", joined)
            self.assertIn("Chemin personnel", joined)
            self.assertIn("docs/absent.md", joined)

    def test_dry_run_timeouts_are_reported_cleanly(self) -> None:
        timeout_exc = subprocess.TimeoutExpired(cmd=["python3"], timeout=10)

        rep_e2e_check = plugin_validator.Report()
        with mock.patch.object(plugin_validator.subprocess, "run", side_effect=timeout_exc):
            plugin_validator._run_e2e_dry_run(PLUGIN_ROOT, rep_e2e_check)
        self.assertFalse(rep_e2e_check.ok(strict=True))
        self.assertTrue(any("init_env.py --check" in e and "timeout" in e.lower() for e in rep_e2e_check.errors))

        ok_check = subprocess.CompletedProcess(args=["init_env.py"], returncode=0, stdout="{}", stderr="")
        rep_e2e_init = plugin_validator.Report()
        with mock.patch.object(plugin_validator.subprocess, "run", side_effect=[ok_check, timeout_exc]):
            plugin_validator._run_e2e_dry_run(PLUGIN_ROOT, rep_e2e_init)
        self.assertFalse(rep_e2e_init.ok(strict=True))
        self.assertTrue(any("init_env.py expiré" in e for e in rep_e2e_init.errors))

        rep_mcp = plugin_validator.Report()
        with mock.patch.object(plugin_validator.subprocess, "run", side_effect=timeout_exc):
            plugin_validator._run_mcp_dry_run(PLUGIN_ROOT, rep_mcp)
        self.assertFalse(rep_mcp.ok(strict=True))
        self.assertTrue(any("Dry-run MCP expiré" in e for e in rep_mcp.errors))


if __name__ == "__main__":
    unittest.main()
