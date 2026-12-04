#!/usr/bin/env python3
"""Read-only cross-repo drift detector and parallel verifier for the 5 active Gravity repositories (100% stdlib Python 3.10+)."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
try:
    import pwd as _pwd
except ImportError:
    _pwd = None  # type: ignore[assignment]
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Optional, Sequence

_SCRIPT_DIR = Path(__file__).resolve().parent
_PLUGIN_DIR = _SCRIPT_DIR.parent / "plugin"
for _p in (_SCRIPT_DIR, _PLUGIN_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

try:
    from scripts import audit_checks as _ac
except ImportError:
    import audit_checks as _ac  # type: ignore[no-redef]

from _shared.path_safety import is_symlink_or_junction, safe_home_dir  # noqa: E402
from _shared.validator_core import run_agy_plugin_validate  # noqa: E402

UTF8_BOM = _ac.UTF8_BOM
audit_clean_legacy_refs = _ac.audit_clean_legacy_refs
audit_commands_doc = _ac.audit_commands_doc
audit_cross_repo = _ac.audit_cross_repo
audit_encoding_hygiene = _ac.audit_encoding_hygiene
audit_installed_sync = _ac.audit_installed_sync
audit_markdown_links = _ac.audit_markdown_links
audit_module_contract = _ac.audit_module_contract
audit_personal_paths = _ac.audit_personal_paths
check_shared_sync = _ac.check_shared_sync
collect_ast_literals = _ac.collect_ast_literals
collect_validator_sources = _ac.collect_validator_sources
count_h2_sections = _ac.count_h2_sections
extract_declared_cli_flags = _ac.extract_declared_cli_flags
extract_latest_changelog_version = _ac.extract_latest_changelog_version
has_executable_manifest = _ac.has_executable_manifest
imports_shared_module = _ac.imports_shared_module
read_utf8_text = _ac.read_utf8_text

REPO_ROOT = _SCRIPT_DIR.parent
DEFAULT_REPOS_ROOT = REPO_ROOT.parent
DEFAULT_PLUGINS_DIR = safe_home_dir() / ".gemini" / "config" / "plugins"
DEFAULT_REPOS: tuple[str, ...] = ("gravity", "gravity-workflow", "gravity-metrics", "gravity-architect", "gravity-ui")
VERIFY_PARALLEL_MAX_WORKERS = 5
VERIFY_CMD_TIMEOUT_SECONDS = 300.0

REQUIRED_INSTALL_FLAGS: tuple[str, ...] = (
    "--scope", "--workspace", "--target", "--method", "--force",
    "--skip-validate", "--strict", "--no-fix-python", "--dry-run", "--check", "--uninstall",
)
OFFICIAL_PLUGIN_FIELDS: frozenset[str] = frozenset({
    "name", "displayName", "version", "description", "logo",
    "suggestedPrompts", "author", "homepage", "repository", "disabled",
})
REQUIRED_PLUGIN_FIELDS: frozenset[str] = OFFICIAL_PLUGIN_FIELDS - {"disabled"}

REPO_AGENTS_MAX_BYTES = 2500
REPO_AGENTS_EXPECTED_H2 = 3
RULES_WARN_BYTES = 600
RULES_ERROR_BYTES = 1000
RULES_EXEMPT_REPOS: frozenset[str] = frozenset({"gravity-workflow"})
SUGGESTED_PROMPT_MAX_CHARS = 100
PY_WARN_LINES = 800
PY_ERROR_LINES = 1500
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


def _configure_stdio() -> None:
    """Force stdout/stderr to UTF-8 so Windows cp1252 consoles never crash."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _audit_install_cli(repo_dir: Path, errors: list[str]) -> dict[str, Any]:
    """Verify the 11-flag common CLI contract in install.py (or delegated _shared/installer_core.py)."""
    installer = repo_dir / "install.py"
    if not installer.is_file():
        errors.append("install.py introuvable à la racine du dépôt.")
        return {"ok": False, "present": [], "missing": list(REQUIRED_INSTALL_FLAGS)}

    flags, parse_err = extract_declared_cli_flags(installer)
    if parse_err is not None or flags is None:
        errors.append(f"install.py : échec inspection AST ({parse_err}).")
        return {"ok": False, "present": [], "missing": list(REQUIRED_INSTALL_FLAGS)}

    delegates, imp_err = imports_shared_module(installer, "installer_core")
    if imp_err is not None:
        errors.append(f"install.py : échec inspection imports AST ({imp_err}).")
        return {"ok": False, "present": [], "missing": list(REQUIRED_INSTALL_FLAGS)}

    if delegates:
        shared_installer = repo_dir / "plugin" / "_shared" / "installer_core.py"
        if not shared_installer.is_file() or is_symlink_or_junction(shared_installer):
            errors.append("install.py délègue à _shared.installer_core mais plugin/_shared/installer_core.py est introuvable.")
            present = [f for f in REQUIRED_INSTALL_FLAGS if f in flags]
            missing = [f for f in REQUIRED_INSTALL_FLAGS if f not in flags]
            return {"ok": False, "present": present, "missing": missing, "delegated_to_shared": True}
        shared_flags, shared_err = extract_declared_cli_flags(shared_installer)
        if shared_err is not None or shared_flags is None:
            errors.append(f"plugin/_shared/installer_core.py : échec inspection AST ({shared_err}).")
            return {"ok": False, "present": [], "missing": list(REQUIRED_INSTALL_FLAGS), "delegated_to_shared": True}
        flags |= shared_flags

    present = [flag for flag in REQUIRED_INSTALL_FLAGS if flag in flags]
    missing = [flag for flag in REQUIRED_INSTALL_FLAGS if flag not in flags]
    if missing:
        errors.append(f"install.py : drapeau(x) CLI manquant(s) ({len(missing)}/11) : {', '.join(missing)}.")
    return {"ok": not missing, "present": present, "missing": missing, "delegated_to_shared": delegates}


