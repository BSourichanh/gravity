#!/usr/bin/env python3
"""Stdio JSON-RPC 2.0 MCP App server for Gravity Core (100% stdlib Python 3.10+)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import urlparse

MCP_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = MCP_DIR.parent
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from _shared.path_safety import ensure_no_symlink_or_junction_under, is_symlink_or_junction, is_within_root  # noqa: E402
from _shared.transcript_reader import strip_file_uri  # noqa: E402
from core.registry import resolve_gravity_home, resolve_module_home  # noqa: E402
from dashboard import api  # noqa: E402
from mcp.tools_schema import build_tool_definitions  # noqa: E402
from mcp.widget_html import render_dashboard_html  # noqa: E402

SERVER_NAME = "gravity"
APP_URI = "ui://gravity/dashboard.html"
APP_MIME = "text/html;profile=mcp-app"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
MAX_TRAJECTORY_BYTES = 450_000
MAX_MARKDOWN_BYTES = 128 * 1024
_ATELIER_ALLOWED_SUBDIRS: tuple[str, ...] = ("specs", "tasks", "tracking", "audits")
_WIN_ABS_PATH_RE = re.compile(r"^[A-Za-z]:[/\\]")
_MD_H1_RE = re.compile(r"^\s*#\s+(.+?)\s*$", re.MULTILINE)
VALID_VIEWS = ("live", "metrics", "architect", "overview", "workflow")
VALID_METRICS_SUBS = ("overview", "sessions", "audits")

_BUDGET_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("live", ("recent_events", "agents", "sessions")),
    ("metrics", ("records", "audits", "pending_sessions", "ignored_sessions")),
    ("workflow", ("events",)),
    ("architect", ("audits", "tasks", "specs", "projects", "handoffs")),
)
_ROOT_BUDGET_KEYS: tuple[str, ...] = (
    "recent_events", "agents", "sessions", "records", "audits",
    "pending_sessions", "ignored_sessions", "events", "tasks", "specs", "projects", "handoffs",
)
_DETAIL_BUDGET_KEYS: tuple[str, ...] = ("events", "agents", "timeline", "steps", "records", "trajectory")
_PROTECTED_BUDGET_KEYS: frozenset[str] = frozenset({"phases", "cycle_phases", "warnings", "ateliers"})
_CTX_PATH_KEYS = (
    "gravity_home",
    "home_dir",
    "brain_dir",
    "workflow_home",
    "metrics_home",
    "architect_home",
    "architect_workspace",
)
_HOST_CLIENT_STATE: dict[str, Any] = {"initialized": False, "ui_supported": None, "client_desc": ""}


def _reset_host_client_state() -> None:
    """Reset cached MCP host capabilities for isolated unit tests."""
    _HOST_CLIENT_STATE["initialized"] = False
    _HOST_CLIENT_STATE["ui_supported"] = None
    _HOST_CLIENT_STATE["client_desc"] = ""


def _inspect_client_ui_support(params: Mapping[str, Any]) -> tuple[Optional[bool], str]:
    """Determine whether the initialized MCP client supports MCP Apps UI."""
    client_info = params.get("clientInfo")
    c_name = str(client_info.get("name") or "").strip() if isinstance(client_info, Mapping) and isinstance(client_info.get("name"), str) else ""
    c_ver = str(client_info.get("version") or "").strip() if isinstance(client_info, Mapping) and isinstance(client_info.get("version"), str) else ""
    client_desc = f"{c_name} {c_ver}".strip() if (c_name or c_ver) else "client inconnu"

    capabilities = params.get("capabilities")
    if isinstance(capabilities, Mapping):
        ext = capabilities.get("extensions")
        exp = capabilities.get("experimental")
        ui_candidates = (
            ext.get("io.modelcontextprotocol/ui") if isinstance(ext, Mapping) else None,
            exp.get("io.modelcontextprotocol/ui") if isinstance(exp, Mapping) else None,
            ext.get("com.google.antigravity/ui") if isinstance(ext, Mapping) else None,
            exp.get("com.google.antigravity/ui") if isinstance(exp, Mapping) else None,
            capabilities.get("ui"),
        )
        if any(bool(candidate) for candidate in ui_candidates):
            return True, client_desc

    if not isinstance(capabilities, Mapping) or (len(capabilities) == 0 and not c_name):
        return None, client_desc
    return False, client_desc


def _read_plugin_version() -> str:
    try:
        raw = (PLUGIN_ROOT / "plugin.json").read_bytes()
        data = json.loads((raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw).decode("utf-8"))
        if isinstance(data, dict) and isinstance(data.get("version"), str) and data["version"].strip():
            return data["version"].strip()
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    return "0.4.0"


SERVER_VERSION = _read_plugin_version()


def _normalize_ctx(ctx: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    if not ctx:
        return {}
    out: dict[str, Any] = {k: Path(ctx[k]) for k in _CTX_PATH_KEYS if ctx.get(k) is not None}
    for seq_key in ("plugin_roots", "audits_dirs"):
        if ctx.get(seq_key) is not None:
            out[seq_key] = [Path(p) for p in ctx[seq_key]]
    return out


def _tool_ok(text: str, structured: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "structuredContent": structured, "isError": False}


def _tool_err(message: str, *, structured: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"content": [{"type": "text", "text": message}], "isError": True}
    if structured is not None:
        payload["structuredContent"] = structured
    return payload


def _encoded_bytes(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _shrink_dict_budget(
    target: dict[str, Any],
    priority_keys: Sequence[str],
    result: dict[str, Any],
    *,
    flag_target: dict[str, Any],
    keep_tail: bool = False,
    include_extra_lists: bool = False,
    allow_str_shrink: bool = False,
) -> None:
    keys = list(priority_keys)
    if include_extra_lists:
        keys.extend(k for k, v in target.items() if isinstance(v, list) and k not in keys and k not in _PROTECTED_BUDGET_KEYS)
    for list_key in keys:
        items = target.get(list_key)
        while _encoded_bytes(result) > MAX_TRAJECTORY_BYTES and isinstance(items, list) and items:
            if keep_tail:
                items = items[len(items) // 2 + 1 :] if len(items) > 1 else []
            else:
                flag_target["truncated"] = True
                items = items[: max(0, len(items) // 2)]
            target[list_key] = items
    if allow_str_shrink:
        for str_key in ("content", "raw_markdown", "raw", "trajectory"):
            val = target.get(str_key)
            while _encoded_bytes(result) > MAX_TRAJECTORY_BYTES and isinstance(val, str) and val:
                flag_target["truncated"] = True
                val = val[: max(0, len(val) // 2)]
                target[str_key] = val


def _enforce_trajectory_budget(result: dict[str, Any], initial_view: str) -> dict[str, Any]:
    if _encoded_bytes(result) <= MAX_TRAJECTORY_BYTES:
        return result
    sc = result.get("structuredContent")
    if not isinstance(sc, dict):
        return result

    for sec_key, list_keys in _BUDGET_SECTIONS:
        sec = sc.get(sec_key)
        if isinstance(sec, dict):
            _shrink_dict_budget(sec, list_keys, result, flag_target=sec, keep_tail=(sec_key == "workflow"))

    _shrink_dict_budget(sc, _ROOT_BUDGET_KEYS, result, flag_target=sc, include_extra_lists=True, allow_str_shrink=True)
    detail = sc.get("detail")
    if isinstance(detail, dict) and _encoded_bytes(result) > MAX_TRAJECTORY_BYTES:
        _shrink_dict_budget(detail, _DETAIL_BUDGET_KEYS, result, flag_target=sc, include_extra_lists=True, allow_str_shrink=True)

    for section in ("workflow", "metrics", "architect", "live"):
        if _encoded_bytes(result) > MAX_TRAJECTORY_BYTES and initial_view != section:
            sc.pop(section, None)
    return result


def _tool_definitions() -> list[dict[str, Any]]:
    return build_tool_definitions(VALID_VIEWS, APP_URI, VALID_METRICS_SUBS)


def _handle_open_gravity_dashboard(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    raw_view = str(args.get("view") or "live").strip().lower()
    initial_view = "live" if raw_view == "workflow" else (raw_view if raw_view in VALID_VIEWS else "live")
    initial_project = str(args.get("project") or "").strip()
    initial_workspace = str(args.get("workspace") or "").strip()
    initial_repo = str(args.get("repo") or "").strip()
    initial_ws = str(args.get("ws") or "").strip()
    initial_atelier = str(args.get("atelier") or "").strip()
    initial_target = str(args.get("target") or "").strip()
    raw_sub = str(args.get("metrics_sub") or "").strip().lower()
    initial_metrics_sub = raw_sub if raw_sub in VALID_METRICS_SUBS else ""
    initial_module_id = str(args.get("module_id") or "").strip()

    overview = api.get_overview(
        gravity_home=ctx.get("gravity_home"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
    )
    tab_ids = {str(t.get("id") or "") for t in (overview.get("tabs") or []) if isinstance(t, dict)}

    jobs: dict[str, Any] = {}
    if initial_view == "live" or "live" in tab_ids:
        jobs["live"] = lambda: api.get_live_session_state(
            session_id=initial_target if initial_view == "live" else "",
            full_conversation=True,
            ws=initial_ws,
            gravity_home=ctx.get("gravity_home"),
            brain_dir=ctx.get("brain_dir"),
            metrics_home=ctx.get("metrics_home"),
            workflow_home=ctx.get("workflow_home"),
            home_dir=ctx.get("home_dir"),
            plugin_roots=ctx.get("plugin_roots"),
        )
    if initial_view == "metrics" or initial_project or initial_workspace or initial_repo or initial_metrics_sub or "metrics" in tab_ids:
        jobs["metrics"] = lambda: api.get_metrics_state(
            project=initial_project,
            workspace=initial_workspace,
            repo=initial_repo,
            gravity_home=ctx.get("gravity_home"),
            brain_dir=ctx.get("brain_dir"),
            metrics_home=ctx.get("metrics_home"),
            audits_dirs=ctx.get("audits_dirs"),
            plugin_roots=ctx.get("plugin_roots"),
            home_dir=ctx.get("home_dir"),
        )
    if initial_view == "architect" or initial_atelier or "architect" in tab_ids:
        jobs["architect"] = lambda: api.get_architect_state(
            atelier=initial_atelier,
            ws=initial_ws,
            gravity_home=ctx.get("gravity_home"),
            architect_home=ctx.get("architect_home"),
            architect_workspace=ctx.get("architect_workspace"),
            plugin_roots=ctx.get("plugin_roots"),
            home_dir=ctx.get("home_dir"),
        )
    if initial_module_id:
        jobs["module_info"] = lambda: api.get_module_info(
            initial_module_id,
            gravity_home=ctx.get("gravity_home"),
            plugin_roots=ctx.get("plugin_roots"),
            home_dir=ctx.get("home_dir"),
        )

    results: dict[str, Optional[dict[str, Any]]] = {}
    if len(jobs) == 1:
        k, fn = next(iter(jobs.items()))
        results[k] = fn()
    elif jobs:
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futs = {k: pool.submit(fn) for k, fn in jobs.items()}
            results = {k: fut.result() for k, fut in futs.items()}

    live = results.get("live")
    metrics = results.get("metrics")
    architect = results.get("architect")
    module_info = results.get("module_info")
    workflow = live.get("workflow") if isinstance(live, dict) and isinstance(live.get("workflow"), dict) else None

    summary = api.build_initial_summary(
        view=initial_view, project=initial_project, workspace=initial_workspace, repo=initial_repo,
        ws=initial_ws, atelier=initial_atelier,
        module_id=initial_module_id, session_id=initial_target if initial_view == "live" else "",
        overview=overview, live=live, workflow=None, metrics=metrics, architect=architect,
        module_info=module_info, gravity_home=ctx.get("gravity_home"), plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"), brain_dir=ctx.get("brain_dir"), workflow_home=ctx.get("workflow_home"),
        metrics_home=ctx.get("metrics_home"), audits_dirs=ctx.get("audits_dirs"),
        architect_home=ctx.get("architect_home"), architect_workspace=ctx.get("architect_workspace"),
    )

    if _HOST_CLIENT_STATE.get("initialized") and _HOST_CLIENT_STATE.get("ui_supported") is False:
        client_desc = str(_HOST_CLIENT_STATE.get("client_desc") or "client inconnu").strip() or "client inconnu"
        summary = (
            f"{summary}\n"
            f"[WARN UI] Client MCP sans support MCP Apps détecté ({client_desc}) : "
            "affichage texte uniquement ; Antigravity App v2.34.0+ requis pour l'interface graphique."
        )

    structured: dict[str, Any] = {
        "initial_view": initial_view,
        "initial_project": initial_project,
        "initial_workspace": initial_workspace,
        "initial_repo": initial_repo,
        "initial_ws": initial_ws,
        "initial_atelier": initial_atelier,
        "initial_target": initial_target,
        "initial_metrics_sub": initial_metrics_sub,
        "initial_module_id": initial_module_id,
        "overview": overview,
    }
    for key, val in (("live", live), ("workflow", workflow), ("metrics", metrics), ("architect", architect), ("module_info", module_info)):
        if val is not None:
            structured[key] = val

    return _enforce_trajectory_budget(_tool_ok(summary, structured), initial_view)


def _handle_get_overview(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    data = api.get_overview(
        since_signature=str(args.get("since_signature") or "").strip(),
        gravity_home=ctx.get("gravity_home"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
    )
    if data.get("unchanged"):
        return _tool_ok("Inchangé.", data)
    doctor = data.get("doctor") or {}
    return _tool_ok(f"Overview: {doctor.get('module_count', 0)} module(s), doctor={doctor.get('status', 'unknown')}.", data)


def _handle_get_workflow_state(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    data = api.get_workflow_state(
        ws=str(args.get("ws") or "").strip(),
        since_signature=str(args.get("since_signature") or "").strip(),
        gravity_home=ctx.get("gravity_home"),
        workflow_home=ctx.get("workflow_home"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
    )
    if data.get("unchanged"):
        return _tool_ok("Inchangé.", data)
    txt = f"Workflow: {data.get('stage', 'idle')} ({data.get('progress', '0/0')})." if data.get("available") else "Workflow: idle."
    return _tool_ok(txt, data)


def _handle_get_metrics_state(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    raw_limit = args.get("limit", 100)
    try:
        limit = int(raw_limit) if raw_limit is not None else 100
    except (TypeError, ValueError):
        limit = 100
    data = api.get_metrics_state(
        project=str(args.get("project") or "").strip(),
        limit=limit,
        q=str(args.get("q") or "").strip(),
        since_signature=str(args.get("since_signature") or "").strip(),
        workspace=str(args.get("workspace") or "").strip(),
        repo=str(args.get("repo") or "").strip(),
        include_pending=bool(args.get("include_pending", False)),
        gravity_home=ctx.get("gravity_home"),
        brain_dir=ctx.get("brain_dir"),
        metrics_home=ctx.get("metrics_home"),
        audits_dirs=ctx.get("audits_dirs"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
    )
    if data.get("unchanged"):
        return _tool_ok("Inchangé.", data)
    res = _tool_ok(
        f"Metrics: {data.get('total_matching', 0)} session(s), "
        f"{len(data.get('pending_sessions') or [])} en attente, {len(data.get('audits') or [])} audit(s).",
        data,
    )
    return _enforce_trajectory_budget(res, "metrics")


def _handle_get_session_detail(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    target = str(args.get("target") or "").strip()
    if not target:
        return _tool_err("Le paramètre 'target' est requis.")
    data = api.get_session_detail(
        target,
        gravity_home=ctx.get("gravity_home"),
        metrics_home=ctx.get("metrics_home"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
    )
    if not data.get("found"):
        return _tool_err(str(data.get("error") or f"Session introuvable : {target!r}."), structured=data)
    return _enforce_trajectory_budget(_tool_ok(f"Détail session '{data.get('label') or target}' chargé.", data), "metrics")


def _handle_get_architect_state(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    data = api.get_architect_state(
        since_signature=str(args.get("since_signature") or "").strip(),
        atelier=str(args.get("atelier") or "").strip(),
        ws=str(args.get("ws") or "").strip(),
        gravity_home=ctx.get("gravity_home"),
        architect_home=ctx.get("architect_home"),
        architect_workspace=ctx.get("architect_workspace"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
    )
    if data.get("unchanged"):
        return _tool_ok("Inchangé.", data)
    txt = (
        f"Architect: {len(data.get('projects') or [])} projet(s), {len(data.get('specs') or [])} spec(s), "
        f"{len(data.get('tasks') or [])} task(s), {len(data.get('audits') or [])} audit(s) code."
        if data.get("available")
        else "Architect: atelier non détecté."
    )
    return _enforce_trajectory_budget(_tool_ok(txt, data), "architect")


def _handle_get_module_info(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    module_id = str(args.get("module_id") or "").strip()
    if not module_id:
        return _tool_err("Le paramètre 'module_id' est requis.")
    data = api.get_module_info(module_id, gravity_home=ctx.get("gravity_home"), plugin_roots=ctx.get("plugin_roots"), home_dir=ctx.get("home_dir"))
    if not data.get("found"):
        return _tool_err(str(data.get("error") or f"Module introuvable : {module_id!r}."), structured=data)
    return _tool_ok(f"Module '{data.get('module_id')}' ({data.get('plugin_name')}) chargé.", data)


def _handle_get_live_session(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    data = api.get_live_session_state(
        session_id=str(args.get("session_id") or "").strip(),
        since_signature=str(args.get("since_signature") or "").strip(),
        include_events=bool(args.get("include_events", True)),
        full_conversation=bool(args.get("full_conversation", True)),
        ws=str(args.get("ws") or "").strip(),
        gravity_home=ctx.get("gravity_home"),
        brain_dir=ctx.get("brain_dir"),
        metrics_home=ctx.get("metrics_home"),
        workflow_home=ctx.get("workflow_home"),
        home_dir=ctx.get("home_dir"),
        plugin_roots=ctx.get("plugin_roots"),
    )
    if data.get("unchanged"):
        return _tool_ok("Inchangé.", data)
    lv_sum = data.get("summary") or {}
    txt = (
        f"Live: {len(data.get('sessions') or [])} session(s), "
        f"{lv_sum.get('active_agents', 0)}/{lv_sum.get('total_agents', 0)} agent(s) actif(s)."
        if data.get("available")
        else "Live: aucune session active."
    )
    return _enforce_trajectory_budget(_tool_ok(txt, data), "live")


def _handle_metrics_action(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    action = str(args.get("action") or "").strip().lower()
    data = api.run_metrics_cli_action(
        action,
        conversation_id=str(args.get("conversation_id") or ""),
        slug=str(args.get("slug") or ""),
        target=str(args.get("target") or ""),
        label=str(args["label"]) if args.get("label") is not None else None,
        project=str(args["project"]) if args.get("project") is not None else None,
        note=str(args["note"]) if args.get("note") is not None else None,
        reason=str(args.get("reason") or ""),
        workspace=str(args.get("workspace") or ""),
        full=bool(args.get("full", False)),
        purge_reports=True if args.get("purge_reports") is None else bool(args.get("purge_reports")),
        scope=str(args.get("scope") or "").strip().lower(),
        confirm=args.get("confirm") is True,
        gravity_home=ctx.get("gravity_home"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
        metrics_home=ctx.get("metrics_home"),
        brain_dir=ctx.get("brain_dir"),
    )
    if not data.get("ok"):
        return _tool_err(str(data.get("message") or data.get("error") or "Action Metrics échouée."), structured=data)
    return _tool_ok(str(data.get("message") or f"Action {action} exécutée."), data)


def _handle_read_audit(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    target = str(args.get("path") or args.get("audit_id") or args.get("target") or "").strip()
    if not target:
        return _tool_err("Le paramètre 'path' est requis.")
    data = api.read_metrics_audit(
        target,
        gravity_home=ctx.get("gravity_home"),
        metrics_home=ctx.get("metrics_home"),
        audits_dirs=ctx.get("audits_dirs"),
        plugin_roots=ctx.get("plugin_roots"),
        home_dir=ctx.get("home_dir"),
    )
    if not data.get("found"):
        return _tool_err(str(data.get("error") or f"Audit introuvable : {target!r}."), structured=data)
    return _enforce_trajectory_budget(_tool_ok(f"Audit '{data.get('title') or target}' chargé.", data), "audit")


def _normalize_markdown_fs_path(raw_target: str) -> Path:
    raw = str(raw_target or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError("Paramètre 'uri' ou 'path' invalide.")
    if raw.lower().startswith("file:"):
        parsed = urlparse(raw)
        if (parsed.netloc or "").lower() not in ("", "localhost"):
            raise ValueError("Hôte URI file:// non autorisé.")
        fs_path = strip_file_uri(raw)
    elif _WIN_ABS_PATH_RE.match(raw) or raw.startswith("/"):
        fs_path = raw
    elif "://" in raw or ":" in raw.split("/", 1)[0]:
        raise ValueError("Schéma URI non autorisé.")
    else:
        fs_path = raw
    if not fs_path or "\x00" in fs_path:
        raise ValueError("Chemin Markdown invalide.")
    parts = [p for p in fs_path.replace("\\", "/").split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise ValueError("Traversal de chemin refusé.")
    cand = Path(fs_path)
    if not cand.is_absolute():
        raise ValueError("Chemin absolu requis.")
    if cand.suffix.lower() != ".md":
        raise ValueError("Extension .md requise.")
    cand_abs = Path(os.path.abspath(os.fspath(cand)))
    if is_symlink_or_junction(cand_abs):
        raise ValueError("Lien symbolique ou jonction refusé.")
    return cand_abs


def _collect_markdown_whitelist(ctx: Mapping[str, Any]) -> tuple[list[tuple[Path, Path]], list[tuple[Path, Path, Path]]]:
    """Return `(allowed_dirs, allowed_files)` as `(raw, resolved)` / `(raw_parent, res_parent, file)` tuples."""
    allowed_dirs: list[tuple[Path, Path]] = []
    allowed_files: list[tuple[Path, Path, Path]] = []

    raw_ateliers: list[Path] = []
    ws_ctx = ctx.get("architect_workspace") or os.environ.get("GRAVITY_ARCHITECT_WORKSPACE", "").strip() or None
    if ws_ctx:
        raw_ateliers.append(Path(ws_ctx).expanduser())
    arch_home_raw = ctx.get("architect_home") or os.environ.get("GRAVITY_ARCHITECT_HOME", "").strip() or None
    arch_home = (
        Path(arch_home_raw).expanduser()
        if arch_home_raw is not None
        else (resolve_gravity_home(ctx.get("gravity_home"), home_dir=ctx.get("home_dir")) / "architect")
    )
    reg_path = arch_home / "ateliers.json"
    if not is_symlink_or_junction(arch_home) and not is_symlink_or_junction(reg_path) and reg_path.is_file():
        try:
            reg_data = json.loads(reg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            reg_data = None
        if isinstance(reg_data, dict) and isinstance(reg_data.get("ateliers"), list):
            for entry in reg_data["ateliers"]:
                if isinstance(entry, dict) and (ws_val := str(entry.get("workspace_path") or "").strip()):
                    raw_ateliers.append(Path(ws_val).expanduser())

    for raw_at in raw_ateliers:
        if is_symlink_or_junction(raw_at) or not raw_at.is_dir():
            continue
        eco_raw, proj_raw = raw_at / "ECOSYSTEM.md", raw_at / "projects.json"
        has_marker = (eco_raw.is_file() and not is_symlink_or_junction(eco_raw)) or (
            proj_raw.is_file() and not is_symlink_or_junction(proj_raw)
        )
        if not has_marker:
            continue
        at_res = raw_at.resolve()
        allowed_files.append((raw_at, at_res, at_res / "ECOSYSTEM.md"))
        for sub in _ATELIER_ALLOWED_SUBDIRS:
            sub_raw = raw_at / sub
            if sub_raw.is_dir() and not is_symlink_or_junction(sub_raw):
                allowed_dirs.append((sub_raw, sub_raw.resolve()))

    m_raw = ctx.get("metrics_home")
    if m_raw is None:
        m_raw = resolve_module_home(
            "metrics",
            env_override="GRAVITY_METRICS_HOME",
            gravity_home=ctx.get("gravity_home"),
            home_dir=ctx.get("home_dir"),
        )
    else:
        m_raw = Path(m_raw).expanduser()
    if m_raw is not None and not is_symlink_or_junction(m_raw) and m_raw.is_dir():
        m_res = m_raw.resolve()
        rep_raw = m_raw / "reports"
        if rep_raw.is_dir() and not is_symlink_or_junction(rep_raw):
            allowed_dirs.append((rep_raw, rep_raw.resolve()))
        allowed_files.append((m_raw, m_res, m_res / "METRICS.md"))

    return allowed_dirs, allowed_files


def _check_under_allowed_root(raw_root: Path, res_root: Path, cand_abs: Path) -> bool:
    if not is_within_root(res_root, cand_abs):
        return False
    base = res_root if cand_abs.is_relative_to(res_root) else Path(os.path.abspath(os.fspath(raw_root)))
    try:
        ensure_no_symlink_or_junction_under(base, cand_abs)
    except ValueError:
        return False
    return is_within_root(res_root, cand_abs)


def _read_bounded_markdown(path: Path) -> tuple[str, int, bool]:
    size_bytes = int(path.stat().st_size)
    with path.open("rb") as fh:
        raw = fh.read(MAX_MARKDOWN_BYTES + 1)
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    truncated = len(raw) > MAX_MARKDOWN_BYTES
    if truncated:
        raw = raw[:MAX_MARKDOWN_BYTES]
        for trim in range(4):
            try:
                content = (raw[:-trim] if trim else raw).decode("utf-8")
                return content, size_bytes, True
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace"), size_bytes, True
    return raw.decode("utf-8", errors="replace"), size_bytes, False


def _handle_read_markdown_file(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    raw_target = str(args.get("uri") or args.get("path") or "").strip()
    if not raw_target:
        return _tool_err("Le paramètre 'uri' ou 'path' est requis.")
    try:
        cand_abs = _normalize_markdown_fs_path(raw_target)
    except ValueError as exc:
        return _tool_err(str(exc), structured={"found": False, "path": raw_target, "error": str(exc)})

    allowed_dirs, allowed_files = _collect_markdown_whitelist(ctx)
    matched = any(_check_under_allowed_root(raw_d, res_d, cand_abs) for raw_d, res_d in allowed_dirs)
    if not matched:
        for raw_p, res_p, exact_f in allowed_files:
            if not is_symlink_or_junction(exact_f) and cand_abs.resolve() == exact_f.resolve() and _check_under_allowed_root(raw_p, res_p, cand_abs):
                matched = True
                break
    if not matched:
        msg = f"Chemin hors périmètre autorisé : {cand_abs}."
        return _tool_err(msg, structured={"found": False, "path": str(cand_abs), "error": msg})

    resolved_file = cand_abs.resolve()
    if is_symlink_or_junction(resolved_file) or not resolved_file.is_file():
        msg = f"Fichier Markdown introuvable : {cand_abs}."
        return _tool_err(msg, structured={"found": False, "path": str(cand_abs), "error": msg})

    try:
        content, size_bytes, truncated = _read_bounded_markdown(resolved_file)
    except OSError as exc:
        msg = f"Lecture Markdown impossible : {exc}"
        return _tool_err(msg, structured={"found": False, "path": str(resolved_file), "error": msg})

    h1_m = _MD_H1_RE.search(content)
    title = h1_m.group(1).strip() if h1_m else resolved_file.name
    data = {
        "found": True,
        "path": str(resolved_file),
        "uri": resolved_file.as_uri(),
        "title": title,
        "content": content,
        "size_bytes": size_bytes,
        "truncated": truncated,
    }
    return _enforce_trajectory_budget(_tool_ok(f"Markdown '{title}' chargé.", data), "architect")


_TOOL_DISPATCH = {
    "open_gravity_dashboard": _handle_open_gravity_dashboard,
    "gravity_get_live_session": _handle_get_live_session,
    "gravity_get_overview": _handle_get_overview,
    "gravity_get_workflow_state": _handle_get_workflow_state,
    "gravity_get_metrics_state": _handle_get_metrics_state,
    "gravity_get_session_detail": _handle_get_session_detail,
    "gravity_metrics_action": _handle_metrics_action,
    "gravity_read_audit": _handle_read_audit,
    "gravity_read_markdown_file": _handle_read_markdown_file,
    "gravity_get_architect_state": _handle_get_architect_state,
    "gravity_get_module_info": _handle_get_module_info,
}


def _rpc_err(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


@lru_cache(maxsize=1)
def _cached_dashboard_html() -> str:
    return render_dashboard_html()


def handle_jsonrpc_message(
    msg: Any, *, ctx: Optional[Mapping[str, Any]] = None
) -> Optional[dict[str, Any]]:
    """Process one MCP JSON-RPC 2.0 request or notification (None returned for notifications)."""
    if not isinstance(msg, dict):
        return _rpc_err(None, -32600, "Invalid Request")
    req_id = msg.get("id")
    if "id" not in msg or req_id is None:
        return None
    method = msg.get("method")
    if not isinstance(method, str):
        return _rpc_err(req_id, -32600, "Invalid Request")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    norm_ctx = _normalize_ctx(ctx)

    try:
        if method == "initialize":
            ui_supported, client_desc = _inspect_client_ui_support(params)
            _HOST_CLIENT_STATE.update({"initialized": True, "ui_supported": ui_supported, "client_desc": client_desc})
            result: dict[str, Any] = {
                "protocolVersion": str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION),
                "capabilities": {"tools": {"listChanged": False}, "resources": {"subscribe": False, "listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _tool_definitions()}
        elif method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            handler = _TOOL_DISPATCH.get(tool_name)
            if handler is None:
                return _rpc_err(req_id, -32602, f"Unknown tool: {tool_name}")
            try:
                result = handler(tool_args, norm_ctx)
            except Exception as exc:
                result = _tool_err(str(exc))
        elif method == "resources/list":
            result = {
                "resources": [{
                    "uri": APP_URI, "name": "gravity_dashboard", "title": "Gravity",
                    "description": "Tableau de bord unifié Gravity (Core, Workflow Live, Metrics, modules OCP).",
                    "mimeType": APP_MIME, "_meta": {"ui": {"prefersBorder": False}},
                }]
            }
        elif method == "resources/templates/list":
            result = {"resourceTemplates": []}
        elif method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri != APP_URI:
                return _rpc_err(req_id, -32002, f"Resource not found: {uri}")
            result = {"contents": [{"uri": APP_URI, "mimeType": APP_MIME, "text": _cached_dashboard_html(), "_meta": {"ui": {"prefersBorder": False}}}]}
        elif method == "prompts/list":
            result = {"prompts": []}
        else:
            return _rpc_err(req_id, -32601, f"Method not found: {method}")
    except Exception as exc:
        return _rpc_err(req_id, -32603, str(exc))

    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _write_jsonrpc(payload: dict[str, Any]) -> None:
    sys.stdout.buffer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def main() -> int:
    while True:
        raw_line = sys.stdin.buffer.readline()
        if not raw_line:
            break
        text = raw_line.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            msg = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            _write_jsonrpc(_rpc_err(None, -32700, "Parse error"))
            continue
        response = handle_jsonrpc_message(msg)
        if response is not None:
            _write_jsonrpc(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
