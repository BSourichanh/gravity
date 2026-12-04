"""Unit tests for Wave W10 UI design system, charts_js, live_views_js, metrics_views_js, and HTML budget."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugin"
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from mcp import ui as ui_pkg  # noqa: E402
from mcp.ui.app_js import APP_JS  # noqa: E402
from mcp.ui.charts_js import CHARTS_JS  # noqa: E402
from mcp.ui.live_views_js import LIVE_VIEWS_JS  # noqa: E402
from mcp.ui.metrics_views_js import METRICS_VIEWS_JS  # noqa: E402
from mcp.ui.styles import WIDGET_CSS  # noqa: E402
from mcp.ui.views_js import VIEWS_JS  # noqa: E402
from mcp.widget_html import render_dashboard_html  # noqa: E402


_DOM_HARNESS_JS = r"""
function makeHtmlCollection(arr) {
  return new Proxy({
    get length() { return arr.length; },
    item(i) { return arr[i] || null; },
    [Symbol.iterator]() { return arr[Symbol.iterator](); },
  }, {
    get(target, prop) {
      if (typeof prop === "string" && /^\d+$/.test(prop)) return arr[Number(prop)];
      return Reflect.get(target, prop);
    },
  });
}
function makeNode(tag) {
  const kids = [];
  const node = {
    tagName: String(tag).toUpperCase(),
    className: "",
    textContent: "",
    attrs: {},
    dataset: {},
    style: {},
    children: makeHtmlCollection(kids),
    listeners: {},
    value: "",
    selected: false,
    disabled: false,
    open: false,
    get firstChild() { return kids[0] || null; },
    appendChild(child) { kids.push(child); return child; },
    removeChild(child) {
      const idx = kids.indexOf(child);
      if (idx >= 0) kids.splice(idx, 1);
      return child;
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === "id") this.id = String(v);
      if (k === "value") this.value = String(v);
    },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    addEventListener(ev, fn) {
      this.listeners[ev] = this.listeners[ev] || [];
      this.listeners[ev].push(fn);
    }
  };
  return node;
}
function collectText(node) {
  if (!node) return "";
  let out = node.textContent ? [node.textContent] : [];
  for (const ch of (node.children || [])) out.push(collectText(ch));
  return out.join(" ");
}
function findAll(node, pred, acc) {
  acc = acc || [];
  if (!node) return acc;
  if (pred(node)) acc.push(node);
  for (const ch of (node.children || [])) findAll(ch, pred, acc);
  return acc;
}
const document = {
  createElement(tag) { return makeNode(tag); },
  createElementNS(_ns, tag) { return makeNode(tag); },
  getElementById() { return null; }
};
const state = {
  overview: { tabs: [] },
  metricsSub: "overview",
  metricsWorkspace: "",
  metricsRepo: "all",
  metricsProject: "",
  metricsQ: "",
  metricsAxis: "model",
  metricsSort: "date",
  slideStack: [],
  metrics: {
    workspaces: ["gravity-workshop"],
    default_workspace: "gravity-workshop",
    repos_by_workspace: { "gravity-workshop": ["gravity"] },
    projects: ["gravity"],
    kpis: { sessions_count: 14, useful_tokens: 57000, cache_read_tokens: 10000, thinking_est_tokens: 500, total_tokens: 67000 },
    by_workspace: [
      { workspace: "gravity-workshop", kind: "atelier", useful_tokens: 12000, sessions: 5, share_pct: 21.1 },
      { workspace: "gravity", kind: "code", useful_tokens: 45000, sessions: 14, share_pct: 78.9 }
    ],
    records: [], pending_sessions: [], ignored_sessions: [], audits: []
  }
};
"""

_ASSERTIONS_JS = r"""
function assert(cond, msg) {
  if (!cond) throw new Error("ASSERT FAILED: " + msg);
}

assert(!Array.isArray(makeNode("div").children), "DOM mock children must be HTMLCollection, not Array");
assert(fmtRelativeTime("") === "—", "fmtRelativeTime empty returns dash");
assert(fmtTimeHms("2026-11-25T13:02:45Z") === "13:02:45", "fmtTimeHms extracts HH:MM:SS");
assert(resolveAgentModel({ model: "unknown", by_model: { unknown: { calls: 9 } } }) === "", "resolveAgentModel excludes unknown");
assert(resolveAgentModel({ model: "unknown", by_model: { unknown: { calls: 9 }, "gemini-4-flash": { calls: 2 } } }) === "gemini-4-flash", "resolveAgentModel skips unknown in by_model");
assert(fmtTokens(420) === "420", "fmtTokens small");
assert(fmtTokens(128400) === "128 k", "fmtTokens k");
assert(fmtTokens(1500000, true) === "1,5 M tokens", "fmtTokens M unit");
assert(fmtDuration(45) === "45 s", "fmtDuration seconds");
assert(fmtDuration(125) === "2 min 05 s", "fmtDuration minutes");
assert(fmtDuration(3720) === "1 h 02 min", "fmtDuration hours");
assert(fmtPct(84.26) === "84,3 %", "fmtPct");

const gOk = renderContextGauge(40000, 60000);
assert(collectText(gOk).includes("40 k"), "gauge ok value");
assert(findAll(gOk, (n) => n.className.includes("ctx-fill ok")).length === 1, "gauge ok class");

const gWarn = renderContextGauge(150000, 150000);
assert(collectText(gWarn).includes("Alerte >128k"), "gauge warn badge");
assert(findAll(gWarn, (n) => n.className.includes("ctx-fill warn")).length === 1, "gauge warn class");

const gCrit = renderContextGauge(220000, 220000);
assert(collectText(gCrit).includes("Critique >200k"), "gauge crit badge");
assert(findAll(gCrit, (n) => n.className.includes("ctx-fill crit")).length === 1, "gauge crit class");

const sb = renderStackedBars([
  { label: "Tokens utiles", value: 30000, color: "var(--g-c1)" },
  { label: "Cache lu", value: 70000, color: "var(--g-c3)" }
], { title: "Tokens" });
assert(findAll(sb, (n) => n.className === "stack-seg").length === 2, "stacked bar segments");
assert(collectText(renderStackedBars([])).includes("Aucune consommation"), "stacked bar empty");

const wb = renderWorkspaceBreakdown([
  { workspace: "gravity-workshop", kind: "atelier", useful_tokens: 12000, agents_count: 1 },
  { workspace: "gravity", kind: "code", useful_tokens: 45000, agents_count: 2 }
]);
const wbTxt = collectText(wb);
assert(!wbTxt.includes("Atelier") && !wbTxt.includes("Code") && wbTxt.includes("gravity-workshop") && wbTxt.includes("gravity"), "workspace breakdown omits Atelier/Code badges");

const wbShare = renderWorkspaceBreakdown([
  { workspace: "gravity-workshop", kind: "atelier", useful_tokens: 12000, sessions: 5, share_pct: 21.1 },
  { workspace: "gravity", kind: "code", useful_tokens: 45000, sessions: 14, share_pct: 78.9 }
]);
const wbShareTxt = collectText(wbShare);
assert(wbShareTxt.includes("21,1 %") && wbShareTxt.includes("5 sess.") && wbShareTxt.includes("14 sess."), "workspace breakdown share_pct + sess.");

const metBox = makeNode("div");
renderMetricsUnifiedView(metBox);
assert(collectText(metBox).includes("14 session(s) unique(s)"), "unique sessions badge in workspace panel header");

const kpi = renderMetricKpiCard("Pic", "150 k", "Actuel 120 k", { tone: "warn", series: [10, 40, 90, 150] });
assert(kpi.className.includes("warn") && findAll(kpi, (n) => n.tagName === "SVG").length === 1, "kpi sparkline");

const loadingBox = makeNode("div");
renderLiveView(loadingBox, null, {});
assert(collectText(loadingBox).includes("Chargement"), "live loading");

const emptyBox = makeNode("div");
renderLiveView(emptyBox, { available: false, sessions: [], selected_session: null, agents: [], recent_events: [], workflow: { available: true, is_active: true, stage: "plan", progress: "1/4", mode: "evo", preset_profile: "standard", guard_status: "ON", nodes: { planner: "running" } } }, {});
assert(collectText(emptyBox).includes("Aucune session active") && collectText(emptyBox).includes("Progression du workflow"), "live empty + active workflow");
assert(findAll(emptyBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "open-history" && collectText(n).includes("Ouvrir l'Historique")).length === 1, "live empty state renders open-history CTA");

const defaultProgBox = makeNode("div");
renderLiveView(defaultProgBox, { available: false, sessions: [], selected_session: null, agents: [], recent_events: [], workflow: { available: true, is_active: true, stage: "plan", waves: [{ id: "W9", done: 1, total: 1, status: "done" }, { id: "W10", done: 0, total: 1, status: "running" }], tasks: [{ status: "done" }, { status: "running" }], progress_detail: { label: "1/2", done: 1, total: 2, pct: 50 } } }, {});
const dpTxt = collectText(defaultProgBox);
assert(dpTxt.includes("W9 1/1") && dpTxt.includes("W10 0/1") && dpTxt.includes("1/2 tâche(s)"), "structured live_progress waves & tasks pills");

const zeroProgBox = makeNode("div");
renderLiveView(zeroProgBox, { available: false, sessions: [], selected_session: null, agents: [], recent_events: [], workflow: { available: true, is_active: true, stage: "plan" } }, {});
assert(collectText(zeroProgBox).includes("Avancement : 0/0"), "0/0 default workflow progress");

const idleBox = makeNode("div");
renderLiveView(idleBox, { available: false, sessions: [], selected_session: null, agents: [], recent_events: [], workflow: { available: true, is_active: false, stage: "idle", progress: "0/0", preset_profile: "standard", mode: "evo", guard_status: "ON" } }, {});
const idleTxt = collectText(idleBox);
assert(!idleTxt.includes("Progression du workflow") && idleTxt.includes("Statut Workflow") && idleTxt.includes("idle"), "idle workflow renders compact status banner");

const fullBox = makeNode("div");
const payload = {
  available: true,
  sessions: [
    { conversation_id: "cid-1111", label: "Audit Live", project: "gravity", captured: false, archived: false },
    { conversation_id: "cid-2222", label: "Autre", project: "gravity-metrics", captured: true, archived: true }
  ],
  selected_session: {
    conversation_id: "cid-1111", label: "Audit Live", project: "gravity", workspace_kind: "code", captured: false,
    session_started_at: "2026-11-25T13:00:00Z", session_last_ts: "2026-11-25T13:03:05Z", last_ts: new Date().toISOString()
  },
  summary: {
    total_agents: 4, active_agents: 1, waiting_agents: 1, done_agents: 1, error_agents: 1,
    useful_tokens: 95000, cache_read_tokens: 210000, cache_hit_pct: 68.8,
    max_context_tokens: 155000, context_tokens: 140000, thinking_est_tokens: 12000,
    llm_calls: 14, tool_calls: 32, error_count: 1, duration_s: 185
  },
  workflow: {
    available: true, is_active: true, stage: "build", progress: "3/5", mode: "evo",
    preset_profile: "standard", suggested_profile: "quick", guard_status: "ON",
    nodes: { planner: "done", builder: "running", reviewer: "idle" }
  },
  agents: [
    { id: "coord", role: "Coordinator", status: "active", source: "root", phase: "conception", depth: 0, model: "claude-sonnet-4-6", workspace: "gravity-workshop", workspace_kind: "atelier", task_title: "Orchestration", last_tool: "swarm", llm_calls: 6, tool_calls: 12, children_count: 3, context_tokens: 140000, max_context_tokens: 155000, useful_tokens: 40000, cache_hit_pct: 70, started_at: "2026-11-25T13:00:00Z", last_ts: "2026-11-25T13:03:00Z", duration_s: 180, error_count: 0 },
    { id: "w1", role: "Builder", status: "waiting", source: "swarm", phase: "production", parent_id: "coord", parent_name: "Coordinator", depth: 1, model: "gemini-4-flash", workspace: "gravity", workspace_kind: "code", task_title: "UI Live", last_tool: "edit_file", llm_calls: 4, tool_calls: 8, context_tokens: 45000, max_context_tokens: 45000, useful_tokens: 25000, cache_hit_pct: 65, started_at: "2026-11-25T13:00:30Z", last_ts: "2026-11-25T13:02:00Z", duration_s: 90, error_count: 0 },
    { id: "w2", role: "Reviewer", status: "done", source: "subagent", phase: "validation", parent_id: "coord", depth: 1, model: "gemini-4-pro", workspace: "gravity-metrics", workspace_kind: "code", task_title: "Tests", last_tool: "run_command", llm_calls: 2, tool_calls: 5, context_tokens: 30000, max_context_tokens: 30000, useful_tokens: 20000, cache_hit_pct: 60, started_at: "2026-11-25T13:01:00Z", last_ts: "2026-11-25T13:02:00Z", duration_s: 60, error_count: 0 },
    { id: "w3", role: "Checker", status: "error", source: "workflow", phase: "production", parent_id: "w1", depth: 2, model: "gemini-4-flash-lite", workspace: "gravity", workspace_kind: "code", task_title: "Lint", last_tool: "run_command", llm_calls: 2, tool_calls: 7, context_tokens: 205000, max_context_tokens: 210000, useful_tokens: 10000, cache_hit_pct: 50, started_at: "2026-11-25T13:02:00Z", last_ts: "2026-11-25T13:02:45Z", duration_s: 45, error_count: 2 }
  ],
  phases: [
    { id: "conception", label: "Conception", status: "done", tokens: 120000, useful_tokens: 40000, agents: 1, duration_s: 60 },
    { id: "planification", label: "Planification", status: "done", tokens: 0, useful_tokens: 0, agents: 0, duration_s: 0 },
    { id: "production", label: "Production", status: "active", tokens: 135000, useful_tokens: 35000, agents: 2, duration_s: 135 },
    { id: "validation", label: "Validation", status: "pending", tokens: 50000, useful_tokens: 20000, agents: 1, duration_s: 60 }
  ],
  current_phase: "production",
  recent_events: [
    { ts: "2026-11-25T13:00:00Z", agent_id: "w1", kind: "tool", name: "edit_file", detail: "styles.py" },
    { ts: "2026-11-25T13:01:00Z", agent_id: "coord", kind: "board", name: "post", detail: "@w1 GO" },
    { ts: "2026-11-25T13:02:00Z", agent_id: "w3", kind: "error", name: "STEP", detail: "FAILED" }
  ]
};
renderLiveView(fullBox, payload, { paused: false, selectedAgentId: "w1" });
const fullTxt = collectText(fullBox);
assert(!fullTxt.includes("Enregistrer") && !fullTxt.includes("Mettre à jour") && fullTxt.includes("Pause"), "live toolbar hides capture button and keeps pause");
assert(findAll(fullBox, (n) => n.id === "g-live-action" || (n.attrs && n.attrs["data-action"] === "live-metrics-action")).length === 0, "no #g-live-action / live-metrics-action in Session");
assert(!fullTxt.includes("[object Object]"), "no [object Object] in Session DOM");
const freshChip = findAll(fullBox, (n) => n.attrs && n.attrs["data-freshness"] === "1")[0];
assert(Boolean(freshChip) && collectText(freshChip).trim() === fmtRelativeTime(payload.selected_session.session_last_ts || payload.selected_session.last_ts) && !collectText(freshChip).includes("Fraîcheur : "), "freshness chip shows relative time without Fraîcheur prefix");
assert(findAll(fullBox, (n) => n.attrs && n.attrs["data-action"] === "nav-projects").length === 0, "redundant Projets button removed from Session");
assert(findAll(fullBox, (n) => n.className.includes("kpi-strip")).length === 1, "kpi-strip rendered");
assert(findAll(fullBox, (n) => n.className && n.className.includes("kpi-card")).length === 4 && fullTxt.includes("Efficacité Token") && fullTxt.includes("Cache & Contexte") && fullTxt.includes("Agents") && fullTxt.includes("Durée") && !fullTxt.includes("$"), "Session renders 4 synthetic Token Efficiency KPIs with 0 USD");
assert(findAll(fullBox, (n) => n.className.includes("tree-row")).length === 4, "4 hierarchical tree rows");
assert(findAll(fullBox, (n) => n.className.includes("tree-children")).length >= 2, "nested recursive .tree-children containers");
assert(findAll(fullBox, (n) => n.className.includes("tree-branch")).length === 3, "3 child .tree-branch containers");
assert(findAll(fullBox, (n) => n.className.includes("badge-model")).length === 4, "4 model badges in tree headers");
assert(findAll(fullBox, (n) => n.className.includes("phase-card")).length === 4, "4 phase stepper cards");
assert(fullTxt.includes("Planification 0%") && findAll(fullBox, (n) => n.className === "phase-seg").length === 3, "0-token phase shows 0% without 3% bar");
assert(findAll(fullBox, (n) => n.attrs && n.attrs.role === "button" && findAll(n, (k) => k.tagName === "BUTTON").length > 0).length === 0, "no nested button inside role=button");
// Incremental fast-path renderLiveView works on HTMLCollection (Array.isArray === false)
const tbBefore = fullBox.children[0];
renderLiveView(fullBox, payload, { paused: false, selectedAgentId: "w1" });
assert(fullBox.children[0] === tbBefore, "renderLiveView fast-path preserves toolbar on HTMLCollection");
// Keyboard Enter/Space on .tree-row triggers onSelect
let kbSelected = "";
const kbTree = renderAgentTree(payload.agents, { onSelect: (_ag, k) => { kbSelected = k; } });
const firstTreeRow = findAll(kbTree, (n) => n.className && n.className.includes("tree-row"))[0];
(firstTreeRow.listeners.keydown || []).forEach((fn) => fn({ key: "Enter", preventDefault() {} }));
assert(kbSelected === "coord", "Enter on .tree-row triggers onSelect");
kbSelected = "";
(firstTreeRow.listeners.keydown || []).forEach((fn) => fn({ key: " ", preventDefault() {} }));
assert(kbSelected === "coord", "Space on .tree-row triggers onSelect");
const treeNode = findAll(fullBox, (n) => n.className.includes("tree-wrap"))[0];
const treeTxt = collectText(treeNode);
assert(!treeTxt.includes("├─") && !treeTxt.includes("└─") && !treeTxt.includes("↳"), "no ASCII tree glyphs in renderAgentTree");
assert(!/·N[0-3]/.test(treeTxt), "no ·N0..N3 suffix in renderAgentTree");
assert(treeTxt.includes("Sonnet 4.6") && treeTxt.includes("G4 flash"), "readable short model badges in tree headers");
assert(findAll(fullBox, (n) => n.className.includes("gantt-mini")).length === 4, "4 timeline bars");
assert(fullTxt.includes("Racine") && fullTxt.includes("Swarm") && fullTxt.includes("Subagent") && fullTxt.includes("Workflow"), "source badges");
assert(findAll(fullBox, (n) => n.tagName === "OPTGROUP").length === 2, "live session selector renders Actives/Récentes/Archivées optgroups");
assert(fullTxt.includes("Audit Live · gravity") && fullTxt.includes("Autre · gravity-metrics") && fullTxt.includes("[archivée]"), "session option label·project & archived suffix");
assert(findAll(fullBox, (n) => n.tagName === "OPTION" && n.selected).length === 1, "single unique selected option");
assert(findAll(fullBox, (n) => n.attrs && n.attrs["data-action"] === "live-reset-session").length === 0, "no reset button without explicit selectedSessionId");

// Explicit selectedSessionId + archive_only fallback banner + idle dot + Mettre à jour
const archOnlyBox = makeNode("div");
const archOnlyPayload = {
  available: true,
  archive_only: true,
  sessions: [
    { conversation_id: "cid-1111", label: "Active", project: "gravity", category: "active", captured: true, archived: false, updated_at: new Date().toISOString() },
    { conversation_id: "cid-3333", label: "Purged Arch", project: "gravity", category: "archived", archived: true, archive_only: true, recorded: true, detail_slug: "purged-arch", updated_at: "2026-11-10T10:00:00Z" }
  ],
  selected_session: {
    conversation_id: "cid-3333", label: "Purged Arch", project: "gravity", workspace_kind: "code",
    captured: false, archived: true, recorded: true, archive_only: true, summary_only: true, detail_slug: "purged-arch",
    session_started_at: "2026-11-10T09:50:00Z", session_last_ts: "2026-11-10T10:00:00Z"
  },
  summary: { total_agents: 1, active_agents: 0, waiting_agents: 0, done_agents: 1, error_agents: 0, useful_tokens: 5000, cache_read_tokens: 10000, cache_hit_pct: 66.7, max_context_tokens: 40000, context_tokens: 40000, llm_calls: 3, tool_calls: 4, error_count: 0, duration_s: 60 },
  agents: [{ id: "root-cid-3333", role: "Session archivée", status: "done", source: "root", phase: "conception", depth: 0, model: "gemini-4-flash", workspace: "gravity", workspace_kind: "code", llm_calls: 3, tool_calls: 4, context_tokens: 40000, max_context_tokens: 40000, useful_tokens: 5000, duration_s: 60 }],
  recent_events: []
};
renderLiveView(archOnlyBox, archOnlyPayload, { selectedSessionId: "cid-3333" });
const archOnlyTxt = collectText(archOnlyBox);
assert(findAll(archOnlyBox, (n) => n.attrs && n.attrs["data-action"] === "live-reset-session").length === 1, "Session courante button shown when selectedSessionId set");
assert(archOnlyTxt.includes("Archive seule — transcript purgé") && archOnlyTxt.includes("Archive RO"), "archive_only banner and Archive RO badge displayed");
assert(findAll(archOnlyBox, (n) => n.className && n.className.includes("live-dot idle")).length === 1, "idle live-dot for archived/archive_only");
assert(findAll(archOnlyBox, (n) => n.id === "g-live-action" || (n.attrs && n.attrs["data-action"] === "live-metrics-action")).length === 0, "archived live session has no #g-live-action");
assert(!archOnlyTxt.includes("Non enregistrée") && !archOnlyTxt.includes("Enregistrer") && !archOnlyTxt.includes("Mettre à jour"), "archived live session hides Non enregistrée/Enregistrer/Mettre à jour");
assert(findAll(archOnlyBox, (n) => n.tagName === "OPTION" && n.selected).length === 1, "single selected option with explicit selectedSessionId");

