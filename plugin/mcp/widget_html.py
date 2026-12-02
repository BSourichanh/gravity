"""Autonomous SEP-1865 HTML5 generator for the Gravity unified MCP App (100% stdlib)."""

from __future__ import annotations

import collections
import json
from pathlib import Path
import re

from mcp import ui as ui_pkg

_JS_FRAGMENT_NAMES = (
    "VIEWS_JS",
    "CHARTS_JS",
    "LIVE_VIEWS_JS",
    "METRICS_VIEWS_JS",
    "APP_JS",
)

_PLUGIN_ROOT = Path(__file__).resolve().parent.parent

_JS_KEYWORDS = frozenset({
    "await", "break", "case", "catch", "class", "const", "continue", "debugger", "default",
    "delete", "do", "else", "enum", "export", "extends", "false", "finally", "for", "function",
    "if", "implements", "import", "in", "instanceof", "interface", "let", "new", "null",
    "package", "private", "protected", "public", "return", "static", "super", "switch",
    "this", "throw", "true", "try", "typeof", "var", "void", "while", "with", "yield",
    "async", "of", "as", "from", "get", "set",
})

_JS_GLOBALS = frozenset({
    "window", "document", "console", "Math", "Object", "Array", "Number", "String", "Boolean",
    "Set", "Map", "WeakSet", "WeakMap", "Promise", "Error", "TypeError", "RegExp", "JSON",
    "Date", "CSS", "URL", "ResizeObserver", "MutationObserver", "Element", "Node",
    "HTMLElement", "SVGElement", "Event", "KeyboardEvent", "setTimeout", "clearTimeout",
    "setInterval", "clearInterval", "requestAnimationFrame", "cancelAnimationFrame",
    "isFinite", "isNaN", "parseInt", "parseFloat", "Infinity", "NaN", "undefined", "arguments",
    "globalThis", "navigator", "location", "history", "localStorage", "sessionStorage",
    "APP_VERSION", "_a",
})

_JS_TESTED_SYMBOLS = frozenset({
    "fmtTokens", "fmtDuration", "fmtPct", "renderContextGauge", "renderStackedBars",
    "renderWorkspaceBreakdown", "renderMetricKpiCard", "renderLiveView",
    "renderMetricsUnifiedView", "resolveAgentModel", "resolveAgentToolCalls",
    "shortModelName", "filterAgentHierarchy", "renderAbCompareRow",
    "renderSourceBadge", "renderFiliationLabel", "buildAgentHierarchy",
    "renderAgentTree", "renderTimelineBar", "navigateTo", "applyHostContext",
    "openMarkdownFile", "renderArchitectView", "captureFocusAndScroll",
})

_REGEX_PREV_KW = frozenset({
    "return", "throw", "case", "delete", "void", "typeof", "instanceof", "in", "of",
    "new", "else", "do", "yield", "await",
})

_REGEX_PREV_PUNC = frozenset({
    "(", "[", "{", ",", ";", ":", "?", "=", "+=", "-=", "*=", "/=", "%=",
    "&", "&&", "|", "||", "^", "!", "~", "<", "<=", ">", ">=", "==", "!=",
    "===", "!==", "+", "-", "*", "/", "%", "**", "<<", ">>", ">>>", "=>",
    "...", "??", "&=", "|=", "^=", "<<=", ">>=", ">>>=", "**=", "&&=", "||=", "??=",
})

_OBJ_BRACE_PREV_PUNC = frozenset({"=", "(", ",", ":", "[", "?", "...", "||", "&&", "??"})
_OBJ_BRACE_PREV_KW = frozenset({"return", "const", "let", "var"})

