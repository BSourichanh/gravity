"""Pure DOM and SVG view renderers for Gravity MCP App (100% stdlib, zero innerHTML)."""

from __future__ import annotations

VIEWS_JS = r"""
const SVG_NS=["http","://www.w3.org/2000/svg"].join("");
function el(tag,cls,text,attrs){
const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined&&text!==null)n.textContent=String(text);
if(attrs&&typeof attrs==="object")for(const[k,v]of Object.entries(attrs))if(v!==undefined&&v!==null)n.setAttribute(k,String(v));
return n;
}
function svgEl(tag,attrs,text){
const n=document.createElementNS(SVG_NS,tag);
if(attrs&&typeof attrs==="object")for(const[k,v]of Object.entries(attrs))if(v!==undefined&&v!==null)n.setAttribute(k,String(v));
if(text!==undefined&&text!==null)n.textContent=String(text);return n;
}
function clearNode(n){while(n.firstChild)n.removeChild(n.firstChild)}
const fmtInt=(n)=>Math.round(Number(n)||0).toLocaleString("fr-FR");
const fmtUsd=(n)=>"$"+(Number(n)||0).toFixed(4);
function fmtBytes(n){if(n===null||n===undefined)return"—";const b=Number(n)||0;return b>=1048576?(b/1048576).toFixed(1)+" Mo":(b>=1024?(b/1024).toFixed(1)+" Ko":b+" o")}
function fmtDate(r){const s=String(r||"");return s?s.slice(0,16).replace("T"," "):"—"}
const makeBadge=(l,t)=>el("span","badge"+(t?" "+t:""),l);
const _vb=(l,a,at,c)=>el("button","btn btn-sm"+(c?" "+c:""),l,Object.assign({type:"button","data-action":a},at||{}));
const _vf=(u,l)=>_vb(l||"Ouvrir .md","open-file",{"data-uri":u});
const _nw=(t)=>el("div","notice warn",t);
const _emp=(t)=>el("div","empty",t);
const _sec=()=>el("section","panel"),_ph=()=>el("div","panel-head"),_ar=()=>el("div","actions-row"),_td=(c,t)=>el("td",c,t),_nm=(t)=>_td("num mono",t),_pil=(t)=>el("span","pill",t),_pt=(t)=>el("div","panel-title",t);
const _docTbl=(h2,xs,fn)=>_makeTable(["Titre","Cible",h2,"Date","Taille","Fichier"],xs.map((x)=>{const[t,c,b,bt,dt,sz,u]=fn(x),tr=el("tr");tr.appendChild(_td(null,t));tr.appendChild(_td("mono",c));const bc=_td();bc.appendChild(makeBadge(b,bt));tr.appendChild(bc);tr.appendChild(_td("mono",dt));tr.appendChild(_nm(fmtBytes(sz)));const fc=_td();if(u)fc.appendChild(_vf(u));tr.appendChild(fc);return tr}),[4]);
function _mkProg(tCls,fCls,val,max,lbl){
const pct=max>0?Math.min(100,Math.round((Number(val||0)/Number(max))*100)):0;
const tr=el("div",tCls,null,{role:"progressbar","aria-valuenow":String(Number(val||0)),"aria-valuemin":"0","aria-valuemax":String(Number(max||0)),"aria-label":lbl});
const fl=el("div",fCls);fl.style.width=pct+"%";tr.appendChild(fl);return tr;
}
function makeKpiCard(l,v,s,t){const c=el("div","kpi-card"+(t?" "+t:""));c.appendChild(el("div","kpi-lbl",l));c.appendChild(el("div","kpi-val num",v));if(s)c.appendChild(el("div","kpi-sub mono",s));return c}
function tabForModule(m){const ts=(state.overview&&state.overview.tabs)||[];return m==="core"?(ts.find((t)=>t.id==="overview")||null):(ts.find((t)=>t.module_id===m||t.id===m)||null)}
function _makeTable(headers,rows,numCols){
const w=el("div","table-wrap"),tbl=el("table"),th=el("thead"),htr=el("tr"),ns=new Set(numCols||[]);
headers.forEach((l,i)=>htr.appendChild(el("th",ns.has(i)?"num":null,l)));th.appendChild(htr);tbl.appendChild(th);
const tb=el("tbody");rows.forEach((r)=>tb.appendChild(r));tbl.appendChild(tb);w.appendChild(tbl);return w;
}
function _statusTone(r){
const c=String(r||"").trim().toLowerCase();
if(c==="done"||c==="completed"||c==="ready"||c==="validated"||c==="ok"||c==="pass")return"ok";
if(c==="in_progress"||c==="running"||c==="active")return"info";
if(c==="blocked"||c==="error"||c==="failed"||c==="fail")return"error";
if(c==="draft"||c==="pending"||c==="backlog"||c==="warn")return"warn";return"";
}
function renderOverviewView(container){
const ov=state.overview;if(!ov){container.appendChild(_emp("Chargement de la vue Système..."));return}
const doc=ov.doctor||{},st=String(doc.status||"unknown"),stT=st==="ok"?"ok":(st==="error"?"error":"warn");
const sp=_sec(),hd=_ph();
hd.appendChild(_pt("Système — Diagnostic Core & Environnement"));hd.appendChild(makeBadge("doctor: "+st.toUpperCase(),stT));sp.appendChild(hd);
const kp=el("div","kpi-strip");
[["Modules",String(doc.module_count||0),(doc.valid_count||0)+" valide(s)"],["Registre",doc.initialized?"Initialisé":"Découverte RO",ov.registry_source||"—"],["Anomalies",String((doc.invalid_count||0)+(doc.duplicate_ids||[]).length),"invalides / doublons"],["Dossiers legacy",String(doc.legacy_count||0),"lecture seule"]].forEach(([l,v,s])=>kp.appendChild(makeKpiCard(l,v,s)));sp.appendChild(kp);
const kv=el("div","kv-grid");[["$GRAVITY_HOME",ov.gravity_home||"—"],["Registre",ov.registry_path||"—"]].forEach(([k,v])=>{kv.appendChild(el("div","kv-k",k));kv.appendChild(el("div","mono",v))});
sp.appendChild(kv);Array.from(new Set([].concat(ov.warnings||[],doc.warnings||[]).filter(Boolean))).forEach((w)=>sp.appendChild(_nw(w)));container.appendChild(sp);
const mp=_sec(),mh=_ph(),mods=ov.modules||[];
mh.appendChild(_pt("Modules Gravity découverts"));mh.appendChild(el("span","mono",mods.length+" module(s)"));mp.appendChild(mh);
if(!mods.length)mp.appendChild(_emp("Aucun module Gravity détecté."));
else{
const gr=el("div","grid-cards");
mods.forEach((m)=>{
const mid=String(m.id||""),tt=tabForModule(mid),cd=el("button","mod-card",null,tt?{type:"button","data-action":"select-tab","data-tab":tt.id}:{type:"button"}),tp=el("div","mod-top");
if(!tt&&mid)cd.addEventListener("click",()=>{
if(typeof loadModuleInfo==="function"&&!state.moduleCache[mid]&&!state.moduleLoading[mid]){const pr=loadModuleInfo(mid,false);if(pr&&typeof pr.then==="function")pr.then(()=>{if(state.slideOver&&typeof renderSlideOver==="function")renderSlideOver()})}
state.slideOver={title:"Module : "+(m.display_name||m.plugin_name||mid),render:(p)=>renderModuleView(p,{module_id:mid,display_name:m.display_name||m.plugin_name||mid})};
if(typeof renderSlideOver==="function")renderSlideOver();
});
tp.appendChild(el("span","mod-name",m.display_name||m.plugin_name||mid));tp.appendChild(makeBadge(m.valid?"OK":"INVALID",m.valid?"ok":"error"));cd.appendChild(tp);
const mt=el("div","pill-list");mt.appendChild(_pil("id="+mid));if(m.version)mt.appendChild(_pil("v"+m.version));
mt.appendChild(_pil("ui:"+((m.ui&&m.ui.mode)?m.ui.mode:"none")));mt.appendChild(_pil(m.home_exists?"home:ok":"home:absent"));cd.appendChild(mt);
if(m.resolved_home)cd.appendChild(el("div","mono",m.resolved_home));if(Array.isArray(m.commands)&&m.commands.length)cd.appendChild(el("div","mono",m.commands.join(" · ")));
if(!m.valid&&Array.isArray(m.errors)&&m.errors.length)m.errors.slice(0,3).forEach((er)=>cd.appendChild(_nw(String(er))));
gr.appendChild(cd);
});mp.appendChild(gr);
}
container.appendChild(mp);
const leg=ov.legacy_homes||[];
if(leg.length){
const lp=_sec(),lh=_ph();
lh.appendChild(el("div","panel-title","Anciens dossiers legacy (lecture seule stricte)"));lh.appendChild(makeBadge(leg.length+" détecté(s)","warn"));lp.appendChild(lh);
lp.appendChild(el("div","notice","Aucune modification automatique. Utilisez /gravity doctor (--migration-plan)."));
lp.appendChild(_makeTable(["Nom","Module cible","Chemin"],leg.map((l)=>{const tr=el("tr");tr.appendChild(_td(null,l.name||"—"));tr.appendChild(_td("mono",l.target_module||"—"));tr.appendChild(_td("mono",l.path||"—"));return tr})));
container.appendChild(lp);
}
}
function renderMetricsView(c){if(typeof renderMetricsUnifiedView==="function")renderMetricsUnifiedView(c);else c.appendChild(_emp("Vue Historique indisponible."))}
function renderModuleView(container,tab){
const mid=(tab&&tab.module_id)||state.activeTab,p=_sec(),h=_ph(),info=state.moduleCache[mid];
h.appendChild(_pt("Module OCP : "+((tab&&tab.display_name)||mid)));
if(info&&info.found)h.appendChild(makeBadge(info.valid?"Contrat valide":"Contrat invalide",info.valid?"ok":"error"));p.appendChild(h);
if(state.moduleLoading[mid]){p.appendChild(_emp("Chargement du contrat module..."));container.appendChild(p);return}
if(!info){p.appendChild(_emp("Sélectionnez ou rafraîchissez cet onglet pour inspecter le module."));container.appendChild(p);return}
if(!info.found){p.appendChild(_nw(info.error||"Module introuvable."));container.appendChild(p);return}
const st=info.storage||{},ui=info.ui||{},uiTxt=ui.mode?(String(ui.mode)+(ui.target?" ("+ui.target+")":"")+(ui.entry?" · "+ui.entry:"")):(Object.entries(ui).map(([k,v])=>k+": "+v).join(", ")||"aucune"),kv=el("div","kv-grid");
[["Plugin",(info.plugin_name||"—")+" v"+(info.version||"?")],["Rôle",info.role||"—"],["Commandes",(info.commands||[]).join(", ")||"—"],["Capacités",(info.capabilities||[]).join(", ")||"—"],["UI",uiTxt],["Stockage subdir",(st.subdir||"—")+(st.env_override?" ("+st.env_override+")":"")],["Chemin résolu",(st.resolved_home||"—")+(st.exists?" [présent]":" [absent]")]].forEach(([k,v])=>{kv.appendChild(el("div","kv-k",k));kv.appendChild(el("div","mono",v))});
p.appendChild(kv);(info.errors||[]).forEach((e)=>p.appendChild(_nw(e)));p.appendChild(_pt("Entrées superficielles (top_entries)"));
const ents=info.top_entries||[];
if(!ents.length)p.appendChild(_emp("Aucune entrée dans le répertoire du module."));
else{
if(info.top_entries_truncated)p.appendChild(el("div","notice","Liste bornée aux 25 premières entrées."));
p.appendChild(_makeTable(["Nom","Type","Taille"],ents.map((e)=>{const tr=el("tr");tr.appendChild(_td("mono",e.name||"—"));tr.appendChild(_td(null,e.kind||"—"));tr.appendChild(_nm(fmtBytes(e.size_bytes)));return tr}),[2]));
}
container.appendChild(p);
}
function _renderProjectCards(sp,projects){
if(!projects.length){sp.appendChild(_emp("Aucun projet suivi dans projects.json."));return}
const gr=el("div","proj-grid");
projects.forEach((p)=>{
const cd=el("article","agent-card"),hd=el("div","agent-head"),tw=el("div",null);
tw.appendChild(el("div","agent-role",p.name||p.id||"Projet"));tw.appendChild(el("div","mono",(p.id||"—")+(p.path?" · "+p.path:"")));hd.appendChild(tw);
const br=_ar();if(p.role)br.appendChild(makeBadge(p.role,"info"));if(p.card_bytes)br.appendChild(makeBadge(fmtBytes(p.card_bytes),p.over_budget?"warn":"ok"));
hd.appendChild(br);cd.appendChild(hd);
const pl=el("div","pill-list");pl.appendChild(_pil("main: "+(p.main_branch||"main")));pl.appendChild(_pil("dev: "+(p.default_dev_branch||p.dev_branch||"dev")));
if(p.release_main)pl.appendChild(_pil("rel: "+p.release_main));if(p.installed_version)pl.appendChild(_pil("inst: "+p.installed_version));
if(p.dev_status)pl.appendChild(makeBadge("dev: "+p.dev_status,/ahead|wip/i.test(p.dev_status)?"info":""));
if(p.wip_status){const cw=/^(aucun|clean|propre|0|none|-|—)$/i.test(String(p.wip_status).trim());pl.appendChild(makeBadge("WIP: "+p.wip_status,cw?"ok":"warn"))}
cd.appendChild(pl);
const st=el("div","agent-stats");st.appendChild(el("span","num",fmtInt(p.specs_count||0)+" spec(s)"));st.appendChild(el("span","num",fmtInt(p.tasks_count||0)+" task(s)"));st.appendChild(el("span","num",fmtInt(p.audits_count||0)+" audit(s)"));cd.appendChild(st);
const ac=_ar();
if(p.card_uri)ac.appendChild(_vf(p.card_uri,"Ouvrir fiche"));
if(p.id)ac.appendChild(_vb("Voir sessions","nav-history",{"data-project":String(p.id)},"btn-primary"));
cd.appendChild(ac);gr.appendChild(cd);
});sp.appendChild(gr);
}
function _renderWavesAndTasks(sp,tasks,wsSum){
if(!tasks.length){sp.appendChild(_emp("Aucune task active dans tasks/."));return}
const gs=new Map();tasks.forEach((t)=>{const k=(typeof t.wave==="number"&&isFinite(t.wave))?t.wave:null;if(!gs.has(k))gs.set(k,[]);gs.get(k).push(t)});
const ks=Array.from(gs.keys()).sort((a,b)=>a===null?1:(b===null?-1:a-b)),wb=new Map(),doneRe=/^(done|completed|complete|archived|merged|ok)$/i;
((wsSum&&wsSum.waves)||[]).forEach((w)=>wb.set(w.wave==null?null:w.wave,w));
ks.forEach((wk)=>{
const wt=gs.get(wk)||[],wm=wb.get(wk)||{},bx=el("div","wave-group"),wh=_ph(),bg=_ar();
const doneC=wt.filter((t)=>doneRe.test(String(t.status_code||t.status||"").trim())).length;
wh.appendChild(_pt(wk===null?"Tasks hors vague":("Vague "+wk)));bg.appendChild(makeBadge(doneC+"/"+wt.length+" done",doneC===wt.length?"ok":"info"));
Object.entries(wm.status_counts||{}).forEach(([s,c])=>bg.appendChild(makeBadge(s+": "+c,_statusTone(s))));wh.appendChild(bg);bx.appendChild(wh);
bx.appendChild(_mkProg("wf-progress-track","wf-progress-fill",doneC,wt.length,"Avancement vague"));
const gr=el("div","proj-grid");
wt.forEach((t)=>{
const cd=el("article","agent-card"),ch=el("div","agent-head");
ch.appendChild(el("div","agent-role",t.title||t.filename||"—"));ch.appendChild(makeBadge(t.status||t.status_code||"unknown",_statusTone(t.status_code||t.status)));cd.appendChild(ch);
const pl=el("div","pill-list");if(t.target_project)pl.appendChild(makeBadge(t.target_project,"code"));
if(t.workflow_profile)pl.appendChild(_pil("profil: "+t.workflow_profile));if(t.expected_branch)pl.appendChild(_pil("branche: "+t.expected_branch));
if(t.date)pl.appendChild(_pil(t.date));if(Array.isArray(t.dependencies)&&t.dependencies.length)pl.appendChild(_pil("déps: "+t.dependencies.join(", ")));
if(t.spec_source)pl.appendChild(_pil("spec: "+t.spec_source));cd.appendChild(pl);
if(t.uri){const ac=_ar();ac.appendChild(_vf(t.uri));cd.appendChild(ac)}
gr.appendChild(cd);
});bx.appendChild(gr);sp.appendChild(bx);
});
}
function renderArchitectView(container){
const arch=state.architect,bar=_sec(),hd=_ph(),ct=_ar(),ats=(arch&&Array.isArray(arch.ateliers))?arch.ateliers:[];
hd.appendChild(_pt("Projets & Atelier Architect (lecture seule)"));
if(ats.length){
const as=el("select","select",null,{id:"g-arch-ws","aria-label":"Atelier Architect"}),ar=(arch.available?arch.atelier_root:state.selectedAtelier)||arch.atelier_root||state.selectedAtelier||"";let picked=false;
ats.forEach((a)=>{const v=String(a.workspace_path||"");if(!v)return;const o=el("option",null,a.workspace_name?(a.workspace_name+" — "+v):v,{value:v});if(!picked&&v===ar){o.selected=true;picked=true}as.appendChild(o)});
if(!arch.available&&state.selectedAtelier&&!ats.some((a)=>String(a.workspace_path||"")===state.selectedAtelier)){const io=el("option",null,state.selectedAtelier+" (invalide)",{value:state.selectedAtelier});if(!picked)io.selected=true;as.appendChild(io)}
ct.appendChild(as);
}
if(arch&&arch.discovery_source)ct.appendChild(makeBadge("source: "+arch.discovery_source,"info"));
if(arch&&arch.ecosystem&&arch.ecosystem.uri)ct.appendChild(_vf(arch.ecosystem.uri,"Ouvrir ECOSYSTEM.md"));
if(arch&&arch.delta&&arch.delta.uri)ct.appendChild(_vf(arch.delta.uri,"Ouvrir delta.md"));
ct.appendChild(_vb("Historique","nav-history"));hd.appendChild(ct);bar.appendChild(hd);
if(arch&&arch.atelier_root)bar.appendChild(el("div","mono","Atelier : "+arch.atelier_root));container.appendChild(bar);
if(!arch){container.appendChild(_emp("Chargement de l'état Projets..."));return}
(arch.warnings||[]).forEach((w)=>container.appendChild(_nw(w)));
if(!arch.available){const em=_sec();em.appendChild(_emp("Aucun atelier Gravity Architect (ECOSYSTEM.md / projects.json) détecté."));em.appendChild(el("div","notice info","Enregistrez un atelier via /gravity-architect init ou /gravity-architect sync."));container.appendChild(em);return}
const eco=arch.ecosystem||{},dlt=arch.delta||{},projs=arch.projects||[],specs=arch.specs||[],tasks=arch.tasks||[],auds=arch.audits||[],ws=arch.waves_summary||{};
const alts=(eco.alerts||[]).concat(dlt.hygiene_alerts||[]),kp=_sec(),ks=el("div","kpi-strip");
const ecoC=makeKpiCard("ECOSYSTEM.md",eco.exists?fmtBytes(eco.size_bytes):"Absent",eco.budget_bytes?("budget "+fmtBytes(eco.budget_bytes)+(eco.over_budget?" [DÉPASSÉ]":"")):fmtDate(eco.updated_at),eco.over_budget?"warn":"");
if(eco.exists&&Number(eco.budget_bytes)>0){const ep=Math.round((Number(eco.size_bytes||0)/Number(eco.budget_bytes))*100);ecoC.appendChild(_mkProg("ctx-track","ctx-fill "+(eco.over_budget?"crit":(ep>=85?"warn":"ok")),eco.size_bytes,eco.budget_bytes,"Budget ECOSYSTEM.md"))}
ks.appendChild(ecoC);
[["delta.md",dlt.editorial_status||"Absent",dlt.date?fmtDate(dlt.date):"aucune synchro"],["Projets & Veilles",fmtInt(projs.length)+" projet(s)",fmtInt(arch.watches_count||0)+" veille(s)"],["Vagues & Tasks",fmtInt(ws.waves_count||0)+" vague(s)",fmtInt(tasks.length)+" task(s) · "+fmtInt(specs.length)+" spec(s)"],["Archivés",fmtInt((arch.archived_specs_count||0)+(arch.archived_tasks_count||0)),fmtInt(arch.archived_specs_count||0)+" specs · "+fmtInt(arch.archived_tasks_count||0)+" tasks"],["Audits Code",fmtInt(auds.length),"audits/code/ uniquement"]].forEach(([l,v,s])=>ks.appendChild(makeKpiCard(l,v,s)));
kp.appendChild(ks);
alts.slice(0,6).forEach((a)=>kp.appendChild(_nw(a)));container.appendChild(kp);
if(arch.truncated)container.appendChild(_nw("Réponse bornée sous le plafond de 450 Ko."));
const sub=state.architectSub==="artifacts"?"waves":(state.architectSub||"projects"),sp=_sec(),sh=_ph(),st=el("div","subtabs");
[["projects","Projets ("+projs.length+")"],["waves","Vagues & Tasks ("+tasks.length+")"],["specs","Spécifications ("+specs.length+")"],["audits","Audits Code ("+auds.length+")"]].forEach(([id,l])=>st.appendChild(_vb(l,"architect-sub",{"data-sub":id},sub===id?"active":"")));
sh.appendChild(st);
const aq=String(state.architectQ||"").trim().toLowerCase(),qi=el("input","input",null,{id:"g-arch-q",type:"search",placeholder:"Filtrer projet, task, spec...",value:state.architectQ||"","aria-label":"Filtrer Projets et Tasks"});
qi.value=state.architectQ||"";qi.addEventListener("input",()=>{state.architectQ=qi.value||"";if(typeof renderActiveView==="function")renderActiveView();else{clearNode(container);renderArchitectView(container)}});
sh.appendChild(qi);sp.appendChild(sh);
const mQ=(xs,fs)=>!aq?xs:xs.filter((x)=>fs(x).some((v)=>String(v||"").toLowerCase().includes(aq)));
const fProjs=mQ(projs,(p)=>[p.id,p.name,p.role,p.path]),fTasks=mQ(tasks,(t)=>[t.title,t.filename,t.target_project,t.status,t.spec_source]),fSpecs=mQ(specs,(s)=>[s.title,s.filename,s.target_project,s.status]),fAuds=mQ(auds,(a)=>[a.title,a.rel_path,a.target,a.verdict]);
if(sub==="waves")_renderWavesAndTasks(sp,fTasks,ws);
else if(sub==="specs"){
if(!fSpecs.length)sp.appendChild(_emp("Aucune spécification active dans specs/."));
else sp.appendChild(_docTbl("Statut",fSpecs,(s)=>[s.title||s.filename||"—",s.target_project||"—",s.status||s.status_code||"—",_statusTone(s.status_code||s.status),s.date||"—",s.size_bytes,s.uri]));
}else if(sub==="audits"){
sp.appendChild(el("div","notice info","Périmètre strict audits/code/ uniquement (audits/agents/ exclu)."));
if(arch.index_audit){const ic=el("div","notice"),rw=_ph();rw.appendChild(el("span",null,"Index Audits Code : "+(arch.index_audit.title||arch.index_audit.rel_path)));if(arch.index_audit.uri)rw.appendChild(_vf(arch.index_audit.uri,"Ouvrir index .md"));ic.appendChild(rw);sp.appendChild(ic)}
if(!fAuds.length)sp.appendChild(_emp("Aucun audit code découvert dans audits/code/."));
else sp.appendChild(_docTbl("Verdict",fAuds,(a)=>[a.title||a.rel_path||"—",a.target||"—",a.verdict||"—",a.verdict_tone||"",a.date||"—",a.size_bytes,a.uri]));
}else _renderProjectCards(sp,fProjs);
container.appendChild(sp);
}
"""