// Collision session_key selection + AC-4: no hidden_subagents_count / toggle-live-full banner even on legacy payload
const colBox = makeNode("div");
const colPayload = {
  available: true,
  sessions: [
    { conversation_id: "cid-shared", session_key: "cid-shared", label: "Live Run", project: "gravity", category: "active", captured: true, archived: false },
    { conversation_id: "cid-shared", session_key: "2026-12-01_run-arch", label: "Archived Run", project: "gravity", category: "archived", archived: true, archive_only: true, detail_slug: "2026-12-01_run-arch" }
  ],
  selected_session: {
    conversation_id: "cid-shared", session_key: "2026-12-01_run-arch", label: "Archived Run", project: "gravity", workspace_kind: "code",
    archived: true, archive_only: true, recorded: true, detail_slug: "2026-12-01_run-arch",
    start_step: 4, hidden_subagents_count: 3, full_conversation: false
  },
  summary: { total_agents: 1 }, agents: [], recent_events: []
};
renderLiveView(colBox, colPayload, { selectedSessionId: "2026-12-01_run-arch" });
const colOpts = findAll(colBox, (n) => n.tagName === "OPTION");
assert(colOpts.length === 2 && !colOpts[0].selected && colOpts[1].selected && colOpts[1].value === "2026-12-01_run-arch", "session_key selects archived collision option distinctly");
const colTxt = collectText(colBox);
assert(!colTxt.includes("hors fenêtre") && !colTxt.includes("Tout afficher") && !colTxt.includes("Vue complète") && !colTxt.includes("Fenêtre courante"), "no hidden_subagents_count or full_conversation banner rendered");
assert(findAll(colBox, (n) => n.attrs && n.attrs["data-action"] === "toggle-live-full").length === 0, "no toggle-live-full button rendered");
const inspNode = findAll(fullBox, (n) => n.id === "g-live-inspector")[0];
const inspTxt = collectText(inspNode);
assert(inspTxt.includes("Builder") && inspTxt.includes("↳ Coordinator · N1") && inspTxt.includes("styles.py") && inspTxt.includes("13:00:00") && !inspTxt.includes("@w1 GO"), "inspector filters events by selected agent and shows HH:MM:SS");
const evBoardBox = makeNode("div");
renderLiveView(evBoardBox, payload, { selectedAgentId: "__all__", eventFilter: "board" });
const evBoardTxt = collectText(findAll(evBoardBox, (n) => n.id === "g-live-inspector")[0]);
assert(evBoardTxt.includes("@w1 GO") && !evBoardTxt.includes("styles.py") && evBoardTxt.includes("13:01:00"), "eventFilter board keeps only board events");

const phaseBox = makeNode("div");
renderLiveView(phaseBox, payload, { phaseFilter: "production", selectedAgentId: "w1" });
assert(findAll(phaseBox, (n) => n.className.includes("tree-row")).length === 3, "phase filter keeps matching subtree + ancestor");
assert(findAll(phaseBox, (n) => n.className.includes("dimmed")).length === 1, "non-matching ancestor is dimmed under phase filter");

const rootPhTree = buildAgentHierarchy([
  { id: "r1", role: "Session racine", source: "root", depth: 0, phase: "planification", phases: ["conception", "planification"] },
  { id: "c1", role: "Worker", source: "swarm", parent_id: "r1", depth: 1, phase: "production" }
]);
const rootPhRes = filterAgentHierarchy(rootPhTree, "conception", "");
assert(rootPhRes.directMatch.has("r1") && !rootPhRes.directMatch.has("c1") && rootPhRes.keepKeys.has("r1") && !rootPhRes.keepKeys.has("c1"), "filterAgentHierarchy matches root ag.phases");

const searchBox = makeNode("div");
renderLiveView(searchBox, payload, { searchQuery: "Lint", selectedAgentId: "w3" });
assert(findAll(searchBox, (n) => n.className.includes("tree-row")).length === 3 && findAll(searchBox, (n) => n.className.includes("dimmed")).length === 2, "search filter preserves dimmed ancestor chain");

const collapsedBox = makeNode("div");
renderLiveView(collapsedBox, payload, { collapsedAgents: { coord: true }, selectedAgentId: "__all__" });
assert(findAll(collapsedBox, (n) => n.className.includes("tree-row")).length === 1, "collapsed root hides descendants");
assert(collectText(collapsedBox).includes("+3"), "collapsed root shows +3 hidden descendants badge");
const globalInspNode = findAll(collapsedBox, (n) => n.id === "g-live-inspector")[0];
const globalInsp = collectText(globalInspNode);
assert(globalInsp.includes("Activité récente (3)") && globalInsp.includes("@w1 GO") && globalInsp.includes("styles.py"), "global inspector mode shows all events");
assert(findAll(globalInspNode, (n) => n.className && n.className.includes("ws-list")).length === 0, "global inspector omits duplicate workspace breakdown");

const compactLiveBox = makeNode("div");
renderLiveView(compactLiveBox, payload, { compact: true, selectedAgentId: "w1" });
assert(findAll(compactLiveBox, (n) => n.id === "g-live-inspector").length === 0, "compact Session omits bottom inspector (uses slide-over)");
assert(findAll(compactLiveBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "open-live-inspector").length === 1, "compact Session renders Flux button for slide-over");

assert(resolveAgentModel({ by_model: { "gemini-4-neon-high": { calls: 12 }, "gemini-4-hydrogen-high": { calls: 3 } } }) === "gemini-4-neon-high", "resolveAgentModel by_model");
assert(resolveAgentModel({ model: "gemini-pro" }) === "gemini-pro", "resolveAgentModel legacy");
assert(resolveAgentToolCalls({ tool_calls_total: 42 }) === 42 && resolveAgentToolCalls({ tool_calls: 9 }) === 9, "resolveAgentToolCalls");

state.metricsSub = "sessions";
state.sessionTarget = "s-35";
state.sessionDetailSub = "agents";
const manyMetricsAgents = [
  { conversation_id: "cid-root", role: "root", source: "root", depth: 0, category: "orchestration", workspace: "gravity-workshop", workspace_kind: "atelier", by_model: { "gemini-4-neon-high": { calls: 10 } }, tool_calls_total: 41, llm_calls: 10, input_tokens: 15000, output_tokens: 3000, cache_read_tokens: 40000, max_context_tokens: 90000, active_s: 125, clean_termination: true, cost_usd: { total_usd: 0.42 } },
  { conversation_id: "cid-intr", role: "Scout", source: "subagent", parent_id: "cid-root", depth: 1, category: "discovery", workspace: "gravity", workspace_kind: "code", by_model: { "gemini-4-hydrogen-high": { calls: 4 } }, tool_calls_total: 11, llm_calls: 4, max_context_tokens: 30000, active_s: 35, clean_termination: false, error_steps: 0 },
  { conversation_id: "cid-err", role: "Audit", source: "workflow", parent_id: "cid-root", depth: 1, category: "verification", workspace: "gravity", workspace_kind: "code", by_model: { "gemini-4-hydrogen-high": { calls: 3 } }, tool_calls_total: 9, llm_calls: 3, max_context_tokens: 40000, active_s: 45, clean_termination: false, error_steps: 2, total_anomalies: 3 }
];
for (let i = 3; i < 35; i++) {
  manyMetricsAgents.push({
    conversation_id: "cid-w-" + i, role: "Worker-" + i, source: "swarm", parent_id: "cid-root", depth: 1,
    category: "build", workspace: "gravity", workspace_kind: "code", by_model: { "gemini-4-hydrogen-high": { calls: 2 } },
    tool_calls_total: 5, llm_calls: 2, max_context_tokens: 25000, active_s: 20, clean_termination: true
  });
}
state.metrics.records = [{ conversation_id: "cid-root", label: "Session 35", detail_slug: "s-35", project: "gravity", status: "archived", input_tokens: 15000, output_tokens: 3000, cache_read_tokens: 40000, total_tokens: 58000, max_context_tokens: 90000, llm_calls: 17, tool_calls: 61 }];
state.metrics.total_matching = 240;
state.metrics.filters = { limit: 100 };
state.metrics.truncated = true;
state.sessionDetail = {
  found: true, source: "history_fallback", summary_only: true, slug: "s-35", conversation_id: "cid-root", label: "Session 35",
  record: state.metrics.records[0],
  detail: { summary: { input_tokens: 15000, output_tokens: 3000, cache_read_tokens: 40000 }, agents: manyMetricsAgents }
};
const det35Box = makeNode("div");
renderMetricsUnifiedView(det35Box);
const det35Txt = collectText(det35Box);
assert(findAll(det35Box, (n) => n.className && n.className.includes("tree-row")).length === 35, "metrics detail renders all 35 agents in tree");
assert(findAll(det35Box, (n) => n.className === "slide-over").length === 1 && findAll(det35Box, (n) => n.id === "g-session-inspector").length === 1, "metrics detail renders in slide-over with inspector");
assert(det35Txt.includes("35 agent(s)") && det35Txt.includes("Worker-34") && det35Txt.includes("Outils : 41"), "35th agent & tool_calls_total");
assert(det35Txt.includes("history_fallback"), "slide-over displays history_fallback notice when summary_only");
assert(det35Txt.includes("1 / 240 session(s)") && det35Txt.includes("tronquée"), "pagination X / Y counter and truncated banner rendered");
assert(findAll(det35Box, (n) => n.attrs && n.attrs["data-action"] === "open-live-session").length >= 2, "Ouvrir cockpit button on session card and slide-over");
const cardUpd = findAll(det35Box, (n) => n.attrs && n.attrs["data-cli-action"] === "update");
assert(cardUpd.length >= 2 && cardUpd[0].attrs["data-label"] === "Session 35" && cardUpd[0].attrs["data-slug"] === "s-35", "update propagates label and detail_slug");

state.metrics.truncated = false;
const loadMoreBox = makeNode("div");
renderMetricsUnifiedView(loadMoreBox);
assert(findAll(loadMoreBox, (n) => n.attrs && n.attrs["data-action"] === "metrics-load-more").length === 1, "Charger plus button shown when total_matching > records.length and not truncated");
state.metrics.total_matching = 1;
delete state.metrics.filters;

state.architectSub = "projects";
state.architect = {
  available: true,
  atelier_root: "/tmp/gravity-workshop",
  discovery_source: "architect_registry",
  ecosystem: { exists: true, size_bytes: 2048, budget_bytes: 6000, over_budget: false, alerts: [] },
  delta: { exists: true, editorial_status: "NO_EDITORIAL_CHANGES", date: "2026-11-26", hygiene_alerts: [] },
  watches_count: 2,
  archived_specs_count: 1,
  archived_tasks_count: 2,
  projects: [{ id: "gravity", name: "Gravity", path: "../gravity", role: "core", main_branch: "main", default_dev_branch: "dev", release_main: "0.3.0", dev_status: "ahead 2", installed_version: "0.3.0", wip_status: "clean", specs_count: 1, tasks_count: 2, audits_count: 1, card_bytes: 1200, card_uri: "file:///tmp/gravity.md" }],
  specs: [{ filename: "s.md", title: "Spec UI", target_project: "gravity", status: "validated", status_code: "validated", date: "2026-11-26", size_bytes: 900, uri: "file:///tmp/s.md" }],
  tasks: [{ filename: "t1.md", title: "Task W1", target_project: "gravity", wave: 1, status: "done", status_code: "done", workflow_profile: "quick", expected_branch: "dev", dependencies: [], date: "2026-11-26", uri: "file:///tmp/t1.md" }],
  waves_summary: { total_tasks: 1, waves_count: 1, waves: [{ wave: 1, tasks_count: 1, projects: ["gravity"], status_counts: { done: 1 } }] },
  audits: []
};
const archBox = makeNode("div");
renderArchitectView(archBox);
const archTxt = collectText(archBox);
assert(findAll(archBox, (n) => n.className === "proj-grid").length === 1 && archTxt.includes("Voir sessions") && archTxt.includes("Ouvrir fiche"), "architect projects grid & cross-link");
state.architectSub = "waves";
const archWaves = makeNode("div");
renderArchitectView(archWaves);
assert(findAll(archWaves, (n) => n.className === "wave-group").length === 1 && collectText(archWaves).includes("Vague 1"), "architect waves group");

const pausedBox = makeNode("div");
payload.selected_session.captured = true;
renderLiveView(pausedBox, payload, { paused: true });
const pausedTxt = collectText(pausedBox);
assert(!pausedTxt.includes("Mettre à jour") && !pausedTxt.includes("Enregistrer") && pausedTxt.includes("Reprendre") && pausedTxt.includes("En pause"), "captured & paused labels without capture action");

