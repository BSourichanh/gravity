"""Pure DOM renderer for the Gravity 'Session' Live Cockpit (100% stdlib, zero innerHTML)."""

from __future__ import annotations

LIVE_VIEWS_JS = r"""
const DEFAULT_PHASES=[["conception","Conception"],["planification","Planification"],["production","Production"],["validation","Validation"]].map(([id,label])=>({id,label,status:"pending",tokens:0,useful_tokens:0,agents:0,duration_s:0}));
function _parseWorkflowProgress(raw,detail){
if(detail&&typeof detail==="object"&&typeof detail.total==="number"){const d=Math.max(0,Number(detail.done)||0),t=Math.max(0,Number(detail.total)||0);return{done:d,total:t,pct:t>0?Math.min(100,Math.round((d/t)*100)):0}}
const m=String(raw||"").match(/(\d+)\s*\/\s*(\d+)/);if(!m)return{done:0,total:0,pct:0};
const d=Math.max(0,Number(m[1])||0),t=Math.max(0,Number(m[2])||0);return{done:d,total:t,pct:t>0?Math.min(100,Math.round((d/t)*100)):0};
}
function _aggregateLiveWorkspaces(agents){
const map=new Map();
(Array.isArray(agents)?agents:[]).forEach((ag)=>{
if(!ag)return;const ws=String(ag.workspace||"workspace"),kind=resolveWorkspaceKind(ws,ag.workspace_kind),k=ws+"::"+kind;
const cur=map.get(k)||{workspace:ws,kind,useful_tokens:0,cache_read_tokens:0,agents_count:0};
cur.useful_tokens+=Number(ag.useful_tokens)||0;cur.cache_read_tokens+=Number(ag.cache_read_tokens)||0;cur.agents_count+=1;map.set(k,cur);
});
return Array.from(map.values()).sort((a,b)=>(b.useful_tokens-a.useful_tokens)||a.workspace.localeCompare(b.workspace));
}
function _renderPhaseStepper(rawPhases,curPhase,selPhase,hostPanel){
const list=(Array.isArray(rawPhases)&&rawPhases.length)?rawPhases:DEFAULT_PHASES;
const p=hostPanel||el("section","panel wf-idle-bar");
if(!hostPanel){
const hd=_ph(),lt=_ar();lt.appendChild(_pt("Cycle 4 Phases"));
if(selPhase)lt.appendChild(_vb("Filtre : "+selPhase+" ×","filter-live-phase",{"data-phase":""},"active"));
hd.appendChild(lt);p.appendChild(hd);
}else if(selPhase){
const fl=_ar();fl.appendChild(_vb("Phase : "+selPhase+" ×","filter-live-phase",{"data-phase":""},"active"));p.appendChild(fl);
}
const grid=el("div","phase-stepper"),strip=el("div","phase-strip"),totTok=list.reduce((s,x)=>s+(Number(x.tokens)||0),0);
list.forEach((ph,i)=>{
const pid=String(ph.id||""),lbl=String(ph.label||pid),st=String(ph.status||(pid===curPhase?"active":"pending")).toLowerCase(),isSel=selPhase&&selPhase===pid;
const tk=Math.max(0,Number(ph.tokens)||0),rawPct=totTok>0?Math.round((tk/totTok)*100):0;
const tip=lbl+" : "+fmtTokens(tk)+" ("+fmtTokens(ph.useful_tokens||0)+" ut.) · "+fmtInt(ph.agents||0)+" ag. · "+fmtDuration(ph.duration_s||0);
const card=el("button","phase-card "+st+(isSel?" selected":""),null,{type:"button","data-action":"filter-live-phase","data-phase":pid,"aria-pressed":isSel?"true":"false",title:tip});
const top=el("span","phase-top"),ico=st==="done"?"✓":(st==="active"?"●":(st==="error"?"!":"○"));
top.appendChild(el("span","phase-ico mono "+st,ico));top.appendChild(el("span","phase-lbl",lbl));card.appendChild(top);
card.appendChild(el("span","phase-num mono",totTok>0?(tk>0?fmtTokens(tk)+" · "+rawPct+"%":"0%"):fmtDuration(ph.duration_s||0)));
grid.appendChild(card);
if(totTok>0&&tk>0){
const seg=el("div","phase-seg",null,{title:lbl+" : "+fmtTokens(tk)+" ("+rawPct+"%)"});
seg.style.width=Math.max(3,rawPct)+"%";seg.style.backgroundColor="var(--g-c"+((i%4)+1)+")";strip.appendChild(seg);
}
});
p.appendChild(grid);if(totTok>0)p.appendChild(strip);return p;
}
function _renderContActivities(raw,cur,sel,hp,o){
o=o||{};const list=(Array.isArray(raw)&&raw.length)?raw:DEFAULT_PHASES,p=hp||_sec(),hd=hp?_ar():_ph(),lt=hp?hd:_ar();
if(!hp){lt.appendChild(_pt(o.title||"Activité continue"));hd.appendChild(lt);p.appendChild(hd)}else p.appendChild(hd);
lt.appendChild(makeBadge("Session continue","info"));
if(sel)lt.appendChild(_vb((hp?"Activité : ":"Filtre : ")+sel+" ×","filter-live-phase",{"data-phase":""},"active"));
const tD=list.reduce((s,x)=>s+(Number(_pick(x.duration_s,x.active_s))||0),0),tT=list.reduce((s,x)=>s+(Number(_pick(x.useful_tokens,x.tokens))||0),0),bx=el("div","ws-list act-list");
list.forEach((ph,i)=>{
const id=String(ph.id||""),d=Math.max(0,Number(_pick(ph.duration_s,ph.active_s))||0),t=Math.max(0,Number(_pick(ph.useful_tokens,ph.tokens))||0);
const pD=ph.pct_duration!=null?ph.pct_duration:(ph.active_share_pct!=null?ph.active_share_pct:(tD?d/tD*100:0)),pT=ph.pct_tokens!=null?ph.pct_tokens:(ph.tokens_share_pct!=null?ph.tokens_share_pct:(tT?t/tT*100:0));
const isS=sel&&sel===id,r=el("div","ws-row act-row"+(isS?" selected":""),null,o.ro?null:{"data-action":"filter-live-phase","data-phase":id,role:"button",tabindex:"0","aria-pressed":isS?"true":"false"}),rh=el("div","ws-row-head"),rl=el("div","ws-name-wrap");
rl.appendChild(el("span","phase-lbl",String(ph.label||id)));if(!o.ro&&id===cur)rl.appendChild(makeBadge("En cours","info"));
rh.appendChild(rl);rh.appendChild(el("span","mono num",fmtDuration(d)+" ("+Math.round(pD)+"%) · "+fmtTokens(t)+" ("+Math.round(pT)+"%)"));r.appendChild(rh);
const bs=el("div","act-bars");
[[pD,"var(--g-c"+((i%4)+1)+")","Durée : "],[pT,"var(--g-c3)","Tokens : "]].forEach(([pc,cl,pf])=>{
const tr=el("div","ws-bar-track",null,{title:pf+fmtPct(pc)}),fl=el("div","ws-bar-fill");fl.style.width=(pc>0?Math.max(3,Math.min(100,Math.round(pc))):0)+"%";fl.style.backgroundColor=cl;tr.appendChild(fl);bs.appendChild(tr);
});r.appendChild(bs);bx.appendChild(r);
});p.appendChild(bx);return p;
}
function _liveCat(s){
const c=String((s&&s.category)||"").toLowerCase();
if(c==="active"||c==="recent"||c==="archived")return c;
return(s&&(s.archived||s.archive_only))?"archived":((s&&s.captured)?"active":"recent");
}
function _fmtOptDate(raw){
if(!raw)return"";const t=Date.parse(String(raw));if(!isFinite(t))return fmtDate(raw);
return Math.max(0,Math.round((Date.now()-t)/1e3))<86400?fmtRelativeTime(raw):fmtDate(raw);
}
const _sKey=(s)=>String((s&&(s.session_key||s.conversation_id))||"");
function _liveWantCid(sessions,selCid,uiSelCid){
if(selCid&&sessions.some((s)=>_sKey(s)===selCid))return selCid;
if(uiSelCid&&sessions.some((s)=>_sKey(s)===uiSelCid))return uiSelCid;
return sessions[0]?_sKey(sessions[0]):"";
}
const _liveSessKey=(sessions,wantCid)=>sessions.map((s)=>[_sKey(s),s.label,s.project,_liveCat(s),s.archived?1:0,s.archive_only?1:0,s.captured?1:0].join(":")).join("|")+"::"+wantCid;
function _fillLiveSelect(sel,sessions,wantCid,key){
clearNode(sel);sel.setAttribute("data-sess-key",key);
if(!sessions.length){sel.appendChild(el("option",null,"Aucune session active",{value:""}));sel.value="";return}
const groups=[["active",[]],["recent",[]],["archived",[]]],gMap=new Map(groups),gLbl={active:"Actives",recent:"Récentes",archived:"Archivées récentes"};
sessions.forEach((s)=>{(gMap.get(_liveCat(s))||gMap.get("recent")).push(s)});
let picked=false;
groups.forEach(([k,list])=>{
if(!list.length)return;const og=el("optgroup",null,null,{label:gLbl[k]});
list.forEach((s)=>{
const sk=_sKey(s),cid=String(s.conversation_id||""),parts=[String(s.label||("session-"+cid.slice(0,8)))];
if(s.project)parts.push(String(s.project));
const dt=_fmtOptDate(s.updated_at||s.ended_at||s.last_ts);if(dt)parts.push(dt);
const suf=s.archive_only?" [archivée · purgée]":(s.archived?" [archivée]":(s.captured?" [suivie]":""));
const opt=el("option",null,parts.join(" · ")+suf,{value:sk});
if(!picked&&sk&&sk===wantCid){opt.selected=true;picked=true}
og.appendChild(opt);
});sel.appendChild(og);
});
if(picked)sel.value=wantCid;
}
function _findTreeId(n,id){if(!n)return null;if(n.id===id)return n;for(const c of(n.children||[])){const f=_findTreeId(c,id);if(f)return f}return null}
function _makeResetBtn(h){const b=_vb("Session courante","live-reset-session",{id:"g-live-reset",title:"Revenir à la session live courante"},"btn-reset-session");if(typeof h.onResetSession==="function")b.addEventListener("click",()=>h.onResetSession());return b}
function _syncLiveToolbar(tb,live,ui,h){
const selObj=live&&live.selected_session,isArchSel=Boolean(selObj&&(selObj.archived||selObj.archive_only)),isIdle=!live||!live.available||!selObj||isArchSel;
const dot=_findTreeId(tb,"g-live-dot");if(dot)dot.className=isIdle?"live-dot idle":(ui.paused?"live-dot paused":"live-dot");
const sessions=(live&&Array.isArray(live.sessions))?live.sessions:[],selCid=_sKey(selObj),wantCid=_liveWantCid(sessions,selCid,String(ui.selectedSessionId||"")),sessKey=_liveSessKey(sessions,wantCid);
const sel=_findTreeId(tb,"g-live-session"),focused=(typeof document!=="undefined"&&document.activeElement===sel);
if(sel&&!focused&&sel.getAttribute("data-sess-key")!==sessKey)_fillLiveSelect(sel,sessions,wantCid,sessKey);
const left=_findTreeId(tb,"g-live-tb-left"),rBtn=_findTreeId(tb,"g-live-reset");
if(left){if(ui.selectedSessionId&&!rBtn)left.appendChild(_makeResetBtn(h));else if(!ui.selectedSessionId&&rBtn)left.removeChild(rBtn)}
const qInp=_findTreeId(tb,"g-live-q");
if(qInp&&(typeof document==="undefined"||document.activeElement!==qInp))qInp.value=ui.searchQuery||"";
const refTs=(selObj&&(selObj.session_last_ts||selObj.last_ts))||ui.lastUpdatedAt||"",fr=_findTreeId(tb,"g-live-fresh");
if(fr){fr.className="badge "+(isArchSel?"info":(ui.paused?"warn":"ok"));fr.textContent=isArchSel?"Archivée (pause)":(ui.paused?"En pause":("Fraîcheur : "+fmtRelativeTime(refTs)));fr.setAttribute("data-ts",String(refTs));fr.setAttribute("data-paused",(ui.paused||isArchSel)?"1":"0");fr.setAttribute("data-archive",isArchSel?"1":"0")}
const pb=_findTreeId(tb,"g-live-pause");
if(pb){pb.className="btn btn-sm"+(ui.paused?" active":"");pb.textContent=ui.paused?"Reprendre":"Pause";pb.setAttribute("aria-pressed",ui.paused?"true":"false");pb.disabled=isArchSel}
const aBtn=_findTreeId(tb,"g-live-action"),meta=_findTreeId(tb,"g-live-meta");
if(aBtn){
if(!live||!live.available||!selObj){aBtn.style.display="none"}
else{
const isArchOnly=Boolean(selObj.archive_only),isArch=Boolean(selObj.archived||isArchOnly),isRec=Boolean(selObj.recorded||selObj.captured||isArch),actName=(selObj.captured||isRec)?"update":"record";
aBtn.style.display="";aBtn.disabled=Boolean(ui.actionInFlight);
aBtn.textContent=ui.actionInFlight?"En cours...":((selObj.captured||isRec)?"Mettre à jour":"Enregistrer");
aBtn.setAttribute("data-metrics-action",actName);aBtn.setAttribute("data-cid",String(selObj.conversation_id||""));
aBtn.setAttribute("data-target",String(selObj.detail_slug||selObj.conversation_id||""));
if(selObj.label)aBtn.setAttribute("data-label",String(selObj.label));
if(selObj.detail_slug){aBtn.setAttribute("data-slug",String(selObj.detail_slug));aBtn.setAttribute("data-detail-slug",String(selObj.detail_slug))}
}
}
if(meta){
clearNode(meta);
if(!live||!live.available||!selObj){meta.style.display="none"}
else{
meta.style.display="";
const isArchOnly=Boolean(selObj.archive_only),isArch=Boolean(selObj.archived||isArchOnly),cid8=String(selObj.conversation_id||"").slice(0,8);
meta.appendChild(el("span","panel-title",String(selObj.label||selObj.swarm_title||selObj.goal_title||"Session active")));
meta.appendChild(renderWorkspaceKindBadge(selObj.workspace_kind));
if(selObj.project)meta.appendChild(_vb(String(selObj.project),"nav-history",{"data-project":String(selObj.project)}));
if(isArch){
meta.appendChild(makeBadge("Archive RO","info"));
if(isArchOnly)meta.appendChild(makeBadge("Archive seule",""));
if(selObj.recorded)meta.appendChild(makeBadge("Enregistrée · #"+cid8,""));
}else{
meta.appendChild(makeBadge(selObj.captured?("Session unifiée · #"+cid8):(selObj.recorded?("Enregistrée · #"+cid8):"Non enregistrée"),(selObj.captured||selObj.recorded)?"ok":"warn"));
if(selObj.captured)meta.appendChild(makeBadge("Auto-clôture active","info"));
}
}
}
}
function _renderLiveToolbar(live,ui,h){
const p=el("section","panel session-bar",null,{id:"g-live-toolbar"}),row=_ph(),left=el("div","actions-row",null,{id:"g-live-tb-left"});
left.appendChild(el("span","live-dot",null,{id:"g-live-dot"}));
const sel=el("select","select",null,{id:"g-live-session","aria-label":"Session active"});
if(typeof h.onSelectSession==="function")sel.addEventListener("change",()=>h.onSelectSession(sel.value||""));
left.appendChild(sel);row.appendChild(left);
const right=el("div","live-controls"),sw=el("span","search-wrap"),qInp=el("input","input",null,{id:"g-live-q",type:"search",placeholder:"Filtrer agent, modèle…",value:ui.searchQuery||"","data-global-search":"1","aria-label":"Filtrer les agents"});
sw.appendChild(qInp);sw.appendChild(el("span","kbd-hint","/"));right.appendChild(sw);
right.appendChild(el("span","badge ok","",{id:"g-live-fresh","data-freshness":"1"}));
const pBtn=_vb("Pause","toggle-live-pause",{id:"g-live-pause","aria-pressed":"false"});
if(typeof h.onTogglePause==="function")pBtn.addEventListener("click",()=>h.onTogglePause());
right.appendChild(pBtn);
const aBtn=_vb("Enregistrer","live-metrics-action",{id:"g-live-action"},"btn-primary");
if(typeof h.onCaptureAction==="function")aBtn.addEventListener("click",()=>h.onCaptureAction(aBtn.getAttribute("data-metrics-action")||"record",aBtn.getAttribute("data-cid")||""));
right.appendChild(aBtn);row.appendChild(right);p.appendChild(row);
p.appendChild(el("div","session-meta",null,{id:"g-live-meta"}));
_syncLiveToolbar(p,live,ui,h);return p;
}
function _renderLiveWorkflowBlock(wf){
if(!wf||!wf.available)return null;const stLow=String(wf.stage||"idle").trim().toLowerCase()||"idle";
const isAct=wf.is_active!==undefined?Boolean(wf.is_active):(stLow!=="idle");
const gOn=String(wf.guard_status||"ON").toUpperCase();
const p=el("section",isAct?"panel":"panel wf-idle-bar"),head=_ph(),bg=_ar();
head.appendChild(_pt(isAct?"Progression du workflow":"Statut Workflow"));
bg.appendChild(makeBadge("Étape : "+String(wf.stage||"idle"),isAct?"info":""));
bg.appendChild(makeBadge(String(wf.preset_profile||"standard")+" · "+String(wf.mode||"evo"),""));
bg.appendChild(makeBadge("Garde : "+gOn,gOn==="ON"?"ok":"warn"));
head.appendChild(bg);p.appendChild(head);if(!isAct)return p;
const pd=(wf.progress_detail&&typeof wf.progress_detail==="object")?wf.progress_detail:null;
const prog=_parseWorkflowProgress(wf.progress,pd),bw=el("div","wf-bar"),bh=el("div","ctx-gauge-head");
bh.appendChild(el("span",null,"Avancement : "+String(wf.progress||(pd&&pd.label)||"0/0")));bh.appendChild(el("span","mono",fmtPct(prog.pct)));bw.appendChild(bh);
const tr=el("div","wf-progress-track",null,{role:"progressbar","aria-valuenow":String(prog.done),"aria-valuemin":"0","aria-valuemax":String(prog.total)}),fl=el("div","wf-progress-fill");
fl.style.width=prog.pct+"%";tr.appendChild(fl);bw.appendChild(tr);p.appendChild(bw);
const rawW=(wf.waves!=null?wf.waves:(pd&&pd.waves))||[],rawT=(wf.tasks!=null?wf.tasks:(pd&&pd.tasks))||[];
const waves=Array.isArray(rawW)?rawW:(rawW&&typeof rawW==="object"?Object.values(rawW):[]);
const tasks=Array.isArray(rawT)?rawT:(rawT&&typeof rawT==="object"?Object.values(rawT):[]);
if(waves.length||tasks.length){
const wp=el("div","pill-list"),doneRe=/^(done|completed|complete|passed|ok|closed|finished)$/i;
waves.slice(0,6).forEach((w,i)=>{
if(!w||typeof w!=="object"){wp.appendChild(makeBadge("Vague "+(i+1)+" : "+String(w||""),""));return}
const nm=String(w.name||w.id||w.wave||("V"+(i+1))),st=String(w.status||"").toLowerCase(),ratio=(typeof w.done==="number"&&typeof w.total==="number")?(" "+w.done+"/"+w.total):"";
wp.appendChild(makeBadge(nm+ratio+(st&&!ratio?" : "+st:""),(w.done===true||doneRe.test(st))?"ok":((st==="running"||st==="active"||st==="in_progress")?"info":((st==="error"||st==="failed")?"error":""))));
});
if(tasks.length){const td=tasks.filter((t)=>t===true||(typeof t==="string"&&doneRe.test(t.trim()))||(t&&typeof t==="object"&&(t.done===true||doneRe.test(String(t.status||"").trim())))).length;wp.appendChild(makeBadge(td+"/"+tasks.length+" tâche(s)",td===tasks.length?"ok":"info"))}
p.appendChild(wp);
}
const nodes=wf.nodes||{},keys=Object.keys(nodes);
if(keys.length){
const pills=el("div","pill-list");
keys.forEach((r)=>{const st=String(nodes[r]||"idle").toLowerCase();pills.appendChild(makeBadge(r+" : "+(nodes[r]||"idle"),(st==="running"||st==="active")?"ok":((st==="error"||st==="failed")?"error":(st==="done"?"info":""))))});
p.appendChild(pills);
}
if(wf.suggested_profile&&wf.suggested_profile!==wf.preset_profile)p.appendChild(el("div","notice info","Profil suggéré : "+wf.suggested_profile));
return p;
}
const _filterLiveEvents=(list,kind)=>{
const k=String(kind||"").toLowerCase();if(!k||k==="all")return list;
return list.filter((e)=>e&&(k==="tool"?(e.kind!=="board"&&e.kind!=="error"):String(e.kind||"")===k));
};
function _renderEventFilterBar(curKind,h){
const cur=String(curKind||"").toLowerCase(),bar=el("div","event-filters",null,{role:"group","aria-label":"Filtrer les événements"});
[["","Tous"],["tool","Outils"],["board","Board"],["error","Erreurs"]].forEach(([k,lbl])=>{
const act=(k===cur)||(k===""&&cur==="all"),btn=_vb(lbl,"filter-live-events",{"data-ev-kind":k,"aria-pressed":act?"true":"false"},act?"active":"");
if(typeof h.onFilterEvents==="function")btn.addEventListener("click",()=>h.onFilterEvents(k));
bar.appendChild(btn);
});
return bar;
}
function _renderEventFeed(events,emptyMsg){
const list=Array.isArray(events)?events:[];if(!list.length)return _emp(emptyMsg||"Aucun événement récent.");
const w=el("div","inspector-events");
list.forEach((ev)=>{
const r=el("div","event-row"),k=String(ev.kind||"tool");
r.appendChild(el("span","mono",fmtTimeHms(ev.ts)));
r.appendChild(makeBadge(k==="board"?"Board":(k==="error"?"Erreur":"Outil"),k==="board"?"atelier":(k==="error"?"error":"info")));
r.appendChild(el("span","pill",String(ev.agent_id||"agent")));r.appendChild(el("strong",null,String(ev.name||"")));
if(ev.detail)r.appendChild(el("span","preview-text",String(ev.detail)));w.appendChild(r);
});
return w;
}
function _renderLiveInspector(agents,ag,allEvents,idMap,h,ui,opts){
const inSlide=Boolean((opts&&opts.inSlideOver)||(ui&&ui.inSlideOver)),pane=el("aside",inSlide?"inspector-flat":"inspector-pane",null,{id:"g-live-inspector"}),evList=Array.isArray(allEvents)?allEvents:[],evKind=(ui&&ui.eventFilter)||"";
if(!ag){
const shown=_filterLiveEvents(evList,evKind),head=_ph();
head.appendChild(_pt("Activité récente ("+shown.length+(shown.length!==evList.length?" / "+evList.length:"")+")"));
head.appendChild(makeBadge(evList.length+" év.","info"));pane.appendChild(head);
pane.appendChild(_renderEventFilterBar(evKind,h));
pane.appendChild(_renderEventFeed(shown,"Aucun appel d'outil ni message de board récent."));return pane;
}
const head=_ph(),tw=_ar();
tw.appendChild(_pt(String(ag.role||ag.id||"Agent")));tw.appendChild(renderStatusBadge(ag.status||"done"));
const srcB=renderSourceBadge(ag.source||(Number(ag.depth)===0?"root":""));if(srcB)tw.appendChild(srcB);
tw.appendChild(renderWorkspaceKindBadge(ag.workspace_kind));head.appendChild(tw);
const gBtn=_vb("Flux global","live-clear-agent");
if(typeof h.onClearAgent==="function")gBtn.addEventListener("click",()=>h.onClearAgent());
head.appendChild(gBtn);pane.appendChild(head);
const fil=renderFiliationLabel(ag,idMap);if(fil)pane.appendChild(fil);
if(ag.task_title)pane.appendChild(el("div","agent-task",String(ag.task_title)));
if(ag.last_tool)pane.appendChild(el("div","mono","Dernier outil : "+String(ag.last_tool)));
pane.appendChild(renderContextGauge(ag.context_tokens||0,ag.max_context_tokens||0,{label:"Contexte"}));
const err=Number(_pick(ag.error_count,ag.error_steps))||0;
pane.appendChild(_kvList([["Modèle",resolveAgentModel(ag)||"inconnu"],["Phase",String(ag.phase||"—")],["Dépôt",String(ag.workspace||"workspace")],["LLM / Outils",fmtInt(ag.llm_calls||0)+" / "+fmtInt(resolveAgentToolCalls(ag))],["Tokens utiles",fmtTokens(ag.useful_tokens||0)+" · Cache "+fmtPct(ag.cache_hit_pct||0)],["Durée / Erreurs",fmtDurPair(_agDur(ag),ag.lifespan_s)+" · "+fmtInt(err)+" erreur(s)"]]));
const agIds=new Set([ag.id,ag.conversation_id].filter(Boolean).map(String)),filtered=evList.filter((ev)=>ev&&agIds.has(String(ev.agent_id||""))),shown=_filterLiveEvents(filtered,evKind),evHead=_ph();
evHead.appendChild(_pt("Événements de l'agent ("+shown.length+(shown.length!==filtered.length?" / "+filtered.length:"")+")"));
const evErr=filtered.filter((e)=>e.kind==="error").length;if(evErr>0)evHead.appendChild(makeBadge(evErr+" erreur(s)","error"));
evHead.appendChild(_renderEventFilterBar(evKind,h));
pane.appendChild(evHead);pane.appendChild(_renderEventFeed(shown,"Aucun événement récent pour cet agent."));return pane;
}
function _renderDiaulosPanel(d){
if(!d||typeof d!=="object")return null;
const tot=Number(d.peer_turns_total||0),avail=Boolean(d.available);
if(!avail&&tot<=0)return null;
const p=el("section","panel wf-idle-bar",null,{id:"g-live-diaulos"}),hd=_ph(),lt=_ar(),rt=_ar();
lt.appendChild(_pt("Pairs Diaulos"));
const peers=Array.isArray(d.peers)?d.peers:[],pendL=Array.isArray(d.pending_peers)?d.pending_peers:[];
const pendSet=new Set(pendL.map(String));
if(d.pending_reply)lt.appendChild(makeBadge("Réponse attendue"+(pendL.length?" ("+pendL.length+")":""),"warn"));
hd.appendChild(lt);
rt.appendChild(el("span","mono num","Humain : "+fmtInt(d.user_turns||0)+" · Pairs : "+fmtInt(tot)+" ("+fmtInt(d.peer_turns_in||0)+" in / "+fmtInt(d.peer_turns_out||0)+" out)"));
hd.appendChild(rt);p.appendChild(hd);
if(peers.length){
const list=el("div","pill-list");
peers.slice(0,12).forEach((pr)=>{
if(!pr||!pr.address)return;
const addr=String(pr.address),inC=Number(pr.in_count||0),outC=Number(pr.out_count||0),pCnt=Number(pr.pending_count||0);
const isP=Boolean(pr.pending_reply)||pendSet.has(addr)||pCnt>0,cls="badge"+(isP?" warn":(pr.live?" ok":""));
const txt=addr+(pr.kind==="remote"?" [distant]":"")+" · "+inC+" in / "+outC+" out"+(pCnt>0?" · "+pCnt+" en att.":"");
list.appendChild(el("span",cls,txt,{title:(pr.workspace?pr.workspace+" · ":"")+(pr.live?"actif":"hors ligne")}));
});
p.appendChild(list);
}else if(avail)p.appendChild(el("div","kpi-sub","Aucun pair actif détecté."));
return p;
}
function renderLiveView(container,liveArg,uiArg,handlersArg){
const live=liveArg!==undefined?liveArg:(typeof state!=="undefined"?state.live:null),rawUi=uiArg||(typeof state!=="undefined"?(state.liveUi||{}):{}),h=handlersArg||{};
const phaseFilter=rawUi.phaseFilter!=null?rawUi.phaseFilter:(typeof state!=="undefined"?(state.livePhaseFilter||""):"");
const searchQuery=rawUi.searchQuery!=null?rawUi.searchQuery:(typeof state!=="undefined"?(state.liveSearchQ||""):"");
const ui=Object.assign({},rawUi,{phaseFilter,searchQuery});
const kids=container&&container.children?Array.from(container.children):[];
const tbFound=kids.find((c)=>c&&c.id==="g-live-toolbar")||null,bodyFound=kids.find((c)=>c&&c.id==="g-live-body")||null;
let tb=tbFound,body=bodyFound;
if(tb&&body){_syncLiveToolbar(tb,live,ui,h);clearNode(body)}
else{tb=_renderLiveToolbar(live,ui,h);body=el("div",null,null,{id:"g-live-body"});Object.assign(body.style,{display:"flex",flexDirection:"column",gap:"9px"});container.appendChild(tb);container.appendChild(body)}
if(!live){body.appendChild(_emp("Chargement de la session en direct..."));return}
const wfBlock=_renderLiveWorkflowBlock(live.workflow),diaBlock=_renderDiaulosPanel(live.diaulos);
if(!live.available||!live.selected_session){
if(wfBlock)body.appendChild(wfBlock);
if(diaBlock)body.appendChild(diaBlock);
(live.warnings||[]).forEach((w)=>body.appendChild(_nw(String(w))));
const ep=_sec();ep.appendChild(_emp("Aucune session active détectée dans le dossier brain/."));
const er=_ph();er.appendChild(el("div","kpi-sub","Les sessions archivées sont consultables dans l'onglet Historique."));
const hBtn=_vb("Ouvrir l'Historique","open-history",{},"btn-primary");
if(typeof h.onOpenHistory==="function")hBtn.addEventListener("click",()=>h.onOpenHistory());
er.appendChild(hBtn);ep.appendChild(er);body.appendChild(ep);return;
}
const sel=live.selected_session,sum=live.summary||{},agents=Array.isArray(live.agents)?live.agents:[];
const isArchOnly=Boolean(sel.archive_only),isArch=Boolean(sel.archived||isArchOnly);
const _mkBan=(txt,bTxt,act)=>{const b=el("div","archive-banner");b.appendChild(el("span",null,txt));if(bTxt)b.appendChild(_vb(bTxt,act));body.appendChild(b)};
if(isArchOnly)_mkBan("Archive seule — transcript purgé"+(sel.summary_only?" (synthèse métriques uniquement).":" (repli lecture seule depuis l'historique)."));
else if(isArch)_mkBan("Session archivée — polling en pause.");
const hidSub=Number(sel.hidden_subagents_count||0);
if(hidSub>0)_mkBan("+"+hidSub+" sous-agent"+(hidSub>1?"s":"")+" hors fenêtre","Tout afficher","toggle-live-full");
else if(sel.full_conversation&&Number(sel.start_step||0)>0)_mkBan("Vue complète","Fenêtre courante","toggle-live-full");
const uT=Number(sum.useful_tokens||0),cT=Number(sum.cache_read_tokens||0),totT=uT+cT,agC=Math.max(0,Number(sum.total_agents||agents.length)||0);
const maxCtx=Number(sum.max_context_tokens)||0,errCnt=Number(sum.error_count)||0,errAg=sum.error_agents!=null?Number(sum.error_agents):agents.filter((a)=>a&&a.status==="error").length,dAct=_pick(sum.active_s,sum.duration_s,sum.wall_clock_s),dWall=_wallStr(dAct,sum.wall_clock_s);
const kpiStrip=el("div","kpi-strip");
[["Tokens",fmtTokens(totT),"Utiles : "+fmtTokens(uT)+(agC?" · "+fmtTokens(Math.round(totT/agC))+"/ag.":""),""],
["Cache & Contexte",fmtPct(sum.cache_hit_pct||0),"Pic "+fmtTokens(maxCtx)+" · "+fmtTokens(cT)+" lus",maxCtx>CTX_CRIT_TOKENS?"error":(maxCtx>CTX_WARN_TOKENS?"warn":"")],
["Agents",fmtInt(sum.active_agents||0)+" / "+fmtInt(agC),(sum.waiting_agents||0)+" att. · "+(errAg>0?errAg+" err":(sum.done_agents||0)+" term."),(errAg>0||errCnt>0)?"error":""],
["Durée",fmtDuration(dAct),fmtInt(sum.llm_calls||0)+" LLM · "+fmtInt(sum.tool_calls||0)+" out."+(dWall?" · mural "+dWall:""),""]].forEach(([l,v,s,t])=>kpiStrip.appendChild(renderMetricKpiCard(l,v,s,t)));
body.appendChild(kpiStrip);
if(diaBlock)body.appendChild(diaBlock);
const lastCtx=Number(_pick(live.last_context_tokens,sel.last_context_tokens,sum.last_context_tokens))||0;
if(live.compact_recommended||sel.compact_recommended||sum.compact_recommended||lastCtx>=250000){
body.appendChild(el("div","notice warn compact-tip","Compaction recommandée (> 250k)"+(lastCtx>0?" ("+fmtTokens(lastCtx)+")":"")+" — utilisez /compact ou /caveman."));
}
const isCont=String(live.session_mode||sel.session_mode||sum.session_mode||"cycle").toLowerCase()==="continuous";
const phArgs=[live.phases||sel.phases,live.current_phase||sel.current_phase||"",phaseFilter],phFn=isCont?_renderContActivities:_renderPhaseStepper;
if(wfBlock){phFn(...phArgs,wfBlock);body.appendChild(wfBlock)}
else body.appendChild(phFn(...phArgs));
const treeObj=buildAgentHierarchy(agents,{sessionStartedAt:sel.session_started_at||live.session_started_at||"",sessionLastTs:sel.session_last_ts||live.session_last_ts||""});
const fltInfo=filterAgentHierarchy(treeObj,phaseFilter,searchQuery),parentIds=treeObj.nodes.filter((n)=>n.children.length).map((n)=>n.key),anyCol=Object.values(ui.collapsedAgents||{}).some(Boolean);
let selAgent=null,selKey="";
if(ui.selectedAgentId!=="__all__"&&agents.length){
const tid=String(ui.selectedAgentId||"");selAgent=agents.find((a)=>a&&(String(a.id||"")===tid||String(a.conversation_id||"")===tid))||agents[0];
if(selAgent)selKey=String(selAgent.id||selAgent.conversation_id||"");
}
const tp=_sec(),tHead=_ph(),tActs=_ar();
tHead.appendChild(_pt("Hiérarchie des agents & Modèles"));
if(parentIds.length)tActs.appendChild(_vb(anyCol?"Tout déplier":"Tout replier","toggle-live-all",{"data-ids":parentIds.join(",")}));
if(ui.compact)tActs.appendChild(_vb("Flux ("+(live.recent_events||[]).length+")","open-live-inspector"));
tActs.appendChild(el("span","mono",(fltInfo.hasFilter?fltInfo.directMatch.size+" / ":"")+agents.length+" agent(s)"));tHead.appendChild(tActs);tp.appendChild(tHead);
if(!agents.length)tp.appendChild(_emp("Aucun agent actif ou historique détecté pour cette session."));
else tp.appendChild(renderAgentTree(agents,{tree:treeObj,filter:fltInfo,selectedId:selKey,collapsedIds:ui.collapsedAgents||{},phaseFilter,searchQuery,sessionStartedAt:sel.session_started_at||live.session_started_at||"",sessionLastTs:sel.session_last_ts||live.session_last_ts||"",onSelect:h.onSelectAgent,onToggle:h.onToggleTree}));
if(ui.compact)body.appendChild(tp);
else{
const layout=el("div","split-tree master-detail");
layout.appendChild(tp);layout.appendChild(_renderLiveInspector(agents,selAgent,live.recent_events||[],treeObj.idMap,h,ui));
body.appendChild(layout);
}
const fold=el("details","fold-panel",null,{id:"g-live-breakdown"});if(ui.breakdownOpen)fold.open=true;
const fSum=el("summary","fold-summary");fSum.appendChild(el("span",null,"Répartition technique & dépôts"));fSum.appendChild(el("span","mono","Atelier vs Code"));fold.appendChild(fSum);
const fBody=el("div","fold-body");
fBody.appendChild(renderStackedBars([{label:"Tokens utiles",value:uT,color:"var(--g-c1)"},{label:"Cache lu",value:cT,color:"var(--g-c3)"},{label:"Raisonnement (est.)",value:sum.thinking_est_tokens||0,color:"var(--g-c2)"}],{title:"Volume tokens session"}));
fBody.appendChild(renderWorkspaceBreakdown(_aggregateLiveWorkspaces(agents)));fold.appendChild(fBody);body.appendChild(fold);
}
"""