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
function fmtBytes(n){if(n===null||n===undefined)return"—";const b=Number(n)||0;return b>=1048576?(b/1048576).toFixed(1)+" Mo":(b>=1024?(b/1024).toFixed(1)+" Ko":b+" o")}
function fmtDate(r){const s=String(r||"");return s?s.slice(0,16).replace("T"," "):"—"}
const _vb=(l,a,at,c)=>el("button","btn btn-sm"+(c?" "+c:""),l,Object.assign({type:"button","data-action":a},at||{}));
const _vf=(u,l)=>_vb(l||"Ouvrir .md","open-file",{"data-uri":u});
const _nw=(t)=>el("div","notice warn",t);
const _emp=(t)=>el("div","empty",t);
const _sec=()=>el("section","panel"),_ph=()=>el("div","panel-head"),_ar=()=>el("div","actions-row"),_td=(c,t)=>el("td",c,t),_nm=(t)=>_td("num mono",t),_pt=(t)=>el("div","panel-title",t);
function _mkFold(t,b,at){const d=el("details","fold-panel",null,at),s=el("summary","fold-summary"),bd=el("div","fold-body");s.appendChild(el("span",null,t));d.appendChild(s);if(b)bd.appendChild(b);d.appendChild(bd);return d}
function _mkSearch(id,ph,val,lbl){const w=el("span","search-wrap"),i=el("input","input",null,{id,type:"search",placeholder:ph,value:val||"","data-global-search":"1","aria-label":lbl});i.value=val||"";w.appendChild(i);w.appendChild(el("span","kbd-hint","/"));return[w,i]}
const _docTbl=(h2,xs,fn)=>_makeTable(["Titre","Cible",h2,"Date","Taille","Fichier"],xs.map((x)=>{const[t,c,b,bt,dt,sz,u]=fn(x),tr=el("tr");tr.appendChild(_td(null,t));tr.appendChild(_td("mono",c));const bc=_td();bc.appendChild(makeChip(b,bt));tr.appendChild(bc);tr.appendChild(_td("mono",dt));tr.appendChild(_nm(fmtBytes(sz)));const fc=_td();if(u)fc.appendChild(_vf(u));else fc.appendChild(el("span","mono","—"));tr.appendChild(fc);return tr}),[4]);
function _mkProg(tCls,fCls,val,max,lbl){
const pct=max>0?Math.min(100,Math.round((Number(val||0)/Number(max))*100)):0;
const tr=el("div",tCls,null,{role:"progressbar","aria-valuenow":String(Number(val||0)),"aria-valuemin":"0","aria-valuemax":String(Number(max||0)),"aria-label":lbl});
const fl=el("div",fCls);fl.style.width=pct+"%";tr.appendChild(fl);return tr;
}
function makeKpiCard(l,v,s,t){const c=el("div","kpi-card"+(t?" "+t:""));c.appendChild(el("div","kpi-lbl",l));c.appendChild(el("div","kpi-val num",v));if(s)c.appendChild(el("div","kpi-sub mono",s));return c}
function tabForModule(m){const ts=(state.overview&&state.overview.tabs)||[];return m==="core"?(ts.find((t)=>t.id==="overview")||null):(ts.find((t)=>t.module_id===m||t.id===m)||null)}
function _makeTable(headers,rows,numCols){
const w=el("div","table-wrap tbl-responsive"),tbl=el("table"),th=el("thead"),htr=el("tr"),ns=new Set(numCols||[]);
headers.forEach((l,i)=>htr.appendChild(el("th",ns.has(i)?"num":null,l)));th.appendChild(htr);tbl.appendChild(th);
const tb=el("tbody");
rows.forEach((r)=>{let i=0;for(const c of(r.children||[])){if(headers[i]!=null&&!c.getAttribute("data-label"))c.setAttribute("data-label",headers[i]);i++}tb.appendChild(r)});
tbl.appendChild(tb);w.appendChild(tbl);return w;
}
function _statusTone(r){
const c=String(r||"").trim().toLowerCase();
if(c==="done"||c==="completed"||c==="ready"||c==="validated"||c==="ok"||c==="pass")return"ok";
if(c==="in_progress"||c==="running"||c==="active")return"accent";
if(c==="blocked"||c==="error"||c==="failed"||c==="fail")return"error";
if(c==="draft"||c==="pending"||c==="backlog"||c==="warn")return"warn";return"";
}
function renderOverviewView(container){
const ov=state.overview;if(!ov){container.appendChild(_emp("Chargement..."));return}
const doc=ov.doctor||{},st=String(doc.status||"unknown"),stT=st==="ok"?"ok":(st==="error"?"error":"warn");
const stLbl=st==="ok"?"Système sain":(st==="error"?"Erreur":"Attention");
const sp=_sec(),hd=_ph(),docB=makeChip(stLbl,stT);docB.setAttribute("title","doctor: "+st.toUpperCase());
hd.appendChild(_pt("Système"));hd.appendChild(docB);sp.appendChild(hd);
const regSrc=({registry:"Registre local",architect_registry:"Registre Architect"})[ov.registry_source]||(ov.registry_source||"—");
const kp=el("div","kpi-strip");
[["Modules",String(doc.module_count||0),(doc.valid_count||0)+" valide(s)"],["Registre",doc.initialized?"Initialisé":"Découverte RO",regSrc],["Anomalies",String((doc.invalid_count||0)+(doc.duplicate_ids||[]).length),"erreurs / doublons"],["Anciens dossiers",String(doc.legacy_count||0),"lecture seule"]].forEach(([l,v,s])=>kp.appendChild(makeKpiCard(l,v,s)));sp.appendChild(kp);
sp.appendChild(_mkFold("Environnement",_kvList([["$GRAVITY_HOME",ov.gravity_home||"—"],["Registre",ov.registry_path||"—"]])));
Array.from(new Set([].concat(ov.warnings||[],doc.warnings||[]).filter(Boolean))).forEach((w)=>sp.appendChild(renderNoticeWithCta(w,"warn",[["Rafraîchir","refresh"],["Ouvrir l'Historique","open-history"]])));
container.appendChild(sp);
const mp=_sec(),mh=_ph(),mods=ov.modules||[];
mh.appendChild(_pt("Modules Gravity"));mh.appendChild(el("span","mono",mods.length+" module(s)"));mp.appendChild(mh);
if(!mods.length)mp.appendChild(renderEmptyState("Aucun module détecté.",2));
else{
const gr=el("div","grid-cards");
mods.forEach((m)=>{
const mid=String(m.id||""),tt=tabForModule(mid),uiMode=(m.ui&&m.ui.mode)||"none";
const uiLbl=({core:"Interface intégrée",panel:"Panneau dédié",none:"Sans interface"})[uiMode]||("Interface "+uiMode);
const tip=["id="+mid,"ui:"+uiMode,m.home_exists?"home:ok":"home:absent"];if(m.resolved_home)tip.push(m.resolved_home);
const cd=el("button","mod-card",null,Object.assign({type:"button",title:tip.join(" · ")},tt?{"data-action":"select-tab","data-tab":tt.id}:{})),tp=el("div","mod-top");
if(!tt&&mid)cd.addEventListener("click",()=>{
if(typeof loadModuleInfo==="function"&&!state.moduleCache[mid]&&!state.moduleLoading[mid]){const pr=loadModuleInfo(mid,false);if(pr&&typeof pr.then==="function")pr.then(()=>{if(state.slideOver&&typeof renderSlideOver==="function")renderSlideOver()})}
state.slideOver={title:"Module : "+(m.display_name||m.plugin_name||mid),render:(p)=>renderModuleView(p,{module_id:mid,display_name:m.display_name||m.plugin_name||mid})};
if(typeof renderSlideOver==="function")renderSlideOver();
});
tp.appendChild(el("span","mod-name",m.display_name||m.plugin_name||mid));tp.appendChild(makeChip(m.valid?"Valide":"Invalide",m.valid?"ok":"error"));cd.appendChild(tp);
const mt=el("div","pill-list");if(m.version)mt.appendChild(makeChip("v"+m.version,"",true));
mt.appendChild(makeChip(uiLbl,uiMode==="none"?"":"accent"));mt.appendChild(makeChip(m.home_exists?"Dossier prêt":"Dossier absent",m.home_exists?"ok":"warn"));cd.appendChild(mt);
if(Array.isArray(m.commands)&&m.commands.length)cd.appendChild(el("div","mono",m.commands.join(" · ")));
if(!m.valid&&Array.isArray(m.errors)&&m.errors.length)m.errors.slice(0,3).forEach((er)=>cd.appendChild(_nw(String(er))));
gr.appendChild(cd);
});mp.appendChild(gr);
}
container.appendChild(mp);
const leg=ov.legacy_homes||[];
if(leg.length){
const lp=_sec(),lh=_ph();
lh.appendChild(_pt("Anciens dossiers"));lh.appendChild(makeChip(leg.length+" détecté(s)","warn"));lp.appendChild(lh);
lp.appendChild(renderNoticeWithCta("Lecture seule · /gravity doctor","",1));
lp.appendChild(_makeTable(["Nom","Module cible","Chemin"],leg.map((l)=>{const tr=el("tr");tr.appendChild(_td(null,l.name||"—"));tr.appendChild(_td("mono",l.target_module||"—"));tr.appendChild(_td("mono",l.path||"—"));return tr})));
container.appendChild(lp);
}
}
function renderMetricsView(c){if(typeof renderMetricsUnifiedView==="function")renderMetricsUnifiedView(c);else c.appendChild(_emp("Vue Historique indisponible."))}
function renderModuleView(container,tab){
const mid=(tab&&tab.module_id)||state.activeTab,p=_sec(),h=_ph(),info=state.moduleCache[mid];
h.appendChild(_pt("Module : "+((tab&&tab.display_name)||mid)));
if(info&&info.found)h.appendChild(makeChip(info.valid?"Valide":"Invalide",info.valid?"ok":"error"));p.appendChild(h);
if(state.moduleLoading[mid]){p.appendChild(_emp("Chargement..."));container.appendChild(p);return}
if(!info){p.appendChild(renderEmptyState("Module non chargé.",2));container.appendChild(p);return}
if(!info.found){p.appendChild(renderNoticeWithCta(info.error||"Module introuvable.","warn",1));container.appendChild(p);return}
const st=info.storage||{},ui=info.ui||{},uiTxt=ui.mode?(String(ui.mode)+(ui.target?" ("+ui.target+")":"")+(ui.entry?" · "+ui.entry:"")):(Object.entries(ui).map(([k,v])=>k+": "+v).join(", ")||"aucune");
p.appendChild(_kvList([["Plugin",(info.plugin_name||"—")+" v"+(info.version||"?")],["Rôle",info.role||"—"],["Commandes",(info.commands||[]).join(", ")||"—"],["Capacités",(info.capabilities||[]).join(", ")||"—"],["UI",uiTxt],["Stockage",(st.subdir||"—")+(st.env_override?" ("+st.env_override+")":"")],["Chemin",(st.resolved_home||"—")+(st.exists?" [présent]":" [absent]")]]));
(info.errors||[]).forEach((e)=>p.appendChild(renderNoticeWithCta(e,"warn",1)));p.appendChild(_pt("Contenu du répertoire"));
const ents=info.top_entries||[];
if(!ents.length)p.appendChild(renderEmptyState("Répertoire vide.",1));
else{
if(info.top_entries_truncated)p.appendChild(el("div","notice","25 premières entrées."));
p.appendChild(_makeTable(["Nom","Type","Taille"],ents.map((e)=>{const tr=el("tr");tr.appendChild(_td("mono",e.name||"—"));tr.appendChild(_td(null,e.kind||"—"));tr.appendChild(_nm(fmtBytes(e.size_bytes)));return tr}),[2]));
}
container.appendChild(p);
}
function _wsFromArch(arch){
if(!arch)return"";
const r=String(arch.atelier_root||"").replace(/\\/g,"/").replace(/\/+$/,""),b=r?(r.split("/").pop()||""):"";
if(b)return b;
const hit=(Array.isArray(arch.ateliers)?arch.ateliers:[]).find((a)=>a&&String(a.workspace_path||"").replace(/\\/g,"/").replace(/\/+$/,"")===r);
return(hit&&hit.workspace_name)?String(hit.workspace_name):"";
}
function _renderProjectCards(sp,projects,wsName){
if(!projects.length){sp.appendChild(renderEmptyState("Aucun projet suivi.",1));return}
const gr=el("div","proj-grid");
projects.forEach((p)=>{
const cd=el("article","agent-card"),hd=el("div","agent-head"),tw=el("div",null);
tw.appendChild(el("div","agent-role",p.name||p.id||"Projet"));
tw.appendChild(el("div","kpi-sub",p.role||(p.id||"—")));hd.appendChild(tw);
const br=_ar(),ver=p.release_main||p.installed_version;
if(ver){
const vLbl=(p.release_main&&p.installed_version&&p.release_main!==p.installed_version)?("v"+p.release_main+" · inst. "+p.installed_version):("v"+ver);
const vb=makeChip(vLbl,"accent");vb.setAttribute("title","Publiée : "+(p.release_main||"—")+" · Installée : "+(p.installed_version||"—"));br.appendChild(vb);
}
if(p.over_budget){const ob=makeChip("Hors budget","warn");if(p.card_bytes)ob.setAttribute("title",fmtBytes(p.card_bytes));br.appendChild(ob)}
hd.appendChild(br);cd.appendChild(hd);
const pl=el("div","pill-list");
if(p.wip_status){const cw=/^(aucun|clean|propre|0|none|-|—)$/i.test(String(p.wip_status).trim());const wb=makeChip(cw?"Dépôt propre":"Modifs locales",cw?"ok":"warn");wb.setAttribute("title","Git : "+p.wip_status);pl.appendChild(wb)}
if(p.dev_status){const ds=String(p.dev_status);pl.appendChild(makeChip("Branche dev · "+ds,/ahead|wip/i.test(ds)?"accent":""))}
if(pl.children.length)cd.appendChild(pl);
const st=el("div","agent-stats");st.appendChild(el("span","num",fmtInt(p.specs_count||0)+" spec(s)"));st.appendChild(el("span","num",fmtInt(p.tasks_count||0)+" task(s)"));st.appendChild(el("span","num",fmtInt(p.audits_count||0)+" audit(s)"));cd.appendChild(st);
const wts=Array.isArray(p.worktrees)?p.worktrees.filter((w)=>w&&w.path):[];
if(wts.length){
const wb=el("div","wt-list");wb.appendChild(el("div","kpi-lbl","Worktrees actifs ("+wts.length+")"));
wts.forEach((wt)=>{
const row=el("div","wt-row"),top=el("div","ws-row-head"),lt=el("div","ws-name-wrap");
lt.appendChild(makeChip(String(wt.branch||"HEAD"),"accent"));
lt.appendChild(makeChip(wt.dirty===true?"WIP":(wt.dirty===false?"Propre":"—"),wt.dirty===true?"warn":(wt.dirty===false?"ok":"")));
top.appendChild(lt);top.appendChild(_vb("Copier chemin","copy-path",{"data-path":String(wt.path)}));
row.appendChild(top);row.appendChild(el("div","mono wt-path",String(wt.path)));wb.appendChild(row);
});
cd.appendChild(wb);
}
cd.appendChild(_mkFold("Détails",_kvList([["ID",p.id||"—"],["Chemin",p.path||"—"],["Branches",(p.main_branch||"main")+" / "+(p.default_dev_branch||p.dev_branch||"dev")],["Versions",(p.release_main||"—")+" / "+(p.installed_version||"—")],["Fiche",p.card_bytes?fmtBytes(p.card_bytes):"—"]])));
const ac=_ar();
if(p.card_uri)ac.appendChild(_vf(p.card_uri,"Ouvrir fiche"));
if(p.id)ac.appendChild(_vb("Voir sessions","nav-history",Object.assign({"data-repo":String(p.id),"data-project":String(p.id)},wsName?{"data-workspace":wsName}:{}),"btn-primary"));
cd.appendChild(ac);gr.appendChild(cd);
});sp.appendChild(gr);
}
function _renderWavesAndTasks(sp,tasks,wsSum){
if(!tasks.length){sp.appendChild(renderEmptyState("Aucune task.",[["Ouvrir l'Historique","open-history"]]));return}
const gs=new Map();tasks.forEach((t)=>{const k=(typeof t.wave==="number"&&isFinite(t.wave))?t.wave:null;if(!gs.has(k))gs.set(k,[]);gs.get(k).push(t)});
const ks=Array.from(gs.keys()).sort((a,b)=>a===null?1:(b===null?-1:a-b)),wb=new Map(),doneRe=/^(done|completed|complete|archived|merged|ok)$/i;
((wsSum&&wsSum.waves)||[]).forEach((w)=>wb.set(w.wave==null?null:w.wave,w));
ks.forEach((wk)=>{
const wt=gs.get(wk)||[],wm=wb.get(wk)||{},bx=el("div","wave-group"),wh=_ph(),bg=_ar();
const doneC=wt.filter((t)=>doneRe.test(String(t.status_code||t.status||"").trim())).length;
wh.appendChild(_pt(wk===null?"Tasks hors vague":("Vague "+wk)));bg.appendChild(makeChip(doneC+"/"+wt.length+" terminée(s)",doneC===wt.length?"ok":"accent"));
Object.entries(wm.status_counts||{}).forEach(([s,c])=>bg.appendChild(makeChip(s+": "+c,_statusTone(s))));wh.appendChild(bg);bx.appendChild(wh);
bx.appendChild(_mkProg("wf-progress-track","wf-progress-fill",doneC,wt.length,"Avancement vague"));
const gr=el("div","proj-grid");
wt.forEach((t)=>{
const cd=el("article","agent-card"),ch=el("div","agent-head");
ch.appendChild(el("div","agent-role",t.title||t.filename||"—"));ch.appendChild(makeChip(t.status||t.status_code||"inconnue",_statusTone(t.status_code||t.status)));cd.appendChild(ch);
const pl=el("div","pill-list");if(t.target_project)pl.appendChild(makeChip(t.target_project,"accent"));
[t.workflow_profile&&("profil : "+t.workflow_profile),t.expected_branch&&("branche : "+t.expected_branch),t.date,(Array.isArray(t.dependencies)&&t.dependencies.length)&&("déps : "+t.dependencies.join(", ")),t.spec_source&&("spec : "+t.spec_source)].filter(Boolean).forEach((v)=>pl.appendChild(makeChip(v,"",true)));
cd.appendChild(pl);if(t.uri){const ac=_ar();ac.appendChild(_vf(t.uri));cd.appendChild(ac)}
gr.appendChild(cd);
});bx.appendChild(gr);sp.appendChild(bx);
});
}
function renderArchitectView(container){
const arch=state.architect,bar=_sec(),hd=_ph(),ct=_ar(),ats=(arch&&Array.isArray(arch.ateliers))?arch.ateliers:[];
hd.appendChild(_pt("Projets & Architect"));
if(ats.length){
const as=el("select","select",null,{id:"g-arch-ws","aria-label":"Atelier Architect"}),ar=(arch.available?arch.atelier_root:state.selectedAtelier)||arch.atelier_root||state.selectedAtelier||"";let picked=false;
ats.forEach((a)=>{const v=String(a.workspace_path||"");if(!v)return;const o=el("option",null,a.workspace_name?(a.workspace_name+" — "+v):v,{value:v});if(!picked&&v===ar){o.selected=true;picked=true}as.appendChild(o)});
if(!arch.available&&state.selectedAtelier&&!ats.some((a)=>String(a.workspace_path||"")===state.selectedAtelier)){const io=el("option",null,state.selectedAtelier+" (invalide)",{value:state.selectedAtelier});if(!picked)io.selected=true;as.appendChild(io)}
ct.appendChild(as);
}
if(arch&&arch.discovery_source){
const srcLbl=({architect_registry:"Registre Architect",registry:"Registre local"})[arch.discovery_source]||String(arch.discovery_source);
const sb=makeChip(srcLbl,"accent");sb.setAttribute("title","Source : "+arch.discovery_source);ct.appendChild(sb);
}
if(arch&&arch.ecosystem&&arch.ecosystem.uri)ct.appendChild(_vf(arch.ecosystem.uri,"ECOSYSTEM.md"));
if(arch&&arch.delta&&arch.delta.uri)ct.appendChild(_vf(arch.delta.uri,"delta.md"));
hd.appendChild(ct);bar.appendChild(hd);
if(arch&&arch.atelier_root)bar.appendChild(el("div","kpi-sub mono",arch.atelier_root));container.appendChild(bar);
if(!arch){container.appendChild(_emp("Chargement..."));return}
(arch.warnings||[]).forEach((w)=>container.appendChild(renderNoticeWithCta(w,"warn",1)));
if(!arch.available){const em=_sec();em.appendChild(renderEmptyState("Aucun atelier détecté.",[["Rafraîchir","refresh","btn-primary"],["Ouvrir l'Historique","open-history"]]));em.appendChild(el("div","notice info","/gravity-architect init|sync"));container.appendChild(em);return}
const eco=arch.ecosystem||{},dlt=arch.delta||{},projs=arch.projects||[],specs=arch.specs||[],tasks=arch.tasks||[],auds=arch.audits||[],ws=arch.waves_summary||{};
const alts=(eco.alerts||[]).concat(dlt.hygiene_alerts||[]),kp=_sec(),ks=el("div","kpi-strip");
const ecoC=makeKpiCard("ECOSYSTEM.md",eco.exists?fmtBytes(eco.size_bytes):"Absent",eco.budget_bytes?("budget "+fmtBytes(eco.budget_bytes)+(eco.over_budget?" [DÉPASSÉ]":"")):fmtDate(eco.updated_at),eco.over_budget?"warn":"");
if(eco.exists&&Number(eco.budget_bytes)>0){const ep=Math.round((Number(eco.size_bytes||0)/Number(eco.budget_bytes))*100);ecoC.appendChild(_mkProg("ctx-track","ctx-fill "+(eco.over_budget?"crit":(ep>=85?"warn":"ok")),eco.size_bytes,eco.budget_bytes,"Budget ECOSYSTEM.md"))}
ks.appendChild(ecoC);
[["delta.md",dlt.editorial_status||"Absent",dlt.date?fmtDate(dlt.date):"—"],["Projets",fmtInt(projs.length)+" projet(s)",fmtInt(arch.watches_count||0)+" veille(s)"],["Vagues",fmtInt(ws.waves_count||0)+" vague(s)",fmtInt(tasks.length)+" task(s) · "+fmtInt(specs.length)+" spec(s)"],["Archivés",fmtInt((arch.archived_specs_count||0)+(arch.archived_tasks_count||0)),fmtInt(arch.archived_specs_count||0)+" specs · "+fmtInt(arch.archived_tasks_count||0)+" tasks"],["Audits Code",fmtInt(auds.length),"audits/code/"]].forEach(([l,v,s])=>ks.appendChild(makeKpiCard(l,v,s)));
kp.appendChild(ks);
const altCtas=[["Rafraîchir","refresh"]];if(eco.uri)altCtas.unshift(["ECOSYSTEM.md","open-file","",{"data-uri":eco.uri}]);
alts.slice(0,6).forEach((a)=>kp.appendChild(renderNoticeWithCta(a,"warn",altCtas)));container.appendChild(kp);
if(arch.truncated)container.appendChild(_nw("Borné à 450 Ko."));
const sub=state.architectSub==="artifacts"?"waves":(state.architectSub||"projects"),sp=_sec(),sh=_ph(),st=el("div","subtabs");
[["projects","Projets ("+projs.length+")"],["waves","Vagues & Tasks ("+tasks.length+")"],["specs","Specs ("+specs.length+")"],["audits","Audits Code ("+auds.length+")"]].forEach(([id,l])=>st.appendChild(_vb(l,"architect-sub",{"data-sub":id},sub===id?"active":"")));
sh.appendChild(st);
const aq=String(state.architectQ||"").trim().toLowerCase(),[sw,qi]=_mkSearch("g-arch-q","Filtrer...",state.architectQ,"Filtrer Projets et Tasks");
if(typeof CLICK_HANDLERS==="undefined"){let tmr=null;qi.addEventListener("input",()=>{state.architectQ=qi.value||"";if(tmr)clearTimeout(tmr);tmr=setTimeout(()=>{tmr=null;if(typeof renderActiveView==="function")renderActiveView();else{clearNode(container);renderArchitectView(container)}},200)})}
sh.appendChild(sw);sp.appendChild(sh);
const mQ=(xs,fs)=>!aq?xs:xs.filter((x)=>fs(x).some((v)=>String(v||"").toLowerCase().includes(aq)));
const fProjs=mQ(projs,(p)=>[p.id,p.name,p.role,p.path].concat((p.worktrees||[]).flatMap((w)=>w?[w.branch,w.path]:[]))),fTasks=mQ(tasks,(t)=>[t.title,t.filename,t.target_project,t.status,t.spec_source]),fSpecs=mQ(specs,(s)=>[s.title,s.filename,s.target_project,s.status]),fAuds=mQ(auds,(a)=>[a.title,a.rel_path,a.target,a.verdict]);
if(sub==="waves")_renderWavesAndTasks(sp,fTasks,ws);
else if(sub==="specs"){
if(!fSpecs.length)sp.appendChild(renderEmptyState("Aucune spec active.",1));
else sp.appendChild(_docTbl("Statut",fSpecs,(s)=>[s.title||s.filename||"—",s.target_project||"—",s.status||s.status_code||"—",_statusTone(s.status_code||s.status),s.date||"—",s.size_bytes,s.uri]));
}else if(sub==="audits"){
sp.appendChild(el("div","notice info","Périmètre : audits/code/."));
if(arch.index_audit){const ic=el("div","notice"),rw=_ph();rw.appendChild(el("span",null,"Index : "+(arch.index_audit.title||arch.index_audit.rel_path)));if(arch.index_audit.uri)rw.appendChild(_vf(arch.index_audit.uri,"Index .md"));ic.appendChild(rw);sp.appendChild(ic)}
if(!fAuds.length)sp.appendChild(renderEmptyState("Aucun audit code.",1));
else sp.appendChild(_docTbl("Verdict",fAuds,(a)=>[a.title||a.rel_path||"—",a.target||"—",a.verdict||"—",a.verdict_tone||"",a.date||"—",a.size_bytes,a.uri]));
}else _renderProjectCards(sp,fProjs,_wsFromArch(arch));
container.appendChild(sp);
}
"""