// Session slide-over: simple Supprimer, no Ignorer, no USD, Sauvegarder edit form, METRICS.md/Audit links with ← Retour
state.sessionTarget = "s-35";
state.sessionDetailSub = "summary";
state.sessionEditOpen = true;
state.sessionDetail.report_md_uri = "file:///tmp/session-report.md";
state.metrics.metrics_md_uri = "file:///tmp/METRICS.md";
state.metrics.audit_links_by_session = { "cid-root": [{ audit_id: "aud-linked.md", title: "Audit Lié" }] };
const archDetBox = makeNode("div");
renderMetricsUnifiedView(archDetBox);
const archDetTxt = collectText(archDetBox);
["Ignorer", "À enregistrer", "Enregistrer", "Tout enregistrer", "Ignorées", "Réactiver", "Atelier", "Code", "$"].forEach((forb) => {
  assert(!archDetTxt.includes(forb), "Historique & Slide-Over exclude forbidden token: " + forb);
});
assert(archDetTxt.includes("Sauvegarder") && archDetTxt.includes("Supprimer") && archDetTxt.includes("METRICS.md") && archDetTxt.includes("Audit Lié"), "Slide-Over renders Sauvegarder, Supprimer, METRICS.md and linked audit");
assert(findAll(archDetBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-cli-action"] === "ignore").length === 0, "slide-over hides Ignorer button");
assert(findAll(archDetBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "open-file" && n.attrs["data-push"] === "1").length === 2, "Slide-Over METRICS.md and Ouvrir .md both set data-push=1");
assert(findAll(archDetBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "read-audit" && n.attrs["data-push"] === "1").length === 1, "Slide-Over linked audit sets data-push=1");
delete state.sessionDetail.report_md_uri;

state.slideStack = [{ _metricsKind: "session", title: "S1" }, { _metricsKind: "audit", title: "Audit Lié" }];
const stackBackBox = makeNode("div");
renderMetricsUnifiedView(stackBackBox);
assert(findAll(stackBackBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "slideover-back" && collectText(n).includes("← Retour")).length === 1, "Slide-Over header renders ← Retour when slideStack.length > 1");
state.slideStack = [];
state.sessionEditOpen = false;
state.sessionTarget = "";
state.sessionDetail = null;
delete state.metrics.metrics_md_uri;
delete state.metrics.audit_links_by_session;

// 3-axis token analytics (Par Modèle, Par Mode, Par Dépôt) & Audit Comparator A vs B (linked_metrics, primary_models, by_category)
state.metricsSub = "overview";
state.metricsWorkspace = "gravity-workshop";
state.metricsRepo = "all";
state.metricsAxis = "model";
state.auditCompareA = "aud-1.md";
state.auditCompareB = "aud-2.md";
state.metrics.workspaces = ["gravity-workshop", "saas-billing-app"];
state.metrics.default_workspace = "gravity-workshop";
state.metrics.repos_by_workspace = { "gravity-workshop": ["gravity", "gravity-metrics"], "saas-billing-app": ["billing-api"] };
state.metrics.kpis = {
  sessions_count: 6, archived_count: 6, active_count: 0, total_tokens: 900000, useful_tokens: 150000,
  avg_tokens_per_session: 150000, avg_useful_tokens_per_session: 25000, avg_cache_hit_rate_pct: 83.3, total_llm_calls: 42
};
state.metrics.analytics = {
  by_session_mode: { Continu: { label: "Continu", count: 4, total_tokens: 640000, avg_tokens: 160000, avg_useful_tokens: 24000, cache_hit_rate_pct: 86.0, share_pct: 71.1 } },
  by_model: { "gemini-4-flash": { label: "gemini-4-flash", count: 5, total_tokens: 550000, avg_tokens: 110000, avg_useful_tokens: 18000, cache_hit_rate_pct: 87.2, share_pct: 61.1 } }
};
state.metrics.by_project = [{ project: "gravity", sessions: 6, total_tokens: 900000, useful_tokens: 150000, cache_hit_rate_pct: 83.3, share_pct: 100 }];
state.metrics.audits = [
  {
    audit_id: "aud-1.md", rel_path: "aud-1.md", title: "Audit Ref", date: "2026-11-20", verdict: "PASS", verdict_tone: "ok", workspace: "gravity-workshop", size_bytes: 1200,
    linked_metrics: {
      sessions_count: 3, avg_tokens_per_session: 200000, avg_useful_tokens_per_session: 30000, avg_cache_hit_rate_pct: 82.0,
      primary_models: [{ model: "gemini-4-pro", share_pct: 80 }],
      by_category: { build: { label: "Construction", avg_tokens_per_session: 120000 } }
    }
  },
  {
    audit_id: "aud-2.md", rel_path: "aud-2.md", title: "Audit Target", date: "2026-11-27", verdict: "PASS", verdict_tone: "ok", workspace: "gravity-workshop", size_bytes: 1400,
    linked_metrics: {
      sessions_count: 3, avg_tokens_per_session: 140000, avg_useful_tokens_per_session: 21000, avg_cache_hit_rate_pct: 88.0,
      primary_models: [{ model: "gemini-4-flash", share_pct: 75 }],
      by_category: { build: { label: "Construction", avg_tokens_per_session: 84000 } }
    }
  }
];
[["model", "G4 flash"], ["mode", "Continu"], ["repo", "gravity"]].forEach(([ax, expected]) => {
  state.metricsAxis = ax;
  const axBox = makeNode("div");
  renderMetricsUnifiedView(axBox);
  const axTxt = collectText(axBox);
  assert(axTxt.includes("Par Modèle") && axTxt.includes("Par Mode") && axTxt.includes("Par Dépôt"), "Synthèse renders Par Modèle / Par Mode / Par Dépôt");
  assert(axTxt.includes(expected), "axis " + ax + " renders " + expected);
  assert(!axTxt.includes("Comparateur d'Audits A vs B"), "Synthèse subtab excludes Audits comparator");
});
assert(findAll(makeNode("div"), () => false).length === 0, "sanity");
const ovMetBox = makeNode("div");
state.metrics.records = [
  { conversation_id: "r1", workspace: "gravity-workshop", project: "gravity", primary_model: "gemini-4-flash", session_mode: "continuous", total_tokens: 10000, input_tokens: 2000, output_tokens: 1000, llm_calls: 1, cache_hit_rate_pct: 50 },
  { conversation_id: "r2", workspace: "gravity-workshop", project: "gravity", primary_model: "claude-sonnet-4-6", session_mode: "cycle", total_tokens: 50000, input_tokens: 10000, output_tokens: 5000, llm_calls: 20, cache_hit_rate_pct: 60 },
  { conversation_id: "r3", workspace: "gravity-workshop", project: "gravity-metrics", primary_model: "gemini-4-flash", session_mode: "cycle", total_tokens: 20000, input_tokens: 4000, output_tokens: 2000, llm_calls: 5, cache_hit_rate_pct: 70 }
];
renderMetricsUnifiedView(ovMetBox);
const ovSubBar = findAll(ovMetBox, (n) => n.className === "subtabs")[0];
const ovSubBtns = findAll(ovSubBar, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "metrics-sub");
assert(ovSubBtns.map((b) => b.attrs["data-sub"]).join(",") === "sessions,overview,audits", "Historique renders 3 segmented subtabs Sessions, Synthèse, Audits");
const ovMetTxt = collectText(ovMetBox);
assert(!ovMetTxt.includes("Moy. utiles / session"), "Synthèse drops duplicate Moy. utiles / session KPI");
assert(ovMetTxt.includes("Efficacité Token") && ovMetTxt.includes("Tok/mut.") && ovMetTxt.includes("Cache Hit moyen") && ovMetTxt.includes("Autocompacts") && !ovMetTxt.includes("$"), "Synthèse renders 100% Token Efficiency KPIs with 0 USD");
const ovSparks = findAll(ovMetBox, (n) => n.tagName === "POLYLINE");
assert(ovSparks.length >= 2, "Synthèse renders sparklines");

// Dynamic Synthèse recalculation in tokens when filtering by repo + Par Dépôt uses by_project when !isNarrowed + mode mapping
state.metrics.by_project = [{ project: "by-proj-server", sessions: 3, total_tokens: 80000, useful_tokens: 16000, cache_hit_rate_pct: 70, share_pct: 100 }];
state.metricsRepo = "all";
state.metricsAxis = "repo";
const bpNonEmptyBox = makeNode("div");
renderMetricsUnifiedView(bpNonEmptyBox);
assert(collectText(bpNonEmptyBox).includes("by-proj-server") && collectText(bpNonEmptyBox).includes("70,0 %"), "Par Dépôt uses met.by_project when !isNarrowed even with non-empty records");
state.metrics.by_project = [{ project: "by-proj-avg", sessions: 3, total_tokens: 80000, useful_tokens: 16000, avg_cache_hit_rate_pct: 64.2, share_pct: 100 }];
const bpAvgBox = makeNode("div");
renderMetricsUnifiedView(bpAvgBox);
const bpAvgTxt = collectText(bpAvgBox);
assert(bpAvgTxt.includes("by-proj-avg") && bpAvgTxt.includes("64,2 %"), "Par Dépôt falls back to avg_cache_hit_rate_pct when cache_hit_rate_pct is omitted");
const modeMap = _fallbackAnalyticsAxis([
  { session_mode: "continuous", execution_mode: "swarm", total_tokens: 10000, input_tokens: 2000, output_tokens: 1000 },
  { session_mode: "cycle", execution_mode: "single", total_tokens: 20000, input_tokens: 4000, output_tokens: 2000 }
], "mode");
assert(Boolean(modeMap["Continu · swarm"]) && Boolean(modeMap["Cycle 4 phases · single"]), "_fallbackAnalyticsAxis mode maps session_mode + execution_mode");

state.metricsRepo = "gravity-metrics";
state.metricsAxis = "repo";
const dynSynBox = makeNode("div");
renderMetricsUnifiedView(dynSynBox);
const dynSynTxt = collectText(dynSynBox);
assert(dynSynTxt.includes("1 sess.") && dynSynTxt.includes("20 k") && !dynSynTxt.includes("50 k"), "Synthèse dynamically recalculates KPIs & breakdown in tokens for selected repo");
state.metricsRepo = "all";

state.metricsSub = "audits";
state.auditCompareOpen = false;
const audBox = makeNode("div");
renderMetricsUnifiedView(audBox);
const audTxt = collectText(audBox);
assert(audTxt.includes("Comparateur d'Audits A vs B") && audTxt.includes("Modèles dominants") && audTxt.includes("-30 %"), "Audits subtab renders audit comparator A vs B");
assert(findAll(audBox, (n) => n.className && n.className.includes("ab-row")).length >= 1, "audit comparator category diff bar rendered");
const audFold = findAll(audBox, (n) => n.id === "g-audit-cmp-fold")[0];
assert(audFold && audFold.tagName === "DETAILS" && !audFold.open && !audFold.getAttribute("open"), "audit comparator collapsed by default inside <details>");
const audPinA = findAll(audBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "pin-audit-compare")[0];
audPinA.listeners.click[0]();
assert(state.auditCompareOpen === true, "pin-audit-compare opens audit comparator fold");
state.auditCompareOpen = false;
state.metrics.records = [];

// Pure-DOM Markdown reader for auditData
state.metricsSub = "overview";
state.auditTarget = "aud-md.md";
state.auditData = {
  found: true, title: "Audit MD", verdict: "PASS", verdict_tone: "ok",
  content: "# Titre Principal\n## Sous-section\n- point un\n- point deux\n```py\nprint('ok')\n```\nParagraphe final"
};
const mdBox = makeNode("div");
renderMetricsUnifiedView(mdBox);
assert(findAll(mdBox, (n) => n.tagName === "H2" && n.textContent === "Titre Principal").length === 1, "markdown H2 heading rendered");
assert(findAll(mdBox, (n) => n.tagName === "H3" && n.textContent === "Sous-section").length === 1, "markdown H3 heading rendered");
assert(findAll(mdBox, (n) => n.tagName === "LI").length === 2, "markdown list items rendered");
assert(findAll(mdBox, (n) => n.tagName === "PRE" && n.textContent.includes("print('ok')")).length === 1, "markdown fenced code rendered");
assert(collectText(mdBox).includes("Paragraphe final"), "markdown paragraph rendered");
state.auditTarget = "";
state.auditData = null;

// Overview: doc.warnings shown when ov.warnings=[], m.errors inline, module without tab inspection & readable info.ui
state.overview = {
  doctor: { status: "warn", module_count: 2, valid_count: 1, warnings: ["Doc Warn Only"] },
  warnings: [],
  tabs: [{ id: "overview", kind: "core", label: "Système" }],
  modules: [
    { id: "mod-notab", display_name: "NoTab", valid: false, errors: ["Module contract invalid"] },
    { id: "core", display_name: "Core", valid: true, commands: ["/gravity"] }
  ]
};
state.moduleCache = state.moduleCache || {};
state.moduleLoading = state.moduleLoading || {};
state.moduleCache["mod-notab"] = {
  found: true, valid: true, plugin_name: "notab", version: "1.0", role: "helper",
  ui: { mode: "panel", target: "mod-notab" }, storage: { subdir: "notab", exists: true }, top_entries: []
};
const ovBox = makeNode("div");
renderOverviewView(ovBox);
const ovTxt = collectText(ovBox);
assert(ovTxt.includes("Doc Warn Only"), "doc.warnings shown when ov.warnings is empty []");
assert(ovTxt.includes("Module contract invalid"), "m.errors shown inline on invalid module");
const noTabCard = findAll(ovBox, (n) => n.className === "mod-card")[0];
assert(noTabCard && (noTabCard.listeners.click || []).length === 1, "module without tab has click inspection handler");
state.slideOver = null;
noTabCard.listeners.click[0]();
assert(state.slideOver && state.slideOver.title.includes("NoTab"), "clicking module without tab opens slideOver inspection");
const modPane = makeNode("div");
state.slideOver.render(modPane);
const modPaneTxt = collectText(modPane);
assert(modPaneTxt.includes("panel (mod-notab)") && !modPaneTxt.includes('{"mode"'), "info.ui formatted readably");
state.slideOver = null;

// Metrics: 3-tier hierarchy (Workspace -> Sessions|Synthèse|Audits -> Dépôt), real by_project.useful_tokens, non-sticky inspector, A/B chips, reset filters, aria-labels
state.metricsWorkspace = "gravity-workshop";
state.metricsRepo = "gravity";
state.metricsQ = "Sess";
state.metricsSort = "errors";
state.metricsSub = "overview";
state.metrics = {
  workspaces: ["gravity-workshop", "saas-billing-app"],
  default_workspace: "gravity-workshop",
  repos_by_workspace: { "gravity-workshop": ["gravity", "gravity-metrics"], "saas-billing-app": ["billing-api"] },
  projects: ["gravity"],
  kpis: { sessions_count: 2, total_tokens: 13000, useful_tokens: 4200, total_llm_calls: 10 },
  by_workspace: [],
  by_project: [{ project: "gravity", llm_calls: 9, useful_tokens: 4200, sessions: 2 }],
  records: [
    { conversation_id: "c1", workspace: "gravity-workshop", project: "gravity", label: "Sess A", total_tokens: 5000, input_tokens: 1500, output_tokens: 500, llm_calls: 3, cache_hit_rate_pct: 50, error_steps: 2, wall_clock_s: 100 },
    { conversation_id: "c2", workspace: "gravity-workshop", project: "gravity", label: "Sess B", total_tokens: 8000, input_tokens: 2000, output_tokens: 200, llm_calls: 7, cache_hit_rate_pct: 75, error_steps: 0, wall_clock_s: 50 }
  ],
  total_matching: 42,
  pending_sessions: [],
  ignored_sessions: [],
  audits: []
};
const bpBox = makeNode("div");
renderMetricsUnifiedView(bpBox);
const bpTxt = collectText(bpBox);
assert(bpTxt.includes("4 k") && !bpTxt.includes("9 k"), "by_project fallback uses real useful_tokens without llm_calls*1000 synthesis");
// Verify 3-tier DOM order: Workspace -> Subtabs -> Dépôt (present on Synthèse too)
const t3Children = Array.from(findAll(bpBox, (n) => n.id === "g-metrics-content")[0].children);
const t1Idx = t3Children.findIndex((n) => n.attrs && n.attrs["data-ux-id"] === "historique.scope");
const t2Idx = t3Children.findIndex((n) => n.attrs && n.attrs["data-ux-id"] === "historique.tabs");
const t3Idx = t3Children.findIndex((n) => n.attrs && n.attrs["data-ux-id"] === "historique.filters");
assert(t1Idx === 0 && t2Idx === 1 && t3Idx === 2, "Historique renders strict 3-tier hierarchy Workspace -> Tabs -> Dépôt");
const wsOpts = findAll(t3Children[t1Idx], (n) => n.tagName === "OPTION");
assert(wsOpts.length === 2 && wsOpts.map((o) => o.value).join(",") === "gravity-workshop,saas-billing-app" && !collectText(t3Children[t1Idx]).includes("Tous les workspaces") && !wsOpts.some((o) => o.value === "gravity-metrics"), "Workspace selector lists workspaces only without Tous les workspaces or repos");
const repoOpts = findAll(t3Children[t3Idx], (n) => n.tagName === "OPTION");
assert(repoOpts[0].value === "all" && collectText(repoOpts[0]) === "Tous les dépôts" && repoOpts.map((o) => o.value).join(",") === "all,gravity,gravity-metrics", "Dépôt selector defaults to Tous les dépôts followed by workspace repos");

state.metricsSub = "sessions";
state.compareOpen = true;
state.sessionEditOpen = true;
state.sessionTarget = "c1";
state.sessionDetailSub = "agents";
state.sessionDetail = {
  found: true, slug: "c1", conversation_id: "c1", label: "Sess A", record: state.metrics.records[0],
  detail: { summary: {}, agents: [{ id: "a1", role: "Coord", depth: 0, llm_calls: 3, tool_calls: 2 }] }
};
const sessBox = makeNode("div");
renderMetricsUnifiedView(sessBox);
const sessTxt = collectText(sessBox);
assert(sessTxt.includes("Sessions (42)") && !sessTxt.includes("À enregistrer") && !sessTxt.includes("Ignorées"), "Sessions tab uses total_matching without pending/ignored sub-filters");
assert(sessTxt.includes("Réinitialiser"), "reset filters button rendered");
const qMetricsInp = findAll(sessBox, (n) => n.id === "g-metrics-q")[0];
assert(qMetricsInp && Boolean(qMetricsInp.getAttribute("aria-label")), "g-metrics-q has aria-label");
const editLblInp = findAll(sessBox, (n) => n.id === "g-edit-label")[0];
assert(editLblInp && editLblInp.getAttribute("aria-label") === "Label", "session edit field has aria-label");
assert(findAll(sessBox, (n) => n.className && n.className.includes("g-chip ok")).length >= 1 && findAll(sessBox, (n) => n.className && n.className.includes("g-chip warn")).length >= 1, "A/B comparator uses .g-chip ok/warn for positive/negative deltas");
const drawer = findAll(sessBox, (n) => n.className === "slide-over")[0];
const inspIdx = Array.from(drawer.children).findIndex((c) => c.id === "g-session-inspector");
const treeIdx = Array.from(drawer.children).findIndex((c) => c.className && c.className.includes("tree-wrap"));
assert(inspIdx >= 0 && treeIdx > inspIdx && drawer.children[inspIdx].style.position !== "sticky" && !drawer.children[inspIdx].style.maxHeight, "non-sticky compact inspector precedes agent tree in slide-over");
assert(findAll(sessBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "pin-compare").length === 4, "A/B pin-compare buttons shown when compareOpen=true");
assert(findAll(sessBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "pin-compare").every((b) => Boolean(b.getAttribute("title") && b.getAttribute("aria-label"))), "A/B buttons expose explicit title and aria-label");
const rstBtn = findAll(sessBox, (n) => n.id === "g-metrics-reset")[0];
assert(rstBtn.className.includes("btn-primary"), "reset button highlighted when filters active");
rstBtn.listeners.click[0]();
assert(state.metricsRepo === "all" && state.metricsProject === "" && state.metricsQ === "" && state.metricsSort === "date", "reset filters clears metricsRepo=all, metricsQ, metricsSort");
state.sessionTarget = "";
state.sessionDetail = null;
state.sessionEditOpen = false;
state.compareOpen = false;
const noCmpBox = makeNode("div");
renderMetricsUnifiedView(noCmpBox);
assert(findAll(noCmpBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "pin-compare").length === 0, "A/B buttons hidden outside Comparer mode");
assert(findAll(noCmpBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "toggle-metrics-menu").length === 1, "Maintenance menu button rendered in Étage 1");
assert(findAll(noCmpBox, (n) => n.id === "g-metrics-project").length === 1, "Dépôt selector rendered in Étage 3");

// Architect: single <option selected>, ECOSYSTEM.md budget gauge, wave progress bar, quick filter #g-arch-q
state.selectedAtelier = "/a2";
state.architectSub = "waves";
state.architectQ = "W1";
state.architect = {
  available: true,
  atelier_root: "/a1",
  ateliers: [{ workspace_path: "/a1", workspace_name: "A1" }, { workspace_path: "/a2", workspace_name: "A2" }],
  ecosystem: { exists: true, size_bytes: 3000, budget_bytes: 6000, over_budget: false, alerts: [] },
  delta: { exists: true, editorial_status: "OK", hygiene_alerts: [] },
  projects: [{ id: "gravity", name: "Gravity" }],
  specs: [],
  tasks: [
    { filename: "t1.md", title: "Task W1", target_project: "gravity", wave: 1, status: "done", status_code: "done" },
    { filename: "t2.md", title: "Other", target_project: "gravity", wave: 2, status: "ready", status_code: "ready" }
  ],
  waves_summary: { waves_count: 2, waves: [] },
  audits: []
};
const archFltBox = makeNode("div");
renderArchitectView(archFltBox);
assert(findAll(archFltBox, (n) => n.tagName === "OPTION" && n.selected).length === 1, "g-arch-ws selects single option");
assert(findAll(archFltBox, (n) => n.attrs && n.attrs["aria-label"] === "Budget ECOSYSTEM.md").length === 1, "ECOSYSTEM.md budget gauge rendered");
assert(findAll(archFltBox, (n) => n.attrs && n.attrs["aria-label"] === "Avancement vague").length === 1, "wave progress bar rendered");
assert(collectText(archFltBox).includes("Task W1") && !collectText(archFltBox).includes("Other"), "g-arch-q filters tasks");
const archQInp = findAll(archFltBox, (n) => n.id === "g-arch-q")[0];
assert(archQInp && archQInp.getAttribute("data-global-search") === "1", "g-arch-q wired to global '/' search");
assert(findAll(archFltBox, (n) => n.className === "kbd-hint" && n.textContent === "/").length === 1, "g-arch-q shows '/' kbd hint");
assert(findAll(archFltBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "nav-history" && !n.attrs["data-project"]).length === 0, "redundant Historique button removed from Projets header");

state.architectSub = "projects";
state.architectQ = "";
state.architect.discovery_source = "architect_registry";
state.architect.atelier_root = "/tmp/my-atelier-dir";
state.architect.ateliers = [{ workspace_path: "/tmp/my-atelier-dir", workspace_name: "Nom Affichage Différent" }];
state.architect.projects = [{ id: "gravity", name: "Gravity", path: "../gravity", role: "core", main_branch: "main", default_dev_branch: "dev", release_main: "0.3.0", installed_version: "0.3.0", wip_status: "clean", specs_count: 1, tasks_count: 2, audits_count: 1, card_bytes: 1200, card_uri: "file:///tmp/gravity.md" }];
state.architect.specs = [{ filename: "s.md", title: "Spec UI", target_project: "gravity", status: "validated", status_code: "validated", date: "2026-11-26", size_bytes: 900, uri: "file:///tmp/s.md" }];
const archProjBox = makeNode("div");
renderArchitectView(archProjBox);
const voirBtn = findAll(archProjBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "nav-history")[0];
assert(voirBtn && voirBtn.attrs["data-workspace"] === "my-atelier-dir" && voirBtn.attrs["data-repo"] === "gravity", "_wsFromArch prefers atelier_root basename over workspace_name for Voir sessions");
const projCard = findAll(archProjBox, (n) => n.className && n.className.includes("agent-card"))[0];
const projSurfaceTxt = collectText({ children: Array.from(projCard.children).filter((c) => c.tagName !== "DETAILS") });
assert(!/main:|dev:|rel:|inst:|WIP:/.test(projSurfaceTxt) && projSurfaceTxt.includes("Dépôt propre"), "project card surface humanizes statuses without raw git/version pills");
assert(findAll(projCard, (n) => n.tagName === "DETAILS").length === 1, "project card moves technical details into <details>");
assert(!collectText(archProjBox).includes("source: architect_registry"), "Architect header humanizes discovery_source");

state.architectSub = "specs";
const archSpecsBox = makeNode("div");
renderArchitectView(archSpecsBox);
const specTblWrap = findAll(archSpecsBox, (n) => n.className && n.className.includes("tbl-responsive"))[0];
assert(Boolean(specTblWrap), "Specs table uses .tbl-responsive");
const specTds = findAll(specTblWrap, (n) => n.tagName === "TD");
assert(specTds.length === 6 && specTds.every((td) => Boolean(td.getAttribute("data-label"))), "all Specs table <td> have data-label");

// Overview: human labels without raw doctor:/ui:/home:/top_entries jargon, CTAs on warnings/empty states, responsive legacy table
state.overview = {
  doctor: { status: "ok", module_count: 1, valid_count: 1, legacy_count: 1, warnings: ["Alerte test"] },
  registry_source: "registry",
  warnings: [],
  tabs: [{ id: "overview", kind: "core", label: "Système" }],
  modules: [{ id: "core", display_name: "Core", valid: true, ui: { mode: "core" }, home_exists: true, version: "0.4.0" }],
  legacy_homes: [{ name: "old", target_module: "core", path: "/tmp/old" }]
};
const ovHumanBox = makeNode("div");
renderOverviewView(ovHumanBox);
const ovHumanTxt = collectText(ovHumanBox);
assert(!/doctor:|ui:core|home:ok|top_entries/.test(ovHumanTxt), "Système hides raw technical jargon from surface");
assert(ovHumanTxt.includes("Système sain") && ovHumanTxt.includes("Interface intégrée") && ovHumanTxt.includes("Dossier prêt"), "Système displays clear French labels");
assert(findAll(ovHumanBox, (n) => n.className && n.className.includes("notice") && findAll(n, (b) => b.tagName === "BUTTON" && b.attrs && b.attrs["data-action"] === "refresh").length >= 1).length >= 1, "Système warning includes clickable refresh CTA");
const legWrap = findAll(ovHumanBox, (n) => n.className && n.className.includes("tbl-responsive"))[0];
assert(Boolean(legWrap) && findAll(legWrap, (n) => n.tagName === "TD").every((td) => Boolean(td.getAttribute("data-label"))), "Système legacy table uses .tbl-responsive + data-label");
assert(treeTxt.includes("utiles") && treeTxt.includes("outils") && !treeTxt.includes(" ut.") && !treeTxt.includes(" out."), "renderAgentTree replaces ut./out. abbreviations with full French labels");

// AC-6: Architect view hides ecosystem.alerts and delta.hygiene_alerts while keeping arch.warnings
state.architectSub = "projects";
state.architectQ = "";
state.architect = {
  available: true,
  atelier_root: "/a1",
  ateliers: [{ workspace_path: "/a1", workspace_name: "A1" }],
  warnings: ["Alerte système conservée"],
  ecosystem: { exists: true, size_bytes: 3000, budget_bytes: 6000, over_budget: false, uri: "file:///a1/ECOSYSTEM.md", alerts: ["Alerte budget ECOSYSTEM"] },
  delta: { exists: true, editorial_status: "OK", hygiene_alerts: ["Alerte hygiène delta"] },
  projects: [{ id: "gravity", name: "Gravity" }],
  specs: [],
  tasks: [],
  waves_summary: { waves_count: 0, waves: [] },
  audits: []
};
const archNoAltsBox = makeNode("div");
renderArchitectView(archNoAltsBox);
const archNoAltsTxt = collectText(archNoAltsBox);
assert(archNoAltsTxt.includes("Alerte système conservée"), "Architect preserves arch.warnings system alerts");
assert(!archNoAltsTxt.includes("Alerte budget ECOSYSTEM") && !archNoAltsTxt.includes("Alerte hygiène delta"), "Architect hides ecosystem.alerts and delta.hygiene_alerts");

state.architect.available = false;
state.selectedAtelier = "/missing-atelier";
const archInvBox = makeNode("div");
renderArchitectView(archInvBox);
const invOpts = findAll(archInvBox, (n) => n.tagName === "OPTION" && n.selected);
assert(invOpts.length === 1 && invOpts[0].value === "/missing-atelier", "invalid atelier selected when !arch.available");
assert(findAll(archInvBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "refresh").length >= 1, "Architect empty state renders refresh CTA");

// Active duration primary + secondary discrete mural (>= 5s) + legacy fallback
assert(fmtDurPair(60, 180) === "1 min (mural 3 min)", "fmtDurPair gap >= 5s");
assert(fmtDurPair(60, 65) === "1 min (mural 1 min 05 s)", "fmtDurPair boundary 5s");
assert(fmtDurPair(60, 64) === "1 min", "fmtDurPair hides mural when gap < 5s");
assert(fmtDurPair(60, null) === "1 min", "fmtDurPair null wall");
assert(fmtDurPair(null, null) === "—", "fmtDurPair null both");
assert(fmtDurPair(0, 30) === "0 s (mural 30 s)", "fmtDurPair zero active with wall");

const ganttSpan = { hasTimeline: true, minMs: Date.parse("2026-12-01T10:00:00Z"), spanMs: 300000, maxDur: 300 };
const ganttAct = renderTimelineBar({ active_s: 45, duration_s: 180, lifespan_s: 180, started_at: "2026-12-01T10:01:00Z", last_ts: "2026-12-01T10:04:00Z" }, ganttSpan);
assert(ganttAct.getAttribute("title") === "Actif : 45 s · Mural : 3 min", "Gantt tooltip shows active + mural");
assert(collectText(ganttAct).includes("45 s") && !collectText(ganttAct).includes("3 min"), "Gantt time label shows active_s");
const ganttBarAct = findAll(ganttAct, (n) => n.className && n.className.includes("gantt-bar"))[0];
assert(ganttBarAct.style.left === "20.0%" && ganttBarAct.style.width === "60.0%", "Gantt positioning keeps started_at/last_ts span");

const ganttSmallGap = renderTimelineBar({ active_s: 60, lifespan_s: 63 }, { hasTimeline: false, maxDur: 100 });
assert(ganttSmallGap.getAttribute("title") === "Actif : 1 min", "Gantt tooltip hides mural when gap < 5s");
const ganttLegacy = renderTimelineBar({ lifespan_s: 120 }, { hasTimeline: false, maxDur: 120 });
assert(ganttLegacy.getAttribute("title") === "Actif : 2 min" && collectText(ganttLegacy).includes("2 min"), "Gantt legacy fallback to lifespan_s");

const liveActBox = makeNode("div");
renderLiveView(liveActBox, {
  available: true,
  sessions: [{ conversation_id: "cid-act", label: "Active Dur", project: "gravity", category: "active", captured: true }],
  selected_session: { conversation_id: "cid-act", label: "Active Dur", project: "gravity", workspace_kind: "code", captured: true },
  summary: { total_agents: 1, llm_calls: 4, tool_calls: 7, active_s: 120, wall_clock_s: 300, duration_s: 300 },
  agents: [{ id: "ag-1", role: "Builder", status: "done", source: "root", depth: 0, workspace: "gravity", active_s: 40, lifespan_s: 120, duration_s: 120, error_count: 1 }],
  recent_events: []
}, { selectedAgentId: "ag-1" });
const liveActTxt = collectText(liveActBox);
assert(liveActTxt.includes("2 min") && liveActTxt.includes("mural 5 min"), "Live KPI Durée displays active_s + discrete mural");
assert(collectText(findAll(liveActBox, (n) => n.id === "g-live-inspector")[0]).includes("40 s (mural 2 min)"), "Live inspector displays active + mural");

const liveNoGapBox = makeNode("div");
renderLiveView(liveNoGapBox, {
  available: true,
  sessions: [{ conversation_id: "cid-leg", label: "Legacy Live", project: "gravity", category: "active" }],
  selected_session: { conversation_id: "cid-leg", label: "Legacy Live", project: "gravity", workspace_kind: "code" },
  summary: { total_agents: 1, llm_calls: 2, tool_calls: 3, duration_s: 185 },
  agents: [{ id: "ag-leg", role: "Legacy", status: "done", source: "root", depth: 0, workspace: "gravity", duration_s: 90 }],
  recent_events: []
}, { selectedAgentId: "ag-leg" });
const liveLegTxt = collectText(liveNoGapBox);
assert(liveLegTxt.includes("3 min 05 s") && liveLegTxt.includes("1 min 30 s") && !liveLegTxt.includes("mural"), "Live KPI & inspector legacy fallback hides mural");

// Metrics session card, slide-over summary, and agent inspector (active + mural vs legacy)
state.metricsSub = "sessions";
state.metricsFilter = "recorded";
state.sessionTarget = "slug-act";
state.sessionDetailSub = "summary";
state.metrics.records = [
  { conversation_id: "cid-m1", detail_slug: "slug-act", label: "Met Active", project: "gravity", status: "archived", active_s: 90, wall_clock_s: 240, input_tokens: 1000, output_tokens: 500, total_tokens: 1500 },
  { conversation_id: "cid-m2", detail_slug: "slug-leg", label: "Met Legacy", project: "gravity", status: "archived", wall_clock_s: 240, input_tokens: 1000, output_tokens: 500, total_tokens: 1500 }
];
state.sessionDetail = {
  found: true, slug: "slug-act", conversation_id: "cid-m1", label: "Met Active", record: state.metrics.records[0],
  detail: { summary: { active_s: 90, wall_clock_s: 240, parallelism_factor: 1.5 }, agents: [{ id: "ma-1", role: "Coord", depth: 0, active_s: 45, lifespan_s: 150, llm_calls: 2, tool_calls: 4 }] }
};
const metActBox = makeNode("div");
renderMetricsUnifiedView(metActBox);
const metCards = findAll(metActBox, (n) => n.className && n.className.includes("g-list-row"));
assert(collectText(metCards[0]).includes("1 min 30 s (mural 4 min)"), "Metrics session row shows active + mural");
assert(collectText(metCards[1]).includes("4 min") && !collectText(metCards[1]).includes("mural"), "Metrics legacy session row falls back to wall_clock_s without mural");
const metSlide = findAll(metActBox, (n) => n.className === "slide-over")[0];
assert(collectText(metSlide).includes("1 min 30 s (mural 4 min)"), "Metrics slide-over summary shows active + mural");

state.sessionDetailSub = "agents";
const metAgBox = makeNode("div");
renderMetricsUnifiedView(metAgBox);
assert(collectText(findAll(metAgBox, (n) => n.id === "g-session-inspector")[0]).includes("45 s (mural 2 min 30 s)"), "Metrics agent inspector shows active + mural");

state.sessionTarget = "slug-leg";
state.sessionDetailSub = "summary";
state.sessionDetail = {
  found: true, slug: "slug-leg", conversation_id: "cid-m2", label: "Met Legacy", record: state.metrics.records[1],
  detail: { summary: { wall_clock_s: 240, parallelism_factor: 1.0 }, agents: [{ id: "ma-leg", role: "Leg", depth: 0, lifespan_s: 150, llm_calls: 2, tool_calls: 4 }] }
};
const metLegSlideBox = makeNode("div");
renderMetricsUnifiedView(metLegSlideBox);
const metLegSlideTxt = collectText(findAll(metLegSlideBox, (n) => n.className === "slide-over")[0]);
assert(metLegSlideTxt.includes("4 min") && !metLegSlideTxt.includes("mural"), "Metrics legacy slide-over summary falls back to wall_clock_s without mural");
state.sessionDetailSub = "agents";
const metLegAgBox = makeNode("div");
renderMetricsUnifiedView(metLegAgBox);
const metLegInspTxt = collectText(findAll(metLegAgBox, (n) => n.id === "g-session-inspector")[0]);
assert(metLegInspTxt.includes("2 min 30 s") && !metLegInspTxt.includes("mural"), "Metrics legacy agent inspector falls back to lifespan_s without mural");
state.sessionTarget = "";
state.sessionDetail = null;

// Metrics purge slide-over: Maintenance menu button, 2 scopes (workspace, history — no ignored), inline confirm danger
state.metricsMenuOpen = true;
state.metricsPurgeOpen = false;
state.metricsPurgeScope = "";
const purgeHeaderBox = makeNode("div");
renderMetricsUnifiedView(purgeHeaderBox);
const purgeOpenBtn = findAll(purgeHeaderBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "open-metrics-purge");
assert(purgeOpenBtn.length === 1 && collectText(purgeOpenBtn[0]).includes("Vider les données"), "open-metrics-purge button rendered inside Maintenance menu");
state.metricsMenuOpen = false;

state.metricsPurgeOpen = true;
const purgeSlideBox = makeNode("div");
renderMetricsUnifiedView(purgeSlideBox);
const purgeScopes = findAll(purgeSlideBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "ask-metrics-purge").map((n) => n.attrs["data-scope"]);
assert(purgeScopes.join(",") === "workspace,history" && collectText(purgeSlideBox).includes("Sessions de gravity-workshop") && collectText(purgeSlideBox).includes("Historique complet") && !collectText(purgeSlideBox).includes("Ignorées"), "purge slide-over renders workspace + history scopes only (no ignored)");
assert(findAll(purgeSlideBox, (n) => n.className && n.className.includes("inline-confirm")).length === 0, "no inline-confirm before scope selection");

state.metricsPurgeScope = "workspace";
const purgeConfBox = makeNode("div");
renderMetricsUnifiedView(purgeConfBox);
const purgeInline = findAll(purgeConfBox, (n) => n.className && n.className.includes("inline-confirm") && n.className.includes("danger"));
assert(purgeInline.length === 1 && collectText(purgeInline[0]).includes("Confirmer purge"), "inline danger confirm rendered for selected purge scope");
const purgeConfBtn = findAll(purgeInline[0], (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "confirm-metrics-purge" && n.attrs["data-scope"] === "workspace");
assert(purgeConfBtn.length === 1 && purgeConfBtn[0].attrs["data-workspace"] === "gravity-workshop", "confirm-metrics-purge button targets workspace scope and carries data-workspace");
state.metricsPurgeOpen = false;
state.metricsPurgeScope = "";

// Continuous mode in Live + >=250k compaction notice vs <250k clean
const contPayload = {
  available: true, session_mode: "continuous", last_context_tokens: 260000, compact_recommended: true,
  selected_session: { conversation_id: "c-cont", session_mode: "continuous", last_context_tokens: 260000, compact_recommended: true },
  summary: { total_agents: 1, last_context_tokens: 260000, compact_recommended: true },
  phases: [
    { id: "conception", label: "Conception", duration_s: 60, useful_tokens: 4000, pct_duration: 60, pct_tokens: 40 },
    { id: "production", label: "Production", duration_s: 40, useful_tokens: 6000, pct_duration: 40, pct_tokens: 60 }
  ],
  current_phase: "production", agents: [], recent_events: []
};
const contBox = makeNode("div");
renderLiveView(contBox, contPayload, {});
const contTxt = collectText(contBox);
assert(contTxt.includes("Session continue") && !contTxt.includes("Cycle 4 Phases"), "continuous mode shows badge and skips linear stepper");
assert(findAll(contBox, (n) => n.className && n.className.includes("phase-stepper")).length === 0, "continuous mode renders no .phase-stepper");
assert(contTxt.includes("60%") && contTxt.includes("40%"), "continuous mode renders % duration and tokens");
assert(!contTxt.includes("Compaction recommandée") && !contTxt.includes("utilisez /compact") && !contTxt.includes("/caveman") && findAll(contBox, (n) => n.className && n.className.includes("compact-tip")).length === 0, "no compaction banner even when last_context_tokens >= 250k or compact_recommended");

// Metrics: Reprendre en direct (reopen) on archived only + continuous breakdown in slide-over
state.metricsSub = "sessions";
state.metrics.records = [
  { conversation_id: "cid-arch", detail_slug: "s-arch", label: "Arch Cont", project: "gravity", status: "archived", session_mode: "continuous", input_tokens: 8000, output_tokens: 2000, total_tokens: 10000, milestones: { session_mode: "continuous", phases: [{ id: "conception", label: "Conception", active_s: 30, tokens: 2000, active_share_pct: 30, tokens_share_pct: 20 }, { id: "production", label: "Production", active_s: 70, tokens: 8000, active_share_pct: 70, tokens_share_pct: 80 }] } },
  { conversation_id: "cid-act", detail_slug: "s-act", label: "Active", project: "gravity", status: "active", input_tokens: 1000, output_tokens: 500, total_tokens: 1500 }
];
state.sessionTarget = "s-arch";
state.sessionDetailSub = "summary";
state.sessionDetail = { found: true, slug: "s-arch", conversation_id: "cid-arch", status: "archived", record: state.metrics.records[0], detail: { summary: { input_tokens: 8000, output_tokens: 2000 }, agents: [] } };
const metContBox = makeNode("div");
renderMetricsUnifiedView(metContBox);
const reopenBtns = findAll(metContBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-cli-action"] === "reopen");
assert(reopenBtns.length === 2 && reopenBtns.every((b) => b.attrs["data-cid"] === "cid-arch"), "reopen button rendered on archived card and slide-over, hidden on active card");
const metContTxt = collectText(metContBox);
assert(metContTxt.includes("Session continue") && metContTxt.includes("Ventilation continue") && metContTxt.includes("70%"), "Historique renders continuous badge and activity breakdown");
state.sessionTarget = ""; state.sessionDetail = null;

// Architect Projets: secondary worktrees display & search
state.architectSub = "projects";
state.architect.available = true;
state.architectQ = "feat/ui";
state.architect.projects = [
  { id: "gravity", name: "Gravity", path: "../gravity", role: "core", worktrees: [{ path: "/tmp/wt-feat", branch: "feat/ui", head: "abc", dirty: true }, { path: "/tmp/wt-clean", branch: "fix/ok", head: "def", dirty: false }] },
  { id: "other", name: "Other", path: "../other", role: "lib", worktrees: [] }
];
const wtBox = makeNode("div");
renderArchitectView(wtBox);
const wtTxt = collectText(wtBox);
assert(wtTxt.includes("Worktrees actifs (2)") && wtTxt.includes("feat/ui") && wtTxt.includes("WIP") && wtTxt.includes("Propre") && wtTxt.includes("/tmp/wt-feat") && !wtTxt.includes("Other"), "Projets renders secondary worktrees with status and filters by branch");
assert(findAll(wtBox, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "copy-path" && n.attrs["data-path"] === "/tmp/wt-feat").length === 1, "worktree row includes copy-path button");
state.architectQ = "";

// Diaulos Live panel: hidden when unavailable && peer_turns_total === 0; visible with peers & Réponse attendue when active
const noDiaBox = makeNode("div");
renderLiveView(noDiaBox, { available: true, selected_session: { conversation_id: "c-nodia" }, summary: { total_agents: 1 }, agents: [], recent_events: [], diaulos: { available: false, user_turns: 3, peer_turns_in: 0, peer_turns_out: 0, peer_turns_total: 0, pending_reply: false, pending_peers: [], peers: [] } }, {});
assert(findAll(noDiaBox, (n) => n.id === "g-live-diaulos").length === 0 && !collectText(noDiaBox).includes("Pairs Diaulos"), "Diaulos panel hidden when unavailable and peer_turns_total === 0");

const diaBox = makeNode("div");
renderLiveView(diaBox, {
  available: true,
  selected_session: { conversation_id: "c-dia" },
  summary: { total_agents: 1 },
  agents: [],
  recent_events: [],
  diaulos: {
    available: true, user_turns: 2, peer_turns_in: 3, peer_turns_out: 2, peer_turns_total: 5,
    pending_reply: true, pending_peers: ["remote:collegue-pc/claude:main"],
    peers: [
      { address: "remote:collegue-pc/claude:main", kind: "remote", in_count: 3, out_count: 2, live: true, workspace: "/repo/moon", pending_count: 0, pending_reply: true },
      { address: "claude:local", kind: "claude", in_count: 0, out_count: 0, live: false, workspace: "/repo/local", pending_count: 1, pending_reply: true }
    ]
  }
}, {});
const diaTxt = collectText(diaBox);
assert(findAll(diaBox, (n) => n.id === "g-live-diaulos").length === 1, "Diaulos panel rendered when active");
assert(diaTxt.includes("Pairs Diaulos") && diaTxt.includes("Réponse attendue") && diaTxt.includes("remote:collegue-pc/claude:main [distant]") && diaTxt.includes("3 in / 2 out") && diaTxt.includes("Humain : 2") && diaTxt.includes("Pairs : 5"), "Diaulos live panel displays peers, in/out counts, and Réponse attendue");

const diaHistOnlyBox = makeNode("div");
renderLiveView(diaHistOnlyBox, {
  available: true, selected_session: { conversation_id: "c-dia-ro" }, summary: { total_agents: 1 }, agents: [], recent_events: [],
  diaulos: { available: false, user_turns: 1, peer_turns_in: 1, peer_turns_out: 1, peer_turns_total: 2, pending_reply: false, pending_peers: [], peers: [{ address: "claude:main", kind: "claude", in_count: 1, out_count: 1, live: false }] }
}, {});
const diaHistTxt = collectText(diaHistOnlyBox);
assert(findAll(diaHistOnlyBox, (n) => n.id === "g-live-diaulos").length === 1 && !diaHistTxt.includes("Réponse attendue"), "Diaulos panel shown on peer_turns_total > 0 even when bridge absent, without pending badge");

// Historique: Tours humain vs Échanges pairs & peer detail only when peer_turns > 0
state.metricsSub = "overview";
state.metrics.kpis = { sessions_count: 2, total_tokens: 15000, useful_tokens: 5000, total_user_turns: 6, diaulos_sessions_count: 1, diaulos_peer_turns_total: 4, diaulos_pending_reply_count: 1 };
const diaOvBox = makeNode("div");
renderMetricsUnifiedView(diaOvBox);
const diaOvTxt = collectText(diaOvBox);
assert(diaOvTxt.includes("Tours humain : 6") && diaOvTxt.includes("Échanges pairs : 4") && diaOvTxt.includes("Réponse attendue (1)"), "Historique overview displays Diaulos KPI bar when diaulos_peer_turns_total > 0");

state.metricsSub = "sessions";
state.metricsFilter = "recorded";
state.metrics.records = [
  { conversation_id: "cid-dia", detail_slug: "s-dia", label: "Dia Session", project: "gravity", status: "archived", input_tokens: 2000, output_tokens: 1000, total_tokens: 3000, diaulos: { user_turns: 4, peer_turns_in: 3, peer_turns_out: 2, peer_turns_total: 5, pending_reply: true, pending_peers: ["remote:pc/claude:1"], bridge_interruptions: 2, peers: [{ address: "remote:pc/claude:1", kind: "remote", in_count: 3, out_count: 2 }] } },
  { conversation_id: "cid-solo", detail_slug: "s-solo", label: "Solo Session", project: "gravity", status: "archived", input_tokens: 1000, output_tokens: 500, total_tokens: 1500, diaulos: { user_turns: 3, peer_turns_in: 0, peer_turns_out: 0, peer_turns_total: 0, pending_reply: false, pending_peers: [], peers: [] } }
];
state.sessionTarget = "s-dia";
state.sessionDetailSub = "summary";
state.sessionDetail = { found: true, slug: "s-dia", conversation_id: "cid-dia", status: "archived", record: state.metrics.records[0], detail: { summary: { input_tokens: 2000, output_tokens: 1000 }, diaulos: state.metrics.records[0].diaulos, agents: [] } };
const diaMetBox = makeNode("div");
renderMetricsUnifiedView(diaMetBox);
const diaCards = findAll(diaMetBox, (n) => n.className && n.className.includes("g-list-row"));
assert(collectText(diaCards[0]).includes("Tours humain : 4") && collectText(diaCards[0]).includes("Échanges pairs : 5") && collectText(diaCards[0]).includes("Réponse attendue"), "Diaulos session row shows human vs peer turns and pending badge");
assert(!collectText(diaCards[1]).includes("Tours humain") && !collectText(diaCards[1]).includes("Échanges pairs"), "Solo session card hides Diaulos stats when peer_turns_total === 0");
const diaSlideTxt = collectText(findAll(diaMetBox, (n) => n.className === "slide-over")[0]);
assert(diaSlideTxt.includes("Tours humain") && diaSlideTxt.includes("Échanges pairs") && diaSlideTxt.includes("Pairs Diaulos") && diaSlideTxt.includes("remote:pc/claude:1 [distant]") && diaSlideTxt.includes("3 in / 2 out"), "Diaulos slide-over summary displays human vs peer turns and peer breakdown");
state.sessionTarget = ""; state.sessionDetail = null;

// TASK-UX-11-W3B: Live _fillLiveSelect deduplication (no archived duplicate for active cid), Token Efficiency & Autocompacts warn/error
const dedupLiveBox = makeNode("div");
renderLiveView(dedupLiveBox, {
  available: true,
  sessions: [
    { conversation_id: "cid-dup", session_key: "cid-dup", label: "Active Dup", project: "gravity", category: "active", captured: true, archived: false },
    { conversation_id: "cid-dup", session_key: "2026-12-03_dup-arch", label: "Archived Dup", project: "gravity", category: "archived", archived: true, archive_only: true },
    { conversation_id: "cid-other-arch", session_key: "cid-other-arch", label: "Other Arch", project: "gravity", category: "archived", archived: true }
  ],
  selected_session: { conversation_id: "cid-dup", session_key: "cid-dup", label: "Active Dup", project: "gravity", captured: true, archived: false },
  last_context_tokens: 67000,
  auto_compact_count: 1,
  manual_compact_count: 2,
  efficiency: {
    auto_compact_count: 1, manual_compact_count: 2, compaction_count: 3,
    efficiency_pct: 70.8, new_tokens_per_mutation: 1450,
    model_switch_count: 3, cache_spike_count: 4,
    turns_over_250k_pct: 51.4, root_token_share_pct: 97.0,
    context_series: [40000, 180000, 260000, 67000],
    error_breakdown: { api_503: 2, hook_denial: 1, tool_error: 3 }
  },
  summary: { total_agents: 2, active_agents: 1, done_agents: 1, useful_tokens: 90000, cache_read_tokens: 300000, cache_hit_pct: 76.9, max_context_tokens: 260000, llm_calls: 20, tool_calls: 45, duration_s: 120 },
  agents: [], recent_events: []
}, {});
const dedupOpts = findAll(dedupLiveBox, (n) => n.tagName === "OPTION");
assert(dedupOpts.length === 2 && !dedupOpts.some((o) => collectText(o).includes("Archived Dup")), "_fillLiveSelect removes archived duplicate for active conversation_id");
const dedupTxt = collectText(dedupLiveBox);
assert(!dedupTxt.includes("$"), "Live view contains 0 USD");
assert(dedupTxt.includes("Efficacité Token") && dedupTxt.includes("70,8 %") && dedupTxt.includes("Rendement productif") && dedupTxt.includes("1 k Tok/mut.") && dedupTxt.includes("3 basc.") && dedupTxt.includes("4 spikes > 30k") && dedupTxt.includes("Racine 97,0 %") && dedupTxt.includes("API 503 : 2") && dedupTxt.includes("Hooks : 1") && dedupTxt.includes("Outils : 3"), "Live Efficacité Token tile renders all efficiency & error fields");
assert(dedupTxt.includes("Autocompacts : 1") && dedupTxt.includes("/compact : 2") && dedupTxt.includes("51,4 % >= 250k"), "Live Cache & Contexte renders Autocompacts, /compact and >=250k pct");
assert(findAll(dedupLiveBox, (n) => n.className.includes("g-chip") && n.className.includes("warn") && collectText(n).includes("Autocompacts : 1")).length === 1, "Autocompacts = 1 renders warn chip");
assert(findAll(dedupLiveBox, (n) => n.className.includes("g-chip") && n.className.includes("accent") && collectText(n).includes("/compact : 2")).length === 1, "/compact > 0 renders accent chip");
assert(findAll(dedupLiveBox, (n) => n.tagName === "POLYLINE").length === 1, "Live Cache & Contexte renders context_series sparkline");
assert(!dedupTxt.includes("Compaction recommandée") && findAll(dedupLiveBox, (n) => n.className && n.className.includes("compact-tip")).length === 0, "no compaction banner even when auto_compact_count >= 1");

const errAutoLiveBox = makeNode("div");
renderLiveView(errAutoLiveBox, {
  available: true,
  sessions: [{ conversation_id: "cid-err3", label: "Err3", project: "gravity", category: "active" }],
  selected_session: { conversation_id: "cid-err3", label: "Err3", project: "gravity" },
  auto_compact_count: 3,
  efficiency: { auto_compact_count: 3, manual_compact_count: 0, efficiency_pct: 55.0 },
  summary: { total_agents: 1 }, agents: [], recent_events: []
}, {});
assert(findAll(errAutoLiveBox, (n) => n.className.includes("g-chip") && n.className.includes("error") && collectText(n).includes("Autocompacts : 3")).length === 1, "Autocompacts >= 3 renders error chip in Live");

// Metrics Overview, Active Sessions banner, Session Cards, Comparator & Slide-Over (0 USD outside <details>)
function collectTextExcludingDetails(node) {
  if (!node || node.tagName === "DETAILS") return "";
  const out = node.textContent ? [node.textContent] : [];
  for (const ch of (node.children || [])) out.push(collectTextExcludingDetails(ch));
  return out.join(" ");
}
state.metricsSub = "overview";
state.metricsWorkspace = "gravity-workshop";
state.metricsRepo = "all";
state.compareOpen = false;
state.sessionTarget = "";
state.sessionDetail = null;
state.metrics = {
  workspaces: ["gravity-workshop"],
  default_workspace: "gravity-workshop",
  repos_by_workspace: { "gravity-workshop": ["gravity"] },
  projects: ["gravity"],
  active_sessions: [{ conversation_id: "cid-act-banner", label: "Live Moon", project: "gravity-workshop", auto_compact_count: 2 }],
  kpis: {
    sessions_count: 2, archived_count: 2, active_count: 0, total_tokens: 200000, useful_tokens: 50000,
    avg_cache_hit_rate_pct: 75.0, total_llm_calls: 30, cost_usd: 12.34, cache_savings_usd: 4.56,
    auto_compact_count: 3, manual_compact_count: 1, efficiency_pct: 72.5, new_tokens_per_mutation: 1600,
    model_switch_count: 5, cache_spike_count: 6, max_context_tokens: 280000, context_alerts_count: 2, context_critical_count: 1
  },
  by_workspace: [],
  records: [
    { conversation_id: "cid-e1", detail_slug: "e1", label: "Run E1", project: "gravity", status: "archived", total_tokens: 120000, input_tokens: 25000, output_tokens: 5000, cache_hit_rate_pct: 80, max_context_tokens: 280000, cost_usd: 8.5, cache_savings_usd: 3.1, auto_compact_count: 3, manual_compact_count: 1, efficiency: { auto_compact_count: 3, manual_compact_count: 1, efficiency_pct: 78.0, new_tokens_per_mutation: 1200, model_switch_count: 2, cache_spike_count: 1 } },
    { conversation_id: "cid-e2", detail_slug: "e2", label: "Run E2", project: "gravity", status: "archived", total_tokens: 80000, input_tokens: 15000, output_tokens: 5000, cache_hit_rate_pct: 70, max_context_tokens: 140000, cost_usd: 3.84, cache_savings_usd: 1.46, auto_compact_count: 1, manual_compact_count: 0, efficiency: { auto_compact_count: 1, manual_compact_count: 0, efficiency_pct: 64.0, new_tokens_per_mutation: 2000, model_switch_count: 3, cache_spike_count: 5 } }
  ],
  pending_sessions: [], ignored_sessions: [], audits: []
};
const effOvBox = makeNode("div");
renderMetricsUnifiedView(effOvBox);
const effOvTxt = collectText(effOvBox);
assert(!effOvTxt.includes("$"), "Metrics overview contains 0 USD");
assert(effOvTxt.includes("Efficacité Token") && effOvTxt.includes("72,5 %") && effOvTxt.includes("Rendement productif") && effOvTxt.includes("2 k") && effOvTxt.includes("5 bascules") && effOvTxt.includes("6 spikes > 30k"), "Metrics overview shows Token Efficiency KPIs");
assert(findAll(effOvBox, (n) => n.className.includes("g-chip") && n.className.includes("error") && collectText(n).includes("Autocompacts : 3")).length === 1, "Metrics overview Autocompacts >= 3 renders error chip");
assert(findAll(effOvBox, (n) => n.className.includes("g-chip") && n.className.includes("accent") && collectText(n).includes("/compact : 1")).length === 1, "Metrics overview /compact renders accent chip");
const actBan = findAll(effOvBox, (n) => n.id === "g-metrics-active-banner")[0];
assert(actBan && collectText(actBan).includes("Sessions actives (1)") && collectText(actBan).includes("Hors KPIs archivés") && collectText(actBan).includes("Live Moon") && collectText(actBan).includes("Autocompacts : 2"), "Separate Sessions actives banner rendered at top of Metrics tab");
assert(findAll(actBan, (n) => n.className.includes("g-chip") && n.className.includes("warn") && collectText(n).includes("Autocompacts : 2")).length === 1, "Active sessions banner shows warn chip for Autocompacts = 2");

state.metricsSub = "sessions";
state.compareOpen = true;
state.sessionTarget = "e1";
state.sessionDetailSub = "summary";
state.sessionDetail = {
  found: true, slug: "e1", conversation_id: "cid-e1", label: "Run E1", status: "archived",
  record: state.metrics.records[0],
  detail: {
    summary: { input_tokens: 25000, output_tokens: 5000, cache_read_tokens: 90000, cost_usd: { total_usd: 8.5, cache_savings_usd: 3.1 } },
    efficiency: state.metrics.records[0].efficiency,
    agents: [{ id: "ag-e1", role: "Root", depth: 0, llm_calls: 10, tool_calls: 20, cost_usd: { total_usd: 8.5 } }]
  }
};
const effSessBox = makeNode("div");
renderMetricsUnifiedView(effSessBox);
const effCards = findAll(effSessBox, (n) => n.className && n.className.includes("g-list-row"));
assert(effCards.length === 2 && effCards.every((c) => !collectText(c).includes("$")), "Session rows contain 0 USD");
assert(collectText(effCards[0]).includes("Rendement : 78,0 %") && collectText(effCards[0]).includes("Tok/mut. : 1 k") && collectText(effCards[0]).includes("Autocompacts : 3") && collectText(effCards[0]).includes("/compact : 1"), "Session row shows Token Efficiency & Autocompacts");
const effCmp = findAll(effSessBox, (n) => n.id === "g-metrics-comparator")[0];
const effCmpTxt = collectText(effCmp);
assert(!effCmpTxt.includes("$") && effCmpTxt.includes("Efficacité %") && effCmpTxt.includes("Tok/mut.") && effCmpTxt.includes("Autocompacts"), "Comparator compares Efficacité %, Tok/mut., Autocompacts with 0 USD");
const effSlide = findAll(effSessBox, (n) => n.className === "slide-over")[0];
const effSlideTxt = collectText(effSlide);
assert(!effSlideTxt.includes("$") && !effSlideTxt.includes("Coût") && findAll(effSlide, (n) => n.id === "g-slideover-cost-fold").length === 0, "Slide-Over summary renders 0 USD everywhere (no cost fold)");
assert(effSlideTxt.includes("Autocompacts : 3") && effSlideTxt.includes("/compact : 1") && effSlideTxt.includes("Efficacité Token"), "Slide-Over displays Autocompacts, /compact and Efficacité Token prominently");

state.sessionDetailSub = "agents";
const effAgBox = makeNode("div");
renderMetricsUnifiedView(effAgBox);
const effAgSlide = findAll(effAgBox, (n) => n.className === "slide-over")[0];
assert(!collectText(effAgSlide).includes("$") && !collectText(effAgSlide).includes("Coût"), "Slide-Over agents inspector renders 0 USD everywhere");
state.sessionTarget = ""; state.sessionDetail = null; state.compareOpen = false; state.metrics.active_sessions = [];

// TASK-UX-35: .g-chip 4 states, L-connector integrated chevron, multi-span active_spans + .g-gantt-lifespan, Session mode chip, zero Atelier/Code/USD
assert(fullTxt.includes("Cycle 4 phases") && !fullTxt.includes("Atelier") && !fullTxt.includes("Code") && !fullTxt.includes("$"), "Session renders Cycle 4 phases chip with 0 Atelier/Code/USD");
assert(contTxt.includes("Continu") && !contTxt.includes("Cycle 4 phases") && !contTxt.includes("Atelier") && !contTxt.includes("Code"), "Continuous Session renders Continu chip in topbar");
assert(findAll(fullBox, (n) => n.className && n.className.split(" ").includes("g-chip")).length >= 4, "Session uses .g-chip components");
assert(findAll(fullBox, (n) => n.className && n.className.includes("tree-row") && findAll(n, (k) => k.className === "tree-toggle").length === 1).length === 2, "parent tree rows integrate .tree-toggle inside .tree-row");
assert(findAll(fullBox, (n) => n.className && n.className.includes("tree-row") && findAll(n, (k) => k.className === "tree-chev-gap").length === 1).length === 2, "leaf tree rows align with .tree-chev-gap");

const multiSpanBar = renderTimelineBar({ status: "active", active_s: 45, active_spans: [[0, 15], [30, 60], [75, 90]] }, { hasTimeline: true, spanMs: 100000 });
assert(findAll(multiSpanBar, (n) => n.className === "g-gantt-lifespan").length === 1, "multi-span Gantt renders .g-gantt-lifespan");
assert(findAll(multiSpanBar, (n) => n.className && n.className.includes("g-gantt-bar active")).length === 3, "multi-span Gantt renders 3 .g-gantt-bar segments");

const monoSpanBar = renderTimelineBar({ status: "waiting", active_s: 20, started_at: "2026-11-25T13:00:00Z", last_ts: "2026-11-25T13:00:20Z" }, { hasTimeline: true, minMs: Date.parse("2026-11-25T13:00:00Z"), spanMs: 100000 });
assert(findAll(monoSpanBar, (n) => n.className === "g-gantt-lifespan").length === 0, "mono-bar fallback omits .g-gantt-lifespan");
assert(findAll(monoSpanBar, (n) => n.className && n.className.includes("g-gantt-bar waiting")).length === 1, "mono-bar fallback renders 1 .g-gantt-bar");

const chNeutral = makeChip("Neutre", "");
const chOk = makeChip("OK", "ok");
const chWarn = makeChip("Warn", "warn");
const chErr = makeChip("Err", "error");
const chAcc = makeChip("Accent", "accent");
assert(chNeutral.className === "g-chip" && findAll(chNeutral, (n) => n.className === "g-chip-dot").length === 0, "neutral .g-chip has no dot");
assert(chAcc.className === "g-chip accent" && findAll(chAcc, (n) => n.className === "g-chip-dot").length === 0, "accent .g-chip has no dot");
assert(chOk.className === "g-chip ok" && chWarn.className === "g-chip warn" && chErr.className === "g-chip error", "status .g-chip classes");
assert([chOk, chWarn, chErr].every((c) => findAll(c, (n) => n.className === "g-chip-dot").length === 1), "ok/warn/error .g-chip include .g-chip-dot");

const sessZeroUsdBox = makeNode("div");
renderLiveView(sessZeroUsdBox, {
  available: true, session_mode: "cycle",
  selected_session: { conversation_id: "c-z", label: "Workshop Run", workspace_kind: "atelier", cost_usd: { total_usd: 9.99 } },
  summary: { total_agents: 1, cost_usd: { total_usd: 9.99 } },
  agents: [{ id: "ag-z", role: "Lead", status: "active", depth: 0, workspace: "gravity-workshop", workspace_kind: "atelier", cost_usd: { total_usd: 9.99 }, active_spans: [[0, 10], [20, 30]] }],
  recent_events: [{ ts: "2026-11-25T13:00:00Z", agent_id: "ag-z", kind: "board", name: "post", detail: "go" }]
}, {});
const sessZeroTxt = collectText(sessZeroUsdBox);
assert(!sessZeroTxt.includes("$") && !sessZeroTxt.includes("Atelier") && !sessZeroTxt.includes("Code") && sessZeroTxt.includes("Cycle 4 phases"), "Session enforces 0 USD, 0 Atelier/Code even when backend provides workspace_kind=atelier and cost_usd");

console.log(JSON.stringify({ ok: true }));
"""


class TestUiLiveAndCharts(unittest.TestCase):
    def test_ui_exports_and_line_budgets(self) -> None:
        self.assertEqual(
            ui_pkg.__all__,
            ["APP_JS", "CHARTS_JS", "LIVE_VIEWS_JS", "METRICS_VIEWS_JS", "VIEWS_JS", "WIDGET_CSS"],
        )
        ui_dir = PLUGIN_ROOT / "mcp" / "ui"
        self.assertLess(len((ui_dir / "charts_js.py").read_text(encoding="utf-8").splitlines()), 600)
        self.assertLess(len((ui_dir / "live_views_js.py").read_text(encoding="utf-8").splitlines()), 600)
        self.assertLess(len((ui_dir / "metrics_views_js.py").read_text(encoding="utf-8").splitlines()), 800)
        self.assertLess(len((ui_dir / "views_js.py").read_text(encoding="utf-8").splitlines()), 800)

    def test_html_budget_and_security_invariants(self) -> None:
        html = render_dashboard_html()
        html_bytes = len(html.encode("utf-8"))
        self.assertGreater(html_bytes, 0)
        self.assertLess(html_bytes, 512 * 1024, msg=f"HTML bundle {html_bytes} B exceeds 512 KiB advisory budget")
        for forbidden in (
            "innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", "new Function",
            "http://", "https://", "window.confirm", "window.alert", "window.prompt",
            "0/8", "gravity-studio", "gravity-bridge",
        ):
            self.assertNotIn(forbidden, html)
        for dead in ("renderWorkflowView", "renderArchitectSvgChart", "renderBridgeView", "renderBridgeSvgChart"):
            self.assertNotIn(dead, html)
        for css_token in (
            "@container app", "min-width:760px", ".master-detail", ".agent-card", ".ctx-gauge", "#g-toast-slot", "prefers-reduced-motion",
            ".fold-panel", ".inline-confirm", ".badge.src-root", ".agent-filiation", ".tree-item", ".wf-idle-bar",
            ".topbar", ".nav-sys", ".tab-badge", ".tab-dot", "#g-refresh-btn", ".subtabs .btn", ".axis-tabs .btn",
            ".kpi-strip", ".tree-row", ".tree-indent", ".gantt-mini", ".tbl-responsive",
            ".inspector-pane", ".slide-over", ".proj-grid", ".wave-group", 'data-layout="compact"',
            ".phase-stepper", ".tree-children", ".tree-branch", ".badge-model", ".ab-row", ".kbd-hint",
            ".archive-banner", ".pagination-bar", ".btn-reset-session", ".event-filters", "#94a3b8", "#5f6368",
            ".md-preview", ".act-row", ".wt-list",
            ".g-chip", ".g-chip.ok", ".g-chip.warn", ".g-chip.error", ".g-chip.accent", ".g-chip-dot",
            ".g-gantt-lifespan", ".g-gantt-bar", ".tree-chev-gap", ".tree-dot", "position:sticky",
        ):
            self.assertIn(css_token, WIDGET_CSS)
        self.assertIn("#g-refresh-btn{min-width:28px;padding:3px 7px;justify-content:center;font-size:14px;line-height:1}", WIDGET_CSS)
        for dead_css in (
            ".agent-done-fold", ".agent-group", ".badge-atelier", ".badge-code",
            ".badge.atelier", ".badge.code", "--g-atelier", "--g-code",
            ".svg-box", ".tab-count", ".split.with-drawer", ".compact-tip",
        ):
            self.assertNotIn(dead_css, WIDGET_CSS)
        font_sizes = [float(m.group(1)) for m in re.finditer(r"font-size:\s*(\d+(?:\.\d+)?)px", WIDGET_CSS)]
        self.assertTrue(font_sizes and all(sz >= 12.0 for sz in font_sizes), msg=f"Found font-size < 12px: {font_sizes}")
        for js_symbol in (
            "fmtTokens", "fmtDuration", "fmtPct", "renderContextGauge", "renderStackedBars", "renderWorkspaceBreakdown",
            "renderMetricKpiCard", "renderLiveView", "renderMetricsUnifiedView", "resolveAgentModel", "resolveAgentToolCalls",
            "shortModelName", "filterAgentHierarchy", "renderAbCompareRow",
            "renderSourceBadge", "renderFiliationLabel", "buildAgentHierarchy", "renderAgentTree", "renderTimelineBar",
            "navigateTo", "applyHostContext", "openMarkdownFile", "renderArchitectView", "captureFocusAndScroll",
        ):
            self.assertIn(js_symbol, html)
        for purge_tok in ("open-metrics-purge", "ask-metrics-purge", "confirm-metrics-purge", "Vider les données", "workspace", "history"):
            self.assertIn(purge_tok, html)
        for removed_tok in ("À enregistrer", "Tout enregistrer", "Ignorées", "Réactiver", "g-slideover-cost-fold", "Détails coût", "_renderPendingCard", "_renderPendingBanner"):
            self.assertNotIn(removed_tok, html)
        import mcp.widget_html as widget_html_mod
        for min_attr in ("_minify_css", "_minify_js", "_shorten_css_vars"):
            self.assertFalse(hasattr(widget_html_mod, min_attr), msg=f"Removed minifier helper still present: {min_attr}")
        for min_tok in ("--v0", "_fe(", "_Oa("):
            self.assertNotIn(min_tok, html)
        for raw_tok in ("--g-accent", "function hydrateInitialPayload(", "function _renderAxisAnalytics("):
            self.assertIn(raw_tok, html)

    def test_app_controller_and_live_view_contracts(self) -> None:
        self.assertNotIn("pollInFlight", APP_JS)
        self.assertNotIn("eventsOpen", APP_JS)
        self.assertNotIn("~/.gemini/gravity", APP_JS)
        self.assertNotIn("860", APP_JS)
        self.assertNotIn("680", APP_JS)
        self.assertNotIn("860px", WIDGET_CSS)
        self.assertIn("760", APP_JS)
        self.assertNotIn("pending_sessions", APP_JS)
        for token in (
            "inflight", "reqSeq", "ResizeObserver", "Escape", "CLICK_HANDLERS", "g-content", "g-slideover",
            "data-freshness", "livePhaseFilter", "metricsAxis", "auditCompareA", "auditCompareB",
            "metricsWorkspace", "metricsRepo", "slideStack", "slideover-back", "← Retour",
            "toggle-metrics-menu", "toggle-audit-compare", "nav-history",
            "metricsLimit", "open-live-session", "live-reset-session", "metrics-load-more", "isLiveArchived",
            "CSS.escape", "ev.source", "ui/resource-teardown", "cleanupResources", "retry-toast",
            "filter-live-events", "aria-labelledby", "APP_VERSION", "fullConversation", "full_conversation",
            "open-metrics-purge", "ask-metrics-purge", "cancel-metrics-purge", "confirm-metrics-purge", "metricsPurgeOpen",
            "tab-badge", "tab-dot", "open-history", "open-live-inspector", "data-global-search",
            "gravity_read_markdown_file", "copy-path", "Copier le chemin", "reopen",
            "↻", "Rafraîchir l'onglet courant",
        ):
            self.assertIn(token, APP_JS)
        for dead_app in ("toggle-live-full", "live-metrics-action", "Fraîcheur : "):
            self.assertNotIn(dead_app, APP_JS)
        self.assertIn("data-freshness", LIVE_VIEWS_JS)
        self.assertNotIn("Actualiser", LIVE_VIEWS_JS)
        self.assertIn("0/0", LIVE_VIEWS_JS)
        for dead_live in (
            "hidden_subagents_count", "toggle-live-full", "Compaction recommandée", "compact-tip",
            "Fraîcheur : ", "g-live-action", "live-metrics-action", "Enregistrer", "Mettre à jour",
        ):
            self.assertNotIn(dead_live, LIVE_VIEWS_JS)
        self.assertIn("session_key", LIVE_VIEWS_JS)
        self.assertIn("fmtDurPair", LIVE_VIEWS_JS)
        self.assertIn("Session continue", LIVE_VIEWS_JS)
        self.assertIn("_renderDiaulosPanel", LIVE_VIEWS_JS)
        self.assertIn("Pairs Diaulos", LIVE_VIEWS_JS)
        self.assertIn("Réponse attendue", LIVE_VIEWS_JS)
        self.assertIn("Efficacité Token", LIVE_VIEWS_JS)
        self.assertIn("Rendement productif", LIVE_VIEWS_JS)
        self.assertNotIn("fmtUsd", LIVE_VIEWS_JS)
        self.assertNotIn("renderWorkspaceKindBadge", LIVE_VIEWS_JS)
        self.assertNotIn("Atelier", LIVE_VIEWS_JS)
        self.assertNotIn("cost_usd", LIVE_VIEWS_JS)
        self.assertIn("Cycle 4 phases", LIVE_VIEWS_JS)
        self.assertIn("Continu", LIVE_VIEWS_JS)
        self.assertIn("_compBadges", CHARTS_JS)
        self.assertIn("_eff", CHARTS_JS)
        self.assertNotIn("fmtUsd", CHARTS_JS)
        self.assertNotIn("Atelier", CHARTS_JS)
        self.assertIn("active_spans", CHARTS_JS)
        self.assertIn("g-gantt-lifespan", CHARTS_JS)
        self.assertIn("buildAgentHierarchy", CHARTS_JS)
        self.assertIn("renderAgentTree", CHARTS_JS)
        self.assertIn("renderTimelineBar", CHARTS_JS)
        self.assertIn("fmtDurPair", CHARTS_JS)
        self.assertIn("fmtTimeHms", CHARTS_JS)
        self.assertIn("resolveWorkspaceKind", CHARTS_JS)
        self.assertIn("_kvList", CHARTS_JS)
        self.assertIn("renderEmptyState", CHARTS_JS)
        self.assertIn("renderNoticeWithCta", CHARTS_JS)
        self.assertIn("renderMetricsUnifiedView", METRICS_VIEWS_JS)
        self.assertIn("fmtDurPair", METRICS_VIEWS_JS)
        self.assertNotIn("*1000", METRICS_VIEWS_JS)
        self.assertNotIn("_wsKind", METRICS_VIEWS_JS)
        self.assertNotIn("Moy. utiles / session", METRICS_VIEWS_JS)
        self.assertNotIn('"sticky"', METRICS_VIEWS_JS)
        for forbidden_met in (
            "_renderPendingCard", "_renderPendingBanner", "À enregistrer", "Enregistrer", "Tout enregistrer",
            "Ignorées", "Ignorer", "Réactiver", "renderWorkspaceKindBadge", "fmtUsd", "cost_usd",
            "g-slideover-cost-fold", "Atelier", "makeBadge", "($)", "USD",
        ):
            self.assertNotIn(forbidden_met, METRICS_VIEWS_JS)
        self.assertIsNone(re.search(r"\$\s*\d", METRICS_VIEWS_JS))
        self.assertIn("g-audit-cmp-fold", METRICS_VIEWS_JS)
        self.assertIn("g-metrics-comparator", METRICS_VIEWS_JS)
        self.assertNotIn("_clearMetricsSlideState", METRICS_VIEWS_JS)
        self.assertNotIn('document.addEventListener("click"', METRICS_VIEWS_JS)
        self.assertNotIn('document.addEventListener("keydown"', METRICS_VIEWS_JS)
        self.assertIn("Reprendre en direct", METRICS_VIEWS_JS)
        self.assertIn("reopen", METRICS_VIEWS_JS)
        self.assertIn("Tours humain", METRICS_VIEWS_JS)
        self.assertIn("Échanges pairs", METRICS_VIEWS_JS)
        self.assertIn("Pairs Diaulos", METRICS_VIEWS_JS)
        self.assertIn("g-metrics-active-banner", METRICS_VIEWS_JS)
        self.assertIn("Efficacité Token", METRICS_VIEWS_JS)
        self.assertIn("g-list-group", METRICS_VIEWS_JS)
        self.assertIn("g-list-row", METRICS_VIEWS_JS)
        self.assertIn("Tous les dépôts", METRICS_VIEWS_JS)
        self.assertIn("Par Modèle", METRICS_VIEWS_JS)
        self.assertIn("Par Mode", METRICS_VIEWS_JS)
        self.assertIn("Par Dépôt", METRICS_VIEWS_JS)
        self.assertIn("← Retour", METRICS_VIEWS_JS)
        self.assertIn("tbl-responsive", VIEWS_JS)
        self.assertIn("data-label", VIEWS_JS)
        self.assertIn("data-global-search", VIEWS_JS)
        self.assertIn("Worktrees actifs", VIEWS_JS)
        self.assertIn("copy-path", VIEWS_JS)
        self.assertIn("makeChip", VIEWS_JS)
        for forbidden_views in ("fmtUsd", "makeBadge", "renderWorkspaceKindBadge", "cost_usd", "($)", "USD", "eco.alerts", "hygiene_alerts", "altCtas"):
            self.assertNotIn(forbidden_views, VIEWS_JS)
        self.assertIsNone(re.search(r"\$\s*\d", VIEWS_JS))
        self.assertNotIn("top_entries", VIEWS_JS.replace("info.top_entries", ""))

    def test_js_syntax_and_dom_renderers(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node binary not available")

        html = render_dashboard_html()
        match = re.search(r"<script>\n(.*)\n</script>", html, flags=re.DOTALL)
        self.assertIsNotNone(match)
        assert match is not None

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_js = tmp_path / "bundle.js"
            bundle_js.write_text(match.group(1), encoding="utf-8")
            chk = subprocess.run([node_bin, "--check", str(bundle_js)], capture_output=True, text=True, check=False)
            self.assertEqual(chk.returncode, 0, msg=chk.stderr or chk.stdout)

            dom_test = tmp_path / "dom_test.js"
            dom_test.write_text(
                "\n".join([_DOM_HARNESS_JS, VIEWS_JS, CHARTS_JS, LIVE_VIEWS_JS, METRICS_VIEWS_JS, _ASSERTIONS_JS]),
                encoding="utf-8",
            )
            run = subprocess.run([node_bin, str(dom_test)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, msg=run.stderr or run.stdout)
            out = json.loads(run.stdout.strip())
            self.assertTrue(out.get("ok"))

            smoke_js = tmp_path / "bundle_smoke.js"
            smoke_harness = r"""
const bNodes = {}, bWin = {}, bDocs = {};
function bNode(tag) {
  const k = [];
  return {
    tagName: String(tag).toUpperCase(), className: "", textContent: "", attrs: {}, dataset: {}, style: {},
    children: new Proxy({ get length(){return k.length}, item(i){return k[i]||null}, [Symbol.iterator](){return k[Symbol.iterator]()} }, { get(t,p){return /^\d+$/.test(String(p))?k[Number(p)]:Reflect.get(t,p)} }),
    value: "", selected: false, disabled: false, classList: { contains: () => false },
    get firstChild() { return k[0] || null; },
    appendChild(c) { k.push(c); return c; },
    removeChild(c) { const i = k.indexOf(c); if (i >= 0) k.splice(i, 1); return c; },
    setAttribute(a, v) { this.attrs[a] = String(v); if (a === "id") { this.id = String(v); bNodes[this.id] = this; } },
    getAttribute(a) { return Object.prototype.hasOwnProperty.call(this.attrs, a) ? this.attrs[a] : null; },
    addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }, focus() {},
  };
}
const bRoot = bNode("div"); bRoot.setAttribute("id", "root");
const document = {
  documentElement: { dataset: {}, style: { setProperty() {} } }, visibilityState: "visible", activeElement: null,
  head: bNode("head"), createElement: bNode, createElementNS: (_ns, t) => bNode(t),
  getElementById: (id) => bNodes[id] || null, querySelector: () => null, querySelectorAll: () => [],
  addEventListener: (e, fn) => { (bDocs[e] = bDocs[e] || []).push(fn); },
};
let bInitOk = false, bTeardownOk = false;
const window = {
  innerWidth: 1200, scrollX: 0, scrollY: 0,
  parent: {
    postMessage(m) {
      if (m && m.id === 990 && m.result) bTeardownOk = true;
      if (m && m.method === "ui/initialize") {
        bInitOk = true;
        setTimeout(() => (bWin.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: m.id, result: { hostCapabilities: { serverTools: false }, hostContext: {} } } })), 0);
      }
    }
  },
  addEventListener: (e, fn) => { (bWin[e] = bWin[e] || []).push(fn); }, scrollTo() {},
};
"""
            smoke_tail = r"""
