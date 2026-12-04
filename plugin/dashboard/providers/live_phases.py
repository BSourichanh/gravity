"""Pure 4-phase classification and incremental root metrics ventilation (100% stdlib)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shlex
from typing import Any, Callable, Optional, Sequence

from _shared.diaulos_reader import classify_peer_kind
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
                if _BRIDGE_CMD_RE.search(cmd) or _extract_bridge_send_targets(cmd):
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
        {"id": pid, "label": label, "status": "idle", "tokens": 0, "useful_tokens": 0, "agents": 0, "duration_s": 0.0}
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
        b["status"] = "active" if (touched or (not is_archived and pid == cur_act)) else "idle"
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


_SHELL_TOOLS: frozenset[str] = frozenset({"run_command", "execute_command", "bash", "shell"})
_SEND_VAL_FLAGS: frozenset[str] = frozenset({"--reply-to", "--from", "--subject", "--priority", "--type", "--thread", "--home", "--bridge-home", "-f"})
_SHELL_SEPS: frozenset[str] = frozenset({";", "&", "&&", "|", "||"})
_BRIDGE_TAG_RE = re.compile(r"<bridge-message\b([^>]*)>", re.IGNORECASE)
_BRIDGE_FROM_RE = re.compile(r"""\bfrom\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def _sanitize_peer_addr(raw: Any, fallback: str = "") -> str:
    if not isinstance(raw, str):
        return fallback
    cleaned = _CTRL_CHARS_RE.sub("", raw).strip().strip("\"'")
    return cleaned[:160] if cleaned else fallback


def _parse_bridge_messages(content: Any) -> list[str]:
    if not isinstance(content, str) or "<bridge-message" not in content.lower():
        return []
    out: list[str] = []
    for m in _BRIDGE_TAG_RE.finditer(content):
        fm = _BRIDGE_FROM_RE.search(m.group(1) or "")
        raw_from = (fm.group(1) or fm.group(2) or fm.group(3) or "") if fm else ""
        out.append(_sanitize_peer_addr(raw_from, "unknown"))
    return out


_BRIDGE_SEND_FALLBACK_RE = re.compile(
    r"""bridge\.py["']?\s+(?:--?\S+(?:\s+"[^"]*"|\s+'[^']*'|\s+(?!send\b)[^\s"';&|]+)?\s+)*send\s+([^\n;&|]+)""",
    re.IGNORECASE,
)


def _extract_send_tail_target(tail: str) -> str:
    parts = tail.split()
    k = 0
    while k < len(parts):
        tok = parts[k]
        if tok.startswith("-") and tok not in _SHELL_SEPS:
            k += 2 if ("=" not in tok and tok.lower() in _SEND_VAL_FLAGS) else 1
            continue
        if tok.startswith(("<<", "<", ">", "$(", "`")):
            return ""
        return _sanitize_peer_addr(tok)
    return ""


def _extract_bridge_send_targets(cmd_raw: Any) -> list[str]:
    if not isinstance(cmd_raw, str) or "bridge.py" not in cmd_raw.lower():
        return []
    cmd = cmd_raw.strip()
    for _ in range(2):
        if len(cmd) >= 2 and cmd[0] == '"' and cmd[-1] == '"':
            try:
                unwrapped = json.loads(cmd)
            except ValueError:
                break
            if isinstance(unwrapped, str) and unwrapped.strip():
                cmd = unwrapped.strip()
                continue
        break
    out: list[str] = []
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        toks = []
    i = 0
    while i < len(toks):
        if Path(toks[i].replace("\\", "/")).name.lower() == "bridge.py":
            j = i + 1
            while j < len(toks) and toks[j].startswith("-") and toks[j] not in _SHELL_SEPS:
                j += 2 if ("=" not in toks[j] and toks[j].lower() in _SEND_VAL_FLAGS) else 1
            if j < len(toks) and toks[j].lower() == "send":
                j += 1
                while j < len(toks) and toks[j].startswith("-") and toks[j] not in _SHELL_SEPS:
                    j += 2 if ("=" not in toks[j] and toks[j].lower() in _SEND_VAL_FLAGS) else 1
                if j < len(toks) and toks[j] not in _SHELL_SEPS and (dest := _sanitize_peer_addr(toks[j])):
                    out.append(dest)
                i = j + 1
                continue
        i += 1
    if not out:
        for m in _BRIDGE_SEND_FALLBACK_RE.finditer(cmd):
            if dest := _extract_send_tail_target(m.group(1)):
                out.append(dest)
    return out


def _max_iso_str(cur: str, cand: str) -> str:
    if not cand:
        return cur
    if not cur:
        return cand
    d0, d1 = parse_iso_ts(cur), parse_iso_ts(cand)
    if d0 is not None and d1 is not None:
        return cand if d1 >= d0 else cur
    return cand if cand >= cur else cur