_PUNCT_3 = ("===", "!==", ">>>", "<<=", ">>=", "**=", "&&=", "||=", "??=", "...")
_PUNCT_2 = ("=>", "?.", "++", "--", "==", "!=", "<=", ">=", "&&", "||", "??", "<<", ">>", "**", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=")
_ID_POOL_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_$"


def _read_plugin_version() -> str:
    try:
        raw = (_PLUGIN_ROOT / "plugin.json").read_bytes()
        data = json.loads((raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw).decode("utf-8"))
        if isinstance(data, dict) and isinstance(data.get("version"), str) and data["version"].strip():
            return data["version"].strip()
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    return "0.4.0"


def _minify_css(src: str) -> str:
    """Safely minify CSS preserving string literals and calc/selector spacing."""
    out: list[str] = []
    n = len(src)
    i = 0
    while i < n:
        ch = src[i]
        if ch in ('"', "'"):
            start = i
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                elif src[i] == ch:
                    i += 1
                    break
                else:
                    i += 1
            out.append(src[start:i])
        elif ch == "/" and i + 1 < n and src[i + 1] == "*":
            end = src.find("*/", i + 2)
            i = n if end == -1 else end + 2
        elif ch in " \t\r\n\v\f":
            while i < n and src[i] in " \t\r\n\v\f":
                i += 1
            prev_ch = out[-1][-1] if out and out[-1] else ""
            nxt_ch = src[i] if i < n else ""
            if prev_ch and nxt_ch and prev_ch not in "{};,>~" and nxt_ch not in "{};,>~)":
                out.append(" ")
        else:
            if ch in "{};,>~" and out and out[-1] == " ":
                out.pop()
            if ch == "}" and out and out[-1] == ";":
                out.pop()
            out.append(ch)
            i += 1
    css = "".join(out).strip()
    return re.sub(r":\s+", ":", css)


def _tokenize_js(src: str) -> list[tuple[str, str]]:
    """Tokenize ES6 JS preserving strings, template literals, and regex literals."""
    tokens: list[tuple[str, str]] = []
    n = len(src)
    i = 0
    prev_sig: tuple[str, str] | None = None
    tpl_stack: list[int] = []

    def read_str(quote: str) -> str:
        nonlocal i
        start = i
        i += 1
        while i < n:
            c = src[i]
            if c == "\\":
                i += 2
            elif c == quote:
                i += 1
                break
            else:
                i += 1
        return src[start:i]

    def read_tpl(is_head: bool) -> tuple[str, str]:
        nonlocal i
        start = i
        i += 1
        while i < n:
            c = src[i]
            if c == "\\":
                i += 2
            elif c == "`":
                i += 1
                return ("TPL_FULL" if is_head else "TPL_END", src[start:i])
            elif c == "$" and i + 1 < n and src[i + 1] == "{":
                i += 2
                return ("TPL_HEAD" if is_head else "TPL_MID", src[start:i])
            else:
                i += 1
        return ("TPL_FULL" if is_head else "TPL_END", src[start:i])

    while i < n:
        ch = src[i]
        if ch in " \t\r\n\v\f":
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = src[i + 1]
            if nxt == "/":
                i += 2
                while i < n and src[i] != "\n":
                    i += 1
                continue
            if nxt == "*":
                end = src.find("*/", i + 2)
                i = n if end == -1 else end + 2
                continue
            is_regex = (
                prev_sig is None
                or (prev_sig[0] == "PUNC" and prev_sig[1] in _REGEX_PREV_PUNC)
                or (prev_sig[0] == "ID" and prev_sig[1] in _REGEX_PREV_KW)
                or prev_sig[0] in ("TPL_HEAD", "TPL_MID")
            )
            if is_regex:
                start = i
                i += 1
                in_cls = False
                while i < n:
                    rc = src[i]
                    if rc == "\\":
                        i += 2
                    elif rc == "[":
                        in_cls = True
                        i += 1
                    elif rc == "]" and in_cls:
                        in_cls = False
                        i += 1
                    elif rc == "/" and not in_cls:
                        i += 1
                        break
                    else:
                        i += 1
                while i < n and src[i].isalpha():
                    i += 1
                tok = ("REGEX", src[start:i])
                tokens.append(tok)
                prev_sig = tok
                continue
        if ch in ('"', "'"):
            tok = ("STR", read_str(ch))
            tokens.append(tok)
            prev_sig = tok
            continue
        if ch == "`":
            tok = read_tpl(True)
            tokens.append(tok)
            if tok[0] == "TPL_HEAD":
                tpl_stack.append(0)
            prev_sig = tok
            continue
        if ch == "{":
            if tpl_stack:
                tpl_stack[-1] += 1
            tok = ("PUNC", "{")
            tokens.append(tok)
            prev_sig = tok
            i += 1
            continue
        if ch == "}":
            if tpl_stack:
                if tpl_stack[-1] == 0:
                    tpl_stack.pop()
                    tok = read_tpl(False)
                    tokens.append(tok)
                    if tok[0] == "TPL_MID":
                        tpl_stack.append(0)
                    prev_sig = tok
                    continue
                tpl_stack[-1] -= 1
            tok = ("PUNC", "}")
            tokens.append(tok)
            prev_sig = tok
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            start = i
            if src[i:i + 2].lower() in ("0x", "0b", "0o"):
                i += 2
                while i < n and (src[i].isalnum() or src[i] == "_"):
                    i += 1
            else:
                while i < n and (src[i].isdigit() or src[i] == "_"):
                    i += 1
                if i < n and src[i] == ".":
                    i += 1
                    while i < n and (src[i].isdigit() or src[i] == "_"):
                        i += 1
                if i < n and src[i] in "eE":
                    i += 1
                    if i < n and src[i] in "+-":
                        i += 1
                    while i < n and (src[i].isdigit() or src[i] == "_"):
                        i += 1
            tok = ("NUM", src[start:i])
            tokens.append(tok)
            prev_sig = tok
            continue
        if ch.isalpha() or ch in "_$":
            start = i
            i += 1
            while i < n and (src[i].isalnum() or src[i] in "_$"):
                i += 1
            tok = ("ID", src[start:i])
            tokens.append(tok)
            prev_sig = tok
            continue
        if src[i:i + 4] == ">>>=":
            tok = ("PUNC", ">>>=")
            i += 4
        elif src[i:i + 3] in _PUNCT_3:
            tok = ("PUNC", src[i:i + 3])
            i += 3
        elif src[i:i + 2] in _PUNCT_2:
            tok = ("PUNC", src[i:i + 2])
            i += 2
        else:
            tok = ("PUNC", ch)
            i += 1
        tokens.append(tok)
        prev_sig = tok
    return tokens


def _rewrite_dom_calls(tokens: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Rewrite hot DOM/builtin calls inside the IIFE to hoisted short helpers."""
    out: list[tuple[str, str]] = []
    m = len(tokens)
    i = 0
    _el_tag_alias = {'"div"': "_ed", "'div'": "_ed", '"span"': "_es", "'span'": "_es", '"button"': "_eb", "'button'": "_eb"}
    _m_helper = {"appendChild": "_a", "addEventListener": "_on", "setAttribute": "_sa", "forEach": "_fe"}
    _obj_alias = {"assign": "_Oa", "entries": "_Oe"}
    _math_alias = {"round": "_R", "max": "_X"}
    while i < m:
        prev = tokens[i - 1] if i > 0 else None
        is_prop = bool(prev and prev[0] == "PUNC" and prev[1] in (".", "?."))
        if (
            not is_prop
            and i + 3 < m
            and tokens[i] == ("ID", "Object")
            and tokens[i + 1] == ("PUNC", ".")
            and tokens[i + 2][0] == "ID"
            and tokens[i + 2][1] in _obj_alias
            and tokens[i + 3] == ("PUNC", "(")
        ):
            out.extend([("ID", _obj_alias[tokens[i + 2][1]]), ("PUNC", "(")])
            i += 4
            continue
        if (
            not is_prop
            and i + 3 < m
            and tokens[i] == ("ID", "Math")
            and tokens[i + 1] == ("PUNC", ".")
            and tokens[i + 2][0] == "ID"
            and tokens[i + 2][1] in _math_alias
            and tokens[i + 3] == ("PUNC", "(")
        ):
            out.extend([("ID", _math_alias[tokens[i + 2][1]]), ("PUNC", "(")])
            i += 4
            continue
        if (
            not is_prop
            and i + 3 < m
            and tokens[i][0] == "ID"
            and tokens[i + 1] == ("PUNC", ".")
            and tokens[i + 2][0] == "ID"
            and tokens[i + 2][1] in _m_helper
            and tokens[i + 3] == ("PUNC", "(")
            and not (
                tokens[i + 2][1] == "addEventListener"
                and tokens[i] == ("ID", "window")
                and i + 4 < m
                and tokens[i + 4] == ("STR", '"message"')
            )
        ):
            recv = ("ID", "_D") if tokens[i] == ("ID", "document") else tokens[i]
            out.extend([("ID", _m_helper[tokens[i + 2][1]]), ("PUNC", "("), recv, ("PUNC", ",")])
            i += 4
            continue
        if (
            not is_prop
            and i + 3 < m
            and tokens[i] == ("ID", "Array")
            and tokens[i + 1] == ("PUNC", ".")
            and tokens[i + 2] == ("ID", "isArray")
            and tokens[i + 3] == ("PUNC", "(")
        ):
            out.extend([("ID", "_I"), ("PUNC", "(")])
            i += 4
            continue
        if (
            not is_prop
            and i + 3 < m
            and tokens[i] == ("ID", "el")
            and tokens[i + 1] == ("PUNC", "(")
            and tokens[i + 2][0] == "STR"
            and tokens[i + 2][1] in _el_tag_alias
            and tokens[i + 3][0] == "PUNC"
            and tokens[i + 3][1] in (",", ")")
        ):
            out.extend([("ID", _el_tag_alias[tokens[i + 2][1]]), ("PUNC", "(")])
            if tokens[i + 3][1] == ")":
                out.append(("PUNC", ")"))
            i += 4
            continue
        if (
            not is_prop
            and (not prev or prev != ("ID", "new"))
            and i + 1 < m
            and tokens[i][0] == "ID"
            and tokens[i][1] in ("String", "Number", "Boolean")
            and tokens[i + 1] == ("PUNC", "(")
        ):
            alias = {"String": "_S", "Number": "_N", "Boolean": "_B"}[tokens[i][1]]
            out.extend([("ID", alias), ("PUNC", "(")])
            i += 2
            continue
        if not is_prop and tokens[i] == ("ID", "Math") and i + 1 < m and tokens[i + 1] == ("PUNC", "."):
            out.append(("ID", "_M"))
            i += 1
            continue
        if not is_prop and tokens[i] == ("ID", "document") and i + 1 < m and tokens[i + 1] == ("PUNC", "."):
            out.append(("ID", "_D"))
            i += 1
            continue
        if not is_prop and (not prev or prev != ("ID", "new")) and tokens[i] == ("ID", "Object") and i + 1 < m and tokens[i + 1] == ("PUNC", "."):
            out.append(("ID", "_O"))
            i += 1
            continue
        out.append(tokens[i])
        i += 1
    return out


def _collect_declared_ids(tokens: list[tuple[str, str]]) -> set[str]:
    """Collect identifiers explicitly bound by function/const/let/var/params/catch."""
    declared: set[str] = set()
    m = len(tokens)
    for idx, (k, v) in enumerate(tokens):
        if k != "ID":
            continue
        if v == "function":
            j = idx + 1
            if j < m and tokens[j][0] == "ID":
                declared.add(tokens[j][1])
                j += 1
            if j < m and tokens[j] == ("PUNC", "("):
                depth = 1
                j += 1
                in_def = False
                while j < m and depth > 0:
                    tk, tv = tokens[j]
                    if tk == "PUNC":
                        if tv in ("(", "[", "{"):
                            depth += 1
                        elif tv in (")", "]", "}"):
                            depth -= 1
                        elif depth == 1 and tv == "=":
                            in_def = True
                        elif depth == 1 and tv == ",":
                            in_def = False
                    elif tk == "ID" and not in_def:
                        declared.add(tv)
                    j += 1
        elif v in ("const", "let", "var"):
            j = idx + 1
            depth = 0
            in_init = False
            while j < m:
                tk, tv = tokens[j]
                if depth == 0 and tk == "PUNC" and tv in (";", ")"):
                    break
                if depth == 0 and tk == "ID" and tv in ("in", "of"):
                    break
                if tk == "PUNC":
                    if tv in ("(", "[", "{"):
                        depth += 1
                    elif tv in (")", "]", "}"):
                        depth -= 1
                    elif depth == 0 and tv == "=":
                        in_init = True
                    elif depth == 0 and tv == ",":
                        in_init = False
                elif tk == "ID" and not in_init:
                    prev = tokens[j - 1] if j > 0 else None
                    nxt = tokens[j + 1] if j + 1 < m else None
                    if not (prev and prev[0] == "PUNC" and prev[1] in (".", "?.")) and nxt != ("PUNC", ":"):
                        declared.add(tv)
                j += 1
        elif v == "catch" and idx + 2 < m and tokens[idx + 1] == ("PUNC", "(") and tokens[idx + 2][0] == "ID":
            declared.add(tokens[idx + 2][1])
    for idx, tok in enumerate(tokens):
        if tok != ("PUNC", "=>") or idx == 0:
            continue
        if tokens[idx - 1][0] == "ID":
            declared.add(tokens[idx - 1][1])
        elif tokens[idx - 1] == ("PUNC", ")"):
            j = idx - 2
            depth = 1
            while j >= 0 and depth > 0:
                tk, tv = tokens[j]
                if tk == "PUNC":
                    if tv in (")", "]", "}"):
                        depth += 1
                    elif tv in ("(", "[", "{"):
                        depth -= 1
                j -= 1
            in_def = False
            depth = 0
            for k_idx in range(j + 2, idx - 1):
                tk, tv = tokens[k_idx]
                if tk == "PUNC":
                    if tv in ("(", "[", "{"):
                        depth += 1
                    elif tv in (")", "]", "}"):
                        depth -= 1
                    elif depth == 0 and tv == "=":
                        in_def = True
                    elif depth == 0 and tv == ",":
                        in_def = False
                elif tk == "ID" and not in_def:
                    declared.add(tv)
    return declared


_KEEP_LITERALS = frozenset({
    '"use strict"', '"open-metrics-purge"', '"ask-metrics-purge"',
    '"confirm-metrics-purge"', '"Vider les données"', '"history"', '"pending"', '"ignored"',
})


def _hoist_string_literals(
    tokens: list[tuple[str, str]],
    pre_len: int,
    used_names: set[str],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Hoist repeated JS string expressions into short IIFE-scoped constants."""
    counts: collections.Counter[str] = collections.Counter()
    m = len(tokens)
    hoist_idx: set[int] = set()
    for idx in range(pre_len, m):
        k, v = tokens[idx]
        if k != "STR" or v.startswith("`") or v in _KEEP_LITERALS:
            continue
        prev = tokens[idx - 1] if idx > 0 else None
        nxt = tokens[idx + 1] if idx + 1 < m else None
        if nxt == ("PUNC", ":") or prev == ("ID", "case"):
            continue
        if len(v.encode("utf-8")) < 5:
            continue
        counts[v] += 1
        hoist_idx.add(idx)

    worth = [
        (lit, n)
        for lit, n in counts.items()
        if (len(lit.encode("utf-8")) - 2) * n > len(lit.encode("utf-8")) + 8
    ]
    worth.sort(key=lambda x: (len(x[0].encode("utf-8")) - 2) * x[1], reverse=True)
    pool = [
        c1 + c2
        for c1 in _ID_POOL_CHARS
        for c2 in _ID_POOL_CHARS
        if (c1 + c2) not in used_names
    ]
    str_map = {lit: var for (lit, _), var in zip(worth, pool)}
    if not str_map:
        return [], tokens
    decl: list[tuple[str, str]] = [("ID", "const")]
    for i, (lit, var) in enumerate(str_map.items()):
        if i:
            decl.append(("PUNC", ","))
        decl.extend([("ID", var), ("PUNC", "="), ("STR", lit)])
    decl.append(("PUNC", ";"))
    rewritten = [
        ("HID", str_map[v]) if (idx in hoist_idx and v in str_map) else (k, v)
        for idx, (k, v) in enumerate(tokens)
    ]
    return decl, rewritten


def _minify_js(preamble: str, body: str, keep_symbols: frozenset[str]) -> str:
    """Minify JS via token stream + bijective alpha-renaming inside the IIFE."""
    pre_tokens = _tokenize_js(preamble)
    tokens = pre_tokens + _rewrite_dom_calls(_tokenize_js(body))
    forbidden = set(_JS_KEYWORDS) | set(_JS_GLOBALS) | set(keep_symbols)
    all_ids = {t[1] for t in tokens if t[0] == "ID"}
    m = len(tokens)
    delim: list[str] = []
    prop_or_key: set[int] = set()
    for idx, (k, v) in enumerate(tokens):
        prev = tokens[idx - 1] if idx > 0 else None
        nxt = tokens[idx + 1] if idx + 1 < m else None
        if k == "PUNC":
            if v == "{":
                is_obj = bool(
                    prev
                    and (
                        (prev[0] == "PUNC" and prev[1] in _OBJ_BRACE_PREV_PUNC)
                        or (prev[0] == "ID" and prev[1] in _OBJ_BRACE_PREV_KW)
                    )
                )
                delim.append("obj" if is_obj else "blk")
            elif v in ("(", "["):
                delim.append(v)
            elif v in (")", "]", "}") and delim:
                delim.pop()
            continue
        if k != "ID":
            continue
        if prev and prev[0] == "PUNC" and prev[1] in (".", "?."):
            prop_or_key.add(idx)
            continue
        if delim and delim[-1] == "obj" and prev and prev[0] == "PUNC" and prev[1] in ("{", ","):
            if nxt == ("PUNC", ":"):
                prop_or_key.add(idx)
            elif nxt and nxt[0] == "PUNC" and nxt[1] in (",", "}", "="):
                forbidden.add(v)

    declared = _collect_declared_ids(tokens)
    cands = [ident for ident in (all_ids & declared) if ident not in forbidden]
    counts: collections.Counter[str] = collections.Counter()
    for idx, (k, v) in enumerate(tokens):
        if k == "ID" and idx not in prop_or_key and v in cands:
            counts[v] += 1

    used_fixed = (all_ids - set(cands)) | _JS_KEYWORDS
    pool: list[str] = [c for c in _ID_POOL_CHARS if c not in used_fixed]
    for c1 in _ID_POOL_CHARS:
        for c2 in _ID_POOL_CHARS:
            s = c1 + c2
            if s not in used_fixed:
                pool.append(s)

    cands.sort(key=lambda x: (len(x) - 1) * counts[x], reverse=True)
    mapping = {old: new for old, new in zip(cands, pool)}

    used_names = used_fixed | set(mapping.values()) | set(mapping.keys())
    str_decl, hoisted_tokens = _hoist_string_literals(tokens, len(pre_tokens), used_names)
    final_tokens = hoisted_tokens[:len(pre_tokens)] + str_decl + hoisted_tokens[len(pre_tokens):]
    fm = len(final_tokens)
    pre_off = len(pre_tokens)

    out: list[str] = []
    prev_emitted: tuple[str, str] | None = None
    for idx, (k, v) in enumerate(final_tokens):
        if k == "PUNC" and v == ";" and idx + 1 < fm and final_tokens[idx + 1] == ("PUNC", "}"):
            continue
        orig_idx = idx if idx < pre_off else (idx - len(str_decl) if idx >= pre_off + len(str_decl) else -1)
        if k == "ID" and orig_idx >= 0 and orig_idx not in prop_or_key and v in mapping:
            v = mapping[v]
        elif k == "HID":
            k = "ID"
        if prev_emitted is not None:
            c1 = prev_emitted[1][-1]
            c2 = v[0]
            if ((c1.isalnum() or c1 in "_$") and (c2.isalnum() or c2 in "_$")) or (c1 in "+-" and c1 == c2) or (c1 == "/" and c2 in "/*"):
                out.append(" ")
        out.append(v)
        prev_emitted = (k, v)
    return "".join(out)


def _shorten_css_vars(css_text: str, js_text: str) -> tuple[str, str]:
    """Shorten static --g-* custom properties consistently across CSS and JS."""
    gvars = sorted(
        {m for m in re.findall(r"--g-[a-z0-9-]+", css_text) if not re.fullmatch(r"--g-c\d*", m)},
        key=lambda v: len(v) * (css_text.count(v) + js_text.count(v)),
        reverse=True,
    )
    pool = [f"--v{c}" for c in "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"]
    var_map = {old: new for old, new in zip(gvars, pool) if len(new) < len(old)}
    if not var_map:
        return css_text, js_text
    pattern = re.compile("|".join(re.escape(k) for k in sorted(var_map, key=len, reverse=True)) + r"(?![a-z0-9-])")
    return pattern.sub(lambda m: var_map[m.group(0)], css_text), pattern.sub(lambda m: var_map[m.group(0)], js_text)


def render_dashboard_html() -> str:
    """Return the self-contained SEP-1865 HTML5 dashboard document (<= 145 000 B)."""
    css_raw = str(getattr(ui_pkg, "WIDGET_CSS", "") or "").strip()
    css_text = _minify_css(css_raw)
    js_fragments = [
        str(getattr(ui_pkg, name, "") or "").strip()
        for name in _JS_FRAGMENT_NAMES
    ]
    preamble = "\n".join(
        [
            "(function () {",
            '  "use strict";',
            f"  const APP_VERSION = {json.dumps(_read_plugin_version())};",
            '  const _D = document, _O = Object, _Oa = _O.assign, _Oe = _O.entries, _a = (p, c) => p.appendChild(c), _on = (n, e, f, o) => n.addEventListener(e, f, o), _sa = (n, k, v) => n.setAttribute(k, v), _fe = (a, f) => a.forEach(f), _S = String, _N = Number, _B = Boolean, _I = Array.isArray, _M = Math, _R = _M.round, _X = _M.max, _ed = (c, t, a) => el("div", c, t, a), _es = (c, t, a) => el("span", c, t, a), _eb = (c, t, a) => el("button", c, t, a);',
        ]
    )
    body = "\n".join([*[frag for frag in js_fragments if frag], "})();"])
    script_body = _minify_js(preamble, body, _JS_TESTED_SYMBOLS)
    css_text, script_body = _shorten_css_vars(css_text, script_body)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="fr">\n'
        "<head>\n"
        '<meta charset="utf-8" />\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        "<title>Gravity</title>\n"
        "<style>\n"
        f"{css_text}\n"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        '<div id="root" class="app">\n'
        '  <div class="empty">Connexion à Gravity...</div>\n'
        "</div>\n"
        "<script>\n"
        f"{script_body}\n"
        "</script>\n"
        "</body>\n"
        "</html>\n"
    )


__all__ = ["render_dashboard_html"]