def _audit_validate_contract(repo_dir: Path, errors: list[str]) -> dict[str, Any]:
    """Verify plugin/scripts/validate.py presence, flags, and required checks (incl. _shared delegation)."""
    plugin_dir = repo_dir / "plugin"
    validate_path = plugin_dir / "scripts" / "validate.py"
    requires_fix = has_executable_manifest(plugin_dir)

    if not validate_path.is_file():
        errors.append("plugin/scripts/validate.py introuvable.")
        return {"ok": False, "missing": ["validate.py"], "requires_fix_python_cmd": requires_fix}

    flags, parse_err = extract_declared_cli_flags(validate_path)
    if parse_err is not None or flags is None:
        errors.append(f"plugin/scripts/validate.py : échec inspection AST ({parse_err}).")
        return {"ok": False, "missing": ["valid_ast"], "requires_fix_python_cmd": requires_fix}

    delegates, imp_err = imports_shared_module(validate_path, "validator_core")
    if imp_err is not None:
        errors.append(f"plugin/scripts/validate.py : échec inspection imports AST ({imp_err}).")
        return {"ok": False, "missing": ["valid_ast"], "requires_fix_python_cmd": requires_fix}

    if delegates:
        shared_val = plugin_dir / "_shared" / "validator_core.py"
        if not shared_val.is_file() or is_symlink_or_junction(shared_val):
            errors.append(
                "plugin/scripts/validate.py délègue à _shared.validator_core mais plugin/_shared/validator_core.py est introuvable."
            )
            return {
                "ok": False, "missing": ["_shared/validator_core.py"],
                "requires_fix_python_cmd": requires_fix, "delegated_to_shared": True,
            }
        shared_flags, shared_err = extract_declared_cli_flags(shared_val)
        if shared_err is not None or shared_flags is None:
            errors.append(f"plugin/_shared/validator_core.py : échec inspection AST ({shared_err}).")
            return {
                "ok": False, "missing": ["_shared/validator_core.py"],
                "requires_fix_python_cmd": requires_fix, "delegated_to_shared": True,
            }
        flags |= shared_flags

    missing_items: list[str] = []
    if "--strict" not in flags:
        missing_items.append("--strict")
        errors.append("plugin/scripts/validate.py : drapeau '--strict' non déclaré.")
    if requires_fix and "--fix-python-cmd" not in flags:
        missing_items.append("--fix-python-cmd")
        errors.append("plugin/scripts/validate.py : drapeau '--fix-python-cmd' requis (manifeste exécutable présent).")

    combined_src, trees = collect_validator_sources(plugin_dir)
    str_lits, bytes_lits = collect_ast_literals(trees)

    if not (("plugin.json" in combined_src) and all(f in str_lits or f'"{f}"' in combined_src for f in REQUIRED_PLUGIN_FIELDS)):
        missing_items.append("check:plugin.json(9)")
        errors.append("plugin/scripts/validate.py : contrôle plugin.json (9 champs) non détecté.")
    if not (("module.json" in combined_src) and ("schema_version" in combined_src or "validate_module_contract" in combined_src)):
        missing_items.append("check:config/module.json")
        errors.append("plugin/scripts/validate.py : contrôle config/module.json non détecté.")
    if "stdlib_module_names" not in combined_src:
        missing_items.append("check:stdlib-only")
        errors.append("plugin/scripts/validate.py : contrôle stdlib-only (stdlib_module_names) non détecté.")
    has_bom = (UTF8_BOM in bytes_lits) or ("\\xef\\xbb\\xbf" in combined_src.lower())
    has_lf = (b"\r\n" in bytes_lits) or ("\r\n" in str_lits) or ("\\r\\n" in combined_src)
    if not (has_bom and has_lf):
        missing_items.append("check:utf8-bom-lf")
        errors.append("plugin/scripts/validate.py : contrôle UTF-8 sans BOM / LF non détecté.")

    return {
        "ok": not missing_items, "missing": missing_items,
        "requires_fix_python_cmd": requires_fix, "delegated_to_shared": delegates,
    }


def _audit_root_agents(repo_dir: Path, errors: list[str]) -> dict[str, Any]:
    """Verify root AGENTS.md budget (<= 2 500 B), UTF-8 no-BOM, LF, and 3 `##` sections."""
    agents_path = repo_dir / "AGENTS.md"
    if not agents_path.is_file():
        errors.append("AGENTS.md racine introuvable.")
        return {"ok": False, "bytes": None, "sections": 0}
    err_before = len(errors)
    text, size = read_utf8_text(agents_path, "AGENTS.md", errors)
    if size > REPO_AGENTS_MAX_BYTES:
        errors.append(f"AGENTS.md : dépasse {REPO_AGENTS_MAX_BYTES} octets ({size} o).")
    sections = count_h2_sections(text) if text is not None else 0
    if text is not None and sections != REPO_AGENTS_EXPECTED_H2:
        errors.append(f"AGENTS.md : {sections} section(s) '##' détectée(s), {REPO_AGENTS_EXPECTED_H2} attendues.")
    return {"ok": len(errors) == err_before, "bytes": size, "sections": sections}


