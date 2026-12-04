"""Pure Brain session discovery, Gravity multi-agent prioritization, and collision archive helpers."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any, Callable, Optional, Sequence

from _shared.path_safety import is_symlink_or_junction
from _shared.transcript_reader import is_worktree_path, normalize_user_prompt, parse_iso_ts
from dashboard.providers import read_json_ro
from dashboard.providers.live_progress import find_cycle_root_overrides

MAX_ROOT_SESSIONS, LIVE_RECENT_WINDOW_S, LIVE_GRAVITY_RECENT_WINDOW_S = 25, 6 * 3600, 48 * 3600
_UUID_LIKE_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F-]{12,}$|^[A-Za-z0-9._-]{4,80}$")
_SUB_TS_KEYS = ("createdAt", "startedAt", "created_at", "started_at")
_MEM_TS_KEYS = ("created_at", "started_at", "joined_at")
_GRAVITY_METRICS_CMD_RE = re.compile(r"^/gravity-metrics(?::gravity-metrics)?(?:\s|$)", re.IGNORECASE)
_GRAVITY_BRIDGE_CMD_RE = re.compile(r"^/gravity-bridge(?::gravity-bridge)?(?:\s|$)", re.IGNORECASE)
_GRAVITY_CORE_ONLY_RE = re.compile(r"^/gravity(?::gravity)?(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_GRAVITY_ARCH_ONLY_RE = re.compile(r"^/gravity-architect(?::gravity-architect)?(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_GRAVITY_WF_ONLY_RE = re.compile(r"^/gravity-workflow(?::gravity-workflow)?(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_GRAVITY_CONSULTATIVE_SUBCMDS = frozenset({"status", "doctor", "dashboard", "modules", "help", "overview"})
_GRAVITY_ARCH_CONSULTATIVE_SUBCMDS = frozenset({"init", "add", "sync", "status", "archive", "audit", "help"})
_GRAVITY_WF_CONSULTATIVE_SUBCMDS = frozenset({"status", "evals", "init", "help"})
_GRAVITY_WF_MODE_PREFIXES = frozenset({"evo", "quick", "standard", "deep"})
_GRAVITY_WF_PREFIXES = _GRAVITY_WF_MODE_PREFIXES | frozenset({"--no-verify", "unsafe", "slow", "fast"})
_GRAVITY_PROMPT_SPECS = (
    (_GRAVITY_CORE_ONLY_RE, _GRAVITY_CONSULTATIVE_SUBCMDS, False),
    (_GRAVITY_ARCH_ONLY_RE, _GRAVITY_ARCH_CONSULTATIVE_SUBCMDS, False),
    (_GRAVITY_WF_ONLY_RE, _GRAVITY_WF_CONSULTATIVE_SUBCMDS, True),
)


def is_gravity_session_prompt(raw: str) -> bool:
    """Return True when raw prompt invokes a non-consultative Gravity command."""
    txt = normalize_user_prompt(raw if isinstance(raw, str) else str(raw or ""))
    if not txt or _GRAVITY_METRICS_CMD_RE.match(txt):
        return False
    if _GRAVITY_BRIDGE_CMD_RE.match(txt):
        return True
    for pattern, excluded, allow_prefixes in _GRAVITY_PROMPT_SPECS:
        if (m := pattern.match(txt)) is not None:
            tokens = [t.lower() for t in (m.group(1) or "").split()]
            if not allow_prefixes:
                return bool(tokens) and tokens[0] not in excluded
            idx = 0
            while idx < len(tokens) and tokens[idx] in _GRAVITY_WF_PREFIXES:
                idx += 1
            rem = tokens[idx:]
            return any(t in _GRAVITY_WF_MODE_PREFIXES for t in tokens) if not rem else (rem[0] not in excluded)
    return False


_GRAVITY_CMD_AFTER_LOCK = threading.RLock()
_GRAVITY_CMD_AFTER_CACHE: OrderedDict[tuple[Any, ...], bool] = OrderedDict()
_MAX_GRAVITY_CMD_CACHE = 256


def reset_gravity_cmd_cache() -> None:
    """Clear the bounded LRU cache used by `transcript_has_gravity_cmd_after`."""
    with _GRAVITY_CMD_AFTER_LOCK:
        _GRAVITY_CMD_AFTER_CACHE.clear()


def parse_gravity_user_input(raw_line: bytes) -> Optional[dict[str, Any]]:
    """Return parsed dict if `raw_line` is a Gravity USER_INPUT transcript record, else None."""
    if b"gravity" not in raw_line.lower() or b"USER_INPUT" not in raw_line:
        return None
    line = raw_line.decode("utf-8", errors="replace").lstrip("\ufeff").strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    if isinstance(obj, dict) and obj.get("type") == "USER_INPUT" and is_gravity_session_prompt(obj.get("content")):
        return obj
    return None


def transcript_has_gravity_cmd_after(
    path: Path,
    *,
    after_epoch: Optional[float] = None,
    after_step: Optional[int] = None,
) -> bool:
    """Return True when transcript JSONL has a Gravity USER_INPUT after `after_step` or `after_epoch`."""
    if is_symlink_or_junction(path) or not path.is_file():
        return False
    try:
        st = path.stat()
    except OSError:
        return False
    try:
        resolved_key = str(path.resolve())
    except OSError:
        resolved_key = str(path)
    step_bound = after_step if (isinstance(after_step, int) and not isinstance(after_step, bool) and after_step >= 0) else None
    epoch_bound = float(after_epoch) if (isinstance(after_epoch, (int, float)) and not isinstance(after_epoch, bool)) else None
    cache_key = (resolved_key, int(st.st_ino), int(st.st_size), int(st.st_mtime_ns), step_bound, epoch_bound)
    with _GRAVITY_CMD_AFTER_LOCK:
        if cache_key in _GRAVITY_CMD_AFTER_CACHE:
            _GRAVITY_CMD_AFTER_CACHE.move_to_end(cache_key)
            return _GRAVITY_CMD_AFTER_CACHE[cache_key]
    try:
        raw = path.read_bytes()
    except OSError:
        return False
    found = False
    if b"gravity" in raw.lower():
        for ln in raw.splitlines():
            if (obj := parse_gravity_user_input(ln)) is None:
                continue
            if step_bound is None and epoch_bound is None:
                found = True
                break
            step_idx = obj.get("step_index")
            if step_bound is not None and isinstance(step_idx, int) and not isinstance(step_idx, bool):
                if step_idx > step_bound:
                    found = True
                    break
                continue
            if epoch_bound is not None and (dt := parse_iso_ts(obj.get("created_at"))) is not None and dt.timestamp() > epoch_bound:
                found = True
                break
    with _GRAVITY_CMD_AFTER_LOCK:
        _GRAVITY_CMD_AFTER_CACHE[cache_key] = found
        _GRAVITY_CMD_AFTER_CACHE.move_to_end(cache_key)
        while len(_GRAVITY_CMD_AFTER_CACHE) > _MAX_GRAVITY_CMD_CACHE:
            _GRAVITY_CMD_AFTER_CACHE.popitem(last=False)
    return found


def transcript_has_gravity_cmd(path: Path) -> bool:
    """Return True when transcript JSONL contains at least one Gravity USER_INPUT command."""
    return transcript_has_gravity_cmd_after(path)


def is_archived_record_gravity(rec: Any) -> bool:
    """Return True when an archived/recorded metadata entry represents a Gravity session (or lacks filter keys)."""
    if not isinstance(rec, dict):
        return False
    user_inputs = rec.get("user_inputs")
    if isinstance(user_inputs, (int, float)) and not isinstance(user_inputs, bool) and user_inputs <= 0:
        return False
    feats = rec.get("features_used")
    window_mode = str(rec.get("window_mode") or "").strip().lower()
    if isinstance(feats, (list, tuple)) and "gravity" not in {str(f).strip().lower() for f in feats} and window_mode != "gravity_session":
        return False
    return True


def max_item_epoch(item: dict[str, Any], fallback_ts: str = "") -> Optional[float]:
    """Return latest UNIX epoch found on `ended_at`/`archived_at`/`updated_at` or `fallback_ts`."""
    epochs = [dt.timestamp() for k in ("ended_at", "archived_at", "updated_at") if (dt := parse_iso_ts(item.get(k))) is not None]
    return max(epochs) if epochs else (dt_fb.timestamp() if (dt_fb := parse_iso_ts(fallback_ts)) is not None else None)


def is_candidate_archived(
    rcid: str,
    mtime_ns: int,
    active_captures: dict[str, Any],
    archived_map: dict[str, tuple[str, Optional[float]]],
    *,
    tpath: Optional[Path] = None,
    after_step: Optional[int] = None,
) -> bool:
    """Return True when a brain candidate is archived and not actively captured."""
    if rcid in active_captures or (hist := archived_map.get(rcid)) is None or hist[0] != "archived":
        return False
    if hist[1] is None or (mtime_ns / 1e9) <= (hist[1] + 60.0):
        return True
    if tpath is not None:
        return not transcript_has_gravity_cmd_after(tpath, after_epoch=hist[1], after_step=after_step)
    return False


def synthetic_archive_root(cid: str, entry: Optional[dict[str, Any]] = None, *, session_key: str = "") -> dict[str, Any]:
    """Build an `archive_only=True` synthetic session root entry."""
    meta = entry if isinstance(entry, dict) else {}
    ep = max_item_epoch(meta)
    return {
        "cid": cid, "session_key": session_key or cid, "dir": None, "sg": None,
        "mtime_ns": int(ep * 1e9) if ep is not None else 0, "archived": True, "archive_only": True, "category": "archived", "rec_meta": meta,
    }


def append_explicit_root(combined: list[dict[str, Any]], item: dict[str, Any]) -> list[dict[str, Any]]:
    """Append `item` to `combined` when its `session_key` (or `cid`) is not already present."""
    key = str(item.get("session_key") or item["cid"])
    if any(str(r.get("session_key") or r["cid"]) == key for r in combined):
        return combined
    return [*(combined[: MAX_ROOT_SESSIONS - 1] if len(combined) >= MAX_ROOT_SESSIONS else combined), item]


def _default_read_json(path: Path) -> Any:
    return None if (is_symlink_or_junction(path) or not path.is_file()) else read_json_ro(path)[0]


def _iter_sg_files(sg: Path, sub_name: str, pred: Callable[[Path], bool]) -> list[Path]:
    d = sg / sub_name
    if is_symlink_or_junction(d) or not d.is_dir():
        return []
    try:
        return sorted((p for p in d.iterdir() if not is_symlink_or_junction(p) and pred(p)), key=lambda p: p.name)
    except OSError:
        return []


def _read_members_and_subagents(sg: Path, rjson: Callable[[Path], Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    m_file = sg / "swarm" / "members.json"
    mdata = rjson(m_file) if m_file.is_file() and not is_symlink_or_junction(m_file) else None
    members_map = {str(k): v for k, v in mdata["members"].items() if isinstance(v, dict)} if isinstance(mdata, dict) and isinstance(mdata.get("members"), dict) else {}
    sub_map = {scid: sd for sf in _iter_sg_files(sg, "subagents", lambda p: p.suffix == ".json") if isinstance((sd := rjson(sf)), dict) and (scid := str(sd.get("conversationId") or sf.stem).strip())}
    return members_map, sub_map


def _collect_wf_children(sg: Path, cid: str, collect_wf_file_fn: Optional[Callable[[Path, str, bool], dict[str, dict[str, Any]]]]) -> dict[str, dict[str, Any]]:
    wf_refs: dict[str, dict[str, Any]] = {}
    if collect_wf_file_fn is None:
        return wf_refs
    for sub_name, is_msg, pred in (("tasks", False, lambda p: p.name.lower().startswith("task-") and p.suffix.lower() == ".log"), ("messages", True, lambda p: p.suffix.lower() == ".json" and p.name.lower() != "read.json")):
        for fp in _iter_sg_files(sg, sub_name, pred):
            for ref in collect_wf_file_fn(fp, cid, is_msg).values():
                wf_refs.setdefault(ref["cid"], ref)
    return wf_refs


def _extract_spawn_step(sdata: Optional[dict[str, Any]], wf: Optional[dict[str, Any]]) -> Optional[int]:
    for src, keys in ((sdata, ("spawnStepIndex", "spawn_step_index", "spawn_step")), (wf, ("spawn_step",))):
        if isinstance(src, dict):
            for key in keys:
                if isinstance((val := src.get(key)), int) and not isinstance(val, bool):
                    return val
    return None


def count_hidden_window_children(
    brain_dir: Path, root_cid: str, *, window_start_step: int = 0, window_started_at: str = "", root_first_ts: str = "",
    read_json_fn: Optional[Callable[[Path], Any]] = None,
    collect_wf_file_fn: Optional[Callable[[Path, str, bool], dict[str, dict[str, Any]]]] = None,
    first_ts_fn: Optional[Callable[[str], str]] = None,
    collect_transcript_wf_fn: Optional[Callable[[Path, str], frozenset[str]]] = None,
) -> int:
    """Count direct subagents/workers/workflow children of `root_cid` filtered out by the active window."""
    if window_start_step <= 0 and not window_started_at:
        return 0
    win_dt = parse_iso_ts(window_started_at) if window_started_at else (parse_iso_ts(root_first_ts) if window_start_step > 0 else None)
    sg = brain_dir / root_cid / ".system_generated"
    if (window_start_step <= 0 and win_dt is None) or is_symlink_or_junction(sg) or not sg.is_dir():
        return 0
    members_map, sub_map = _read_members_and_subagents(sg, read_json_fn or _default_read_json)
    wf_refs = _collect_wf_children(sg, root_cid, collect_wf_file_fn)
    tr_cids = sorted(collect_transcript_wf_fn(sg / "logs" / "transcript.jsonl", root_cid)) if collect_transcript_wf_fn else []
    specs = [
        *((mcid, m_info, sub_map.get(mcid), wf_refs.get(mcid)) for m_name, m_info in members_map.items() if m_name != "coordinator" and (mcid := str(m_info.get("conversation_id") or "").strip())),
        *((scid, None, sd, wf_refs.get(scid)) for scid, sd in sub_map.items()),
        *((wcid, None, None, wref) for wcid, wref in wf_refs.items()),
        *((tcid, None, None, None) for tcid in tr_cids),
    ]
    seen, hidden = {root_cid}, 0
    for ccid, m_info, sdata, wf_ref in specs:
        if not ccid or ccid in seen:
            continue
        seen.add(ccid)
        spawn_step = _extract_spawn_step(sdata, wf_ref)
        if window_start_step > 0 and isinstance(spawn_step, int) and spawn_step < window_start_step:
            hidden += 1
            continue
        if win_dt is not None and not (isinstance(spawn_step, int) and window_start_step > 0 and spawn_step >= window_start_step):
            dt = next((d for src, keys in ((sdata, _SUB_TS_KEYS), (m_info, _MEM_TS_KEYS)) if isinstance(src, dict) for k in keys if (d := parse_iso_ts(src.get(k))) is not None), None)
            if dt is None and first_ts_fn and (raw_ts := first_ts_fn(ccid)):
                dt = parse_iso_ts(raw_ts)
            if dt is not None and dt < win_dt:
                hidden += 1
    return hidden


def _resolve_after_step(cid: str, recent_arch_by_cid: dict[str, dict[str, Any]], recorded_by_cid: Optional[dict[str, Any]]) -> Optional[int]:
    steps: list[int] = []
    for rec in (recent_arch_by_cid.get(cid), recorded_by_cid.get(cid) if isinstance(recorded_by_cid, dict) else None):
        if isinstance(rec, dict):
            val = rec.get("root_last_step_index")
            if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                steps.append(val)
    return max(steps) if steps else None


def _is_explicit_cid(cid: str, q_cid: str) -> bool:
    return bool(q_cid and cid.lower().startswith(q_cid))


def _is_session_masked(
    cid: str,
    mtime_ns: int,
    *,
    active_captures: dict[str, Any],
    q_cid: str,
    cleared_before_epoch: Optional[float],
    suppressed_map: dict[str, float],
) -> bool:
    if cid in active_captures or _is_explicit_cid(cid, q_cid):
        return False
    epoch_s = mtime_ns / 1e9
    if cleared_before_epoch is not None and epoch_s <= cleared_before_epoch:
        return True
    sup_cutoff = suppressed_map.get(cid)
    return sup_cutoff is not None and epoch_s <= sup_cutoff


def discover_brain_sessions(
    brain_root: Path, active_captures: dict[str, Any], session_meta: dict[str, Any], archived_map: dict[str, tuple[str, Optional[float]]], *,
    recent_archived: Sequence[dict[str, Any]] = (), recorded_by_cid: Optional[dict[str, Any]] = None, explicit_cid: str = "",
    cleared_before_epoch: Optional[float] = None, suppressed_cids: Optional[dict[str, float]] = None,
    read_json_fn: Optional[Callable[[Path], Any]] = None,
    collect_wf_file_fn: Optional[Callable[[Path, str, bool], dict[str, dict[str, Any]]]] = None,
    collect_transcript_wf_fn: Optional[Callable[[Path, str], frozenset[str]]] = None,
    has_gravity_cmd_fn: Optional[Callable[[Path], bool]] = None,
    first_ts_fn: Optional[Callable[[str], str]] = None, now_s: Optional[float] = None,
) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    """Discover Brain root sessions, prioritizing Gravity signals (<6h), multi-agents (<=48h), and collision archives."""
    q_cid, cur_now = explicit_cid.strip().lower(), (float(now_s) if now_s is not None else datetime.now(timezone.utc).timestamp())
    cbe = float(cleared_before_epoch) if isinstance(cleared_before_epoch, (int, float)) and not isinstance(cleared_before_epoch, bool) else None
    sup_map: dict[str, float] = {
        str(k).strip(): float(v)
        for k, v in (suppressed_cids or {}).items()
        if str(k).strip() and isinstance(v, (int, float)) and not isinstance(v, bool)
    } if isinstance(suppressed_cids, dict) else {}
    rjson = read_json_fn or _default_read_json
    raw_recent_arch_entries = [e for e in recent_archived if isinstance(e, dict) and str(e.get("conversation_id") or "").strip()]
    raw_recent_arch_cids = {str(e["conversation_id"]).strip() for e in raw_recent_arch_entries}
    recent_arch_entries = [e for e in raw_recent_arch_entries if is_archived_record_gravity(e)]
    recent_arch_cids = {str(e["conversation_id"]).strip() for e in recent_arch_entries}
    recent_arch_by_cid: dict[str, dict[str, Any]] = {}
    for e in recent_arch_entries:
        ecid = str(e["conversation_id"]).strip()
        if (prev_e := recent_arch_by_cid.get(ecid)) is None or (max_item_epoch(e) or float("-inf")) >= (max_item_epoch(prev_e) or float("-inf")):
            recent_arch_by_cid[ecid] = e

    child_cids, strong_child_cids, edges, candidates = set(), set(), {}, []
    if not is_symlink_or_junction(brain_root) and brain_root.is_dir():
        try:
            entries = list(brain_root.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if is_symlink_or_junction(entry) or not entry.is_dir() or not _UUID_LIKE_RE.match(entry.name):
                continue
            cid, sg = entry.name, entry / ".system_generated"
            if is_symlink_or_junction(sg) or not sg.is_dir():
                continue
            members_map, sub_map = _read_members_and_subagents(sg, rjson)
            strong_ids = {scid for scid in sub_map if scid != cid} | {mcid for m in members_map.values() if (mcid := str(m.get("conversation_id") or "").strip()) not in ("", cid)}
            if strong_ids:
                node_edges = edges.setdefault(cid, set())
                child_cids.update(strong_ids); strong_child_cids.update(strong_ids); node_edges.update(strong_ids)
            tpath, members_file = sg / "logs" / "transcript.jsonl", sg / "swarm" / "members.json"
            mtime_ns = max((p.stat().st_mtime_ns for p in (tpath, members_file, sg / "swarm" / "board.jsonl", entry) if p.exists()), default=0)
            age_s = (cur_now - (mtime_ns / 1e9)) if mtime_ns > 0 else float("inf")
            within_6h, within_48h = mtime_ns > 0 and age_s <= LIVE_RECENT_WINDOW_S, mtime_ns > 0 and age_s <= LIVE_GRAVITY_RECENT_WINDOW_S
            explicit_hit = bool(q_cid and cid.lower().startswith(q_cid))
            if not (within_48h or cid in active_captures or cid in recent_arch_cids or explicit_hit):
                continue
            has_multi_agent = bool(sub_map) or bool(members_map)
            if not (within_6h or has_multi_agent or cid in active_captures or cid in recent_arch_cids or explicit_hit):
                continue
            has_transcript = tpath.is_file() and not is_symlink_or_junction(tpath)
            rec_entry = recorded_by_cid.get(cid) if isinstance(recorded_by_cid, dict) else None
            has_rec_entry = isinstance(rec_entry, dict)
            rec_is_gravity = has_rec_entry and is_archived_record_gravity(rec_entry)
            arch_is_gravity = cid in recent_arch_cids
            explicitly_non_gravity = (has_rec_entry or cid in raw_recent_arch_cids) and not (rec_is_gravity or arch_is_gravity)
            is_known_gravity = (cid in active_captures) or arch_is_gravity or rec_is_gravity or ((cid in archived_map) and not explicitly_non_gravity)
            is_gravity = is_known_gravity or (has_transcript and bool((has_gravity_cmd_fn or transcript_has_gravity_cmd)(tpath)))
            if not (is_gravity or explicit_hit):
                continue
            wf_ids = _collect_wf_children(sg, cid, collect_wf_file_fn).keys()
            if wf_ids:
                node_edges = edges.setdefault(cid, set())
                child_cids.update(wf_ids); node_edges.update(wf_ids)
            if has_transcript and collect_transcript_wf_fn is not None:
                tr_ids = collect_transcript_wf_fn(tpath, cid)
                if tr_ids:
                    node_edges = edges.setdefault(cid, set())
                    child_cids.update(tr_ids); node_edges.update(tr_ids)
            if has_transcript or cid in active_captures:
                candidates.append({"cid": cid, "session_key": cid, "dir": entry, "sg": sg, "mtime_ns": mtime_ns, "has_multi_agent": has_multi_agent})

    if any(c in edges for cs in edges.values() for c in cs):
        child_cids -= find_cycle_root_overrides(edges, strong_child_cids, first_ts_fn or (lambda _c: ""))
    roots = sorted([
        {
            **it,
            "archived": is_candidate_archived(
                it["cid"], int(it["mtime_ns"]), active_captures, archived_map,
                tpath=it["sg"] / "logs" / "transcript.jsonl",
                after_step=_resolve_after_step(it["cid"], recent_arch_by_cid, recorded_by_cid),
            ),
        }
        for it in candidates
        if it["cid"] not in child_cids and not (it["cid"] not in active_captures and is_worktree_path((session_meta.get(it["cid"]) or {}).get("cwd")) and not (it["sg"] / "swarm").is_dir() and not (it["sg"] / "subagents").is_dir())
    ], key=lambda r: (-int(r["mtime_ns"]), r["cid"]))

    candidates_by_cid = {r["cid"]: r for r in roots}
    active_roots = [{**r, "category": "active", "archive_only": False, "session_key": r["cid"]} for r in roots if not r["archived"] and r["cid"] in active_captures]
    recent_roots = sorted(
        [
            {**r, "category": "recent", "archive_only": False, "session_key": r["cid"]}
            for r in roots
            if not r["archived"]
            and r["cid"] not in active_captures
            and r["mtime_ns"] > 0
            and ((cur_now - (r["mtime_ns"] / 1e9)) <= LIVE_RECENT_WINDOW_S or (r.get("has_multi_agent") and (cur_now - (r["mtime_ns"] / 1e9)) <= LIVE_GRAVITY_RECENT_WINDOW_S))
            and not _is_session_masked(r["cid"], int(r["mtime_ns"]), active_captures=active_captures, q_cid=q_cid, cleared_before_epoch=cbe, suppressed_map=sup_map)
        ],
        key=lambda r: ((0 if (r.get("has_multi_agent") or r["cid"] in session_meta) else 1) if (cur_now - (r["mtime_ns"] / 1e9)) <= LIVE_RECENT_WINDOW_S else 2, -int(r["mtime_ns"]), r["cid"]),
    )
    seen_live = {r["cid"] for r in active_roots} | {r["cid"] for r in recent_roots}
    archived_roots = [
        {**r, "category": "archived", "archive_only": False, "session_key": r["cid"]}
        for r in roots
        if r["archived"]
        and r["cid"] not in seen_live
        and (r["cid"] not in sup_map or _is_explicit_cid(r["cid"], q_cid))
        and (r["cid"] in recent_arch_cids or (r["mtime_ns"] > 0 and (cur_now - (r["mtime_ns"] / 1e9)) <= LIVE_RECENT_WINDOW_S))
    ]
    seen_arch, seen_keys = {r["cid"] for r in archived_roots}, {str(r["session_key"]) for r in archived_roots}
    for entry in recent_arch_entries:
        rcid, slug = str(entry["conversation_id"]).strip(), str(entry.get("detail_slug") or "").strip()
        if rcid in child_cids:
            continue
        if rcid in sup_map and not _is_explicit_cid(rcid, q_cid):
            continue
        if rcid in seen_live:
            if slug and slug != rcid and slug not in seen_keys:
                archived_roots.append(synthetic_archive_root(rcid, entry, session_key=slug)); seen_keys.add(slug)
            continue
        if rcid in seen_arch:
            continue
        if (cand := candidates_by_cid.get(rcid)) is None:
            archived_roots.append(synthetic_archive_root(rcid, entry)); seen_arch.add(rcid); seen_keys.add(rcid)
        elif cand["archived"]:
            archived_roots.append({**cand, "archived": True, "archive_only": False, "category": "archived", "session_key": rcid}); seen_arch.add(rcid); seen_keys.add(rcid)
    archived_roots.sort(key=lambda r: (-max(int(r.get("mtime_ns") or 0), int((max_item_epoch(r.get("rec_meta") or recent_arch_by_cid.get(r["cid"]) or {}) or 0) * 1e9)), str(r.get("session_key") or r["cid"])))
    combined = (active_roots + recent_roots + archived_roots)[:MAX_ROOT_SESSIONS]

    if not q_cid:
        return combined, (combined[0] if combined else None)
    match = (
        next((r for r in combined if str(r.get("session_key") or r["cid"]).lower() == q_cid), None)
        or next((r for r in combined if r["cid"].lower() == q_cid), None)
        or next((r for r in combined if str((r.get("rec_meta") or {}).get("detail_slug") or "").strip().lower() == q_cid), None)
        or next((r for r in combined if str(r.get("session_key") or r["cid"]).lower().startswith(q_cid) or r["cid"].lower().startswith(q_cid)), None)
    )
    if match is not None:
        return combined, match
    if (dm := next((c for c in candidates if c["cid"].lower() == q_cid), None) or next((c for c in sorted(candidates, key=lambda it: (-int(it["mtime_ns"]), it["cid"])) if c["cid"].lower().startswith(q_cid)), None)) is not None:
        is_arch = is_candidate_archived(
            dm["cid"], int(dm["mtime_ns"]), active_captures, archived_map,
            tpath=dm["sg"] / "logs" / "transcript.jsonl",
            after_step=_resolve_after_step(dm["cid"], recent_arch_by_cid, recorded_by_cid),
        )
        enriched = {**dm, "archived": is_arch, "archive_only": False, "category": "archived" if is_arch else ("active" if dm["cid"] in active_captures else "recent")}
        return append_explicit_root(combined, enriched), enriched
    if (arch_hit := next((e for e in recent_arch_entries if str(e.get("detail_slug") or "").strip().lower() == q_cid), None)) is not None:
        rcid, slug = str(arch_hit["conversation_id"]).strip(), str(arch_hit.get("detail_slug") or "").strip()
        syn = synthetic_archive_root(rcid, arch_hit, session_key=slug if (slug and rcid in seen_live) else rcid)
        return append_explicit_root(combined, syn), syn
    if isinstance(recorded_by_cid, dict):
        rec_hit = next(((str(rcid), rm) for rcid, rm in recorded_by_cid.items() if isinstance(rm, dict) and (str(rcid).lower() == q_cid or str(rm.get("detail_slug") or "").strip().lower() == q_cid)), None)
        if rec_hit is None:
            prefs = sorted(((str(rcid), rm) for rcid, rm in recorded_by_cid.items() if isinstance(rm, dict) and str(rcid).lower().startswith(q_cid)), key=lambda kv: (-(max_item_epoch(kv[1]) or float("-inf")), kv[0]))
            rec_hit = prefs[0] if prefs else None
        if rec_hit is not None:
            rcid, rm = rec_hit
            slug = str(rm.get("detail_slug") or "").strip()
            syn = synthetic_archive_root(rcid, rm, session_key=slug if (slug and slug.lower() == q_cid and rcid in seen_live) else rcid)
            return append_explicit_root(combined, syn), syn
    return combined, None


__all__ = [
    "LIVE_GRAVITY_RECENT_WINDOW_S", "LIVE_RECENT_WINDOW_S", "MAX_ROOT_SESSIONS",
    "append_explicit_root", "count_hidden_window_children", "discover_brain_sessions",
    "is_archived_record_gravity", "is_candidate_archived", "is_gravity_session_prompt", "max_item_epoch",
    "parse_gravity_user_input", "reset_gravity_cmd_cache", "synthetic_archive_root", "transcript_has_gravity_cmd", "transcript_has_gravity_cmd_after",
]