setTimeout(() => {
  (bWin.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", method: "ui/notifications/tool-result", params: { structuredContent: { initial_view: "live", overview: { doctor: { status: "ok" }, tabs: [{ id: "live", kind: "live", label: "Session" }] }, live: { available: false, sessions: [], selected_session: null, agents: [], recent_events: [] } } } } }));
  (bWin.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: 990, method: "ui/resource-teardown" } }));
  if (!bInitOk || !bTeardownOk || !bNodes["g-live-toolbar"]) { console.error("Bundle smoke failed", { bInitOk, bTeardownOk, hasTb: Boolean(bNodes["g-live-toolbar"]) }); process.exit(1); }
  console.log(JSON.stringify({ smoke: true }));
  process.exit(0);
}, 30);
"""
            smoke_js.write_text("\n".join([smoke_harness, match.group(1), smoke_tail]), encoding="utf-8")
            srun = subprocess.run([node_bin, str(smoke_js)], capture_output=True, text=True, check=False)
            self.assertEqual(srun.returncode, 0, msg=srun.stderr or srun.stdout)
            self.assertTrue(json.loads(srun.stdout.strip()).get("smoke"))

    def test_app_js_remove_refresh_and_inline_confirm_handlers(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node binary not available")

        app_test_js = r"""
const calls = [];
const hostPosts = [];
const docListeners = {};
const winListeners = {};
const nodesById = {};
let roDisconnected = 0;
let failOverviewOnce = false;
let cssEscaped = [];
globalThis.CSS = { escape: (v) => { cssEscaped.push(String(v)); return String(v).replace(/["\\]/g, "\\$&"); } };
globalThis.ResizeObserver = class { observe() {} disconnect() { roDisconnected++; } };
function mkHtmlCol(arr) {
  return new Proxy({
    get length() { return arr.length; },
    item(i) { return arr[i] || null; },
    [Symbol.iterator]() { return arr[Symbol.iterator](); },
  }, {
    get(t, p) { return (typeof p === "string" && /^\d+$/.test(p)) ? arr[Number(p)] : Reflect.get(t, p); }
  });
}
function mkNode(tag) {
  const kids = [];
  const nodeRef = {
    tagName: String(tag).toUpperCase(),
    className: "",
    textContent: "",
    attrs: {},
    dataset: {},
    style: {},
    children: mkHtmlCol(kids),
    value: "",
    selected: false,
    disabled: false,
    classList: { contains: (c) => String(nodeRef.className || "").split(/\s+/).includes(c), toggle: () => false },
    get firstChild() { return kids[0] || null; },
    appendChild(ch) { ch.parentNode = this; kids.push(ch); return ch; },
    removeChild(ch) { const i = kids.indexOf(ch); if (i >= 0) { kids.splice(i, 1); ch.parentNode = null; } return ch; },
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") { this.id = String(v); nodesById[this.id] = this; } },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    addEventListener() {},
    querySelector() { return null; },
    querySelectorAll() { return []; },
    contains(n) { return n === this || kids.some((k) => k.contains && k.contains(n)); },
    focus() { this._focused = true; document.activeElement = this; },
  };
  return nodeRef;
}
const rootNode = mkNode("div");
rootNode.setAttribute("id", "root");
let throwOnQuerySelector = false;
const document = {
  documentElement: { dataset: {}, style: { setProperty() {} } },
  visibilityState: "visible",
  activeElement: null,
  head: mkNode("head"),
  createElement: mkNode,
  createElementNS: (_ns, t) => mkNode(t),
  getElementById: (id) => nodesById[id] || null,
  querySelector: () => { if (throwOnQuerySelector) throw new Error("invalid selector"); return null; },
  querySelectorAll: (sel) => sel === '[data-action="select-tab"]' ? Object.values(nodesById).filter((n) => n.attrs && n.attrs["data-action"] === "select-tab") : [],
  addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
};
const copiedTexts = [];
const navigator = { clipboard: { writeText: (s) => { copiedTexts.push(s); return Promise.resolve(); } } };
function collectText(node) {
  if (!node) return "";
  const out = node.textContent ? [node.textContent] : [];
  for (const ch of (node.children || [])) out.push(collectText(ch));
  return out.join(" ");
}
function findAll(node, pred, acc) {
  acc = acc || [];
  if (!node) return acc;
  if (pred(node)) acc.push(node);
  for (const ch of (node.children || [])) findAll(ch, pred, acc);
  return acc;
}
const window = {
  innerWidth: 1200,
  scrollX: 0,
  scrollY: 0,
  parent: {
    postMessage(msg) {
      hostPosts.push(msg);
      if (!msg || msg.id == null) return;
      if (msg.method === "ui/initialize") {
        setTimeout(() => {
          (winListeners.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: msg.id, result: { hostCapabilities: { serverTools: true }, hostContext: {} } } }));
        }, 0);
        return;
      }
      if (msg.method === "com.google.antigravity/toggle-aux-pane") {
        const uri = (msg.params && msg.params.uri) || "";
        calls.push({ name: "toggle-aux-pane", args: { uri } });
        const result = uri.includes("ok") ? { isError: false } : { isError: true };
        setTimeout(() => {
          (winListeners.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: msg.id, result } }));
        }, 0);
        return;
      }
      if (msg.method === "tools/call") {
        const name = msg.params && msg.params.name;
        const args = (msg.params && msg.params.arguments) || {};
        calls.push({ name, args });
        let result;
        if (name === "gravity_get_overview" && failOverviewOnce) {
          failOverviewOnce = false;
          result = { isError: true, content: [{ type: "text", text: "Serveur occupé" }] };
        } else if (name === "gravity_read_markdown_file") {
          result = String(args.uri || "").includes("bad")
            ? { isError: true, content: [{ type: "text", text: "Hors périmètre" }], structuredContent: { found: false, error: "Hors périmètre" } }
            : { isError: false, structuredContent: { found: true, title: "Spec Doc", path: "/tmp/spec.md", content: "# Titre\n- item", truncated: false } };
        } else if (name === "gravity_read_audit") {
          result = { isError: false, structuredContent: { found: true, title: "Audit New", content: "ok" } };
        } else if (name === "gravity_metrics_action" && args.target === "stale-target") {
          result = { isError: true, content: [{ type: "text", text: "Historique vide." }], structuredContent: { ok: false, message: "Historique vide." } };
        } else if (name === "gravity_metrics_action" && args.action === "update-meta") {
          result = { isError: false, content: [{ type: "text", text: "OK" }], structuredContent: { ok: true, message: "OK", detail_slug: "new-slug", record: { detail_slug: "new-slug", label: "New Label" } } };
        } else if (name === "gravity_metrics_action") {
          result = { isError: false, content: [{ type: "text", text: "Supprimée." }], structuredContent: { ok: true, message: "Supprimée." } };
        } else if (name === "gravity_get_session_detail") {
          result = { isError: false, structuredContent: { found: true, slug: args.target, conversation_id: "cid-1", label: "New Label", record: { detail_slug: args.target }, detail: { summary: {}, agents: [] } } };
        } else if (name === "gravity_get_live_session") {
          result = { isError: false, structuredContent: { available: true, changed: true, unchanged: false, signature: "live-sig", sessions: [{ conversation_id: args.session_id || "cid-active", label: "L1", project: "gravity", category: "active" }], selected_session: { conversation_id: args.session_id || "cid-active", label: "L1", project: "gravity", archived: false }, summary: { total_agents: 0 }, agents: [], recent_events: [] } };
        } else if (name === "gravity_get_metrics_state") {
          result = { isError: false, structuredContent: { available: true, changed: true, unchanged: false, signature: "fresh-sig", kpis: { sessions_count: 0 }, records: [], pending_sessions: [], ignored_sessions: [], audits: [] } };
        } else {
          result = { isError: false, structuredContent: { available: true, changed: true, unchanged: false, doctor: { status: "ok" }, tabs: [{ id: "metrics", kind: "metrics", label: "Historique" }] } };
        }
        setTimeout(() => {
          (winListeners.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: msg.id, result } }));
        }, 0);
      }
    }
  },
  addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
  scrollTo() {},
};
"""
        tail_js = r"""