def _audit_rules_d4(
    repo_name: str, repo_dir: Path, errors: list[str], warnings: list[str], infos: list[str],
) -> dict[str, Any]:
    """Verify plugin/rules/AGENTS.md D4 budgets and zero YAML frontmatter."""
    rules_path = repo_dir / "plugin" / "rules" / "AGENTS.md"
    if not rules_path.is_file():
        if repo_name in RULES_EXEMPT_REPOS:
            infos.append(f"plugin/rules/AGENTS.md absent (exception documentée SRP {repo_name}).")
            return {"ok": True, "exempt": True, "bytes": None, "severity": "exempt"}
        errors.append("plugin/rules/AGENTS.md introuvable.")
        return {"ok": False, "exempt": False, "bytes": None, "severity": "error"}

    err_before, warn_before = len(errors), len(warnings)
    text, size = read_utf8_text(rules_path, "plugin/rules/AGENTS.md", errors)
    if size > RULES_ERROR_BYTES:
        errors.append(f"plugin/rules/AGENTS.md : dépasse {RULES_ERROR_BYTES} octets ({size} o).")
    elif size > RULES_WARN_BYTES:
        warnings.append(
            f"plugin/rules/AGENTS.md : dépasse la cible éditoriale de {RULES_WARN_BYTES} octets ({size} o <= {RULES_ERROR_BYTES} o)."
        )
    if text is not None and text.lstrip().startswith("---"):
        errors.append("plugin/rules/AGENTS.md : frontmatter YAML interdit.")
    severity = "error" if len(errors) > err_before else ("warn" if len(warnings) > warn_before else "ok")
    return {"ok": severity == "ok", "exempt": False, "bytes": size, "severity": severity}


def _audit_manifest_and_changelog(repo_dir: Path, errors: list[str]) -> tuple[dict[str, Any], Optional[dict[str, Any]]]:
    """Verify plugin.json (9 fields, suggestedPrompts <= 100 c, /cmd — summary) and CHANGELOG sync."""
    manifest_path, changelog_path = repo_dir / "plugin" / "plugin.json", repo_dir / "CHANGELOG.md"
    err_before = len(errors)
    plugin_version: Optional[str] = None
    changelog_version: Optional[str] = None
    prompts_ok = True
    manifest: Optional[dict[str, Any]] = None

    if not manifest_path.is_file():
        errors.append("plugin/plugin.json introuvable.")
    else:
        manifest_text, _ = read_utf8_text(manifest_path, "plugin/plugin.json", errors)
        if manifest_text is not None:
            try:
                parsed = json.loads(manifest_text)
            except ValueError as exc:
                errors.append(f"plugin/plugin.json : JSON invalide ({exc}).")
                parsed = None
            if isinstance(parsed, dict):
                manifest = parsed
                if (unknown := sorted(set(manifest) - OFFICIAL_PLUGIN_FIELDS)):
                    errors.append(f"plugin/plugin.json : champs non officiels détectés : {unknown}.")
                if (missing := sorted(REQUIRED_PLUGIN_FIELDS - set(manifest))):
                    errors.append(f"plugin/plugin.json : champs officiels requis manquants : {missing}.")
                desc = manifest.get("description")
                if not isinstance(desc, str) or not desc.strip() or len(desc) > 160:
                    errors.append(f"plugin/plugin.json : 'description' vide ou > 160 caractères ({len(desc) if isinstance(desc, str) else 0}).")
                raw_ver = manifest.get("version")
                if not isinstance(raw_ver, str) or not SEMVER_RE.match(raw_ver.strip()):
                    errors.append(f"plugin/plugin.json : 'version' SemVer invalide ({raw_ver!r}).")
                else:
                    plugin_version = raw_ver.strip()
                prompts = manifest.get("suggestedPrompts")
                if not isinstance(prompts, list) or len(prompts) != 3 or not all(isinstance(p, str) and p.strip() for p in prompts):
                    prompts_ok = False
                    errors.append("plugin/plugin.json : exactement 3 'suggestedPrompts' non vides sont requis.")
                else:
                    for idx, prompt in enumerate(prompts):
                        if len(prompt) > SUGGESTED_PROMPT_MAX_CHARS:
                            prompts_ok = False
                            errors.append(f"plugin/plugin.json : suggestedPrompts[{idx}] > {SUGGESTED_PROMPT_MAX_CHARS} car. ({len(prompt)}).")
                        stripped = prompt.lstrip()
                        if stripped.startswith("/"):
                            sep = " — " if " — " in stripped else (" - " if " - " in stripped else None)
                            if sep is None:
                                prompts_ok = False
                                errors.append(f"plugin/plugin.json : suggestedPrompts[{idx}] débutant par '/' doit suivre '/cmd — résumé'.")
                            else:
                                cmd_part, sum_part = stripped.split(sep, 1)
                                if len(cmd_part.strip()) <= 1 or not sum_part.strip():
                                    prompts_ok = False
                                    errors.append(f"plugin/plugin.json : suggestedPrompts[{idx}] commande ou résumé vide.")
            elif parsed is not None:
                errors.append("plugin/plugin.json doit contenir un objet JSON.")

    if not changelog_path.is_file():
        errors.append("CHANGELOG.md introuvable.")
    else:
        cl_text, _ = read_utf8_text(changelog_path, "CHANGELOG.md", errors)
        if cl_text is not None:
            changelog_version = extract_latest_changelog_version(cl_text)
            if changelog_version is None:
                errors.append("CHANGELOG.md : aucune release '## [X.Y.Z]' détectée.")
            elif plugin_version is not None and plugin_version != changelog_version:
                errors.append(f"Désynchronisation SemVer : plugin.json={plugin_version!r} != CHANGELOG.md={changelog_version!r}.")

    return {
        "ok": len(errors) == err_before, "plugin_version": plugin_version,
        "changelog_version": changelog_version, "prompts_ok": prompts_ok,
    }, manifest


