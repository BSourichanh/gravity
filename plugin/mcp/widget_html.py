"""Autonomous SEP-1865 HTML5 generator for the Gravity unified MCP App (100% stdlib)."""

from __future__ import annotations

import json
from pathlib import Path

from mcp import ui as ui_pkg

_JS_FRAGMENT_NAMES = (
    "VIEWS_JS",
    "CHARTS_JS",
    "LIVE_VIEWS_JS",
    "METRICS_VIEWS_JS",
    "APP_JS",
)

_PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _read_plugin_version() -> str:
    try:
        raw = (_PLUGIN_ROOT / "plugin.json").read_bytes()
        data = json.loads((raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw).decode("utf-8"))
        if isinstance(data, dict) and isinstance(data.get("version"), str) and data["version"].strip():
            return data["version"].strip()
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    return "0.4.0"


def render_dashboard_html() -> str:
    """Return the self-contained SEP-1865 HTML5 dashboard document."""
    css_text = str(getattr(ui_pkg, "WIDGET_CSS", "") or "").strip()
    js_fragments = [
        str(getattr(ui_pkg, name, "") or "").strip()
        for name in _JS_FRAGMENT_NAMES
    ]
    script_parts = [
        "(function () {",
        '  "use strict";',
        f"  const APP_VERSION = {json.dumps(_read_plugin_version())};",
        *[frag for frag in js_fragments if frag],
        "})();",
    ]
    script_body = "\n".join(script_parts)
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