(async () => {
  await new Promise((r) => setTimeout(r, 20));
  state.hostCaps = { serverTools: true };
  state.overview = { doctor: { status: "ok" }, tabs: [{ id: "metrics", kind: "metrics", label: "Historique" }] };
  state.activeTab = "metrics";
  state.metricsSub = "sessions";
  state.metrics = { signature: "old-sig", kpis: { sessions_count: 1 }, records: [{ conversation_id: "cid-1", detail_slug: "s1", label: "S1", status: "archived" }], audits: [] };

  // Test inline confirm click handlers in session slide-over
  const fakeBtn = mkNode("button");
  fakeBtn.setAttribute("data-action", "ask-remove-session");
  fakeBtn.setAttribute("data-target", "s1");
  CLICK_HANDLERS["ask-remove-session"](fakeBtn);
  if (!state.sessionDeleteConfirm || state.pendingDeleteTarget !== "s1") {
    throw new Error("ask-remove-session failed to set pendingDeleteTarget");
  }
  CLICK_HANDLERS["cancel-remove-session"]();
  if (state.sessionDeleteConfirm || state.pendingDeleteTarget !== "") {
    throw new Error("cancel-remove-session failed to reset confirm state");
  }

  // Test successful remove closes slideOver & refreshes metrics
  state.sessionTarget = "s1";
  state.sessionDetail = { found: true };
  state.sessionDeleteConfirm = true;
  state.pendingDeleteTarget = "s1";
  state.slideOver = { title: "S1" };
  calls.length = 0;
  await dispatchMetricsCliAction({ action: "remove", target: "s1", conversation_id: "cid-1", purge_reports: true });
  if (state.slideOver !== null || state.sessionTarget !== "" || state.sessionDeleteConfirm || state.pendingDeleteTarget !== "") {
    throw new Error("remove success did not clear slideOver/confirm state");
  }
  if (!calls.some((c) => c.name === "gravity_get_metrics_state")) {
    throw new Error("remove success did not refresh metrics");
  }

  // Test stale-state error on remove STILL closes slideOver, clears confirm, and refreshes metrics
  state.sessionTarget = "stale-target";
  state.sessionDetail = { found: true };
  state.sessionDeleteConfirm = true;
  state.pendingDeleteTarget = "stale-target";
  state.slideOver = { title: "Stale" };
  state.metrics = { signature: "old-sig", records: [{ conversation_id: "cid-stale", label: "Stale" }], pending_sessions: [], ignored_sessions: [], audits: [] };
  calls.length = 0;
  await dispatchMetricsCliAction({ action: "remove", target: "stale-target", conversation_id: "cid-stale", purge_reports: true });
  if (state.slideOver !== null || state.sessionTarget !== "" || state.sessionDeleteConfirm || state.pendingDeleteTarget !== "") {
    throw new Error("stale-state remove error did not clear slideOver/confirm state");
  }
  if (!state.toast || !state.toast.isError) {
    throw new Error("stale-state remove error did not show error toast");
  }
  if (!calls.some((c) => c.name === "gravity_get_metrics_state") || state.metrics.signature !== "fresh-sig") {
    throw new Error("stale-state remove error did not refresh state.metrics");
  }

  // Test UX v2 state handlers & '/' search shortcut
  const phBtn = mkNode("button");
  phBtn.setAttribute("data-phase", "production");
  CLICK_HANDLERS["filter-live-phase"](phBtn);
  if (state.livePhaseFilter !== "production") throw new Error("filter-live-phase failed to set phase");
  CLICK_HANDLERS["filter-live-phase"](phBtn);
  if (state.livePhaseFilter !== "") throw new Error("filter-live-phase failed to toggle off");

  const togBtn = mkNode("button");
  togBtn.setAttribute("data-ids", "coord,w1");
  CLICK_HANDLERS["toggle-live-all"](togBtn);
  if (!state.liveUi.collapsedAgents.coord || !state.liveUi.collapsedAgents.w1) throw new Error("toggle-live-all failed to collapse");
  CLICK_HANDLERS["toggle-live-all"](togBtn);
  if (Object.keys(state.liveUi.collapsedAgents).length !== 0) throw new Error("toggle-live-all failed to expand");

  const axBtn = mkNode("button");
  axBtn.setAttribute("data-axis", "model");
  CLICK_HANDLERS["metrics-axis"](axBtn);
  if (state.metricsAxis !== "model") throw new Error("metrics-axis failed");

  const audBtnA = mkNode("button");
  audBtnA.setAttribute("data-slot", "A");
  audBtnA.setAttribute("data-audit-id", "aud-a.md");
  CLICK_HANDLERS["pin-audit-compare"](audBtnA);
  if (state.auditCompareA !== "aud-a.md") throw new Error("pin-audit-compare failed");

  const searchInp = mkNode("input");
  searchInp.setAttribute("id", "g-live-q");
  let prevented = false;
  (docListeners.keydown || []).forEach((fn) => fn({ key: "/", preventDefault: () => { prevented = true; } }));
  if (!prevented || !searchInp._focused) throw new Error("'/' shortcut failed to focus search input");

  // Test openSessionDetail resets state.sessionDetail synchronously before fetch
  state.sessionDetail = { found: true, slug: "old-slug" };
  const detPromise = openSessionDetail("new-target");
  if (state.sessionDetail !== null) throw new Error("openSessionDetail did not reset state.sessionDetail to null");
  await detPromise;
  if (!state.sessionDetail || state.sessionDetail.slug !== "new-target") throw new Error("openSessionDetail did not load new-target");

  // Test update-meta updates state.sessionTarget to sc.record.detail_slug before reloading detail
  state.activeTab = "metrics";
  state.sessionTarget = "old-slug";
  calls.length = 0;
  await dispatchMetricsCliAction({ action: "update-meta", target: "old-slug", label: "New Label" });
  if (state.sessionTarget !== "new-slug") throw new Error("update-meta did not update state.sessionTarget to new-slug");
  if (!calls.some((c) => c.name === "gravity_get_session_detail" && c.args.target === "new-slug")) {
    throw new Error("update-meta did not reload detail with new-slug");
  }

  // Test metrics-cli-action forwards label and detail_slug/slug on update
  calls.length = 0;
  const updBtn = mkNode("button");
  updBtn.setAttribute("data-cli-action", "update");
  updBtn.setAttribute("data-cid", "cid-1");
  updBtn.setAttribute("data-target", "s-1");
  updBtn.setAttribute("data-label", "Lbl 1");
  updBtn.setAttribute("data-slug", "s-1");
  CLICK_HANDLERS["metrics-cli-action"](updBtn);
  await new Promise((r) => setTimeout(r, 20));
  const updCall = calls.find((c) => c.name === "gravity_metrics_action" && c.args.action === "update");
  if (!updCall || updCall.args.label !== "Lbl 1" || updCall.args.slug !== "s-1") {
    throw new Error("metrics-cli-action did not forward label and slug on update");
  }

  // Test metrics-load-more increments metricsLimit up to 500
  calls.length = 0;
  state.metricsLimit = 100;
  CLICK_HANDLERS["metrics-load-more"]();
  await new Promise((r) => setTimeout(r, 20));
  if (state.metricsLimit !== 200 || !calls.some((c) => c.name === "gravity_get_metrics_state" && c.args.limit === 200)) {
    throw new Error("metrics-load-more failed to increment limit to 200");
  }
  state.metricsLimit = 500;
  CLICK_HANDLERS["metrics-load-more"]();
  if (state.metricsLimit !== 500) throw new Error("metricsLimit exceeded 500 cap");

  // Test open-live-session & live-reset-session + non-destructive <select> polling + isLiveArchived
  state.overview = { doctor: { status: "ok" }, tabs: [{ id: "live", kind: "live", label: "Session" }, { id: "metrics", kind: "metrics", label: "Historique" }] };
  state.slideOver = { title: "Drawer" };
  calls.length = 0;
  const openCockpitBtn = mkNode("button");
  openCockpitBtn.setAttribute("data-cid", "cid-999");
  CLICK_HANDLERS["open-live-session"](openCockpitBtn);
  await new Promise((r) => setTimeout(r, 20));
  if (state.activeTab !== "live" || state.liveUi.selectedSessionId !== "cid-999" || state.slideOver !== null) {
    throw new Error("open-live-session failed to switch tab/session or clear slideOver");
  }
  if (!calls.some((c) => c.name === "gravity_get_live_session" && c.args.session_id === "cid-999")) {
    throw new Error("open-live-session did not fetch target live session");
  }

  // Render live view and verify <select id="g-live-session"> identity preserved during polling when focused or unchanged
  render();
  const selBefore = nodesById["g-live-session"];
  if (!selBefore) throw new Error("g-live-session not rendered");
  renderActiveView(true);
  if (nodesById["g-live-session"] !== selBefore) throw new Error("g-live-session destroyed on poll with unchanged list");
  document.activeElement = selBefore;
  state.live.sessions.push({ conversation_id: "cid-extra", label: "Extra", project: "gravity", category: "recent" });
  renderActiveView(true);
  if (nodesById["g-live-session"] !== selBefore) throw new Error("g-live-session destroyed while focused");
  document.activeElement = null;

  state.live.selected_session = { conversation_id: "cid-999", archived: true, archive_only: false };
  if (!isLiveArchived()) throw new Error("isLiveArchived failed for archived session");
  state.live.selected_session = { conversation_id: "cid-999", archived: false, archive_only: true };
  if (!isLiveArchived()) throw new Error("isLiveArchived failed for archive_only session");

  calls.length = 0;
  CLICK_HANDLERS["live-reset-session"]();
  await new Promise((r) => setTimeout(r, 20));
  if (state.liveUi.selectedSessionId !== "" || !calls.some((c) => c.name === "gravity_get_live_session" && c.args.session_id === "")) {
    throw new Error("live-reset-session failed to reset selectedSessionId");
  }

  // Test ev.source rejection on untrusted postMessage
  state.loading = true;
  (winListeners.message || []).forEach((fn) => fn({ source: { foreign: true }, data: { jsonrpc: "2.0", method: "ui/notifications/tool-cancelled" } }));
  (winListeners.message || []).forEach((fn) => fn({ source: null, data: { jsonrpc: "2.0", method: "ui/notifications/tool-cancelled" } }));
  if (state.loading !== true) throw new Error("untrusted ev.source message was not ignored");

  // Test loadChannelState handles res.isError with retry button
  calls.length = 0;
  failOverviewOnce = true;
  state.toast = null;
  await loadOverview(false);
  if (!state.toast || !state.toast.isError || typeof state.toast.retry !== "function") {
    throw new Error("res.isError did not surface error toast with retry callback");
  }
  CLICK_HANDLERS["retry-toast"]();
  await new Promise((r) => setTimeout(r, 20));
  if (calls.filter((c) => c.name === "gravity_get_overview").length < 2 || state.toast !== null) {
    throw new Error("retry-toast did not retry loadOverview");
  }

  // Test openAuditReader resets state.auditData = null synchronously
  state.auditData = { found: true, title: "Old Audit" };
  const audPromise = openAuditReader("aud-new.md");
  if (state.auditData !== null) throw new Error("openAuditReader did not reset state.auditData to null");
  await audPromise;
  if (!state.auditData || state.auditData.title !== "Audit New") throw new Error("openAuditReader did not load new audit");

  // Test CSS.escape + try/catch in restoreFocusAndScroll
  cssEscaped.length = 0;
  throwOnQuerySelector = true;
  restoreFocusAndScroll({ scrollX: 0, scrollY: 0, action: "open-session-detail", target: 'a"b/c' });
  throwOnQuerySelector = false;
  if (!cssEscaped.includes('a"b/c')) throw new Error("restoreFocusAndScroll did not call CSS.escape");

  // Test '/' shortcut guards (ctrlKey / isContentEditable)
  searchInp._focused = false;
  (docListeners.keydown || []).forEach((fn) => fn({ key: "/", ctrlKey: true, preventDefault() {} }));
  if (searchInp._focused) throw new Error("Ctrl+/ should not focus search");
  document.activeElement = { tagName: "DIV", isContentEditable: true };
  (docListeners.keydown || []).forEach((fn) => fn({ key: "/", preventDefault() {} }));
  if (searchInp._focused) throw new Error("isContentEditable '/' should not focus search");
  document.activeElement = null;

  // Test global Enter/Space keydown on .tree-row ([role=button][data-action]) & wide toggle / compact slide-over
  state.layoutMode = "wide";
  state.liveUi.selectedAgentId = "";
  const rowEvt = mkNode("div");
  rowEvt.setAttribute("role", "button");
  rowEvt.setAttribute("data-action", "select-live-agent");
  rowEvt.setAttribute("data-agent-id", "ag-kb-1");
  (docListeners.keydown || []).forEach((fn) => fn({ key: "Enter", target: rowEvt, preventDefault() {} }));
  if (state.liveUi.selectedAgentId !== "ag-kb-1") throw new Error("Enter on .tree-row did not select agent");
  (docListeners.keydown || []).forEach((fn) => fn({ key: "Enter", target: rowEvt, preventDefault() {} }));
  if (state.liveUi.selectedAgentId !== "__all__") throw new Error("Second Enter on .tree-row in wide mode did not toggle to __all__");

  // Compact mode: clicking agent opens #g-slideover and Escape closes it
  state.overview = { doctor: { status: "ok" }, tabs: [{ id: "live", kind: "live", label: "Session" }, { id: "metrics", kind: "metrics", label: "Historique" }, { id: "overview", kind: "core", label: "Système" }] };
  state.activeTab = "live";
  state.layoutMode = "compact";
  state.live = { available: true, selected_session: { conversation_id: "cid-c" }, agents: [{ id: "ag-kb-1", role: "Builder", status: "active", depth: 0 }], recent_events: [] };
  state.slideOver = null;
  CLICK_HANDLERS["select-live-agent"](rowEvt);
  if (!state.slideOver || !state.slideOver._liveAgent || state.liveUi.selectedAgentId !== "ag-kb-1") {
    throw new Error("compact select-live-agent did not open live agent slide-over");
  }
  (docListeners.keydown || []).forEach((fn) => fn({ key: "Escape" }));
  if (state.slideOver !== null) throw new Error("Escape did not close compact agent slide-over");
  state.layoutMode = "wide";

  // Unified 760px responsive threshold in updateLayoutMode
  applyHostContext({ containerDimensions: { width: 759 }, displayMode: "inline" });
  if (state.layoutMode !== "compact") throw new Error("759px should be compact");
  applyHostContext({ containerDimensions: { width: 760 }, displayMode: "inline" });
  if (state.layoutMode !== "wide") throw new Error("760px should be wide");

  // Topbar clean brand-sub, tab badges & #g-refresh-btn visibility + busy glyph (AC-7)
  state.overview = { doctor: { status: "warn", module_count: 3 }, gravity_home: "/tmp/should-not-appear", tabs: [{ id: "live", kind: "live", label: "Session" }, { id: "architect", kind: "architect", label: "Projets" }, { id: "metrics", kind: "metrics", label: "Historique" }, { id: "overview", kind: "core", label: "Système" }] };
  state.live = { available: true, summary: { error_count: 2 }, agents: [], recent_events: [] };
  state.metrics = { workspaces: ["gravity-workshop"], default_workspace: "gravity-workshop", pending_sessions: [{ conversation_id: "p1" }, { conversation_id: "p2" }], records: [], ignored_sessions: [], audits: [] };
  lastTabsKey = "";
  state.activeTab = "live";
  renderHeader();
  if (nodesById["g-brand-sub"] && nodesById["g-brand-sub"].textContent !== "") {
    throw new Error("g-brand-sub should not expose filesystem path");
  }
  const rBtn = nodesById["g-refresh-btn"];
  if (!rBtn || rBtn.textContent !== "↻" || rBtn.getAttribute("title") !== "Rafraîchir l'onglet courant" || rBtn.getAttribute("aria-label") !== "Rafraîchir l'onglet courant") {
    throw new Error("g-refresh-btn missing icon text, title, or aria-label");
  }
  if (rBtn.style.display !== "none" || rBtn.getAttribute("aria-hidden") !== "true") {
    throw new Error("g-refresh-btn should be hidden on live tab");
  }
  for (const visTab of ["architect", "metrics", "overview"]) {
    state.activeTab = visTab;
    renderHeader();
    if (rBtn.style.display === "none" || rBtn.getAttribute("aria-hidden") !== "false") {
      throw new Error("g-refresh-btn should be visible on " + visTab + " tab");
    }
  }
  busyCount = 1;
  syncBusyUi();
  if (rBtn.textContent !== "…") {
    throw new Error("g-refresh-btn should show '…' while busy");
  }
  busyCount = 0;
  syncBusyUi();
  if (rBtn.textContent !== "↻") {
    throw new Error("g-refresh-btn should restore '↻' when idle");
  }
  state.activeTab = "live";
  renderHeader();
  const liveBadge = Array.from(nodesById["g-tab-live"].children || []).find((c) => String(c.className || "").includes("tab-badge"));
  const metBadge = Array.from(nodesById["g-tab-metrics"].children || []).find((c) => String(c.className || "").includes("tab-badge"));
  const sysDot = Array.from(nodesById["g-tab-overview"].children || []).find((c) => String(c.className || "").includes("tab-dot"));
  if (!liveBadge || liveBadge.textContent !== "2" || metBadge || !sysDot || !String(sysDot.className).includes("warn")) {
    throw new Error("renderHeader should show Live badge + System dot and omit Historique pending badge");
  }

  // Test hydrateInitialPayload with filters.workspace="" triggers gravity_get_metrics_state with default_workspace
  state.metricsWorkspace = "";
  state.metricsRepo = "all";
  calls.length = 0;
  hydrateInitialPayload({
    initial_view: "metrics",
    overview: state.overview,
    metrics: { workspaces: ["gravity-workshop", "saas-app"], default_workspace: "gravity-workshop", filters: { workspace: "" }, repos_by_workspace: { "gravity-workshop": ["gravity"] }, records: [], audits: [] }
  });
  await new Promise((r) => setTimeout(r, 20));
  if (state.metricsWorkspace !== "gravity-workshop") {
    throw new Error("hydrateInitialPayload did not initialize metricsWorkspace from default_workspace");
  }
  if (!calls.some((c) => c.name === "gravity_get_metrics_state" && c.args.workspace === "gravity-workshop")) {
    throw new Error("hydrateInitialPayload with filters.workspace='' did not reload gravity_get_metrics_state with default_workspace");
  }
  // Test hydrateInitialPayload with initial_workspace + initial_repo avoids redundant 2nd gravity_get_metrics_state RPC
  state.metricsWorkspace = "";
  state.metricsRepo = "all";
  calls.length = 0;
  hydrateInitialPayload({
    initial_view: "metrics",
    initial_workspace: "saas-app",
    initial_repo: "billing-api",
    overview: state.overview,
    metrics: { workspaces: ["gravity-workshop", "saas-app"], default_workspace: "gravity-workshop", filters: { workspace: "" }, repos_by_workspace: { "saas-app": ["billing-api"] }, records: [], audits: [] }
  });
  await new Promise((r) => setTimeout(r, 20));
  if (state.metricsWorkspace !== "saas-app" || state.metricsRepo !== "billing-api") {
    throw new Error("hydrateInitialPayload did not consume initial_workspace and initial_repo");
  }
  if (calls.some((c) => c.name === "gravity_get_metrics_state")) {
    throw new Error("hydrateInitialPayload with initial_workspace fired a redundant gravity_get_metrics_state RPC");
  }
  // Test hydrateInitialPayload with filters.workspace already populated matching default_workspace avoids redundant RPC
  state.metricsWorkspace = "";
  state.metricsRepo = "all";
  calls.length = 0;
  hydrateInitialPayload({
    initial_view: "metrics",
    overview: state.overview,
    metrics: { workspaces: ["gravity-workshop", "saas-app"], default_workspace: "gravity-workshop", filters: { workspace: "gravity-workshop" }, repos_by_workspace: { "gravity-workshop": ["gravity"] }, records: [], audits: [] }
  });
  await new Promise((r) => setTimeout(r, 20));
  if (state.metricsWorkspace !== "gravity-workshop" || calls.some((c) => c.name === "gravity_get_metrics_state")) {
    throw new Error("hydrateInitialPayload with filters.workspace matching default_workspace fired a redundant RPC");
  }
  // Test hydrateInitialPayload with initial_repo (unique workspace match) and empty initial_workspace/filters.workspace avoids redundant RPC
  state.metricsWorkspace = "";
  state.metricsRepo = "all";
  calls.length = 0;
  hydrateInitialPayload({
    initial_view: "metrics",
    initial_workspace: "",
    initial_repo: "billing-api",
    overview: state.overview,
    metrics: { workspaces: ["gravity-workshop", "saas-app"], default_workspace: "gravity-workshop", filters: { workspace: "" }, repos_by_workspace: { "gravity-workshop": ["gravity"], "saas-app": ["billing-api"] }, records: [], audits: [] }
  });
  await new Promise((r) => setTimeout(r, 20));
  if (state.metricsWorkspace !== "saas-app" || state.metricsRepo !== "billing-api") {
    throw new Error("hydrateInitialPayload with initial_repo did not align metricsWorkspace from repos_by_workspace");
  }
  if (calls.some((c) => c.name === "gravity_get_metrics_state")) {
    throw new Error("hydrateInitialPayload with initial_repo (unique match) fired a redundant gravity_get_metrics_state RPC");
  }
  // Test hydrateInitialPayload with ambiguous/cross-workspace initial_repo keeps metricsWorkspace="" and avoids redundant RPC
  state.metricsWorkspace = "";
  state.metricsRepo = "all";
  calls.length = 0;
  hydrateInitialPayload({
    initial_view: "metrics",
    initial_workspace: "",
    initial_repo: "shared-lib",
    overview: state.overview,
    metrics: { workspaces: ["gravity-workshop", "saas-app"], default_workspace: "gravity-workshop", filters: { workspace: "" }, repos_by_workspace: { "gravity-workshop": ["shared-lib"], "saas-app": ["shared-lib"] }, records: [], audits: [] }
  });
  await new Promise((r) => setTimeout(r, 20));
  if (state.metricsWorkspace !== "" || state.metricsRepo !== "shared-lib" || calls.some((c) => c.name === "gravity_get_metrics_state")) {
    throw new Error("hydrateInitialPayload with cross-workspace initial_repo forced default_workspace or fired redundant RPC");
  }
  calls.length = 0;
  state.metricsWorkspace = "gravity-workshop";
  state.metricsRepo = "gravity";
  await loadMetricsState(false, true);
  const mCall = calls.find((c) => c.name === "gravity_get_metrics_state");
  if (!mCall || mCall.args.workspace !== "gravity-workshop" || mCall.args.repo !== "gravity") {
    throw new Error("loadMetricsState did not forward workspace and repo to gravity_get_metrics_state");
  }
  calls.length = 0;
  (docListeners.change || []).forEach((fn) => fn({ target: { id: "g-metrics-ws", value: "saas-app" } }));
  await new Promise((r) => setTimeout(r, 20));
  if (state.metricsWorkspace !== "saas-app" || state.metricsRepo !== "all" || !calls.some((c) => c.name === "gravity_get_metrics_state" && c.args.workspace === "saas-app" && c.args.repo === "all")) {
    throw new Error("Changing #g-metrics-ws did not reset metricsRepo='all' and reload loadMetricsState");
  }
  const navHistBtn = mkNode("button");
  navHistBtn.setAttribute("data-workspace", "gravity-workshop");
  navHistBtn.setAttribute("data-repo", "gravity");
  CLICK_HANDLERS["nav-history"](navHistBtn);
  if (state.activeTab !== "metrics" || state.metricsWorkspace !== "gravity-workshop" || state.metricsRepo !== "gravity" || state.metricsSub !== "sessions") {
    throw new Error("nav-history from Projets did not set metricsWorkspace and metricsRepo");
  }

  // Test slideStack + ← Retour button in #g-slideover (Session -> METRICS.md -> ← Retour -> Audit -> ← Retour)
  state.activeTab = "metrics";
  state.metricsSub = "sessions";
  await openSessionDetail("s-stack");
  if (!state.slideOver || state.slideStack.length !== 1 || nodesById["g-slideover"].querySelectorAll && findAll(nodesById["g-slideover"], (n) => n.attrs && n.attrs["data-action"] === "slideover-back").length !== 0) {
    throw new Error("Single-level slide-over should not render ← Retour");
  }
  await openMarkdownFile("file:///tmp/METRICS.md", { push: true });
  if (state.slideStack.length !== 2 || findAll(nodesById["g-slideover"], (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "slideover-back" && collectText(n).includes("← Retour")).length !== 1) {
    throw new Error("Pushing markdown onto slideStack did not render ← Retour");
  }
  CLICK_HANDLERS["slideover-back"]();
  if (state.slideStack.length !== 1 || state.slideOver._metricsKind !== "session") {
    throw new Error("slideover-back did not pop back to session slide-over");
  }
  await openAuditReader("aud-linked.md", true);
  if (state.slideStack.length !== 2 || findAll(nodesById["g-slideover"], (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "slideover-back").length !== 1) {
    throw new Error("Pushing linked audit onto slideStack did not render ← Retour");
  }
  CLICK_HANDLERS["slideover-back"]();
  if (state.slideStack.length !== 1 || state.auditTarget !== "" || state.slideOver._metricsKind !== "session") {
    throw new Error("slideover-back from audit did not restore session and clear auditTarget");
  }
  _clearSel(); renderSlideOver();

  // open-history CTA switches to metrics sessions
  CLICK_HANDLERS["open-history"]();
  if (state.activeTab !== "metrics" || state.metricsSub !== "sessions") {
    throw new Error("open-history did not navigate to metrics sessions");
  }

  // Test slide-over aria-labelledby and focus restoration on close
  state.auditTarget = "";
  state.auditData = null;
  state.slideOver = null;
  renderSlideOver();
  const openerBtn = mkNode("button");
  document.activeElement = openerBtn;
  state.slideOver = { title: "Mon Titre", render() {} };
  renderSlideOver();
  const dlg = nodesById["g-slideover"].children[0].children[0];
  if (!dlg || dlg.getAttribute("aria-labelledby") !== "g-slideover-title") {
    throw new Error("slide-over missing aria-labelledby");
  }
  state.slideOver = null;
  renderSlideOver();
  if (!openerBtn._focused) throw new Error("slide-over close did not restore focus to opener");

  // Test pendingRpc timeout rejects cleanly
  let timedOut = false;
  try {
    await sendRequest("never/replied", {}, 100);
  } catch (e) {
    timedOut = String(e.message || "").includes("Délai dépassé");
  }
  if (!timedOut) throw new Error("pendingRpc did not reject on timeout");

  // Test ui/resource-teardown cleans up ResizeObserver & timers and replies
  hostPosts.length = 0;
  (winListeners.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: 999, method: "ui/resource-teardown" } }));
  if (roDisconnected < 1 || !hostPosts.some((p) => p.id === 999 && p.result)) {
    throw new Error("ui/resource-teardown did not disconnect ResizeObserver or reply");
  }

  // Test no duplicate document click/keydown listeners & slide-over cleanup on close-slideover, Escape, and select-tab
  if ((docListeners.click || []).length !== 1 || (docListeners.keydown || []).length !== 1) {
    throw new Error("Expected single document click & keydown listener (no duplicate listeners in metrics_views_js)");
  }
  state.activeTab = "metrics";
  state.sessionTarget = "s-close";
  state.sessionDetail = { found: true };
  state.metricsPurgeOpen = true;
  state.slideOver = { title: "Close Test", render() {} };
  const closeBtn = mkNode("button");
  closeBtn.setAttribute("data-action", "close-slideover");
  closeBtn.closest = () => closeBtn;
  (docListeners.click || []).forEach((fn) => fn({ target: closeBtn }));
  if (state.slideOver !== null || state.sessionTarget !== "" || state.sessionDetail !== null || state.metricsPurgeOpen !== false) {
    throw new Error("close-slideover did not clear metrics sessionTarget/sessionDetail/metricsPurgeOpen/slideOver");
  }

  state.auditTarget = "aud-esc.md";
  state.auditData = { found: true };
  state.slideOver = { title: "Esc Test", render() {} };
  (docListeners.keydown || []).forEach((fn) => fn({ key: "Escape" }));
  if (state.slideOver !== null || state.auditTarget !== "" || state.auditData !== null) {
    throw new Error("Escape did not clear metrics auditTarget/auditData/slideOver");
  }

  // In-flight openAuditReader / openSessionDetail cancelled via Escape/_clearSel resets loading and discards stale response
  const inflightAudP = openAuditReader("aud-inflight.md");
  if (!state.auditLoading) throw new Error("openAuditReader did not set auditLoading=true");
  (docListeners.keydown || []).forEach((fn) => fn({ key: "Escape" }));
  if (state.auditLoading || state.auditTarget !== "" || state.slideOver !== null) {
    throw new Error("Escape during in-flight openAuditReader did not reset auditLoading and clear state");
  }
  await inflightAudP;
  if (state.auditData !== null || state.slideOver !== null) {
    throw new Error("Stale in-flight openAuditReader response re-populated slideOver after Escape");
  }

  state.sessionTarget = "s-tab";
  state.slideOver = { title: "Tab Test", render() {} };
  const tabBtn = mkNode("button");
  tabBtn.setAttribute("data-action", "select-tab");
  tabBtn.setAttribute("data-tab", "live");
  tabBtn.closest = () => tabBtn;
  (docListeners.click || []).forEach((fn) => fn({ target: tabBtn }));
  if (state.slideOver !== null || state.sessionTarget !== "") {
    throw new Error("select-tab did not clear metrics slideOver/sessionTarget");
  }

  // Test metrics purge UI handlers: open, ask, cancel, invalid/ignored scope fail-closed, confirm purge (workspace + history) -> invalidate state.live & reset selectedSessionId
  state.activeTab = "metrics";
  state.metricsWorkspace = "gravity-workshop";
  state.live = { signature: "stale-live-sig", available: true };
  state.liveUi.selectedSessionId = "cid-old-selected";
  CLICK_HANDLERS["open-metrics-purge"]();
  if (!state.metricsPurgeOpen || state.metricsPurgeScope !== "") {
    throw new Error("open-metrics-purge failed to open purge state");
  }
  const askWsBtn = mkNode("button");
  askWsBtn.setAttribute("data-scope", "workspace");
  CLICK_HANDLERS["ask-metrics-purge"](askWsBtn);
  if (state.metricsPurgeScope !== "workspace") throw new Error("ask-metrics-purge failed to set workspace scope");
  CLICK_HANDLERS["cancel-metrics-purge"]();
  if (state.metricsPurgeScope !== "") throw new Error("cancel-metrics-purge failed to reset scope");

  calls.length = 0;
  for (const badSc of ["invalid-scope", "ignored", "pending", "all"]) {
    const badPurgeBtn = mkNode("button");
    badPurgeBtn.setAttribute("data-scope", badSc);
    CLICK_HANDLERS["confirm-metrics-purge"](badPurgeBtn);
  }
  if (calls.length !== 0) throw new Error("confirm-metrics-purge accepted disallowed scope");

  const confWsBtn = mkNode("button");
  confWsBtn.setAttribute("data-scope", "workspace");
  CLICK_HANDLERS["confirm-metrics-purge"](confWsBtn);
  await new Promise((r) => setTimeout(r, 30));
  const wsPurgeCall = calls.find((c) => c.name === "gravity_metrics_action" && c.args.action === "purge" && c.args.scope === "workspace");
  if (!wsPurgeCall || wsPurgeCall.args.workspace !== "gravity-workshop" || wsPurgeCall.args.confirm !== true) {
    throw new Error("confirm-metrics-purge did not dispatch workspace purge with workspace and confirm=true");
  }

  // Fallback when state.metricsWorkspace is empty: confirm-metrics-purge reads data-workspace / dataset.workspace
  calls.length = 0;
  state.metricsWorkspace = "";
  const confDataAttrBtn = mkNode("button");
  confDataAttrBtn.setAttribute("data-scope", "workspace");
  confDataAttrBtn.setAttribute("data-workspace", "ws-from-attr");
  CLICK_HANDLERS["confirm-metrics-purge"](confDataAttrBtn);
  await new Promise((r) => setTimeout(r, 30));
  const attrPurgeCall = calls.find((c) => c.name === "gravity_metrics_action" && c.args.action === "purge" && c.args.scope === "workspace");
  if (!attrPurgeCall || attrPurgeCall.args.workspace !== "ws-from-attr") {
    throw new Error("confirm-metrics-purge did not read data-workspace when state.metricsWorkspace is empty");
  }
  calls.length = 0;
  state.metricsWorkspace = "";
  const confDatasetBtn = mkNode("button");
  confDatasetBtn.setAttribute("data-scope", "workspace");
  confDatasetBtn.dataset.workspace = "ws-from-dataset";
  CLICK_HANDLERS["confirm-metrics-purge"](confDatasetBtn);
  await new Promise((r) => setTimeout(r, 30));
  const dsPurgeCall = calls.find((c) => c.name === "gravity_metrics_action" && c.args.action === "purge" && c.args.scope === "workspace");
  if (!dsPurgeCall || dsPurgeCall.args.workspace !== "ws-from-dataset") {
    throw new Error("confirm-metrics-purge did not read dataset.workspace when state.metricsWorkspace is empty");
  }

  // End-to-end: render _populatePurgeSlideOver with state.metricsWorkspace="" and click the rendered confirm-metrics-purge button
  calls.length = 0;
  state.metricsWorkspace = "";
  state.metrics = { workspaces: ["ws-rendered"], default_workspace: "ws-rendered", records: [{ conversation_id: "c-prg", workspace: "ws-rendered", project: "p1", total_tokens: 100 }], audits: [] };
  state.metricsPurgeOpen = true;
  state.metricsPurgeScope = "workspace";
  const purgeDomBox = mkNode("div");
  renderMetricsUnifiedView(purgeDomBox);
  const renderedPurgeBtn = findAll(nodesById["g-slideover"], (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "confirm-metrics-purge" && n.attrs["data-scope"] === "workspace")[0];
  if (!renderedPurgeBtn || renderedPurgeBtn.getAttribute("data-workspace") !== "ws-rendered") {
    throw new Error("_populatePurgeSlideOver did not render confirm-metrics-purge button with data-workspace=ws-rendered");
  }
  CLICK_HANDLERS["confirm-metrics-purge"](renderedPurgeBtn);
  await new Promise((r) => setTimeout(r, 30));
  const e2ePurgeCall = calls.find((c) => c.name === "gravity_metrics_action" && c.args.action === "purge" && c.args.scope === "workspace");
  if (!e2ePurgeCall || e2ePurgeCall.args.workspace !== "ws-rendered" || e2ePurgeCall.args.confirm !== true) {
    throw new Error("Rendered confirm-metrics-purge button did not dispatch workspace=ws-rendered");
  }
  state.metricsWorkspace = "gravity-workshop";

  CLICK_HANDLERS["open-metrics-purge"]();
  const confPurgeBtn = mkNode("button");
  confPurgeBtn.setAttribute("data-scope", "history");
  CLICK_HANDLERS["confirm-metrics-purge"](confPurgeBtn);
  await new Promise((r) => setTimeout(r, 30));
  const purgeCall = calls.find((c) => c.name === "gravity_metrics_action" && c.args.action === "purge" && c.args.scope === "history");
  if (!purgeCall || purgeCall.args.scope !== "history" || purgeCall.args.confirm !== true) {
    throw new Error("confirm-metrics-purge did not dispatch gravity_metrics_action purge with scope=history and confirm=true");
  }
  if (state.metricsPurgeOpen || state.metricsPurgeScope !== "" || state.slideOver !== null) {
    throw new Error("purge success did not close slide-over state");
  }
  if (state.liveUi.selectedSessionId !== "") {
    throw new Error("purge success did not reset state.liveUi.selectedSessionId");
  }
  if (!calls.some((c) => c.name === "gravity_get_metrics_state") || !calls.some((c) => c.name === "gravity_get_live_session")) {
    throw new Error("purge success did not refresh both metrics and live state");
  }
  if (!state.live || state.live.signature !== "live-sig") {
    throw new Error("purge success did not replace stale state.live");
  }

  // Test openMarkdownFile: aux-pane success skips fallback; isError falls back to gravity_read_markdown_file in slideOver + copy-path; bad path surfaces error toast
  calls.length = 0;
  state.slideOver = null;
  await openMarkdownFile("file:///tmp/ok.md");
  if (calls.some((c) => c.name === "gravity_read_markdown_file") || state.slideOver !== null) {
    throw new Error("openMarkdownFile should not call fallback when toggle-aux-pane succeeds");
  }
  calls.length = 0;
  await openMarkdownFile("file:///tmp/spec.md");
  if (!calls.some((c) => c.name === "gravity_read_markdown_file") || !state.slideOver || state.slideOver.title !== "Spec Doc") {
    throw new Error("openMarkdownFile did not fall back to gravity_read_markdown_file slideOver on isError");
  }
  const mdSlot = nodesById["g-slideover"];
  const copyBtn = findAll(mdSlot, (n) => n.tagName === "BUTTON" && n.attrs && n.attrs["data-action"] === "copy-path")[0];
  if (!copyBtn || copyBtn.attrs["data-path"] !== "/tmp/spec.md" || !collectText(mdSlot).includes("Copier le chemin") || !collectText(mdSlot).includes("Titre")) {
    throw new Error("Markdown slideOver missing Copier le chemin button or rendered content");
  }
  CLICK_HANDLERS["copy-path"](copyBtn);
  await new Promise((r) => setTimeout(r, 10));
  if (!copiedTexts.includes("/tmp/spec.md")) {
    throw new Error("copy-path handler did not copy path to clipboard");
  }
  state.slideOver = null;
  await openMarkdownFile("file:///tmp/bad.md");
  if (state.slideOver !== null || !state.toast || !state.toast.isError) {
    throw new Error("Rejected gravity_read_markdown_file should surface error toast without opening slideOver");
  }

  // Test reopen action via metrics-cli-action switches to live tab and targets reopened conversation_id
  state.activeTab = "metrics";
  state.sessionTarget = "s-arch";
  state.slideOver = { title: "Détail" };
  calls.length = 0;
  const roBtn = mkNode("button");
  roBtn.setAttribute("data-cli-action", "reopen");
  roBtn.setAttribute("data-cid", "cid-reopen-1");
  roBtn.setAttribute("data-target", "s-arch");
  CLICK_HANDLERS["metrics-cli-action"](roBtn);
  await new Promise((r) => setTimeout(r, 30));
  const roCall = calls.find((c) => c.name === "gravity_metrics_action" && c.args.action === "reopen");
  if (!roCall || state.activeTab !== "live" || state.liveUi.selectedSessionId !== "cid-reopen-1" || state.slideOver !== null) {
    throw new Error("reopen action did not switch to live tab with target cid and clear slideOver");
  }
  if (!calls.some((c) => c.name === "gravity_get_live_session" && c.args.session_id === "cid-reopen-1")) {
    throw new Error("reopen action did not reload live session");
  }

  console.log(JSON.stringify({ ok: true }));
  process.exit(0);
})().catch((err) => { console.error(err); process.exit(1); });
"""
        with tempfile.TemporaryDirectory() as tmp:
            app_test = Path(tmp) / "app_test.js"
            app_test.write_text(
                "\n".join([app_test_js, VIEWS_JS, CHARTS_JS, LIVE_VIEWS_JS, METRICS_VIEWS_JS, APP_JS, tail_js]),
                encoding="utf-8",
            )
            run = subprocess.run([node_bin, str(app_test)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, msg=run.stderr or run.stdout)
            out = json.loads(run.stdout.strip())
            self.assertTrue(out.get("ok"))

    def test_app_js_bootstrap_session_key_and_full_toggle(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node binary not available")

        harness = r"""