def _is_mcp_ui_bundle(py_file: Path, plugin_dir: Path) -> bool:
    try:
        rel = py_file.relative_to(plugin_dir)
    except ValueError:
        return False
    return len(rel.parts) == 3 and rel.parts[0] == "mcp" and rel.parts[1] == "ui"


def _audit_python_monoliths(repo_dir: Path, errors: list[str], warnings: list[str], infos: list[str]) -> dict[str, Any]:
    """Detect oversized Python modules under plugin/**/*.py with exemption for plugin/mcp/ui/*.py."""
    plugin_dir = repo_dir / "plugin"
    warn_files: list[dict[str, Any]] = []
    error_files: list[dict[str, Any]] = []
    exempt_files: list[dict[str, Any]] = []
    if not plugin_dir.is_dir():
        return {"ok": True, "warn_files": [], "error_files": [], "exempt_files": []}

    for py_file in sorted(plugin_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        try:
            content = py_file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            errors.append(f"{py_file.relative_to(repo_dir).as_posix()} illisible : {exc}")
            continue
        lines, rel_posix = len(content.splitlines()), py_file.relative_to(repo_dir).as_posix()
        if _is_mcp_ui_bundle(py_file, plugin_dir):
            if lines > PY_WARN_LINES:
                exempt_files.append({"path": rel_posix, "lines": lines})
                infos.append(f"{rel_posix} ({lines} L) exempté (bundle JS/CSS embarqué sous plugin/mcp/ui/).")
            continue
        entry = {"path": rel_posix, "lines": lines}
        if lines > PY_ERROR_LINES:
            error_files.append(entry)
            errors.append(f"{rel_posix} : dette monolithique critique ({lines} L > {PY_ERROR_LINES} L).")
        elif lines > PY_WARN_LINES:
            warn_files.append(entry)
            warnings.append(f"{rel_posix} : alerte dette monolithique ({lines} L > {PY_WARN_LINES} L).")

    return {"ok": not error_files, "warn_files": warn_files, "error_files": error_files, "exempt_files": exempt_files}


def audit_repo(
    repo_name: str,
    repo_dir: Path,
    *,
    check_installed: bool = False,
    plugins_dir: Optional[Path] = None,
    repos_root: Optional[Path] = None,
) -> dict[str, Any]:
    """Run all read-only compliance checks on a single Gravity repository."""
    errors: list[str] = []
    warnings: list[str] = []
    infos: list[str] = []

    if not repo_dir.is_dir():
        errors.append(f"Dépôt introuvable : {repo_dir}")
        return {
            "repo": repo_name, "path": str(repo_dir), "exists": False, "status": "FAIL",
            "errors": errors, "warnings": warnings, "infos": infos, "checks": {},
        }

    resolved_root = repos_root if repos_root is not None else repo_dir.parent
    install_res = _audit_install_cli(repo_dir, errors)
    validate_res = _audit_validate_contract(repo_dir, errors)
    agents_res = _audit_root_agents(repo_dir, errors)
    rules_res = _audit_rules_d4(repo_name, repo_dir, errors, warnings, infos)
    manifest_res, manifest_obj = _audit_manifest_and_changelog(repo_dir, errors)
    monolith_res = _audit_python_monoliths(repo_dir, errors, warnings, infos)
    module_res = audit_module_contract(repo_dir, manifest_obj, errors)
    links_res = audit_markdown_links(repo_dir, errors)
    encoding_res = audit_encoding_hygiene(repo_dir, errors)
    paths_res = audit_personal_paths(repo_dir, errors)
    cmds_res = audit_commands_doc(repo_dir, module_res, errors)
    shared_res = check_shared_sync(resolved_root, repo_name, repo_dir, errors)
    legacy_res = audit_clean_legacy_refs(repo_dir, errors)

    checks: dict[str, Any] = {
        "install_cli": install_res, "validate_contract": validate_res, "agents_root": agents_res,
        "rules_d4": rules_res, "manifest_changelog": manifest_res, "monoliths": monolith_res,
        "module_contract": module_res, "markdown_links": links_res, "encoding_hygiene": encoding_res,
        "personal_paths": paths_res, "commands_doc": cmds_res, "shared_sync": shared_res,
        "legacy_refs": legacy_res,
    }
    if check_installed:
        pname = (manifest_obj.get("name") if isinstance(manifest_obj, dict) else None) or module_res.get("plugin_name") or repo_name
        checks["installed_sync"] = audit_installed_sync(repo_dir, str(pname), (plugins_dir or DEFAULT_PLUGINS_DIR).expanduser().resolve(), errors)

    status = "FAIL" if errors else ("WARN" if warnings else "PASS")
    return {
        "repo": repo_name, "path": str(repo_dir), "exists": True, "status": status,
        "errors": errors, "warnings": warnings, "infos": infos, "checks": checks,
    }


def _tail_lines(text: str, max_lines: int = 12) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-max_lines:])