def _dia_touch(d: dict[str, Any], raw_addr: str, *, is_in: bool, ts: str) -> None:
    d["seq"] += 1
    peers: dict[str, dict[str, Any]] = d["peers"]
    addr = raw_addr
    if not is_in and addr not in peers and ":" not in addr:
        kind = classify_peer_kind(addr)
        cands = [a for a, info in peers.items() if info["kind"] == kind and info["in_count"] > 0]
        if len(cands) == 1:
            addr = cands[0]
    p = peers.setdefault(addr, {"address": addr, "kind": classify_peer_kind(addr), "in_count": 0, "out_count": 0, "last_in_ts": "", "last_out_ts": "", "in_seq": -1, "out_seq": -1})
    p["in_count" if is_in else "out_count"] += 1
    p["in_seq" if is_in else "out_seq"] = d["seq"]
    k_ts = "last_in_ts" if is_in else "last_out_ts"
    p[k_ts] = _max_iso_str(p[k_ts], ts)


def update_diaulos_acc(acc: dict[str, Any], obj: dict[str, Any]) -> None:
    """Incrementally track Diaulos user/peer turns on `acc` without storing message bodies."""
    d = acc.setdefault("_diaulos", {"user_turns": 0, "peer_turns_in": 0, "peer_turns_out": 0, "seq": 0, "peers": {}})
    stype, ts = str(obj.get("type") or "").strip(), str(obj.get("created_at") or "").strip()
    if stype == "USER_INPUT":
        if addrs := _parse_bridge_messages(obj.get("content") or ""):
            for addr in addrs:
                d["peer_turns_in"] += 1
                _dia_touch(d, addr, is_in=True, ts=ts)
        else:
            d["user_turns"] += 1
        return
    if stype == "PLANNER_RESPONSE":
        for tc in (obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else ()):
            if isinstance(tc, dict) and str(tc.get("name") or "").strip().lower() in _SHELL_TOOLS and isinstance(tc.get("args"), dict):
                for dest in _extract_bridge_send_targets(tc["args"].get("CommandLine") or tc["args"].get("command") or ""):
                    d["peer_turns_out"] += 1
                    _dia_touch(d, dest, is_in=False, ts=ts)