const calls = [], docListeners = {}, winListeners = {}, nodesById = {};
function mkHtmlCol(arr) {
  return new Proxy({
    get length() { return arr.length; },
    item(i) { return arr[i] || null; },
    [Symbol.iterator]() { return arr[Symbol.iterator](); },
  }, { get(t, p) { return (typeof p === "string" && /^\d+$/.test(p)) ? arr[Number(p)] : Reflect.get(t, p); } });
}
function mkNode(tag) {
  const kids = [];
  return {
    tagName: String(tag).toUpperCase(), className: "", textContent: "", attrs: {}, dataset: {}, style: {},
    children: mkHtmlCol(kids), value: "", selected: false, disabled: false,
    classList: { contains: () => false },
    get firstChild() { return kids[0] || null; },
    appendChild(ch) { ch.parentNode = this; kids.push(ch); return ch; },
    removeChild(ch) { const i = kids.indexOf(ch); if (i >= 0) { kids.splice(i, 1); ch.parentNode = null; } return ch; },
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") { this.id = String(v); nodesById[this.id] = this; } if (k === "value") this.value = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; },
    contains(n) { return n === this || kids.some((k) => k.contains && k.contains(n)); }, focus() {},
  };
}
function collectText(node) {
  if (!node) return "";
  const out = node.textContent ? [node.textContent] : [];
  for (const ch of (node.children || [])) out.push(collectText(ch));
  return out.join(" ");
}
function findAll(node, pred, acc) {
  acc = acc || [];
  if (!node) return acc;
  if (pred(node)) acc.push(node);
  for (const ch of (node.children || [])) findAll(ch, pred, acc);
  return acc;
}
const rootNode = mkNode("div"); rootNode.setAttribute("id", "root");
const document = {
  documentElement: { dataset: {}, style: { setProperty() {} } }, visibilityState: "visible", activeElement: null,
  head: mkNode("head"), createElement: mkNode, createElementNS: (_ns, t) => mkNode(t),
  getElementById: (id) => nodesById[id] || null, querySelector: () => null, querySelectorAll: () => [],
  addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
};
const window = {
  innerWidth: 1200, scrollX: 0, scrollY: 0,
  parent: {
    postMessage(msg) {
      if (!msg || msg.id == null) return;
      if (msg.method === "ui/initialize") {
        setTimeout(() => (winListeners.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: msg.id, result: { hostCapabilities: { serverTools: true }, hostContext: {} } } })), 0);
        return;
      }
      if (msg.method === "tools/call") {
        const name = msg.params && msg.params.name, args = (msg.params && msg.params.arguments) || {};
        calls.push({ name, args });
        let result;
        if (name === "gravity_get_overview") {
          result = { isError: false, structuredContent: { available: true, changed: true, unchanged: false, doctor: { status: "ok" }, tabs: [{ id: "live", kind: "live", label: "Session" }, { id: "metrics", kind: "metrics", label: "Historique" }] } };
        } else if (name === "gravity_get_live_session") {
          const isArch = args.session_id === "2026-12-01_arch", full = Boolean(args.full_conversation);
          result = {
            isError: false,
            structuredContent: {
              available: true, changed: true, unchanged: false, signature: "sig-" + (args.session_id || "def") + "-" + (full ? "1" : "0"),
              sessions: [
                { conversation_id: "cid-shared", session_key: "cid-shared", label: "Live", project: "gravity", category: "active", captured: true, archived: false },
                { conversation_id: "cid-shared", session_key: "2026-12-01_arch", label: "Arch", project: "gravity", category: "archived", archived: true, archive_only: true, detail_slug: "2026-12-01_arch" }
              ],
              selected_session: {
                conversation_id: "cid-shared", session_key: isArch ? "2026-12-01_arch" : "cid-shared",
                label: isArch ? "Arch" : "Live", project: "gravity", workspace_kind: "code",
                archived: isArch, archive_only: isArch, start_step: 5,
                hidden_subagents_count: (full || isArch) ? 0 : 2, full_conversation: full
              },
              summary: { total_agents: 1 }, agents: [], recent_events: []
            }
          };
        } else {
          result = { isError: false, structuredContent: { available: true, changed: true, unchanged: false } };
        }
        setTimeout(() => (winListeners.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: msg.id, result } })), 0);
      }
    }
  },
  addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); }, scrollTo() {},
};
"""
        tail = r"""