def _failed_check_result(
    error: str, *, cmd: Optional[list[str]] = None, returncode: int = 1, duration_s: float = 0.0,
) -> dict[str, Any]:
    return {
        "cmd": list(cmd or []), "returncode": returncode, "ok": False,
        "duration_s": round(duration_s, 3), "stdout_tail": "", "stderr_tail": error, "error": error,
    }


def _run_verify_cmd(cmd: list[str], cwd: Path, timeout_s: float) -> dict[str, Any]:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd), env=env, shell=False, text=True,
            encoding="utf-8", errors="replace", capture_output=True, timeout=timeout_s, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        res = _failed_check_result(f"Timeout après {timeout_s:.0f}s : {' '.join(cmd)}", cmd=cmd, returncode=124, duration_s=time.monotonic() - started)
        if exc.stdout:
            res["stdout_tail"] = _tail_lines(exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else str(exc.stdout))
        if exc.stderr:
            res["stderr_tail"] = _tail_lines(exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else str(exc.stderr))
        return res
    except OSError as exc:
        return _failed_check_result(f"Erreur exécution ({exc}) : {' '.join(cmd)}", cmd=cmd, returncode=127, duration_s=time.monotonic() - started)

    elapsed, ok = round(time.monotonic() - started, 3), proc.returncode == 0
    result: dict[str, Any] = {
        "cmd": cmd, "returncode": proc.returncode, "ok": ok, "duration_s": elapsed,
        "stdout_tail": _tail_lines(proc.stdout), "stderr_tail": _tail_lines(proc.stderr),
    }
    if not ok:
        detail = result["stderr_tail"] or result["stdout_tail"] or f"exit {proc.returncode}"
        result["error"] = f"Échec commande (rc={proc.returncode}) : {detail.splitlines()[-1]}"
    return result


