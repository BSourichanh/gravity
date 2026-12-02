"""Pure 4-phase classification and incremental root metrics ventilation (100% stdlib)."""

from __future__ import annotations

import re
from typing import Any, Callable, Optional, Sequence

from _shared.transcript_reader import normalize_user_prompt, parse_iso_ts, strip_file_uri

CYCLE_PHASES: tuple[tuple[str, str], ...] = (("conception", "Conception"), ("planification", "Planification"), ("production", "Production"), ("validation", "Validation"))
PHASE_IDS: tuple[str, ...] = ("conception", "planification", "production", "validation")
PHASE_INDEX: dict[str, int] = {pid: idx for idx, pid in enumerate(PHASE_IDS)}
SESSION_MODES: tuple[str, ...] = ("cycle", "continuous")
COMPACT_CONTEXT_THRESHOLD: int = 250_000
MAX_PHASE_STEP_DELTA_S = 120.0

_PHASE_ALIASES: dict[str, str] = {
    "conception": "conception", "concept": "conception", "spec": "conception", "specs": "conception",
    "design": "conception", "discovery": "conception", "research": "conception",
    "planification": "planification", "plan": "planification", "planning": "planification",
    "production": "production", "prod": "production", "build": "production", "building": "production",
    "validation": "validation", "val": "validation", "verify": "validation", "verif": "validation",
    "verification": "validation", "review": "validation", "cloture": "validation",
}
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9_]+")
_WRITE_TOOLS: frozenset[str] = frozenset({"edit_file", "write_file", "replace_file_content", "multi_replace_file_content", "write_to_file"})
_VALIDATION_DOC_BASENAMES: frozenset[str] = frozenset({"changelog.md", "ecosystem.md", "roadmap.md"})
_VALIDATION_CMD_RE = re.compile(
    r"\b(?:validate\.py|audit_ecosystem\.py|sync_shared\.py|ecosystem_install\.py|test_unit\.py|unittest|pytest|cargo\s+test|npm\s+test)\b"
    r"|sync_tracking\.py[^\n]*--ack-editorial",
    re.IGNORECASE,
)
_PLAN_CMD_RE = re.compile(r"\bwaves\.py\b", re.IGNORECASE)
_PLAN_PROMPT_RE = re.compile(r"^/(?:plan(?::[a-z0-9_-]+)?|gravity-architect(?::gravity-architect)?\s+(?:handoff|tasks?|plan))\b", re.IGNORECASE)
_CONCEPTION_PROMPT_RE = re.compile(r"^/gravity-architect(?::gravity-architect)?(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_ARCH_EXCLUDED_SUBCMDS: frozenset[str] = frozenset({"init", "add", "sync", "status", "archive", "audit", "help"})
_GRAVITY_WF_ONLY_RE = re.compile(r"^/gravity-workflow(?::gravity-workflow)?(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_WF_EXCLUDED_SUBCMDS: frozenset[str] = frozenset({"status", "evals", "init", "help"})
_WF_MODE_PREFIXES: frozenset[str] = frozenset({"evo", "quick", "standard", "deep"})
_WF_PREFIXES: frozenset[str] = _WF_MODE_PREFIXES | frozenset({"--no-verify", "unsafe", "slow", "fast"})
_SWARM_PROMPT_RE = re.compile(r"^/swarm(?::[a-z0-9_-]+)?(?:\s|$)", re.IGNORECASE)
_GOAL_PROMPT_RE = re.compile(r"^/goal(?::[a-z0-9_-]+)?(?:\s|$)", re.IGNORECASE)
_BRIDGE_CMD_RE = re.compile(r"\bbridge\.py\s+send\b", re.IGNORECASE)
_CONCEPTION_TOOLS: frozenset[str] = frozenset({"read_file", "view_file", "grep_search", "find_by_name", "list_dir", "ask_question", "search_web", "read_url_content"})
_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL | re.IGNORECASE)
_OWN_TASK_SENDER_RE = re.compile(r"\bsender=[^\s]+/task-\d+\b")


def normalize_session_mode(raw: Any, *, default: str = "cycle") -> str:
    """Normalize a session mode into `'cycle'` or `'continuous'` (defaults to `'cycle'`)."""
    cleaned = str(raw or "").strip().lower()
    if cleaned in SESSION_MODES:
        return cleaned
    return default if default in SESSION_MODES else "cycle"


def normalize_phase_id(raw: Any) -> str:
    """Normalize a phase name or alias into one of the 4 canonical phase IDs, or ''."""
    cleaned = str(raw or "").strip().lower()
    if not cleaned:
        return ""
    if cleaned in _PHASE_ALIASES:
        return _PHASE_ALIASES[cleaned]
    for tok in _TOKEN_SPLIT_RE.split(cleaned):
        if tok in _PHASE_ALIASES:
            return _PHASE_ALIASES[tok]
    return ""


def new_phase_signals() -> dict[str, Any]:
    """Return a fresh phase signal accumulator dict."""
    return {"conception": False, "planification": False, "production": False, "validation": False, "last_phase": "", "has_session": False}


def new_phase_metrics() -> dict[str, dict[str, Any]]:
    """Return a fresh per-phase root metrics dict."""
    return {pid: {"tokens": 0, "useful_tokens": 0, "llm_calls": 0, "duration_s": 0.0} for pid in PHASE_IDS}


def classify_write_phase(raw_path: str) -> str:
    """Map a written file path to its lifecycle phase."""
    norm = strip_file_uri(raw_path).replace("\\", "/").strip().lower()
    if not norm:
        return ""
    if "/specs/" in norm or norm.startswith("specs/"):
        return ""
    if "/tasks/" in norm or norm.startswith("tasks/"):
        return "planification"
    base = norm.rsplit("/", 1)[-1]
    if base in _VALIDATION_DOC_BASENAMES or any(seg in norm for seg in ("/audits/", "/docs/", "/tracking/")) or norm.startswith(("audits/", "docs/", "tracking/")):
        return "validation"
    return "production"


def classify_tool_phase(name: str, args: Any) -> str:
    """Map a tool invocation `(name, args)` to a lifecycle phase, or ''."""
    lname = name.lower()
    if lname in _WRITE_TOOLS and isinstance(args, dict):
        for key in ("Path", "path", "TargetFile", "file_path"):
            if isinstance(args.get(key), str) and args[key].strip():
                return classify_write_phase(args[key])
        return "production"
    if lname in ("run_command", "execute_command") and isinstance(args, dict):
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        if _VALIDATION_CMD_RE.search(cmd):
            return "validation"
        return "planification" if _PLAN_CMD_RE.search(cmd) else ""
    if lname in ("update_steps", "exit_plan_mode"):
        return "planification"
    return "production" if lname in ("swarm", "run_workflow") else ""


def _extract_user_prompt(raw: str) -> str:
    req_m = _USER_REQ_RE.search(raw)
    return normalize_user_prompt(req_m.group(1) if req_m else raw)


def _is_non_consultative_arch(text: str) -> bool:
    if (m := _CONCEPTION_PROMPT_RE.match(text)) is None:
        return False
    tokens = [t.lower() for t in (m.group(1) or "").split()]
    return bool(tokens) and tokens[0] not in _ARCH_EXCLUDED_SUBCMDS


def _is_non_consultative_wf(text: str) -> bool:
    if (m := _GRAVITY_WF_ONLY_RE.match(text)) is None:
        return False
    tokens = [t.lower() for t in (m.group(1) or "").split()]
    idx = 0
    while idx < len(tokens) and tokens[idx] in _WF_PREFIXES:
        idx += 1
    rem = tokens[idx:]
    return any(t in _WF_MODE_PREFIXES for t in tokens) if not rem else (rem[0] not in _WF_EXCLUDED_SUBCMDS)


def classify_user_input_phase(obj: dict[str, Any]) -> str:
    """Map a `USER_INPUT` transcript record to its lifecycle phase, or ''."""
    raw = str(obj.get("content") or "").strip()
    if not raw or "<SYSTEM_MESSAGE>" in raw:
        return ""
    text = _extract_user_prompt(raw)
    if not text:
        return ""
    if _PLAN_PROMPT_RE.match(text):
        return "planification"
    if _is_non_consultative_arch(text):
        return "conception"
    return "production" if (_SWARM_PROMPT_RE.match(text) or _is_non_consultative_wf(text)) else ""


def _is_ack_editorial_tool(name: str, args: Any) -> bool:
    return name.lower() in ("run_command", "execute_command") and isinstance(args, dict) and "--ack-editorial" in str(args.get("CommandLine") or args.get("command") or "").lower()


def _record_phase_signal(
    ps: dict[str, Any], phase: str, *, allow_validation: bool = False, require_conception: bool = False, continuous: bool = False,
) -> None:
    if phase not in PHASE_INDEX:
        return
    if not continuous:
        if require_conception and phase != "conception" and not ps.get("conception"):
            return
        if phase == "validation" and not (allow_validation or ps.get("production")):
            return
        cur = normalize_phase_id(ps.get("last_phase"))
        if cur and PHASE_INDEX[phase] < PHASE_INDEX[cur] and not (cur == "validation" and phase == "production"):
            return
    ps[phase] = True
    ps["last_phase"] = phase


def _classify_continuous_tool_phase(name: str, args: Any) -> str:
    if base := classify_tool_phase(name, args):
        return base
    lname = name.lower()
    if lname in _WRITE_TOOLS and isinstance(args, dict):
        for key in ("Path", "path", "TargetFile", "file_path"):
            if isinstance(args.get(key), str) and ("/specs/" in (p := strip_file_uri(args[key]).replace("\\", "/").lower()) or p.startswith("specs/")):
                return "conception"
    return "conception" if lname in _CONCEPTION_TOOLS else ""


def _detect_continuous_signals(acc: dict[str, Any], obj: dict[str, Any]) -> None:
    step_type = str(obj.get("type") or "").strip()
    if step_type == "USER_INPUT":
        raw_u = str(obj.get("content") or "").strip()
        if "<bridge-message" in raw_u.lower():
            acc["has_bridge_signal"] = True
        if raw_u and "<SYSTEM_MESSAGE>" not in raw_u:
            prompt_u = _extract_user_prompt(raw_u)
            if _GOAL_PROMPT_RE.match(prompt_u):
                acc["has_goal_signal"] = True
            if _is_non_consultative_arch(prompt_u):
                acc["has_architect_cycle_prompt"] = True
    elif step_type == "SYSTEM_MESSAGE":
        if "<bridge-message" in str(obj.get("content") or "").lower():
            acc["has_bridge_signal"] = True
    elif step_type == "PLANNER_RESPONSE":
        for tc in (obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else []):
            if isinstance(tc, dict) and str(tc.get("name") or "").strip().lower() in ("run_command", "execute_command") and isinstance(tc.get("args"), dict):
                cmd = str(tc["args"].get("CommandLine") or tc["args"].get("command") or "")
                if _BRIDGE_CMD_RE.search(cmd):
                    acc["has_bridge_signal"] = True


def _accumulate_step_metrics(pm: dict[str, dict[str, Any]], step_phase: str, step_type: str, obj: dict[str, Any], prev_ts: str, cur_ts: str) -> None:
    if step_type == "PLANNER_RESPONSE":
        in_t, cache_t, out_t = max(0, int(obj.get("input_tokens") or 0)), max(0, int(obj.get("cache_read_tokens") or 0)), max(0, int(obj.get("output_tokens") or 0))
        useful_t = in_t + out_t
        b = pm[step_phase]
        b["useful_tokens"] += useful_t
        b["tokens"] += useful_t + cache_t
        b["llm_calls"] += 1
    if prev_ts and cur_ts and is_active_step_gap(step_type, obj.get("content")) and (dt0 := parse_iso_ts(prev_ts)) is not None and (dt1 := parse_iso_ts(cur_ts)) is not None:
        pm[step_phase]["duration_s"] += min(MAX_PHASE_STEP_DELTA_S, max(0.0, (dt1 - dt0).total_seconds()))


def is_active_step_gap(step_type: str, content: Any) -> bool:
    """Return True when the elapsed gap before this step counts as agent active work."""
    stype = str(step_type or "").strip()
    if stype == "USER_INPUT":
        return False
    if stype == "SYSTEM_MESSAGE":
        text = content if isinstance(content, str) else str(content or "")
        return bool(_OWN_TASK_SENDER_RE.search(text) or 'Task id "' in text)
    return True


def merge_active_intervals(interval_lists: Sequence[Sequence[tuple[float, float]]]) -> list[tuple[float, float]]:
    """Merge sequences of `(start_ep, end_ep)` pairs into sorted disjoint intervals."""
    raw = sorted((float(s), float(e)) for seq in interval_lists for s, e in seq if float(e) > float(s))
    merged: list[tuple[float, float]] = []
    for s, e in raw:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def append_active_interval(intervals: list[tuple[float, float]], start_ep: float, end_ep: float) -> None:
    """Insert `(start_ep, end_ep)` into sorted disjoint `intervals` in place."""
    s, e = float(start_ep), float(end_ep)
    if e <= s:
        return
    if not intervals or s > intervals[-1][1]:
        intervals.append((s, e))
    elif s >= intervals[-1][0]:
        intervals[-1] = (intervals[-1][0], max(intervals[-1][1], e))
    else:
        intervals[:] = merge_active_intervals((intervals, ((s, e),)))


def intervals_duration_s(intervals: Sequence[tuple[float, float]]) -> float:
    """Return total duration in seconds covered by `intervals`."""
    return sum(e - s for s, e in merge_active_intervals((intervals,))) if intervals else 0.0


def _update_continuous_acc(acc: dict[str, Any], obj: dict[str, Any], *, prev_ts: str = "", cur_ts: str = "") -> str:
    cs = acc.setdefault("continuous_signals", new_phase_signals())
    cm = acc.setdefault("continuous_metrics", new_phase_metrics())
    cs["has_session"] = True
    step_type = str(obj.get("type") or "").strip()

    if step_type == "USER_INPUT":
        if cand := classify_user_input_phase(obj):
            _record_phase_signal(cs, cand, continuous=True)
        elif (acc.get("has_goal_signal") or acc.get("has_bridge_signal")) and not cs.get("last_phase"):
            _record_phase_signal(cs, "conception", continuous=True)
    elif step_type == "PLANNER_RESPONSE":
        step_candidates: list[str] = []
        for tc in (obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else []):
            if not isinstance(tc, dict) or not (tname := str(tc.get("name") or "").strip()):
                continue
            if ph := _classify_continuous_tool_phase(tname, tc.get("args")):
                step_candidates.append(ph)
        non_con = [p for p in step_candidates if p != "conception"]
        chosen = non_con[-1] if non_con else ("conception" if step_candidates else "")
        if chosen:
            _record_phase_signal(cs, chosen, continuous=True)

    step_phase = normalize_phase_id(cs.get("last_phase")) or "conception"
    _accumulate_step_metrics(cm, step_phase, step_type, obj, prev_ts, cur_ts)
    return step_phase


def update_root_phase_acc(
    acc: dict[str, Any], obj: dict[str, Any], *, prev_ts: str = "", cur_ts: str = "",
    require_conception: bool = False, session_mode: str = "",
) -> str:
    """Incrementally update `phase_signals`/`phase_metrics` and continuous activity metrics on `acc`."""
    _detect_continuous_signals(acc, obj)
    cont_phase = _update_continuous_acc(acc, obj, prev_ts=prev_ts, cur_ts=cur_ts)

    ps = acc.setdefault("phase_signals", new_phase_signals())
    pm = acc.setdefault("phase_metrics", new_phase_metrics())
    ps["has_session"] = True
    step_type = str(obj.get("type") or "").strip()
    is_cont = normalize_session_mode(session_mode) == "continuous"

    if step_type == "USER_INPUT":
        cand = classify_user_input_phase(obj)
        _record_phase_signal(ps, cand, require_conception=require_conception, continuous=is_cont)
        raw_u = str(obj.get("content") or "").strip()
        if raw_u and "<SYSTEM_MESSAGE>" not in raw_u and _SWARM_PROMPT_RE.match(_extract_user_prompt(raw_u)):
            acc["has_swarm_activity"] = True
    elif step_type == "PLANNER_RESPONSE":
        for tc in (obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else []):
            if not isinstance(tc, dict) or not str(tc.get("name") or "").strip():
                continue
            tname, targs = str(tc["name"]).strip(), tc.get("args")
            if tname.lower() in ("swarm", "post_message", "swarm_wait"):
                acc["has_swarm_activity"] = True
            ph = _classify_continuous_tool_phase(tname, targs) if is_cont else classify_tool_phase(tname, targs)
            _record_phase_signal(ps, ph, allow_validation=_is_ack_editorial_tool(tname, targs), require_conception=require_conception, continuous=is_cont)

    if is_cont:
        ps.update(acc["continuous_signals"])
        for pid in PHASE_IDS:
            pm[pid] = dict(acc["continuous_metrics"][pid])
        return cont_phase

    step_phase = normalize_phase_id(ps.get("last_phase")) or "conception"
    if require_conception and not ps.get("conception"):
        return step_phase
    _accumulate_step_metrics(pm, step_phase, step_type, obj, prev_ts, cur_ts)
    return step_phase


def resolve_session_mode(explicit_mode: Any = "", *, acc: Optional[dict[str, Any]] = None) -> str:
    """Resolve `'cycle'` vs `'continuous'` from explicit metadata or `/goal` / `<bridge-message>` signals."""
    if normalize_session_mode(explicit_mode) == "continuous":
        return "continuous"
    if isinstance(acc, dict) and (
        acc.get("has_goal_signal") or (acc.get("has_bridge_signal") and not acc.get("has_architect_cycle_prompt"))
    ):
        return "continuous"
    return "cycle"


def build_continuous_phases(
    *,
    agents: Sequence[dict[str, Any]] = (),
    signals: Optional[dict[str, Any]] = None,
    is_archived: bool = False,
    root_phase_metrics: Optional[dict[str, dict[str, Any]]] = None,
    classify_fn: Optional[Callable[..., str]] = None,
) -> dict[str, Any]:
    """Build non-linear step-by-step activity buckets (`session_mode='continuous'`) without monotone lock."""
    cur_act = normalize_phase_id((signals or {}).get("last_phase")) or "conception"
    if not is_archived and agents and isinstance(agents[0], dict) and (agents[0].get("depth") == 0 or agents[0].get("source") == "root"):
        agents[0]["phase"] = cur_act
    buckets: list[dict[str, Any]] = [
        {"id": pid, "label": label, "status": "pending", "tokens": 0, "useful_tokens": 0, "agents": 0, "duration_s": 0.0}
        for pid, label in CYCLE_PHASES
    ]
    apply_phase_buckets(
        buckets,
        agents,
        current_phase=cur_act,
        is_archived=is_archived,
        classify_fn=classify_fn or (lambda ag, default="production": normalize_phase_id(ag.get("phase")) or default),
        root_phase_metrics=root_phase_metrics,
    )
    tot_dur = sum(float(b["duration_s"]) for b in buckets)
    tot_tok = sum(int(b["useful_tokens"]) for b in buckets)
    for b in buckets:
        pid = b["id"]
        pm = (root_phase_metrics or {}).get(pid) if isinstance(root_phase_metrics, dict) else None
        b["llm_calls"] = max(0, int((pm or {}).get("llm_calls") or 0))
        b["pct_duration"] = round((float(b["duration_s"]) / tot_dur) * 100.0, 1) if tot_dur > 0.0 else 0.0
        b["pct_tokens"] = round((int(b["useful_tokens"]) / tot_tok) * 100.0, 1) if tot_tok > 0 else 0.0
        touched = bool(b["tokens"] or b["useful_tokens"] or b["duration_s"] > 0.0 or b["agents"] or b["llm_calls"])
        b["status"] = ("done" if touched else "pending") if is_archived else ("active" if pid == cur_act else ("done" if touched else "pending"))
    return {"phases": buckets, "current_phase": cur_act, "session_mode": "continuous"}


def _add_bucket(bucket: dict[str, Any], *, agents_inc: int, useful: int, tokens: int, duration_s: float) -> None:
    bucket["agents"] += agents_inc
    bucket["useful_tokens"] += useful
    bucket["tokens"] += tokens
    bucket["duration_s"] = round(bucket["duration_s"] + duration_s, 1)


def apply_phase_buckets(
    buckets: list[dict[str, Any]], agents: Sequence[dict[str, Any]], *,
    current_phase: str, is_archived: bool, classify_fn: Callable[..., str],
    root_phase_metrics: Optional[dict[str, dict[str, Any]]] = None,
) -> None:
    """Aggregate per-phase `tokens`, `useful_tokens`, `agents`, and `duration_s` into `buckets`."""
    has_root_pm = isinstance(root_phase_metrics, dict) and any(
        int((root_phase_metrics.get(pid) or {}).get(k) or 0) > 0
        for pid in PHASE_IDS for k in ("llm_calls", "tokens", "useful_tokens")
    )
    for ag in agents:
        if not isinstance(ag, dict):
            continue
        is_root = ag.get("depth") == 0 or str(ag.get("source") or "") == "root"
        ag_phase = normalize_phase_id(ag.get("phase")) or (
            classify_fn(ag, default="conception") if (is_root and is_archived) else (current_phase if is_root else classify_fn(ag))
        )
        if is_root and has_root_pm:
            assert root_phase_metrics is not None
            touched: list[str] = []
            for pid in PHASE_IDS:
                pm = root_phase_metrics.get(pid) or {}
                u, t, c, d = max(0, int(pm.get("useful_tokens") or 0)), max(0, int(pm.get("tokens") or 0)), max(0, int(pm.get("llm_calls") or 0)), max(0.0, float(pm.get("duration_s") or 0.0))
                if u or t or c:
                    touched.append(pid)
                if u or t or c or d > 0.0:
                    _add_bucket(buckets[PHASE_INDEX[pid]], agents_inc=1 if (u or t or c) else 0, useful=u, tokens=t, duration_s=d)
            if touched:
                ag["phases"] = touched
            continue
        useful = max(0, int(ag.get("useful_tokens") or 0))
        tot = max(0, int(ag.get("total_tokens") or 0)) if ag.get("total_tokens") is not None else (useful + max(0, int(ag.get("cache_read_tokens") or 0)))
        _add_bucket(buckets[PHASE_INDEX[ag_phase]], agents_inc=1, useful=useful, tokens=tot, duration_s=max(0.0, float(ag.get("duration_s") or 0.0)))


__all__ = [
    "COMPACT_CONTEXT_THRESHOLD", "CYCLE_PHASES", "MAX_PHASE_STEP_DELTA_S", "PHASE_IDS", "PHASE_INDEX", "SESSION_MODES",
    "append_active_interval", "apply_phase_buckets", "build_continuous_phases", "classify_tool_phase", "classify_user_input_phase",
    "classify_write_phase", "intervals_duration_s", "is_active_step_gap", "merge_active_intervals",
    "new_phase_metrics", "new_phase_signals", "normalize_phase_id", "normalize_session_mode", "resolve_session_mode", "update_root_phase_acc",
]