(async () => {
  // Wait for 450ms fallbackTimer without tool-result -> loadOverview -> ensureActiveTabLoaded -> loadLiveSession
  await new Promise((r) => setTimeout(r, 540));
  const ovIdx = calls.findIndex((c) => c.name === "gravity_get_overview");
  const liveIdx = calls.findIndex((c) => c.name === "gravity_get_live_session");
  if (ovIdx < 0 || liveIdx <= ovIdx) {
    throw new Error("Bootstrap fallbackTimer did not chain loadOverview -> loadLiveSession: " + JSON.stringify(calls));
  }
  if (calls[liveIdx].args.full_conversation !== true) {
    throw new Error("Initial loadLiveSession should send full_conversation=true by default");
  }
  const initTxt = collectText(rootNode);
  if (initTxt.includes("hors fenêtre") || initTxt.includes("Vue complète") || initTxt.includes("Fraîcheur : ") || initTxt.includes("Enregistrer") || initTxt.includes("Mettre à jour")) {
    throw new Error("Initial live view rendered removed banners/prefix/buttons: " + initTxt);
  }
  const freshEl = nodesById["g-live-fresh"];
  if (!freshEl || freshEl.textContent.includes("Fraîcheur : ")) {
    throw new Error("#g-live-fresh should not include 'Fraîcheur : ' prefix");
  }

  // Changing g-live-session to archived collision session_key keeps fullConversation=true and selects distinct option
  calls.length = 0;
  const selNode = nodesById["g-live-session"];
  selNode.value = "2026-12-01_arch";
  (docListeners.change || []).forEach((fn) => fn({ target: selNode }));
  await new Promise((r) => setTimeout(r, 25));
  const chgCall = calls.find((c) => c.name === "gravity_get_live_session");
  if (state.liveUi.fullConversation !== true || state.liveUi.selectedSessionId !== "2026-12-01_arch") {
    throw new Error("g-live-session change did not keep fullConversation=true or set selectedSessionId");
  }
  if (!chgCall || chgCall.args.session_id !== "2026-12-01_arch" || chgCall.args.full_conversation !== true) {
    throw new Error("g-live-session change did not fetch collision session_key with full_conversation=true");
  }
  const opts = findAll(nodesById["g-live-session"], (n) => n.tagName === "OPTION");
  if (opts.length !== 2 || opts[0].selected || !opts[1].selected || opts[1].value !== "2026-12-01_arch") {
    throw new Error("g-live-session did not select collision option distinctly");
  }

  // live-reset-session and open-live-session both keep fullConversation=true
  state.liveUi.fullConversation = false;
  CLICK_HANDLERS["live-reset-session"]();
  await new Promise((r) => setTimeout(r, 25));
  if (state.liveUi.fullConversation !== true) throw new Error("live-reset-session did not reset fullConversation=true");

  state.liveUi.fullConversation = false;
  const openBtn = mkNode("button");
  openBtn.setAttribute("data-cid", "cid-open");
  CLICK_HANDLERS["open-live-session"](openBtn);
  await new Promise((r) => setTimeout(r, 25));
  if (state.liveUi.fullConversation !== true || state.liveUi.selectedSessionId !== "cid-open") {
    throw new Error("open-live-session did not reset fullConversation=true");
  }

  // Teardown timers cleanly
  (winListeners.message || []).forEach((fn) => fn({ source: window.parent, data: { jsonrpc: "2.0", id: 998, method: "ui/resource-teardown" } }));
  console.log(JSON.stringify({ ok: true }));
  process.exit(0);
})().catch((err) => { console.error(err); process.exit(1); });
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bootstrap_test.js"
            p.write_text("\n".join([harness, VIEWS_JS, CHARTS_JS, LIVE_VIEWS_JS, METRICS_VIEWS_JS, APP_JS, tail]), encoding="utf-8")
            run = subprocess.run([node_bin, str(p)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, msg=run.stderr or run.stdout)
            self.assertTrue(json.loads(run.stdout.strip()).get("ok"))


if __name__ == "__main__":
    unittest.main()