def _within_real_home(path: Path) -> bool:
    if _pwd is not None and hasattr(os, "getuid"):
        try:
            real_home = Path(_pwd.getpwuid(os.getuid()).pw_dir).resolve()
            return path.resolve().is_relative_to(real_home)
        except (KeyError, OSError, ValueError):
            pass
    try:
        return path.resolve().is_relative_to(Path.home().resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def _run_agy_verify(plugin_dir: Path, repo_dir: Path, resolved_agy: str, timeout_s: float) -> dict[str, Any]:
    is_snap = "/snap/" in resolved_agy or "/snap/" in os.path.realpath(resolved_agy)
    resolved_plugin = plugin_dir.resolve()
    has_hidden = any(part.startswith(".") for part in resolved_plugin.parts if part not in ("/", ""))
    tmp_base = os.path.abspath(tempfile.gettempdir())
    in_posix_tmp = os.name != "nt" and resolved_plugin.parts[:2] == ("/", "tmp")
    in_tmp = in_posix_tmp or str(resolved_plugin) == tmp_base or str(resolved_plugin).startswith(tmp_base.rstrip(os.sep) + os.sep)
    if not (has_hidden or in_tmp or (is_snap and not _within_real_home(resolved_plugin))):
        return _run_verify_cmd([resolved_agy, "plugin", "validate", "./plugin", "--strict"], repo_dir, timeout_s)
    started = time.monotonic()
    res = run_agy_plugin_validate(plugin_dir, strict=True, agy_bin=resolved_agy, timeout_s=timeout_s)
    out = {
        "cmd": [resolved_agy, "plugin", "validate", "./plugin", "--strict"],
        "returncode": int(res.get("rc", 1)), "ok": bool(res.get("ok")),
        "duration_s": round(time.monotonic() - started, 3), "staged": bool(res.get("staged")),
        "stdout_tail": _tail_lines(str(res.get("stdout") or "")), "stderr_tail": _tail_lines(str(res.get("stderr") or "")),
    }
    if not out["ok"]:
        detail = out["stderr_tail"] or out["stdout_tail"] or f"exit {out['returncode']}"
        out["error"] = f"Échec commande (rc={out['returncode']}) : {detail.splitlines()[-1]}"
    return out


def verify_repo_checks(
    repo_name: str, repo_dir: Path, *, agy_bin: Optional[str] = None, timeout_s: float = VERIFY_CMD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run validate.py --strict, agy plugin validate ./plugin --strict, and unittest discover for one repo."""
    started = time.monotonic()
    if not repo_dir.is_dir():
        msg = f"Dépôt introuvable : {repo_dir}"
        return {
            "repo": repo_name, "path": str(repo_dir), "exists": False, "ok": False, "status": "FAIL",
            "duration_s": 0.0, "errors": [msg],
            "checks": {k: _failed_check_result(msg) for k in ("validate", "agy", "unittest")},
        }

    checks: dict[str, dict[str, Any]] = {}
    val_script, plugin_dir, tests_dir = repo_dir / "plugin" / "scripts" / "validate.py", repo_dir / "plugin", repo_dir / "tests"
    checks["validate"] = (
        _run_verify_cmd([sys.executable, "-B", str(val_script), "--strict"], repo_dir, timeout_s)
        if val_script.is_file() else _failed_check_result("plugin/scripts/validate.py introuvable.")
    )
    resolved_agy = agy_bin if agy_bin is not None else shutil.which("agy")
    if not plugin_dir.is_dir():
        checks["agy"] = _failed_check_result("Dossier plugin/ introuvable.")
    elif not resolved_agy:
        checks["agy"] = _failed_check_result("Exécutable 'agy' introuvable dans PATH (fail-closed).", returncode=127)
    else:
        checks["agy"] = _run_agy_verify(plugin_dir, repo_dir, resolved_agy, timeout_s)
    checks["unittest"] = (
        _run_verify_cmd([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"], repo_dir, timeout_s)
        if tests_dir.is_dir() else _failed_check_result("Dossier tests/ introuvable.")
    )

    errors = [f"{cname}: {res.get('error') or 'failed'}" for cname, res in checks.items() if not res.get("ok")]
    repo_ok = not errors and all(bool(c.get("ok")) for c in checks.values())
    return {
        "repo": repo_name, "path": str(repo_dir), "exists": True, "ok": repo_ok,
        "status": "PASS" if repo_ok else "FAIL", "duration_s": round(time.monotonic() - started, 3),
        "errors": errors, "checks": checks,
    }


def verify_ecosystem_parallel(
    repos_root: Path,
    repos: Sequence[str],
    *,
    strict: bool = False,
    max_workers: int = VERIFY_PARALLEL_MAX_WORKERS,
    agy_bin: Optional[str] = None,
    timeout_s: float = VERIFY_CMD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run all 3 verification commands across target repositories in parallel (fail-closed)."""
    started, repo_list = time.monotonic(), list(repos)
    if not repo_list:
        return {
            "ok": False, "mode": "verify-parallel", "strict": strict, "repos_root": str(repos_root),
            "max_workers": max_workers, "duration_s": 0.0, "repos": [],
            "errors": ["Aucun dépôt cible fourni (fail-closed)."],
            "summary": {"repo_count": 0, "pass_count": 0, "fail_count": 0, "total_errors": 1, "checks_total": 0, "checks_passed": 0, "checks_failed": 0},
        }

    ordered_results: list[Optional[dict[str, Any]]] = [None] * len(repo_list)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(verify_repo_checks, name, repos_root / name, agy_bin=agy_bin, timeout_s=timeout_s): idx
            for idx, name in enumerate(repo_list)
        }
        for future in as_completed(future_map):
            idx = future_map[future]
            rname = repo_list[idx]
            try:
                ordered_results[idx] = future.result()
            except Exception as exc:
                msg = f"Exception interne worker ({exc})"
                ordered_results[idx] = {
                    "repo": rname, "path": str(repos_root / rname), "exists": (repos_root / rname).is_dir(),
                    "ok": False, "status": "FAIL", "duration_s": 0.0, "errors": [msg],
                    "checks": {k: _failed_check_result(msg) for k in ("validate", "agy", "unittest")},
                }

    repo_results = [r for r in ordered_results if r is not None]
    pass_count = sum(1 for r in repo_results if r.get("ok"))
    fail_count = len(repo_results) - pass_count
    total_errors = sum(len(r.get("errors") or []) for r in repo_results)
    checks_total = sum(len(r.get("checks") or {}) for r in repo_results)
    checks_passed = sum(1 for r in repo_results for c in (r.get("checks") or {}).values() if c.get("ok"))
    return {
        "ok": len(repo_results) == len(repo_list) and fail_count == 0 and total_errors == 0,
        "mode": "verify-parallel", "strict": strict, "repos_root": str(repos_root),
        "max_workers": max_workers, "duration_s": round(time.monotonic() - started, 3), "repos": repo_results,
        "summary": {
            "repo_count": len(repo_results), "pass_count": pass_count, "fail_count": fail_count,
            "total_errors": total_errors, "checks_total": checks_total,
            "checks_passed": checks_passed, "checks_failed": checks_total - checks_passed,
        },
    }


def audit_ecosystem(
    repos_root: Path,
    repos: Sequence[str],
    *,
    strict: bool = False,
    check_installed: bool = False,
    plugins_dir: Optional[Path] = None,
    verify_parallel: bool = False,
) -> dict[str, Any]:
    """Audit or parallel-verify all requested Gravity repositories under repos_root."""
    repo_reports = [
        audit_repo(name, repos_root / name, check_installed=check_installed, plugins_dir=plugins_dir, repos_root=repos_root)
        for name in repos
    ]
    cross_repo = audit_cross_repo(repo_reports, repos_root, required_repos=DEFAULT_REPOS)
    static_errors = sum(len(r["errors"]) for r in repo_reports) + len(cross_repo["errors"])
    static_warnings = sum(len(r["warnings"]) for r in repo_reports) + len(cross_repo["warnings"])

    if not verify_parallel:
        return {
            "ok": static_errors == 0 and (not strict or static_warnings == 0),
            "strict": strict, "repos_root": str(repos_root), "repos": repo_reports, "cross_repo": cross_repo,
            "summary": {
                "repo_count": len(repo_reports),
                "pass_count": sum(1 for r in repo_reports if r["status"] == "PASS"),
                "warn_count": sum(1 for r in repo_reports if r["status"] == "WARN"),
                "fail_count": sum(1 for r in repo_reports if r["status"] == "FAIL"),
                "total_errors": static_errors, "total_warnings": static_warnings,
                "cross_repo_errors": len(cross_repo["errors"]), "cross_repo_warnings": len(cross_repo["warnings"]),
                "rules_total_bytes": cross_repo["rules_total_bytes"],
            },
        }

    par_report = verify_ecosystem_parallel(repos_root, repos, strict=strict)
    static_by_repo = {r["repo"]: r for r in repo_reports}
    for item in par_report["repos"]:
        if (srep := static_by_repo.get(str(item.get("repo") or ""))) is not None:
            item["static_checks"] = srep["checks"]
            item["warnings"] = list(srep["warnings"])
            item["errors"] = [*(item.get("errors") or []), *srep["errors"]]
            par_ok = bool(item.get("ok"))
            item["ok"] = par_ok and not item["errors"] and (not strict or not item["warnings"])
            item["status"] = "FAIL" if (item["errors"] or not par_ok) else ("WARN" if item["warnings"] else "PASS")

    pass_count = sum(1 for r in par_report["repos"] if r.get("ok"))
    total_errors = sum(len(r.get("errors") or []) for r in par_report["repos"]) + len(cross_repo["errors"])
    par_ok = bool(par_report.get("ok")) and total_errors == 0 and (not strict or static_warnings == 0)
    par_report.update({"ok": par_ok, "check_installed": check_installed, "cross_repo": cross_repo})
    par_report["summary"].update({
        "pass_count": pass_count, "fail_count": len(par_report["repos"]) - pass_count,
        "total_errors": total_errors, "total_warnings": static_warnings,
        "cross_repo_errors": len(cross_repo["errors"]), "cross_repo_warnings": len(cross_repo["warnings"]),
        "rules_total_bytes": cross_repo["rules_total_bytes"],
    })
    return par_report


def _fmt_table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)] if rows else [len(h) for h in headers]
    fmt = lambda vals: " | ".join(vals[i].ljust(widths[i]) for i in range(len(headers)))
    return [fmt(headers), "-+-".join("-" * w for w in widths), *(fmt(r) for r in rows)]


