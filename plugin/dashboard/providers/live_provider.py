"""Read-only incremental live session provider scanning Antigravity brain/ and workflow state."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Optional, Sequence

from _shared.diaulos_reader import read_diaulos_state
from _shared.path_safety import is_symlink_or_junction, safe_home_dir
from _shared.signal_bus import list_topic_signals
from _shared.token_efficiency import finalize_efficiency, new_efficiency_acc, update_efficiency_acc
from _shared.transcript_reader import extract_shell_nonzero_code, is_worktree_path, normalize_worktree_path, parse_iso_ts, read_jsonl_incremental, strip_file_uri
from core.registry import resolve_gravity_home
from dashboard.providers import enforce_payload_budget, normalize_plugin_roots, read_json_ro, short_digest, stat_token, truncate_preview, unchanged_response
from dashboard.providers.live_phases import (
    COMPACT_CONTEXT_THRESHOLD, MAX_PHASE_STEP_DELTA_S, append_active_interval, build_continuous_phases, build_live_diaulos, compact_active_spans, intervals_duration_s,
    is_active_step_gap, merge_active_intervals, new_phase_metrics, new_phase_signals, normalize_session_mode,
    resolve_session_mode, update_diaulos_acc, update_root_phase_acc,
)
from dashboard.providers.live_progress import (
    build_live_phases, build_live_progress, classify_agent_phase, collect_descendant_sig_tokens, collect_wf_refs_from_obj,
    discover_live_tree, normalize_phase_id, parse_wf_agent_refs, project_session_detail_to_live,
    resolve_session_phases, update_termination_acc,
)
from dashboard.providers.live_sessions import (
    LIVE_GRAVITY_RECENT_WINDOW_S, LIVE_RECENT_WINDOW_S, MAX_ROOT_SESSIONS,
    append_explicit_root as _append_explicit_root, count_hidden_window_children, discover_brain_sessions,
    is_candidate_archived as _is_candidate_archived, is_gravity_session_prompt, max_item_epoch as _max_item_epoch,
    synthetic_archive_root as _synthetic_archive_root,
)
from dashboard.providers.spi import invoke_dashboard_provider

MAX_AGENT_EVENTS, MAX_BOARD_EVENTS, MAX_RECENT_EVENTS = 25, 30, 80
MAX_PAYLOAD_BYTES, MAX_CACHE_ENTRIES, SPI_VIEW_CACHE_TTL_S = 450_000, 256, 5.0

_WORKTREE_SUFFIX_RE = re.compile(r"-w\d+$", re.IGNORECASE)
_REPO_MARKER_RE = re.compile(
    r"/([^/]+)/(?:plugin|src|tests|specs|tasks|docs|scripts|config|audits|assets|tracking|dashboard|templates|archives|README\.md|AGENTS\.md|CHANGELOG\.md)(?:/|$)"
)
_CMD_CD_RE = re.compile(r"(?:^|[;&|]\s*)(?:cd|git\s+-C)\s+[\"']?([^\s\"';&|]+)", re.IGNORECASE)

_CACHE_LOCK = threading.RLock()
_TRANSCRIPT_CACHE: dict[str, dict[str, Any]] = {}
_WINDOW_TRANSCRIPT_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_BOARD_CACHE: dict[str, dict[str, Any]] = {}
_JSON_CACHE: dict[str, dict[str, Any]] = {}
_WF_CHILD_CACHE: dict[str, tuple[Any, ...]] = {}
_FIRST_TS_CACHE: dict[str, tuple[int, int, str]] = {}
_GRAVITY_SESSION_CACHE: dict[str, tuple[int, int, int, bool, int, bytes]] = {}
_SPI_VIEW_CACHE: dict[tuple[Any, ...], tuple[str, dict[str, Any], float, Any]] = {}
_CACHE_STATS: dict[str, int] = {"bytes_read": 0, "incremental_reads": 0, "full_reads": 0, "cache_hits": 0}


def reset_live_cache() -> None:
    """Clear in-memory incremental caches and counters."""
    with _CACHE_LOCK:
        for cache in (_TRANSCRIPT_CACHE, _WINDOW_TRANSCRIPT_CACHE, _BOARD_CACHE, _JSON_CACHE, _WF_CHILD_CACHE, _FIRST_TS_CACHE, _GRAVITY_SESSION_CACHE, _SPI_VIEW_CACHE):
            cache.clear()
        for k in _CACHE_STATS:
            _CACHE_STATS[k] = 0


def invalidate_spi_view_cache(mod_id: str = "") -> None:
    """Invalidate cached SPI view entries (all or filtered by module id)."""
    clean_mod = str(mod_id or "").strip()
    with _CACHE_LOCK:
        if not clean_mod:
            _SPI_VIEW_CACHE.clear()
            return
        for k in [k for k in _SPI_VIEW_CACHE if k and k[0] == clean_mod]:
            _SPI_VIEW_CACHE.pop(k, None)


def get_live_cache_stats() -> dict[str, int]:
    """Return a copy of incremental read counters."""
    return dict(_CACHE_STATS)


def _cache_put(cache: dict[Any, Any], key: Any, val: Any) -> None:
    if key in cache:
        cache.pop(key, None)
    while len(cache) >= MAX_CACHE_ENTRIES:
        cache.pop(next(iter(cache)), None)
    cache[key] = val


def _normalize_repo_name(raw_path: str, root_parent: Optional[Path] = None) -> str:
    cleaned = strip_file_uri(raw_path).replace("\\", "/").strip()
    if not cleaned:
        return ""
    if is_worktree_path(cleaned) and (wt_repo := normalize_worktree_path(cleaned, root_workspace_path=root_parent)):
        return wt_repo
    if root_parent is not None:
        parent_posix = str(root_parent).replace("\\", "/").rstrip("/")
        prefix = parent_posix + "/"
        if parent_posix and cleaned[: len(prefix)].casefold() == prefix.casefold() and (rest := cleaned[len(prefix) :].split("/", 1)[0]):
            return _WORKTREE_SUFFIX_RE.sub("", rest) if "worktree" in parent_posix.lower() else rest
    if shared_repo := normalize_worktree_path(cleaned, root_workspace_path=root_parent):
        return shared_repo
    if marker_m := _REPO_MARKER_RE.search(cleaned):
        return marker_m.group(1)
    p = Path(cleaned.rstrip("/"))
    return p.parent.name if (p.suffix and p.parent.name) else p.name


def _classify_workspace_kind(ws_name: str, ws_path: str = "", root_ws: str = "") -> str:
    low = ws_name.strip().lower()
    if low == "gravity-workshop" or low.endswith("-workshop"):
        return "atelier"
    if ws_path and (p := Path(strip_file_uri(ws_path))).is_dir() and not is_symlink_or_junction(p) and ((p / "projects.json").is_file() or (p / "specs").is_dir()):
        return "atelier"
    return "code"


def _stat_safe(path: Path) -> Any:
    try:
        return None if (is_symlink_or_junction(path) or not path.is_file()) else path.stat()
    except OSError:
        return None


def _read_json_cached(path: Path) -> Any:
    if (st := _stat_safe(path)) is None:
        return None
    key = str(path)
    if (cached := _JSON_CACHE.get(key)) and cached["inode"] == st.st_ino and cached["size"] == st.st_size and cached["mtime_ns"] == st.st_mtime_ns:
        _JSON_CACHE[key] = _JSON_CACHE.pop(key)
        _CACHE_STATS["cache_hits"] += 1
        return cached["data"]
    data, _ = read_json_ro(path)
    _CACHE_STATS["bytes_read"] += int(st.st_size); _CACHE_STATS["full_reads"] += 1
    _cache_put(_JSON_CACHE, key, {"inode": st.st_ino, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "data": data})
    return data


def _read_jsonl_incremental(path: Path, cache: dict[str, dict[str, Any]], make_state: Callable[[], Any], apply_line: Callable[[Any, dict[str, Any]], None]) -> Any:
    return read_jsonl_incremental(path, cache, make_state, apply_line, max_cache_entries=MAX_CACHE_ENTRIES, stats=_CACHE_STATS)


def _new_transcript_acc() -> dict[str, Any]:
    return {
        "first_ts": "", "last_ts": "", "last_step_index": -1, "model": "", "input_tokens": 0, "cache_read_tokens": 0,
        "output_tokens": 0, "context_tokens": 0, "max_context_tokens": 0, "thinking_chars": 0, "llm_calls": 0, "tool_calls": 0,
        "error_count": 0, "last_tool": "", "last_status": "", "write_paths": Counter(), "read_paths": Counter(), "recent_events": [],
        "last_non_sys_type": "", "last_non_sys_status": "", "last_non_sys_shell_nonzero": False, "last_planner_status": "",
        "last_planner_has_tools": False, "last_planner_terminal_tool": "", "trailing_after_planner_count": 0,
        "trailing_after_planner_all_clean_generic": False, "wf_child_refs": {}, "phase_signals": new_phase_signals(),
        "phase_metrics": new_phase_metrics(), "continuous_signals": new_phase_signals(), "continuous_metrics": new_phase_metrics(),
        "has_swarm_activity": False, "has_goal_signal": False, "has_bridge_signal": False, "has_architect_cycle_prompt": False, "active_intervals": [], "eff_acc": new_efficiency_acc(),
    }


def _extract_tool_paths(name: str, args: Any, acc: dict[str, Any]) -> None:
    if not isinstance(args, dict):
        return
    lname = name.lower()
    if lname in ("edit_file", "write_file", "replace_file_content", "multi_replace_file_content", "write_to_file"):
        keys, bucket = ("Path", "path", "TargetFile", "file_path"), "write_paths"
    elif lname in ("run_command", "execute_command"):
        for m in _CMD_CD_RE.finditer(str(args.get("CommandLine") or args.get("command") or "")):
            acc["write_paths"][m.group(1)] += 1
        keys, bucket = ("Cwd", "cwd"), "write_paths"
    elif lname in ("read_file", "view_file", "grep_search", "find_by_name", "list_dir"):
        keys, bucket = ("Path", "path", "AbsolutePath", "SearchPath", "DirectoryPath", "SearchDirectory"), "read_paths"
    else:
        return
    for k in keys:
        if isinstance(args.get(k), str) and args[k].strip():
            acc[bucket][args[k].strip().strip("\"'")] += 1
            return


def _apply_transcript_obj(acc: dict[str, Any], obj: dict[str, Any], agent_id: str, *, parent_cid: str = "", is_root: bool = False) -> None:
    prev_ts, ts = acc["last_ts"], str(obj.get("created_at") or "").strip()
    if ts:
        acc["first_ts"], acc["last_ts"] = acc["first_ts"] or ts, ts
    step_idx = obj.get("step_index")
    clean_step = step_idx if (isinstance(step_idx, int) and not isinstance(step_idx, bool)) else None
    if clean_step is not None:
        acc["last_step_index"] = max(acc["last_step_index"], clean_step)
    step_type, status = str(obj.get("type") or "").strip(), str(obj.get("status") or "").strip()
    update_efficiency_acc(acc.setdefault("eff_acc", new_efficiency_acc()), obj)
    update_root_phase_acc(acc, obj, prev_ts=prev_ts, cur_ts=ts, require_conception=is_root)
    update_diaulos_acc(acc, obj)
    if prev_ts and ts and is_active_step_gap(step_type, obj.get("content")) and (dt0 := parse_iso_ts(prev_ts)) is not None and (dt1 := parse_iso_ts(ts)) is not None:
        if (d := max(0.0, (dt1 - dt0).total_seconds())) > 0.0:
            t1_ep = dt1.timestamp()
            append_active_interval(acc["active_intervals"], t1_ep - min(d, MAX_PHASE_STEP_DELTA_S), t1_ep)
    status_up = status.upper()
    if status:
        acc["last_status"] = status
    if status_up in ("ERROR", "INVALID", "FAILED"):
        acc["error_count"] += 1
        acc["recent_events"].append({"ts": ts, "agent_id": agent_id, "kind": "error", "name": step_type or "STEP", "detail": status})
    shell_nonzero = False
    if step_type == "GENERIC" and status_up not in ("ERROR", "INVALID", "FAILED") and (shell_code := extract_shell_nonzero_code(obj.get("content"))) is not None:
        shell_nonzero = True; acc["error_count"] += 1
        acc["recent_events"].append({"ts": ts, "agent_id": agent_id, "kind": "error", "name": "GENERIC", "detail": f"shell exit={shell_code}"})
    update_termination_acc(acc, obj, step_type, status, shell_nonzero)
    collect_wf_refs_from_obj(obj, parent_cid, clean_step, acc["wf_child_refs"])
    if step_type == "PLANNER_RESPONSE":
        acc["llm_calls"] += 1
        if str(obj.get("model") or "").strip():
            acc["model"] = str(obj.get("model")).strip()
        in_t, cache_t, out_t = max(0, int(obj.get("input_tokens") or 0)), max(0, int(obj.get("cache_read_tokens") or 0)), max(0, int(obj.get("output_tokens") or 0))
        acc["input_tokens"] += in_t; acc["cache_read_tokens"] += cache_t; acc["output_tokens"] += out_t
        if (in_t + cache_t) > 0:
            acc["context_tokens"], acc["max_context_tokens"] = in_t + cache_t, max(acc["max_context_tokens"], in_t + cache_t)
        if isinstance(obj.get("thinking"), str):
            acc["thinking_chars"] += len(obj["thinking"])
        for tc in (obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else []):
            if isinstance(tc, dict) and (tname := str(tc.get("name") or "").strip()):
                acc["tool_calls"] += 1; acc["last_tool"] = tname
                _extract_tool_paths(tname, tc.get("args"), acc)
                acc["recent_events"].append({"ts": ts, "agent_id": agent_id, "kind": "tool", "name": tname, "detail": truncate_preview(json.dumps(tc.get("args") or {}, ensure_ascii=False), 120)})
    if len(acc["recent_events"]) > MAX_AGENT_EVENTS:
        acc["recent_events"] = acc["recent_events"][-MAX_AGENT_EVENTS:]


def _read_windowed_transcript(path: Path, agent_id: str, *, parent_cid: str, start_step: int, started_at: str = "") -> dict[str, Any]:
    if start_step <= 0 and not started_at:
        return _read_jsonl_incremental(path, _TRANSCRIPT_CACHE, _new_transcript_acc, lambda a, o: _apply_transcript_obj(a, o, agent_id, parent_cid=parent_cid, is_root=True))
    cache_key = (str(path), start_step, started_at)
    if (sub_cache := _WINDOW_TRANSCRIPT_CACHE.get(cache_key)) is None:
        sub_cache = {}
        _cache_put(_WINDOW_TRANSCRIPT_CACHE, cache_key, sub_cache)
    else:
        _WINDOW_TRANSCRIPT_CACHE[cache_key] = _WINDOW_TRANSCRIPT_CACHE.pop(cache_key)
    win_dt = parse_iso_ts(started_at) if started_at else None

    def _apply_win(acc: dict[str, Any], obj: dict[str, Any]) -> None:
        dt = parse_iso_ts(obj.get("created_at")) if win_dt is not None else None
        step_idx = obj.get("step_index")
        has_step = isinstance(step_idx, int) and not isinstance(step_idx, bool)
        if win_dt is not None and start_step <= 0:
            if (dt is not None and dt < win_dt) or (dt is None and not acc["first_ts"]):
                return
        elif has_step:
            if step_idx < start_step:
                return
        elif win_dt is not None:
            if dt is not None and dt < win_dt:
                return
        elif acc["last_step_index"] < start_step:
            return
        _apply_transcript_obj(acc, obj, agent_id, parent_cid=parent_cid, is_root=True)

    return _read_jsonl_incremental(path, sub_cache, _new_transcript_acc, _apply_win)


def _read_board_events(board_jsonl: Path, board_json: Path) -> list[dict[str, Any]]:
    _to_ev = lambda o: {"ts": str(o.get("time") or ""), "agent_id": str(o.get("agent") or "board"), "kind": "board", "name": str(o.get("kind") or "post"), "detail": truncate_preview(str(o.get("text") or ""), 140), "seq": o.get("seq")}
    if board_jsonl.is_file() and not is_symlink_or_junction(board_jsonl):
        def _append_board(events: list[dict[str, Any]], obj: dict[str, Any]) -> None:
            events.append(_to_ev(obj))
            if len(events) > MAX_BOARD_EVENTS:
                del events[:-MAX_BOARD_EVENTS]
        return list(_read_jsonl_incremental(board_jsonl, _BOARD_CACHE, list, _append_board))
    data = _read_json_cached(board_json)
    raw = data.get("messages") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    return [_to_ev(o) for o in (raw[-MAX_BOARD_EVENTS:] if isinstance(raw, list) else []) if isinstance(o, dict)]


def _resolve_agent_workspace(acc: dict[str, Any], *, uris: Sequence[str], meta_cwd: str, root_ws: str, root_parent: Optional[Path]) -> tuple[str, str]:
    root_cf = root_ws.casefold()
    for bucket, skip_root in ((acc["write_paths"], False), (acc["read_paths"], True)):
        repos: Counter[str] = Counter()
        for p, cnt in bucket.items():
            norm_cf = p.replace("\\", "/").casefold()
            if skip_root and root_cf and (f"/{root_cf}/specs/" in norm_cf or f"/{root_cf}/tasks/" in norm_cf):
                continue
            if (repo := _normalize_repo_name(p, root_parent=root_parent)) and (not skip_root or repo.casefold() != root_cf):
                repos[repo] += cnt
        if repos:
            ws = repos.most_common(1)[0][0]
            ws_path = meta_cwd if (meta_cwd and root_cf and ws.casefold() == root_cf) else (str(root_parent / ws) if root_parent is not None and (root_parent / ws).is_dir() else "")
            return ws, _classify_workspace_kind(ws, ws_path, root_ws=root_ws)
    for uri in uris:
        if (repo := _normalize_repo_name(uri, root_parent=root_parent)) and (not root_cf or repo.casefold() != root_cf):
            return repo, _classify_workspace_kind(repo, uri, root_ws=root_ws)
    if meta_cwd and (repo := _normalize_repo_name(meta_cwd, root_parent=root_parent)):
        return repo, _classify_workspace_kind(repo, meta_cwd, root_ws=root_ws)
    return root_ws or "workspace", _classify_workspace_kind(root_ws, meta_cwd if (meta_cwd and root_ws) else "", root_ws=root_ws)


def _build_agent_entry(
    *, agent_id: str, cid: str, role: str, type_name: str, status: str, acc: dict[str, Any], model_hint: str,
    workspace: str, workspace_kind: str, task_title: str, parent_id: Optional[str] = None, parent_name: Optional[str] = None,
    depth: int = 0, source: str = "root", spawn_step: Optional[int] = None, clean_termination: bool = False,
    children_count: int = 0, phase: Optional[str] = None, session_origin_s: Optional[float] = None,
) -> dict[str, Any]:
    in_t, cache_t, out_t, ivs = acc["input_tokens"], acc["cache_read_tokens"], acc["output_tokens"], acc.get("active_intervals") or ()
    prompt_t, t0, t1 = in_t + cache_t, parse_iso_ts(acc["first_ts"]), parse_iso_ts(acc["last_ts"])
    lifespan_s = round(max(0.0, (t1 - t0).total_seconds()), 1) if t0 and t1 else 0.0
    active_s = round(intervals_duration_s(ivs), 1)
    origin_s = session_origin_s if session_origin_s is not None else (t0.timestamp() if t0 else (ivs[0][0] if ivs else 0.0))
    resolved_phase = normalize_phase_id(phase) or classify_agent_phase({"id": agent_id, "role": role, "type_name": type_name, "source": source, "depth": depth, "phase_signals": acc.get("phase_signals")}, default="conception" if depth == 0 else "production")
    return {
        "id": agent_id, "conversation_id": cid, "role": role, "type_name": type_name, "status": status, "phase": resolved_phase,
        "parent_id": parent_id, "parent_name": parent_name, "depth": depth, "source": source, "spawn_step": spawn_step,
        "clean_termination": clean_termination, "children_count": children_count, "model": acc["model"] or model_hint or "unknown",
        "workspace": workspace, "workspace_kind": workspace_kind, "task_title": task_title, "last_tool": acc["last_tool"],
        "context_tokens": acc["context_tokens"], "max_context_tokens": acc["max_context_tokens"], "input_tokens": in_t,
        "useful_tokens": in_t + out_t, "cache_read_tokens": cache_t, "thinking_est_tokens": acc["thinking_chars"] // 4,
        "cache_hit_pct": round((cache_t / prompt_t) * 100.0, 2) if prompt_t > 0 else 0.0, "llm_calls": acc["llm_calls"],
        "tool_calls": acc["tool_calls"], "duration_s": active_s, "active_s": active_s, "active_spans": compact_active_spans(ivs, origin_s=origin_s), "lifespan_s": lifespan_s, "idle_gap_s": round(max(0.0, lifespan_s - active_s), 1),
        "error_count": acc["error_count"], "error_steps": acc["error_count"], "started_at": acc["first_ts"], "last_ts": acc["last_ts"],
    }


def _collect_wf_children_from_file(path: Path, parent_cid: str, *, is_msg_json: bool) -> dict[str, dict[str, Any]]:
    if (st := _stat_safe(path)) is None:
        return {}
    key, fp = str(path), (int(st.st_ino), int(st.st_size), int(st.st_mtime_ns))
    if (cached := _WF_CHILD_CACHE.get(key)) and cached[:3] == fp:
        _WF_CHILD_CACHE[key] = _WF_CHILD_CACHE.pop(key)
        return cached[3]
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    found = {ref["cid"]: ref for ref in parse_wf_agent_refs(raw, parent_cid=parent_cid)} if not (is_msg_json and "run_workflow" not in raw and "[agent:" not in raw) else {}
    _cache_put(_WF_CHILD_CACHE, key, (*fp, found))
    return found


def _collect_wf_children_from_transcript(path: Path, parent_cid: str) -> frozenset[str]:
    if (st := _stat_safe(path)) is None:
        return frozenset()
    key, fp = f"tr::{path}", (int(st.st_ino), int(st.st_size), int(st.st_mtime_ns))
    if (cached := _WF_CHILD_CACHE.get(key)) and cached[:3] == fp:
        _WF_CHILD_CACHE[key] = _WF_CHILD_CACHE.pop(key)
        return cached[3]
    is_inc = bool(cached and cached[0] == int(st.st_ino) and int(st.st_size) >= int(cached[4]))
    offset, partial, found_set = (int(cached[4]), bytes(cached[5]), set(cached[3])) if (is_inc and cached) else (0, b"", set())
    try:
        with path.open("rb") as fh:
            if offset > 0:
                fh.seek(offset)
            chunk = fh.read()
    except OSError:
        return frozenset(found_set)
    lines = (partial + chunk).splitlines(keepends=True)
    new_partial = lines.pop() if lines and not lines[-1].endswith((b"\n", b"\r")) else b""
    if b"[agent:" in (partial + chunk):
        refs: dict[str, dict[str, Any]] = {}
        for raw_line in lines:
            if b"[agent:" in raw_line:
                try:
                    if isinstance((obj := json.loads(raw_line.decode("utf-8", errors="replace").lstrip("\ufeff").strip() or "null")), dict):
                        collect_wf_refs_from_obj(obj, parent_cid, None, refs)
                except ValueError:
                    pass
        found_set.update(refs.keys())
    frozen = frozenset(found_set)
    _cache_put(_WF_CHILD_CACHE, key, (*fp, frozen, offset + len(chunk), new_partial))
    return frozen


def _ingest_archived_item(out: dict[str, tuple[str, Optional[float]]], item: Any, fallback_ts: str = "") -> None:
    if isinstance(item, str) and item.strip():
        cid, dt = item.strip(), parse_iso_ts(fallback_ts)
        ep, prev = (dt.timestamp() if dt is not None else None), out.get(cid)
        if prev is None or (ep is not None and (prev[1] is None or ep > prev[1])):
            out[cid] = ("archived", ep)
    elif isinstance(item, dict) and (cid := str(item.get("conversation_id") or item.get("cid") or "").strip()):
        st, ep, prev = (str(item.get("status") or "archived").strip().lower() or "archived"), _max_item_epoch(item, fallback_ts), out.get(cid)
        if prev is None or (1 if st == "archived" else 0) > (1 if prev[0] == "archived" else 0) or ((1 if st == "archived" else 0) == (1 if prev[0] == "archived" else 0) and ep is not None and (prev[1] is None or ep > prev[1])):
            out[cid] = (st, ep)


def _load_archived_status_ro(*, gravity_home: Optional[Path], recorded_by_cid: Optional[dict[str, Any]] = None, recent_archived: Optional[Sequence[Any]] = None) -> tuple[dict[str, tuple[str, Optional[float]]], list[Any]]:
    """Load archived session status from `_shared.signal_bus` (`session-metrics`) and `live-meta`."""
    out, sig_tokens = {}, []
    try:
        envelopes = list_topic_signals("session-metrics", gravity_home=gravity_home)
    except (ValueError, OSError):
        envelopes = []
    for env in envelopes:
        payload, emitted = (env.get("payload") if isinstance(env, dict) else None), (str(env.get("emitted_at") or "") if isinstance(env, dict) else "")
        sig_tokens.append((emitted, env.get("sample_count") if isinstance(env, dict) else 0))
        if not isinstance(payload, dict):
            continue
        if isinstance(arch_map := payload.get("archived_cids"), dict):
            for cid, meta in arch_map.items():
                _ingest_archived_item(out, {"conversation_id": cid, **(meta if isinstance(meta, dict) else {"ended_at": meta if isinstance(meta, str) else emitted})}, emitted)
        for items in (arch_map, payload.get("records"), payload.get("sessions")):
            for entry in (items if isinstance(items, list) else ()):
                _ingest_archived_item(out, entry, emitted)
        if payload.get("conversation_id"):
            _ingest_archived_item(out, payload, emitted)
    for cid, meta in (recorded_by_cid.items() if isinstance(recorded_by_cid, dict) else ()):
        _ingest_archived_item(out, {"conversation_id": cid, **(meta if isinstance(meta, dict) else {})})
    for entry in (recent_archived if isinstance(recent_archived, Sequence) and not isinstance(recent_archived, (str, bytes)) else ()):
        _ingest_archived_item(out, entry)
    return out, sig_tokens


def _read_first_transcript_ts(brain_root: Path, cid: str) -> str:
    tpath = brain_root / cid / ".system_generated" / "logs" / "transcript.jsonl"
    if (st := _stat_safe(tpath)) is None:
        return ""
    key, ino, sz = str(tpath), int(st.st_ino), int(st.st_size)
    with _CACHE_LOCK:
        if (cached := _FIRST_TS_CACHE.get(key)) and cached[0] == ino and (cached[1] == sz or (cached[2] and sz >= cached[1])):
            return cached[2]
    ts = ""
    try:
        with tpath.open("r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                if line := raw_line.lstrip("\ufeff").strip():
                    obj = json.loads(line)
                    ts = str(obj.get("created_at") or "").strip() if isinstance(obj, dict) else ""
                    break
    except (OSError, ValueError):
        pass
    with _CACHE_LOCK:
        _cache_put(_FIRST_TS_CACHE, key, (ino, sz, ts))
    return ts


def _dir_json_token(base_dir: Optional[Path], *, nested_subdir: str = "", extra_files: Sequence[str] = ()) -> Any:
    if base_dir is None or is_symlink_or_junction(base_dir) or not base_dir.is_dir():
        return ()
    try:
        tokens = [(p.name, stat_token(p)) for p in sorted(base_dir.iterdir(), key=lambda x: x.name) if p.suffix == ".json" and not is_symlink_or_junction(p)]
        if nested_subdir and (sub := base_dir / nested_subdir).is_dir() and not is_symlink_or_junction(sub):
            for d in sorted(sub.iterdir(), key=lambda x: x.name):
                if d.is_dir() and not is_symlink_or_junction(d):
                    tokens.extend((f"{d.name}/{p.name}", stat_token(p)) for p in sorted(d.iterdir(), key=lambda x: x.name) if p.suffix == ".json" and not is_symlink_or_junction(p))
        for rel in extra_files:
            rel_p = base_dir / rel
            if not is_symlink_or_junction(rel_p.parent) and not is_symlink_or_junction(rel_p):
                tokens.append((rel, stat_token(rel_p)))
    except OSError:
        return ()
    return tuple(tokens)


def _invoke_spi_cached(
    mod_id: str, *, view: str, params: Optional[dict[str, Any]] = None, ctx: Optional[dict[str, Any]] = None,
    eff_gravity: Optional[Path], eff_roots: Optional[Sequence[Path]], home_dir: Optional[Path], watch_dir: Optional[Path], nested_subdir: str = "",
    extra_files: Sequence[str] = (),
) -> dict[str, Any]:
    key = (mod_id, view, json.dumps(params or {}, sort_keys=True), json.dumps({k: str(v) if isinstance(v, Path) else v for k, v in (ctx or {}).items()}, sort_keys=True), str(eff_gravity or ""), tuple(str(r) for r in eff_roots) if eff_roots is not None else None, str(home_dir or ""))
    now_mono, dir_tok = time.monotonic(), _dir_json_token(watch_dir, nested_subdir=nested_subdir, extra_files=extra_files)
    with _CACHE_LOCK:
        if (cached := _SPI_VIEW_CACHE.get(key)) is not None and cached[3] == dir_tok and (now_mono - cached[2]) < SPI_VIEW_CACHE_TTL_S:
            return cached[1]
    prev_sig = cached[0] if cached is not None else ""
    res = invoke_dashboard_provider(mod_id, view=view, since_signature=prev_sig, params=params, ctx=ctx, gravity_home=eff_gravity, plugin_roots=eff_roots, home_dir=home_dir)
    with _CACHE_LOCK:
        if isinstance(res, dict) and res.get("unchanged") and cached is not None:
            _cache_put(_SPI_VIEW_CACHE, key, (prev_sig, cached[1], now_mono, dir_tok))
            return cached[1]
        if isinstance(res, dict) and not res.get("spi_fallback") and res.get("ok") is not False and not res.get("error"):
            _cache_put(_SPI_VIEW_CACHE, key, (str(res.get("signature") or ""), res, now_mono, dir_tok))
    return res


def _has_gravity_cmd_cached(path: Path) -> bool:
    if (st := _stat_safe(path)) is None:
        return False
    key, ino, sz, mt = str(path), int(st.st_ino), int(st.st_size), int(st.st_mtime_ns)
    if (cached := _GRAVITY_SESSION_CACHE.get(key)):
        if (cached[0], cached[1], cached[2]) == (ino, sz, mt):
            _GRAVITY_SESSION_CACHE[key] = _GRAVITY_SESSION_CACHE.pop(key)
            return cached[3]
        if cached[0] == ino and cached[3] and sz >= cached[1]:
            _cache_put(_GRAVITY_SESSION_CACHE, key, (ino, sz, mt, True, cached[4], b""))
            return True
    offset, partial = (cached[4], cached[5]) if (cached and cached[0] == ino and sz >= cached[4]) else (0, b"")
    try:
        with path.open("rb") as fh:
            if offset > 0:
                fh.seek(offset)
            chunk = fh.read()
    except OSError:
        return bool(cached and cached[3])
    buf = partial + chunk
    lines = buf.splitlines(keepends=True)
    new_partial = lines.pop() if lines and not lines[-1].endswith((b"\n", b"\r")) else b""
    found = False
    if b"gravity" in buf.lower():
        for ln in lines:
            if b"gravity" in ln.lower() and b"USER_INPUT" in ln:
                line = ln.decode("utf-8", errors="replace").lstrip("\ufeff").strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("type") == "USER_INPUT" and is_gravity_session_prompt(obj.get("content")):
                    found = True
                    break
    _cache_put(_GRAVITY_SESSION_CACHE, key, (ino, sz, mt, found, offset + len(chunk), b"" if found else new_partial))
    return found


def _discover_brain_sessions(
    brain_root: Path, active_captures: dict[str, Any], session_meta: dict[str, Any], archived_map: dict[str, tuple[str, Optional[float]]], *,
    recent_archived: Sequence[dict[str, Any]] = (), recorded_by_cid: Optional[dict[str, Any]] = None, explicit_cid: str = "",
    cleared_before_epoch: Optional[float] = None, suppressed_cids: Optional[dict[str, float]] = None,
) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    return discover_brain_sessions(
        brain_root, active_captures, session_meta, archived_map, recent_archived=recent_archived, recorded_by_cid=recorded_by_cid, explicit_cid=explicit_cid,
        cleared_before_epoch=cleared_before_epoch, suppressed_cids=suppressed_cids,
        read_json_fn=_read_json_cached, collect_wf_file_fn=lambda p, pcid, is_msg: _collect_wf_children_from_file(p, pcid, is_msg_json=is_msg),
        collect_transcript_wf_fn=_collect_wf_children_from_transcript, has_gravity_cmd_fn=_has_gravity_cmd_cached,
        first_ts_fn=lambda c: _read_first_transcript_ts(brain_root, c), now_s=datetime.now(timezone.utc).timestamp(),
    )


def _resolve_brain_dir(brain_dir: Optional[Path], home_dir: Optional[Path]) -> Path:
    if brain_dir is not None:
        return Path(brain_dir).expanduser().resolve()
    if home_dir is not None:
        return (Path(home_dir).expanduser() / ".gemini" / "antigravity" / "brain").resolve()
    env_b = os.environ.get("GRAVITY_BRAIN_DIR", "").strip()
    return Path(env_b).expanduser().resolve() if env_b else (safe_home_dir() / ".gemini" / "antigravity" / "brain").resolve()


def _build_session_item(r: dict[str, Any], active_captures: dict[str, Any], recorded_by_cid: dict[str, Any], session_meta: dict[str, Any]) -> dict[str, Any]:
    cid, is_r_arch = r["cid"], bool(r.get("archived"))
    cap_r = None if is_r_arch else active_captures.get(cid)
    rec_r = {} if (cap_r is not None and not is_r_arch) else (r.get("rec_meta") or recorded_by_cid.get(cid) or {})
    meta_r = session_meta.get(cid) or {}
    return {
        "conversation_id": cid, "session_key": str(r.get("session_key") or cid),
        "label": str((cap_r or {}).get("label") or rec_r.get("label") or f"session-{cid[:8]}"),
        "project": str((cap_r or {}).get("project") or rec_r.get("project") or meta_r.get("project") or _normalize_repo_name(str(meta_r.get("cwd") or ""))),
        "captured": cap_r is not None, "archived": is_r_arch, "recorded": bool(rec_r or is_r_arch or r.get("archive_only")),
        "detail_slug": str(rec_r.get("detail_slug") or ""), "archive_only": bool(r.get("archive_only")),
        "is_live": not is_r_arch and not bool(r.get("archive_only")),
        "category": str(r.get("category") or ("archived" if is_r_arch else ("active" if cap_r is not None else "recent"))),
        "updated_at": str((cap_r or {}).get("updated_at") or rec_r.get("archived_at") or rec_r.get("ended_at") or meta_r.get("updated_at") or (datetime.fromtimestamp(r["mtime_ns"] / 1e9, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if r["mtime_ns"] else "")),
    }


def _dedupe_sessions(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[str, tuple[tuple[bool, bool, bool, bool], int, dict[str, Any]]] = {}
    for idx, it in enumerate(items):
        cid = str(it.get("conversation_id") or "").strip()
        if not cid:
            continue
        rank = (bool(it.get("captured")), bool(it.get("is_live")), not bool(it.get("archived")), not bool(it.get("archive_only")))
        prev = best.get(cid)
        if prev is None or rank > prev[0]:
            best[cid] = (rank, idx, it)
    return [v[2] for v in sorted(best.values(), key=lambda x: x[1])]


def _eff_fields(eff: dict[str, Any], last_ctx: int) -> dict[str, Any]:
    auto_c, manual_c = int(eff.get("auto_compact_count") or 0), int(eff.get("manual_compact_count") or 0)
    return {
        "auto_compact_count": auto_c, "manual_compact_count": manual_c,
        "compaction_count": int(eff.get("compaction_count") if eff.get("compaction_count") is not None else (auto_c + manual_c)),
        "compact_recommended": last_ctx >= COMPACT_CONTEXT_THRESHOLD or auto_c >= 1, "efficiency": eff,
    }


def get_live_session_state(
    session_id: str = "", since_signature: str = "", include_events: bool = True, full_conversation: bool = False, *,
    ws: str = "", gravity_home: Optional[Path] = None, brain_dir: Optional[Path] = None, metrics_home: Optional[Path] = None,
    workflow_home: Optional[Path] = None, registry_path: Optional[Path] = None, home_dir: Optional[Path] = None,
    plugin_roots: Optional[Sequence[Path]] = None, plugins_dir: Optional[Any] = None, architect_state: Optional[dict[str, Any]] = None,
    bridge_home: Optional[Any] = None, **_: Any,
) -> dict[str, Any]:
    """Return incremental read-only live session state from brain/ and Gravity Workflow."""
    eff_roots = normalize_plugin_roots(plugin_roots, plugins_dir)
    eff_gravity = resolve_gravity_home(gravity_home, home_dir=home_dir) if (gravity_home is not None or home_dir is not None) else None
    b_dir = _resolve_brain_dir(brain_dir, home_dir)
    m_ctx = {"metrics_home": metrics_home} if metrics_home is not None else None
    m_watch = Path(metrics_home).expanduser().resolve() if metrics_home is not None else ((eff_gravity / "metrics") if eff_gravity is not None else None)
    meta_res = _invoke_spi_cached("metrics", view="live-meta", ctx=m_ctx, eff_gravity=eff_gravity, eff_roots=eff_roots, home_dir=home_dir, watch_dir=m_watch, extra_files=("data/history.jsonl",))
    ok_meta = isinstance(meta_res, dict) and not meta_res.get("spi_fallback") and meta_res.get("ok") is not False and not meta_res.get("error")
    _mget = lambda k, tp, d: meta_res.get(k) if ok_meta and isinstance(meta_res.get(k), tp) else d
    active_captures, session_meta, recorded_by_cid, recent_archived = _mget("active_captures", dict, {}), _mget("session_meta", dict, {}), _mget("recorded_by_cid", dict, {}), _mget("recent_archived", list, [])
    raw_cbe = meta_res.get("cleared_before_epoch") if ok_meta else None
    cleared_before_epoch: Optional[float] = float(raw_cbe) if isinstance(raw_cbe, (int, float)) and not isinstance(raw_cbe, bool) else None
    raw_sup = _mget("suppressed_cids", dict, {})
    suppressed_cids: dict[str, float] = {str(k).strip(): float(v) for k, v in raw_sup.items() if str(k).strip() and isinstance(v, (int, float)) and not isinstance(v, bool)}
    live_meta_sig = str(meta_res.get("signature") or "") if ok_meta else ""
    archived_map, archived_sig_tokens = _load_archived_status_ro(gravity_home=eff_gravity, recorded_by_cid=recorded_by_cid, recent_archived=recent_archived)
    q_cid = session_id.strip().lower()
    roots, selected = _discover_brain_sessions(
        b_dir, active_captures, session_meta, archived_map,
        recent_archived=recent_archived, recorded_by_cid=recorded_by_cid, explicit_cid=q_cid,
        cleared_before_epoch=cleared_before_epoch, suppressed_cids=suppressed_cids,
    )

    detail_res, extra_warnings = None, []
    if (q_cid and selected is None) or (selected is not None and selected.get("archive_only")):
        if selected is None:
            targets = [session_id.strip()]
        else:
            s_cid, s_key = selected["cid"], str(selected.get("session_key") or selected["cid"]).strip()
            s_slug = str((selected.get("rec_meta") or {}).get("detail_slug") or (recorded_by_cid.get(s_cid) or {}).get("detail_slug") or "").strip()
            targets = [s_key, s_cid] if s_key != s_cid else ([s_cid] + ([s_slug] if s_slug and s_slug != s_cid else []))
        for t_arg in dict.fromkeys(t for t in targets if t):
            cand_det = invoke_dashboard_provider("metrics", view="session-detail", params={"target": t_arg}, ctx=m_ctx, gravity_home=eff_gravity, plugin_roots=eff_roots, home_dir=home_dir)
            if isinstance(cand_det, dict) and not cand_det.get("spi_fallback") and cand_det.get("found"):
                detail_res = cand_det; break
        if detail_res is not None and selected is None:
            res_cid = str(detail_res.get("conversation_id") or targets[0]).strip()
            det_rec = detail_res.get("record") if isinstance(detail_res.get("record"), dict) else {}
            det_slug = str(detail_res.get("slug") or det_rec.get("detail_slug") or "").strip()
            selected = next((r for r in roots if str(r.get("session_key") or r["cid"]) == targets[0]), None)
            if selected is None and not (det_slug and det_slug != res_cid and any(r["cid"] == res_cid and not r.get("archive_only") for r in roots)):
                selected = next((r for r in roots if r["cid"] == res_cid), None)
            if selected is None:
                selected = _synthetic_archive_root(res_cid, det_rec, session_key=det_slug if (det_slug and any(r["cid"] == res_cid for r in roots)) else res_cid)
                roots = _append_explicit_root(roots, selected)
        elif selected is None:
            extra_warnings.append(f"Session '{targets[0]}' introuvable dans brain/ et dans l'historique.")

    sel_cid_str = selected["cid"] if selected is not None else ""
    sel_key_str = str(selected.get("session_key") or sel_cid_str) if selected is not None else ""
    sel_rec = (recorded_by_cid.get(sel_cid_str) or {}) if (selected is not None and isinstance(recorded_by_cid.get(sel_cid_str), dict)) else {}
    sel_meta = (session_meta.get(sel_cid_str) or {}) if selected is not None else {}
    sel_cap = None if (selected is None or selected.get("archived")) else active_captures.get(sel_cid_str)
    raw_ss = (sel_cap or {}).get("start_step")
    raw_win_step = raw_ss if (isinstance(raw_ss, int) and not isinstance(raw_ss, bool) and raw_ss > 0) else 0
    raw_win_at = str((sel_cap or {}).get("started_at") or "").strip() if sel_cap is not None else ""
    is_reused_capture = sel_cap is not None and (raw_win_step > 0 or bool(sel_rec))
    isolate_reused = is_reused_capture and not full_conversation
    window_start_step, window_started_at = (0, "") if full_conversation else (raw_win_step, raw_win_at)
    root_cwd = str(sel_meta.get("cwd") or "").strip() if selected is not None else ""
    root_ws = str((sel_cap or {}).get("project") or ("" if isolate_reused else sel_rec.get("project")) or sel_meta.get("project") or _normalize_repo_name(root_cwd) or "workspace") if selected is not None else ""
    effective_ws = ws.strip() or (root_cwd or (root_ws if root_ws and root_ws != "workspace" else ""))

    now_s = datetime.now(timezone.utc).timestamp()
    current_live_cid = roots[0]["cid"] if (roots and not roots[0].get("archived") and not roots[0].get("archive_only")) else ""
    eff_win_s = LIVE_GRAVITY_RECENT_WINDOW_S if (selected and selected.get("has_multi_agent")) else LIVE_RECENT_WINDOW_S
    is_stale = selected is not None and (sel_cid_str not in active_captures) and (int(selected.get("mtime_ns") or 0) <= 0 or (now_s - (int(selected["mtime_ns"]) / 1e9)) > eff_win_s)
    allow_wf_state = bool(ws.strip()) if selected is None else ((not selected.get("archived")) and (not selected.get("archive_only")) and (not is_stale) and (not q_cid or sel_cid_str == current_live_cid))

    wf_state: dict[str, Any] = {"available": False, "stage": "idle", "progress": "0/0", "wave_name": "", "tasks": [], "events": [], "signature": ""}
    if allow_wf_state:
        wf_watch = Path(workflow_home).expanduser().resolve() if workflow_home is not None else ((eff_gravity / "workflow") if eff_gravity is not None else None)
        cand_wf = _invoke_spi_cached("workflow", view="workflow", params={"ws": effective_ws}, ctx={"workflow_home": workflow_home}, eff_gravity=eff_gravity, eff_roots=eff_roots, home_dir=home_dir, watch_dir=wf_watch, nested_subdir="workspaces")
        if isinstance(cand_wf, dict) and not cand_wf.get("spi_fallback"):
            wf_state = cand_wf

    progress_info = build_live_progress(wf_state)
    wf_slim = {k: wf_state.get(k) for k in ("available", "stage", "progress", "mode", "level", "preset_profile", "suggested_profile", "guard_status", "nodes", "selected_workspace")}
    wf_slim["progress"], wf_slim["progress_detail"], wf_slim["is_active"] = progress_info["label"], progress_info, str(wf_slim.get("stage") or "").strip().lower() not in ("", "idle")
    is_live_active = selected is not None and not selected.get("archived") and not selected.get("archive_only") and (sel_cid_str in active_captures or wf_slim["is_active"] or (int(selected.get("mtime_ns") or 0) > 0 and (now_s - (int(selected["mtime_ns"]) / 1e9)) <= eff_win_s))
    eff_bridge = bridge_home if bridge_home is not None else (None if os.environ.get("AGENT_BRIDGE_HOME", "").strip() else ((Path(home_dir).expanduser() / ".agent-bridge") if home_dir is not None else None))
    diaulos_fs = read_diaulos_state(eff_bridge)
    raw_mode_hint = (sel_cap or {}).get("session_mode") or sel_meta.get("session_mode") or ("" if isolate_reused else sel_rec.get("session_mode")) or ""
    sig_parts: list[Any] = [
        str(b_dir), q_cid, sel_cid_str, sel_key_str, bool(full_conversation), window_start_step, window_started_at, raw_mode_hint,
        bool(selected and selected.get("archive_only")), bool(include_events), live_meta_sig, cleared_before_epoch, sorted(suppressed_cids.items()), archived_sig_tokens,
        wf_state.get("signature", ""), wf_state.get("stage", ""), progress_info["label"], json.dumps(wf_state.get("nodes") or {}, sort_keys=True),
        json.dumps(architect_state or {}, sort_keys=True) if architect_state else "", "phases_v2", int(now_s // 60) if is_live_active else None,
        [(r["cid"], r.get("session_key") or r["cid"], r["mtime_ns"], bool(r.get("archived")), bool(r.get("archive_only"))) for r in roots],
        (detail_res.get("slug", ""), detail_res.get("source", "")) if isinstance(detail_res, dict) else "",
        diaulos_fs,
    ]
    wf_file_fn = lambda p, pcid, is_msg: _collect_wf_children_from_file(p, pcid, is_msg_json=is_msg)
    first_ts_fn = lambda c: _read_first_transcript_ts(b_dir, c)
    root_task_logs_count = 0
    if selected is not None and not selected.get("archive_only"):
        desc_tokens, root_task_logs_count = collect_descendant_sig_tokens(b_dir, sel_cid_str, read_json_fn=_read_json_cached, collect_wf_file_fn=wf_file_fn, collect_transcript_wf_fn=_collect_wf_children_from_transcript, stat_token_fn=stat_token)
        sig_parts.extend(desc_tokens)
    sig = short_digest(sig_parts)
    if since_signature and since_signature == sig:
        return unchanged_response(sig)

    sessions_list = _dedupe_sessions([_build_session_item(r, active_captures, recorded_by_cid, session_meta) for r in roots])
    if selected is None:
        empty_phases = build_live_phases(wf_state, architect_state=architect_state)
        empty_ef = _eff_fields(finalize_efficiency(new_efficiency_acc()), 0)
        resp = {"changed": True, "unchanged": False, "signature": sig, "available": False, "brain_dir": str(b_dir), "sessions": sessions_list, "selected_session": None, "session_started_at": "", "session_last_ts": "", "session_mode": "cycle", "last_context_tokens": 0, **empty_ef, "diaulos": build_live_diaulos((), diaulos_fs), "agents": [], "recent_events": [], "summary": {"total_agents": 0, "active_agents": 0, "waiting_agents": 0, "done_agents": 0, "error_agents": 0, "duration_s": 0.0, "active_s": 0.0, "wall_clock_s": 0.0, "sum_agent_active_s": 0.0, "session_started_at": "", "session_last_ts": "", "last_context_tokens": 0, "session_mode": "cycle", **empty_ef}, "workflow": wf_slim, "phases": empty_phases["phases"], "current_phase": empty_phases["current_phase"]}
        return {**resp, "warnings": extra_warnings} if extra_warnings else resp
    if selected.get("archive_only"):
        ao_payload = project_session_detail_to_live(detail_res, fallback_entry=selected.get("rec_meta") or sel_rec, cid=sel_cid_str, sessions_list=sessions_list, brain_dir=str(b_dir), signature=sig, wf_slim=wf_slim, architect_state=architect_state)
        ao_rec = detail_res.get("record") if isinstance(detail_res, dict) and isinstance(detail_res.get("record"), dict) else {}
        ao_det = detail_res.get("detail") if isinstance(detail_res, dict) and isinstance(detail_res.get("detail"), dict) else {}
        ao_mode = normalize_session_mode(ao_rec.get("session_mode") or ao_det.get("session_mode") or sel_rec.get("session_mode"))
        ao_ctx = int((ao_payload.get("summary") or {}).get("context_tokens") or 0)
        ao_eff_src = ao_det.get("efficiency") if isinstance(ao_det.get("efficiency"), dict) else (ao_rec.get("efficiency") if isinstance(ao_rec.get("efficiency"), dict) else None)
        ao_eff = dict(ao_eff_src) if ao_eff_src is not None else finalize_efficiency(new_efficiency_acc())
        for k in ("auto_compact_count", "manual_compact_count", "compaction_count"):
            if k not in (ao_eff_src or {}) and ao_rec.get(k) is not None:
                ao_eff[k] = max(0, int(ao_rec.get(k) or 0))
        if ao_eff_src is None and ao_rec.get("compaction_count") is None:
            ao_eff["compaction_count"] = int(ao_eff["auto_compact_count"]) + int(ao_eff["manual_compact_count"])
        ao_ef = _eff_fields(ao_eff, ao_ctx)
        ao_payload.update({"session_mode": ao_mode, "last_context_tokens": ao_ctx, **ao_ef, "diaulos": build_live_diaulos((), diaulos_fs, self_cid=sel_cid_str, seed_diaulos=ao_det.get("diaulos") or ao_rec.get("diaulos"))})
        if isinstance((ao_sum := ao_payload.get("summary")), dict):
            ao_sum.update({"session_mode": ao_mode, "last_context_tokens": ao_ctx, **ao_ef})
        if isinstance((sel_ao := ao_payload.get("selected_session")), dict):
            ao_proj = str(sel_ao.get("project") or root_ws)
            ao_ws_kind = _classify_workspace_kind(ao_proj, root_cwd, root_ws=root_ws) if (root_cwd or (ao_proj and ao_proj != "workspace")) else str(sel_ao.get("workspace_kind") or "code")
            sel_ao.update({"session_key": sel_key_str, "workspace_kind": ao_ws_kind, "hidden_subagents_count": 0, "windowed": False, "full_conversation": bool(full_conversation), "session_mode": ao_mode, "last_context_tokens": ao_ctx, **ao_ef})
        return enforce_payload_budget(ao_payload, ("recent_events", "agents", "sessions"), max_bytes=MAX_PAYLOAD_BYTES)

    sel_cid, sg = selected["cid"], selected["sg"]
    root_parent = Path(strip_file_uri(root_cwd)).parent if root_cwd else None
    members_raw, plan_raw = _read_json_cached(sg / "swarm" / "members.json"), _read_json_cached(sg / "swarm" / "plan.json")
    swarm_title = str(members_raw.get("title") or "").strip() if isinstance(members_raw, dict) else ""
    members_map = {str(k): v for k, v in members_raw["members"].items() if isinstance(v, dict)} if isinstance(members_raw, dict) and isinstance(members_raw.get("members"), dict) else {}
    plan_tasks = plan_raw.get("tasks") if isinstance(plan_raw, dict) and isinstance(plan_raw.get("tasks"), dict) else {}
    goal_title = str((plan_raw.get("goal") or {}).get("title") or "").strip() if isinstance(plan_raw, dict) and isinstance(plan_raw.get("goal"), dict) else ""
    coord_member = members_map.get("coordinator")
    root_aid = "coordinator" if coord_member is not None else f"root-{sel_cid[:8]}"
    tree_started_at = window_started_at if (not full_conversation and (window_start_step > 0 or is_reused_capture)) else ""
    is_windowed = bool(not full_conversation and (window_start_step > 0 or bool(tree_started_at)))
    root_acc = _read_windowed_transcript(sg / "logs" / "transcript.jsonl", root_aid, parent_cid=sel_cid, start_step=window_start_step, started_at=tree_started_at)
    has_new_swarm = bool(root_acc.get("has_swarm_activity"))
    if not has_new_swarm and window_started_at and members_map and (win_dt := parse_iso_ts(window_started_at)) is not None:
        has_new_swarm = any((m_dt := parse_iso_ts(_read_first_transcript_ts(b_dir, mcid))) is not None and m_dt >= win_dt for m_name, m_info in members_map.items() if m_name != "coordinator" and (mcid := str(m_info.get("conversation_id") or "").strip()) and mcid != sel_cid)
    if isolate_reused and not has_new_swarm:
        swarm_title, goal_title, members_map, plan_tasks, coord_member, root_aid = "", "", {}, {}, None, f"root-{sel_cid[:8]}"
    hidden_subagents_count = count_hidden_window_children(b_dir, sel_cid, window_start_step=window_start_step, window_started_at=tree_started_at, root_first_ts=root_acc["first_ts"], read_json_fn=_read_json_cached, collect_wf_file_fn=wf_file_fn, first_ts_fn=first_ts_fn, collect_transcript_wf_fn=_collect_wf_children_from_transcript) if is_windowed else 0
    r_ws, r_kind = _resolve_agent_workspace(root_acc, uris=[], meta_cwd=root_cwd, root_ws=root_ws, root_parent=root_parent)
    is_arch = bool(selected.get("archived"))
    agent_ivs: list[tuple[dict[str, Any], Sequence[tuple[float, float]]]] = []
    agent_diaulos_accs: list[dict[str, Any]] = []

    def _build_entry_collect(**kw: Any) -> dict[str, Any]:
        acc_arg, entry = kw.get("acc"), _build_agent_entry(**kw)
        if isinstance(acc_arg, dict):
            agent_diaulos_accs.append(acc_arg)
            if ivs := acc_arg.get("active_intervals"):
                agent_ivs.append((entry, ivs))
        return entry

    agents, all_events = discover_live_tree(
        b_dir, sel_cid, root_aid=root_aid, root_role="Coordinator" if coord_member else "Session racine",
        root_type="coordinator" if coord_member else "root", root_acc=root_acc, coord_member=coord_member,
        root_model_hint=str((coord_member or {}).get("applied_model") or (coord_member or {}).get("model") or ""),
        root_ws=r_ws, root_ws_kind=r_kind, root_task_title=goal_title or swarm_title, root_parent=root_parent,
        plan_tasks=plan_tasks, session_meta=session_meta, is_archived=is_arch, read_json_fn=_read_json_cached,
        collect_wf_file_fn=wf_file_fn, resolve_ws_fn=_resolve_agent_workspace, build_entry_fn=_build_entry_collect,
        read_transcript_fn=lambda c_cid, c_aid: _read_jsonl_incremental(b_dir / c_cid / ".system_generated" / "logs" / "transcript.jsonl", _TRANSCRIPT_CACHE, _new_transcript_acc, lambda a, o, _id=c_aid, _cid=c_cid: _apply_transcript_obj(a, o, _id, parent_cid=_cid)),
        include_events=include_events, window_start_step=window_start_step, window_started_at=tree_started_at, first_ts_fn=first_ts_fn,
    )
    session_mode = resolve_session_mode(raw_mode_hint, acc=root_acc)
    if session_mode == "continuous":
        phases_info = build_continuous_phases(agents=agents, signals=root_acc.get("continuous_signals"), is_archived=is_arch, root_phase_metrics=root_acc.get("continuous_metrics"), classify_fn=classify_agent_phase)
    else:
        phases_info = resolve_session_phases(wf_state, architect_state=architect_state, agents=agents, signals={**(root_acc.get("phase_signals") or {}), "has_session": True}, is_archived=is_arch, root_phase_metrics=root_acc.get("phase_metrics"))
    if include_events:
        all_events = ([dict(ev, agent_id=root_aid) if ev.get("agent_id") == "coordinator" else ev for ev in all_events] if (isolate_reused and not has_new_swarm) else [*all_events, *_read_board_events(sg / "swarm" / "board.jsonl", sg / "swarm" / "board.json")])
        all_events = sorted(all_events, key=lambda ev: str(ev.get("ts") or ""), reverse=True)[:MAX_RECENT_EVENTS]

    sc, tot_useful, tot_cache = Counter(a["status"] for a in agents), sum(a["useful_tokens"] for a in agents), sum(a["cache_read_tokens"] for a in agents)
    tot_prompt = sum(int(a.get("input_tokens") if a.get("input_tokens") is not None else a["useful_tokens"]) for a in agents) + tot_cache
    start_ts_list, last_ts_list = [str(a["started_at"]) for a in agents if a.get("started_at")], [str(a["last_ts"]) for a in agents if a.get("last_ts")]
    session_started_at = min(start_ts_list, key=lambda s: (parse_iso_ts(s) or datetime.max.replace(tzinfo=timezone.utc), s)) if start_ts_list else root_acc["first_ts"]
    session_last_ts = max(last_ts_list, key=lambda s: (parse_iso_ts(s) or datetime.min.replace(tzinfo=timezone.utc), s)) if last_ts_list else root_acc["last_ts"]
    st_dt, en_dt = parse_iso_ts(session_started_at), parse_iso_ts(session_last_ts)
    wall_clock_s = round(max(0.0, (en_dt - st_dt).total_seconds()), 1) if st_dt and en_dt else 0.0
    session_active_s = round(intervals_duration_s(merge_active_intervals([ivs for _, ivs in agent_ivs])), 1)
    for ag_e, ivs in (agent_ivs if st_dt is not None else ()):
        ag_e["active_spans"] = compact_active_spans(ivs, origin_s=st_dt.timestamp())
    sum_agent_active_s = round(sum(float(a.get("active_s") or 0.0) for a in agents), 1)
    sel_updated_at = str((sel_cap or {}).get("updated_at") or ("" if isolate_reused else (sel_rec.get("archived_at") or sel_rec.get("ended_at"))) or sel_meta.get("updated_at") or session_last_ts or "")
    session_ws_kind = _classify_workspace_kind(root_ws, root_cwd, root_ws=root_ws) if (root_cwd or (root_ws and root_ws != "workspace")) else r_kind
    root_useful = agents[0]["useful_tokens"] if agents else (root_acc["input_tokens"] + root_acc["output_tokens"])
    eff = finalize_efficiency(root_acc.get("eff_acc") or new_efficiency_acc(), root_useful_tokens=root_useful, total_useful_tokens=tot_useful)
    last_context_tokens = int(agents[0]["context_tokens"]) if (agents and agents[0]["context_tokens"]) else int(eff.get("last_context_tokens") or 0)
    ef = _eff_fields(eff, last_context_tokens)
    payload: dict[str, Any] = {
        "changed": True, "unchanged": False, "signature": sig, "available": True, "archive_only": False, "brain_dir": str(b_dir), "sessions": sessions_list,
        "session_started_at": session_started_at, "session_last_ts": session_last_ts, "session_mode": session_mode, "last_context_tokens": last_context_tokens, **ef,
        "selected_session": {
            "conversation_id": sel_cid, "session_key": sel_key_str,
            "label": str((sel_cap or {}).get("label") or ("" if isolate_reused else sel_rec.get("label")) or swarm_title or goal_title or f"session-{sel_cid[:8]}"),
            "project": root_ws, "workspace_kind": session_ws_kind, "captured": sel_cap is not None, "archived": is_arch, "recorded": bool((not isolate_reused and sel_rec) or is_arch),
            "detail_slug": "" if isolate_reused else str(sel_rec.get("detail_slug") or ""), "is_live": not is_arch, "archive_only": False,
            "category": str(selected.get("category") or ("archived" if is_arch else ("active" if sel_cap is not None else "recent"))),
            "updated_at": sel_updated_at, "start_step": (sel_cap or {}).get("start_step"), "hidden_subagents_count": hidden_subagents_count,
            "windowed": is_windowed, "full_conversation": bool(full_conversation), "swarm_title": swarm_title, "goal_title": goal_title,
            "last_step_index": root_acc["last_step_index"], "started_at": session_started_at, "session_started_at": session_started_at,
            "session_last_ts": session_last_ts, "last_ts": root_acc["last_ts"], "phases": phases_info["phases"], "current_phase": phases_info["current_phase"],
            "session_mode": session_mode, "last_context_tokens": last_context_tokens, **ef,
        },
        "agents": agents, "recent_events": all_events if include_events else [],
        "diaulos": build_live_diaulos(agent_diaulos_accs, diaulos_fs, self_cid=sel_cid),
        "summary": {"total_agents": len(agents), "active_agents": sc["active"], "waiting_agents": sc["waiting"], "done_agents": sc["done"], "error_agents": sc["error"], "useful_tokens": tot_useful, "cache_read_tokens": tot_cache, "cache_hit_pct": round((tot_cache / tot_prompt) * 100.0, 2) if tot_prompt > 0 else 0.0, "max_context_tokens": max((a["max_context_tokens"] for a in agents), default=0), "context_tokens": agents[0]["context_tokens"] if agents else 0, "last_context_tokens": last_context_tokens, "session_mode": session_mode, **ef, "thinking_est_tokens": sum(a["thinking_est_tokens"] for a in agents), "llm_calls": sum(a["llm_calls"] for a in agents), "tool_calls": sum(a["tool_calls"] for a in agents), "error_count": sum(a["error_count"] for a in agents), "duration_s": session_active_s, "active_s": session_active_s, "wall_clock_s": wall_clock_s, "sum_agent_active_s": sum_agent_active_s, "session_started_at": session_started_at, "session_last_ts": session_last_ts, "background_tasks": root_task_logs_count},
        "workflow": wf_slim, "phases": phases_info["phases"], "current_phase": phases_info["current_phase"],
    }
    return enforce_payload_budget(payload, ("recent_events", "agents", "sessions"), max_bytes=MAX_PAYLOAD_BYTES)


__all__ = ["LIVE_GRAVITY_RECENT_WINDOW_S", "LIVE_RECENT_WINDOW_S", "MAX_AGENT_EVENTS", "MAX_BOARD_EVENTS", "MAX_CACHE_ENTRIES", "MAX_PAYLOAD_BYTES", "MAX_RECENT_EVENTS", "MAX_ROOT_SESSIONS", "get_live_cache_stats", "get_live_session_state", "invalidate_spi_view_cache", "reset_live_cache"]