def build_live_diaulos(
    accs: Sequence[dict[str, Any]],
    fs_state: Optional[dict[str, Any]] = None,
    *,
    self_cid: str = "",
    seed_diaulos: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Merge incremental transcript Diaulos stats with RO `_shared.diaulos_reader` state."""
    user_turns = peer_in = peer_out = self_inbox = 0
    peers_map: dict[str, dict[str, Any]] = {}
    pending_hint: dict[str, bool] = {}

    def _ingest_peer(addr: str, kind: str, in_c: int, out_c: int, in_ts: str, out_ts: str, is_pend: bool) -> None:
        cur = peers_map.get(addr)
        if cur is None:
            peers_map[addr] = {"address": addr, "kind": kind or classify_peer_kind(addr), "in_count": in_c, "out_count": out_c, "last_in_ts": in_ts or None, "last_out_ts": out_ts or None, "workspace": "", "live": False, "pending_count": 0, "pending_reply": False}
        else:
            cur["in_count"] += in_c; cur["out_count"] += out_c
            cur["last_in_ts"] = _max_iso_str(cur["last_in_ts"] or "", in_ts) or None
            cur["last_out_ts"] = _max_iso_str(cur["last_out_ts"] or "", out_ts) or None
        if is_pend:
            pending_hint[addr] = True
        elif out_c > 0:
            pending_hint[addr] = False

    if isinstance(seed_diaulos, dict):
        user_turns += max(0, int(seed_diaulos.get("user_turns") or 0))
        peer_in += max(0, int(seed_diaulos.get("peer_turns_in") or 0))
        peer_out += max(0, int(seed_diaulos.get("peer_turns_out") or 0))
        seed_pend = set(str(x) for x in (seed_diaulos.get("pending_peers") or ()) if isinstance(x, str))
        for p in (seed_diaulos.get("peers") or ()):
            if isinstance(p, dict) and (addr := _sanitize_peer_addr(p.get("address"))):
                _ingest_peer(addr, str(p.get("kind") or ""), max(0, int(p.get("in_count") or 0)), max(0, int(p.get("out_count") or 0)), str(p.get("last_in_ts") or ""), str(p.get("last_out_ts") or ""), addr in seed_pend)

    for acc in accs:
        d = acc.get("_diaulos") if isinstance(acc, dict) else None
        if not isinstance(d, dict):
            continue
        user_turns += int(d.get("user_turns") or 0)
        peer_in += int(d.get("peer_turns_in") or 0)
        peer_out += int(d.get("peer_turns_out") or 0)
        for p in (d.get("peers") or {}).values():
            _ingest_peer(p["address"], p["kind"], p["in_count"], p["out_count"], p["last_in_ts"], p["last_out_ts"], p["in_count"] > 0 and p["in_seq"] > p["out_seq"])

    fs = fs_state if isinstance(fs_state, dict) else {}
    inbox_pending = fs.get("inbox_pending") if isinstance(fs.get("inbox_pending"), dict) else {}
    self_addr = f"agy:{self_cid}" if self_cid else ""
    for fp in (fs.get("peers") if isinstance(fs.get("peers"), list) else ()):
        if not isinstance(fp, dict) or not (addr := _sanitize_peer_addr(fp.get("address"))):
            continue
        if addr == self_addr and addr not in peers_map:
            continue
        p_cnt = max(0, int(fp.get("pending_count") or inbox_pending.get(addr, 0) or 0))
        is_live = bool(fp.get("live"))
        if addr not in peers_map and not is_live and p_cnt <= 0:
            continue
        cur = peers_map.setdefault(addr, {"address": addr, "kind": str(fp.get("kind") or classify_peer_kind(addr)), "in_count": 0, "out_count": 0, "last_in_ts": None, "last_out_ts": None, "workspace": "", "live": False, "pending_count": 0, "pending_reply": False})
        if fp.get("workspace"):
            cur["workspace"] = str(fp["workspace"])
        cur["live"] = is_live
        cur["pending_count"] = max(cur["pending_count"], p_cnt)
    for raw_addr, raw_cnt in inbox_pending.items():
        if not (addr := _sanitize_peer_addr(raw_addr)) or (cnt := max(0, int(raw_cnt or 0))) <= 0:
            continue
        if addr == self_addr:
            self_inbox += cnt
        elif addr not in peers_map:
            peers_map[addr] = {"address": addr, "kind": classify_peer_kind(addr), "in_count": 0, "out_count": 0, "last_in_ts": None, "last_out_ts": None, "workspace": "", "live": False, "pending_count": cnt, "pending_reply": True}
        else:
            peers_map[addr]["pending_count"] = max(peers_map[addr]["pending_count"], cnt)

    pending_peers: list[str] = []
    for addr, p in peers_map.items():
        dt_i, dt_o = parse_iso_ts(p["last_in_ts"]), parse_iso_ts(p["last_out_ts"])
        tr_pend = p["in_count"] > 0 and (p["out_count"] <= 0 or (dt_i > dt_o if (dt_i is not None and dt_o is not None and dt_i != dt_o) else pending_hint.get(addr, False)))
        p["pending_reply"] = bool(tr_pend or p["pending_count"] > 0)
        if p["pending_reply"]:
            pending_peers.append(addr)
    active_or_tr = sorted(
        (p for p in peers_map.values() if (p["in_count"] + p["out_count"]) > 0 or p["pending_reply"]),
        key=lambda x: (-(x["in_count"] + x["out_count"]), 0 if x["live"] else 1, x["address"]),
    )
    idle_live = sorted(
        (p for p in peers_map.values() if (p["in_count"] + p["out_count"]) <= 0 and not p["pending_reply"] and p["live"]),
        key=lambda x: (1 if x["kind"] == "agy" else 0, x["address"]),
    )
    idle_cap = max(0, min(8, 16 - len(active_or_tr)))
    peers_out = active_or_tr + idle_live[:idle_cap]
    return {
        "available": bool(fs.get("available")),
        "user_turns": user_turns,
        "peer_turns_in": peer_in,
        "peer_turns_out": peer_out,
        "peer_turns_total": peer_in + peer_out,
        "pending_reply": bool(pending_peers) or self_inbox > 0,
        "pending_peers": sorted(pending_peers),
        "peers": peers_out,
    }


def compact_active_spans(
    intervals: Sequence[tuple[float, float]],
    *,
    origin_s: float,
    max_spans: int = 24,
) -> list[list[float]]:
    """Convert epoch intervals to sorted relative `[start_s, end_s]` pairs (`>= 0.0`), merging smallest gaps if `> max_spans`."""
    if not intervals or max_spans <= 0:
        return []
    origin = float(origin_s)
    spans: list[list[float]] = []
    for s_ep, e_ep in merge_active_intervals((intervals,)):
        rs, re_s = max(0.0, s_ep - origin), max(0.0, e_ep - origin)
        if re_s > rs:
            spans.append([rs, re_s])
    while len(spans) > max_spans:
        best_i = min(range(len(spans) - 1), key=lambda i: spans[i + 1][0] - spans[i][1])
        spans[best_i : best_i + 2] = [[spans[best_i][0], max(spans[best_i][1], spans[best_i + 1][1])]]
    return [[round(s, 1) + 0.0, round(e, 1) + 0.0] for s, e in spans]


__all__ = [
    "COMPACT_CONTEXT_THRESHOLD", "CYCLE_PHASES", "MAX_PHASE_STEP_DELTA_S", "PHASE_IDS", "PHASE_INDEX", "SESSION_MODES",
    "append_active_interval", "apply_phase_buckets", "build_continuous_phases", "build_live_diaulos", "classify_tool_phase", "classify_user_input_phase",
    "classify_write_phase", "compact_active_spans", "intervals_duration_s", "is_active_step_gap", "merge_active_intervals",
    "new_phase_metrics", "new_phase_signals", "normalize_phase_id", "normalize_session_mode", "resolve_session_mode", "update_diaulos_acc", "update_root_phase_acc",
]