def _format_cell_integrity(checks: dict[str, Any]) -> str:
    keys = ("module_contract", "markdown_links", "encoding_hygiene", "personal_paths", "commands_doc", "shared_sync", "legacy_refs")
    if not any(k in checks for k in keys):
        return "-"
    fails = sum(1 for k in keys if checks.get(k) and not checks[k].get("ok"))
    inst = checks.get("installed_sync")
    if inst is not None:
        return f"ERR({fails + (0 if inst.get('ok') else 1)})" if (fails or not inst.get("ok")) else "OK+INST"
    return "OK" if fails == 0 else f"ERR({fails})"


def _format_repo_cells(checks: dict[str, Any]) -> tuple[str, ...]:
    ic, vc, ag = checks.get("install_cli") or {}, checks.get("validate_contract") or {}, checks.get("agents_root") or {}
    rl, mc, mn = checks.get("rules_d4") or {}, checks.get("manifest_changelog") or {}, checks.get("monoliths") or {}
    c_inst = f"{len(ic.get('present') or [])}/11" if ic else "-"
    c_val = "-" if not vc else ("OK" if vc.get("ok") else f"ERR({len(vc.get('missing') or [])})")
    c_ag = "MISSING" if ag.get("bytes") is None else f"{ag['bytes']}o({'OK' if ag.get('ok') else 'ERR'})"
    c_rl = "EXEMPT" if rl.get("exempt") else ("MISSING" if rl.get("bytes") is None else f"{rl['bytes']}o({rl.get('severity', 'ok').upper()})")
    pv, cv = mc.get("plugin_version") or "?", mc.get("changelog_version") or "?"
    c_mc = "-" if not mc else (f"{pv}=={cv}" if mc.get("ok") else (f"{pv}!={cv}" if pv != cv else f"{pv}(ERR)"))
    c_mn = "-" if not mn else " ".join([f"E:{len(mn.get('error_files') or [])}", f"W:{len(mn.get('warn_files') or [])}", *([f"Ex:{len(mn['exempt_files'])}"] if mn.get("exempt_files") else [])])
    return (c_inst, c_val, c_ag, c_rl, c_mc, c_mn, _format_cell_integrity(checks))


def _fmt_verify_cell(checks: dict[str, Any], key: str) -> str:
    res = checks.get(key)
    if not isinstance(res, dict):
        return "-"
    tag = "OK" if res.get("ok") else f"ERR({res.get('returncode', 1)})"
    return f"{tag} {float(res.get('duration_s') or 0.0):.1f}s"


def format_verify_parallel_report(report: dict[str, Any]) -> str:
    """Render a compact summary table and failure details for --verify-parallel output."""
    headers = ("Repo", "Status", "validate", "agy", "unittest", "Duration")
    rows = [
        (str(it.get("repo") or "?"), str(it.get("status") or "FAIL"), _fmt_verify_cell(it.get("checks") or {}, "validate"),
         _fmt_verify_cell(it.get("checks") or {}, "agy"), _fmt_verify_cell(it.get("checks") or {}, "unittest"), f"{float(it.get('duration_s') or 0.0):.2f}s")
        for it in report.get("repos") or []
    ]
    lines = [
        f"Gravity Ecosystem Parallel Verify (repos-root={report.get('repos_root')}, workers={report.get('max_workers', VERIFY_PARALLEL_MAX_WORKERS)}, strict={bool(report.get('strict'))})",
        *_fmt_table(headers, rows),
    ]
    for item in report.get("repos") or []:
        errs, warns = item.get("errors") or [], item.get("warnings") or []
        if not errs and not warns:
            continue
        lines.extend(["", f"[{item.get('repo')}] ({item.get('status')})", *(f"  [ERROR] {e}" for e in errs), *(f"  [WARN]  {w}" for w in warns)])
        for cname in ("validate", "agy", "unittest"):
            cres = (item.get("checks") or {}).get(cname) or {}
            if not cres.get("ok") and (tail := cres.get("stderr_tail") or cres.get("stdout_tail") or ""):
                lines.extend([f"  [{cname} tail]", *(f"    {ln}" for ln in tail.splitlines())])
    cross = report.get("cross_repo") or {}
    if cross.get("errors") or cross.get("warnings"):
        lines.extend(["", f"[cross-repo] (rules_total={cross.get('rules_total_bytes', 0)} o)", *(f"  [ERROR] {e}" for e in cross.get("errors") or []), *(f"  [WARN]  {w}" for w in cross.get("warnings") or [])])
    s = report.get("summary") or {}
    lines.extend(["", f"[{'PASS' if report.get('ok') else 'FAIL'}] {s.get('pass_count', 0)}/{s.get('repo_count', 0)} dépôts validés en parallèle ({s.get('checks_passed', 0)}/{s.get('checks_total', 0)} vérifs OK, erreurs={s.get('total_errors', 0)}, durée={float(report.get('duration_s') or 0.0):.2f}s)."])
    return "\n".join(lines)


def format_console_report(report: dict[str, Any], *, strict: bool = False) -> str:
    """Render a compact summary table plus detailed findings for console output."""
    if report.get("mode") == "verify-parallel":
        return format_verify_parallel_report(report)
    headers = ("Repo", "Status", "install", "validate", "AGENTS", "rules D4", "SemVer/UX", "Monoliths", "INT")
    rows = [(it["repo"], it["status"], *_format_repo_cells(it.get("checks") or {})) for it in report["repos"]]
    lines = [f"Gravity Ecosystem Drift Audit (repos-root={report['repos_root']}, strict={strict})", *_fmt_table(headers, rows)]
    for it in report["repos"]:
        if it["errors"] or it["warnings"] or it["infos"]:
            lines.extend(["", f"[{it['repo']}] ({it['status']})", *(f"  [ERROR] {e}" for e in it["errors"]), *(f"  [WARN]  {w}" for w in it["warnings"]), *(f"  [INFO]  {i}" for i in it["infos"])])
    cross = report.get("cross_repo") or {}
    if cross.get("errors") or cross.get("warnings"):
        lines.extend(["", f"[cross-repo] (rules_total={cross.get('rules_total_bytes', 0)} o)", *(f"  [ERROR] {e}" for e in cross.get("errors") or []), *(f"  [WARN]  {w}" for w in cross.get("warnings") or [])])
    s = report["summary"]
    lines.extend(["", f"[{'PASS' if report['ok'] else 'FAIL'}] {s['repo_count']} dépôts audités (PASS={s['pass_count']}, WARN={s['warn_count']}, FAIL={s['fail_count']}; erreurs={s['total_errors']}, avertissements={s['total_warnings']}; rules_cumul={s.get('rules_total_bytes', 0)} o)."])
    return "\n".join(lines)


def _parse_repos_csv(raw_csv: str) -> list[str]:
    repos = [tok.strip() for tok in raw_csv.split(",") if tok.strip()]
    if not repos:
        raise ValueError("--repos requiert au moins un nom de dépôt.")
    return list(dict.fromkeys(repos))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Auditeur lecture seule de dérive multi-dépôts Gravity (100% stdlib).")
    parser.add_argument("--repos-root", type=Path, default=DEFAULT_REPOS_ROOT, help="Dossier parent contenant les dépôts Gravity.")
    parser.add_argument("--repos", default=",".join(DEFAULT_REPOS), help="Liste CSV des dépôts à auditer.")
    parser.add_argument("--check-installed", action="store_true", help="Compare plugin/ aux copies installées (INT-05).")
    parser.add_argument("--plugins-dir", type=Path, default=DEFAULT_PLUGINS_DIR, help="Dossier des plugins installés (défaut: ~/.gemini/config/plugins).")
    parser.add_argument("--json", action="store_true", help="Émet le rapport complet en JSON (CI-ready).")
    parser.add_argument("--strict", action="store_true", help="Échoue (exit 1) également en présence d'avertissements.")
    parser.add_argument("--verify-parallel", action="store_true", help=f"Exécute en parallèle (max_workers={VERIFY_PARALLEL_MAX_WORKERS}) validate.py --strict, agy plugin validate ./plugin --strict et unittest discover.")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_stdio()
    args = build_parser().parse_args(argv)
    try:
        repos = _parse_repos_csv(args.repos)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2) if args.json else f"[ERROR] {exc}", file=sys.stdout if args.json else sys.stderr)
        return 2

    report = audit_ecosystem(
        args.repos_root.expanduser().resolve(), repos, strict=args.strict,
        check_installed=args.check_installed,
        plugins_dir=args.plugins_dir.expanduser().resolve() if args.plugins_dir else None,
        verify_parallel=args.verify_parallel,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else format_console_report(report, strict=args.strict))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
