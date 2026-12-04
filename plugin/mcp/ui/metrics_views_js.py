"""Pure DOM renderer for the Gravity unified 'Historique' views & slide-over (100% stdlib, zero innerHTML)."""

from __future__ import annotations

METRICS_VIEWS_JS = r"""
const ROLE_LABELS_FR={orchestrator:"Orchestration",orchestration:"Orchestration",coordinator:"Coordination",worker:"Exécution (Workers)",builder:"Construction",build:"Construction",reviewer:"Revue & Audit",verification:"Vérification",research:"Exploration",discovery:"Découverte",subagent:"Sous-agents",root:"Session racine",planner:"Planification",other:"Autre"};
const AXIS_CFG=[["model","by_model","Par Modèle"],["mode","by_session_mode","Par Mode"],["repo","by_project","Par Dépôt"]];
const _recUseful=(r)=>!r?0:(r.input_tokens!=null||r.output_tokens!=null?Math.max(0,(Number(r.input_tokens)||0)+(Number(r.output_tokens)||0)):Math.max(0,(Number(r.total_tokens)||0)-(Number(r.cache_read_tokens)||0)));
const _recTot=(r)=>!r?0:(Number(r.total_tokens)||(_recUseful(r)+(Number(r.cache_read_tokens)||0)));
const _recKey=(r)=>String((r&&(r.detail_slug||r.label||r.conversation_id))||"");
const _audKey=(a)=>String((a&&(a.audit_id||a.rel_path||a.title))||"");
const _d=(c,t,a)=>el("div",c,t,a),_s=(c,t,a)=>el("span",c,t,a),_actBtn=_vb;
const _cli=(a,c,t,ex)=>Object.assign({"data-cli-action":a,"data-cid":c,"data-target":t},ex||{});
const _updLbl=(dc)=>dc>0?("Mettre à jour (+"+dc+" appels)"):"Mettre à jour";
const _updAttrs=(cid,tg,lbl,sl)=>{const a=_cli("update",cid,tg);if(lbl)a["data-label"]=lbl;if(sl){a["data-slug"]=sl;a["data-detail-slug"]=sl}return a};
function _kpisEff(k,recs){
const e=_eff(k),ke=(k&&k.efficiency)||{},es=(recs||[]).map((r)=>_eff(r)),avg=(f)=>{const xs=es.map(f).filter((v)=>v!=null);return xs.length?xs.reduce((a,b)=>a+b,0)/xs.length:null},sum=(f)=>es.reduce((s,x)=>s+f(x),0),aT=avg((x)=>x.tpm);
return{auto:k.auto_compact_count!=null||ke.auto_compact_count!=null?e.auto:sum((x)=>x.auto),manual:k.manual_compact_count!=null||ke.manual_compact_count!=null?e.man:sum((x)=>x.man),sw:k.model_switch_count!=null||ke.model_switch_count!=null?e.sw:sum((x)=>x.sw),sp:k.cache_spike_count!=null||ke.cache_spike_count!=null?e.sp:sum((x)=>x.sp),pct:_opt(k.efficiency_pct,k.avg_efficiency_pct,e.pct,avg((x)=>x.pct)),tpm:_opt(k.new_tokens_per_mutation,e.tpm,aT!=null?Math.round(aT):null)};
}
function _diaInfo(r,s){
const d=(s&&s.diaulos)||(r&&r.diaulos)||null,g=(k)=>Number(_pick(d&&d[k],s&&s[k],r&&r[k]))||0,pIn=g("peer_turns_in"),pOut=g("peer_turns_out");
return{user_turns:g("user_turns"),in_c:pIn,out_c:pOut,total:Number((d&&d.peer_turns_total!=null?d.peer_turns_total:(pIn+pOut)))||0,pending:Boolean(d&&d.pending_reply),pending_peers:(d&&Array.isArray(d.pending_peers))?d.pending_peers:[],interruptions:Number((d&&d.bridge_interruptions)||0)||0,peers:(d&&Array.isArray(d.peers))?d.peers:[]};
}
const _clearMetricsSlideState=()=>Object.assign(state,{sessionTarget:"",sessionDetail:null,sessionEditOpen:false,sessionDeleteConfirm:false,pendingDeleteTarget:"",auditTarget:"",auditData:null,_auditPushed:false,metricsMenuOpen:false,metricsPurgeOpen:false,metricsPurgeScope:"",slideStack:[]});
const _purgeScopes=(ws)=>[["workspace","Sessions de "+(ws||"ce workspace"),"Supprime uniquement les sessions du workspace actif."],["history","Historique complet","Supprime toutes les sessions enregistrées (hors brain/)."]];
function _mkSel(id,lbl,items,val){
const s=el("select","select",null,{id,"aria-label":lbl});
items.forEach(([v,t])=>{const o=el("option",null,t,{value:v});if(v===val)o.selected=true;s.appendChild(o)});return s;
}
const _liveDeltaCalls=(rec)=>{const lv=state.live;return(!lv||!lv.selected_session||!rec||String(lv.selected_session.conversation_id||"")!==String(rec.conversation_id||""))?0:Math.max(0,Number((lv.summary&&lv.summary.llm_calls)||0)-Number(rec.llm_calls||0))};
const _hasSlideOverHost=()=>typeof renderSlideOver==="function"&&typeof document.getElementById==="function"&&Boolean(document.getElementById("g-slideover"));
function _refreshSessionSlideOver(){
if(_hasSlideOverHost()&&state.slideOver){
const prev=document.querySelector?document.querySelector(".slide-over"):null,top=prev?prev.scrollTop:0;
renderSlideOver();const next=document.querySelector?document.querySelector(".slide-over"):null;if(next&&top>0)next.scrollTop=top;
}else if(typeof renderMetricsBodyOrFull==="function")renderMetricsBodyOrFull();
}
const _eq=(a,b)=>_lc(a)===_lc(b),_stState=(k)=>(typeof state!=="undefined"&&state[k])||"";
function _metricsWorkspaces(met){
if(met&&Array.isArray(met.workspaces)&&met.workspaces.length)return met.workspaces.slice();
const ws=[],add=(v)=>{const s=String(v||"").trim();if(s&&!ws.some((x)=>_eq(x,s)))ws.push(s)};
if(met){add(met.default_workspace);(met.by_workspace||[]).forEach((w)=>w&&add(w.workspace));(met.records||[]).forEach((r)=>r&&add(r.workspace));(met.audits||[]).forEach((a)=>a&&add(a.workspace))}
add(_stState("metricsWorkspace"));return ws;
}
function _activeMetricsWs(met){
const ws=_metricsWorkspaces(met),cur=String(_stState("metricsWorkspace")).trim(),def=String((met&&met.default_workspace)||"").trim();
if(cur)return ws.find((w)=>_eq(w,cur))||cur;
if(def)return ws.find((w)=>_eq(w,def))||def;
return ws[0]||"";
}
function _activeMetricsRepo(){
const p=_stState("metricsProject"),r=String(_stState("metricsRepo")||(p&&p!=="all"?p:"")||"all").trim();
return(!r||_eq(r,"all"))?"all":r;
}
function _matchesWs(item,ws,met){
if(!ws||!item)return true;
const fWs=met&&met.filters&&String(met.filters.workspace||"").trim();
if(fWs&&_eq(fWs,ws))return true;
const cands=[item.workspace].concat(Array.isArray(item.bridge_workspaces)?item.bridge_workspaces:[]).filter(Boolean);
return!cands.length||cands.some((w)=>_eq(w,ws));
}
function _matchesRepo(item,repo,met){
if(!repo||_eq(repo,"all")||!item)return true;
const fR=met&&met.filters&&String(met.filters.repo||met.filters.project||"").trim();
if(fR&&_eq(fR,repo))return true;
if(_eq(item.project,repo)||_eq(item.repo,repo))return true;
if(Array.isArray(item.touched)&&item.touched.some((x)=>_eq(x,repo)))return true;
if(Array.isArray(item.repos)&&item.repos.some((x)=>_eq(x,repo)))return true;
return Boolean(item.workspace_share_pct&&Object.keys(item.workspace_share_pct).some((k)=>_eq(k,repo)));
}
const _matchesQuery=(item,q,ex)=>!q||!item||[item.label,item.title,item.project,item.repo,item.workspace,item.primary_model,item.conversation_id,item.detail_slug,item.audit_id,item.rel_path].concat(ex||[]).some((v)=>_lc(v).includes(_lc(q)));
function _metricsReposForWs(met,ws){
const out=[],add=(v)=>{const s=String(v||"").trim();if(s&&!_eq(s,"all")&&!out.some((x)=>_eq(x,s)))out.push(s)};
const rbw=met&&met.repos_by_workspace;
if(rbw&&typeof rbw==="object"){
const k=ws?Object.keys(rbw).find((x)=>_eq(x,ws)):"";
if(k&&Array.isArray(rbw[k]))rbw[k].forEach(add);
else if(!ws)Object.values(rbw).forEach((arr)=>Array.isArray(arr)&&arr.forEach(add));
}
if(!out.length&&met){
(met.records||[]).filter((r)=>_matchesWs(r,ws,met)).forEach((r)=>{add(r.project);add(r.repo);if(Array.isArray(r.touched))r.touched.forEach(add)});
if(Array.isArray(met.projects)&&(!rbw||!Object.keys(rbw).length))met.projects.forEach(add);
}
const curR=_activeMetricsRepo();if(curR!=="all")add(curR);return out;
}
const _scopeRecords=(met,ws,repo)=>((met&&met.records)||[]).filter((r)=>_matchesWs(r,ws,met)&&_matchesRepo(r,repo,met));
function _scopeAudits(met,ws,repo,scopedRecs){
const cids=new Set((scopedRecs||[]).map((r)=>_cid(r)).filter(Boolean));
return((met&&met.audits)||[]).filter((a)=>{
if(!_matchesWs(a,ws,met))return false;
if(!repo||_eq(repo,"all"))return true;
const fR=met&&met.filters&&String(met.filters.repo||"").trim();
if(fR&&_eq(fR,repo))return true;
if(_eq(a.workspace,repo)||_eq(a.project,repo)||(Array.isArray(a.touched)&&a.touched.some((x)=>_eq(x,repo))))return true;
return Array.isArray(a.linked_sessions)&&a.linked_sessions.some((ls)=>ls&&(_eq(ls.project,repo)||cids.has(String(ls.conversation_id||""))));
});
}
function _fallbackAnalyticsAxis(records,axis){
const map=new Map(),add=(k,lbl,tot,use,cp)=>{const c=map.get(k)||{l:lbl,n:0,t:0,u:0,cs:0,sc:0};c.n+=1;c.t+=tot;c.u+=use;c.cs+=cp;c.sc+=1;map.set(k,c)};
(records||[]).forEach((r)=>{
const tot=_recTot(r),use=_recUseful(r),cp=Number(r.cache_hit_rate_pct||0);
if(axis==="model"){
const ms=r.models;if(ms&&typeof ms==="object"&&Object.keys(ms).length){const tc=Object.values(ms).reduce((s,v)=>s+Number((v&&v.calls)||0),0)||1;Object.entries(ms).forEach(([mn,md])=>{const q=Number((md&&md.calls)||0)/tc;add(mn,mn,md&&md.tokens!=null?Number(md.tokens):Math.round(tot*q),md&&md.useful_tokens!=null?Number(md.useful_tokens):Math.round(use*q),cp)})}
else{const m=String(r.primary_model||"inconnu");add(m,m,tot,use,cp)}
}else if(axis==="mode"){
const sm=_lc(r.session_mode||(r.milestones&&r.milestones.session_mode)||"");
const sLbl=sm==="continuous"?"Continu":(sm==="cycle"?"Cycle 4 phases":""),em=r.execution_mode?String(r.execution_mode):"";
const lbl=(sLbl&&em&&!_eq(sLbl,em))?(sLbl+" · "+em):(sLbl||em||"Cycle 4 phases");
add(lbl,lbl,tot,use,cp);
}else{const k=String(r.project||r.repo||"(sans dépôt)");add(k,k,tot,use,cp)}
});
const gT=Array.from(map.values()).reduce((s,b)=>s+b.t,0)||1,out={};
Array.from(map.entries()).sort((a,b)=>b[1].t-a[1].t).forEach(([k,b])=>{out[k]={label:b.l,count:b.n,total_tokens:b.t,useful_tokens:b.u,avg_tokens:b.n?b.t/b.n:0,avg_useful_tokens:b.n?b.u/b.n:0,cache_hit_rate_pct:b.sc?b.cs/b.sc:0,share_pct:(b.t/gT)*100}});
return out;
}
function _renderAxisAnalytics(met,scopedRecs,isNarrowed){
const axis=AXIS_CFG.some((c)=>c[0]===state.metricsAxis)?state.metricsAxis:"model",cfg=AXIS_CFG.find((c)=>c[0]===axis)||AXIS_CFG[0];
const panel=_sec(),hd=_ph(),tabs=_d("axis-tabs"),tb=_d(null);
_ap(tb,_pt("Ventilation analytique"),_d("kpi-sub","Tokens par modèle, mode et dépôt"));
AXIS_CFG.forEach(([id,_k,lbl])=>tabs.appendChild(_actBtn(lbl,"metrics-axis",{"data-axis":id},axis===id?"active":"")));
panel.appendChild(_ap(hd,tb,tabs));
let raw=null;
if(!isNarrowed&&cfg[0]!=="repo"&&met.analytics&&met.analytics[cfg[1]]&&typeof met.analytics[cfg[1]]==="object"&&Object.keys(met.analytics[cfg[1]]).length){
raw=met.analytics[cfg[1]];
}else if(!isNarrowed&&cfg[0]==="repo"&&Array.isArray(met.by_project)&&met.by_project.length){
raw={};const gT=met.by_project.reduce((s,p)=>s+(Number(p.total_tokens||p.useful_tokens||0)),0)||1;
met.by_project.forEach((p)=>{const n=Number(p.sessions||0)||1,tt=Number(p.total_tokens||p.useful_tokens||0),ut=Number(p.useful_tokens||0);raw[String(p.project||"(sans dépôt)")]={label:String(p.project||"(sans dépôt)"),count:n,total_tokens:tt,useful_tokens:ut,avg_tokens:tt/n,avg_useful_tokens:ut/n,cache_hit_rate_pct:Number(p.cache_hit_rate_pct||0),share_pct:p.share_pct!=null?Number(p.share_pct):((tt/gT)*100)}});
}else{
raw=_fallbackAnalyticsAxis(scopedRecs,axis);
}
const rows=Object.entries(raw||{}).map(([k,v])=>Object.assign({key:k},v));
if(!rows.length){panel.appendChild(_emp("Aucune donnée pour cet axe."));return panel}
const maxAvg=Math.max(...rows.map((r)=>Number(r.avg_tokens)||0),1);
const trRows=rows.map((r,idx)=>{
const tr=el("tr"),lc=_td(),dot=_s("legend-dot"),avg=Number(r.avg_tokens||0),sh=Number(r.share_pct||0),col="var(--g-c"+((idx%6)+1)+")";
dot.style.backgroundColor=col;dot.style.marginRight="6px";
_ap(lc,dot,_s(null,String(axis==="model"?(shortModelName(r.label||r.key)||r.key):(r.label||r.key)),axis==="model"?{title:String(r.label||r.key)}:null));
const bTd=_td(),bw=_d("ab-line"),trk=_d("ab-track"),fl=_d("ab-fill");
fl.style.width=Math.max(avg>0?4:0,Math.round((avg/maxAvg)*100))+"%";fl.style.backgroundColor=col;
_ap(bTd,_ap(bw,_ap(trk,fl),_s("mono num",fmtPct(sh))));
return _ap(tr,lc,_nm(fmtInt(r.count||0)),_nm(fmtTokens(r.total_tokens||0)),_nm(fmtTokens(avg)),_nm(fmtTokens(r.avg_useful_tokens||0)),_nm(fmtPct(r.cache_hit_rate_pct||0)),bTd);
});
panel.appendChild(_makeTable(["Segment","Sessions","Tokens totaux","Moy. / unité","Moy. utiles","Cache %","Part"],trRows,[1,2,3,4,5]));return panel;
}
function _renderDistBars(rows,opts){
const o=opts||{},w=_d("ws-list");if(!rows.length){w.appendChild(_d("empty",o.emptyLabel||"Aucune donnée."));return w}
const tot=rows.reduce((a,r)=>a+(Number(r.value)||0),0)||1,mx=Math.max(...rows.map((r)=>Number(r.value)||0),1);
rows.slice(0,o.limit||7).forEach((r,i)=>{
const v=Number(r.value)||0,row=_d("ws-row"),hd=_d("ws-row-head");
hd.appendChild(_s("mono",String(r.label)));hd.appendChild(_s("mono num",(o.isTokens?fmtTokens(v):(fmtInt(v)+" appels"))+" ("+fmtPct((v/tot)*100)+")"));
row.appendChild(hd);const tr=_d("ws-bar-track"),fl=_d("ws-bar-fill");
fl.style.width=Math.max(v>0?4:0,Math.round((v/mx)*100))+"%";fl.style.backgroundColor="var(--g-c"+((i%6)+1)+")";
tr.appendChild(fl);row.appendChild(tr);w.appendChild(row);
});return w;
}
function _scopedKpis(met,scopedRecs){
const rawRecs=(met&&Array.isArray(met.records))?met.records:[];
const kpis=(met&&met.kpis)||{};
const isNarrowed=rawRecs.length>0&&scopedRecs.length<rawRecs.length;
if(!isNarrowed&&kpis&&Object.keys(kpis).length)return{kpis,isNarrowed:false};
const cnt=scopedRecs.length;
if(!cnt)return{kpis:{sessions_count:0,total_tokens:0,useful_tokens:0,avg_tokens_per_session:0,avg_cache_hit_rate_pct:0,total_llm_calls:0,max_context_tokens:0,context_alerts_count:0,context_critical_count:0},isNarrowed};
const totT=scopedRecs.reduce((s,r)=>s+_recTot(r),0),useT=scopedRecs.reduce((s,r)=>s+_recUseful(r),0);
const avgC=scopedRecs.reduce((s,r)=>s+(Number(r.cache_hit_rate_pct)||0),0)/cnt;
const llm=scopedRecs.reduce((s,r)=>s+(Number(r.llm_calls)||0),0),maxC=Math.max(...scopedRecs.map((r)=>Number(r.max_context_tokens)||0),0);
const alts=scopedRecs.filter((r)=>Number(r.max_context_tokens||0)>CTX_WARN_TOKENS).length,crits=scopedRecs.filter((r)=>Number(r.max_context_tokens||0)>CTX_CRIT_TOKENS).length;
return{kpis:{sessions_count:cnt,total_tokens:totT,useful_tokens:useT,avg_tokens_per_session:Math.round(totT/cnt),avg_cache_hit_rate_pct:avgC,total_llm_calls:llm,max_context_tokens:maxC,context_alerts_count:alts,context_critical_count:crits},isNarrowed};
}
function _renderMetricsOverview(container,met,scopedRecs){
const {kpis,isNarrowed}=_scopedKpis(met,scopedRecs),recs=(scopedRecs||[]).slice(0,12).reverse(),cnt=Math.max(0,Number(kpis.sessions_count!=null?kpis.sessions_count:recs.length)||0);
const avgTot=kpis.avg_tokens_per_session!=null?Number(kpis.avg_tokens_per_session):(cnt?Math.round((Number(kpis.total_tokens)||0)/cnt):0);
const maxCtx=Number(kpis.max_context_tokens||0),alerts=Number(kpis.context_alerts_count||0),crits=Number(kpis.context_critical_count||0),ke=_kpisEff(kpis,scopedRecs||[]),kpiGrid=_d("kpi-strip");
const effPts=recs.map((r)=>_eff(r).pct).filter((v)=>v!=null);
[
["Efficacité Token",ke.pct!=null?fmtPct(ke.pct):"—","Rendement productif · "+fmtTokens(kpis.useful_tokens||0)+" / "+fmtTokens(kpis.total_tokens||0),{series:effPts.length>=2?effPts:recs.map(_recTot),seriesColor:"var(--g-c1)"}],
["Tok/mut.",ke.tpm!=null?fmtTokens(ke.tpm):"—",fmtInt(ke.sw)+" bascules · "+fmtInt(ke.sp)+" spikes > 30k",{series:recs.map(_recTot),seriesColor:"var(--g-c2)"}],
["Cache Hit moyen",fmtPct(kpis.avg_cache_hit_rate_pct||0),fmtInt(cnt)+" sess. · "+fmtInt(kpis.total_llm_calls||0)+" LLM · moy. "+fmtTokens(avgTot),{series:recs.map((r)=>Number(r.cache_hit_rate_pct||0)),seriesColor:"var(--g-c3)"}],
["Autocompacts",fmtInt(ke.auto),"Pic "+fmtTokens(maxCtx)+(maxCtx>0?" ("+alerts+" al. / "+crits+" crit.)":""),{tone:_autoTone(ke.auto)||(crits>0?"error":(alerts>0?"warn":"")),badges:_compBadges(ke.auto,ke.manual)}]
].forEach(([l,v,s,o])=>kpiGrid.appendChild(renderMetricKpiCard(l,v,s,o)));
container.appendChild(kpiGrid);
if(Number(kpis.diaulos_peer_turns_total||0)>0){
const db=_d("notice actions-row");
_ap(db,_s("kpi-lbl","Diaulos :"),makeChip("Tours humain : "+fmtInt(kpis.total_user_turns||0),""),makeChip("Échanges pairs : "+fmtInt(kpis.diaulos_peer_turns_total||0),"accent"),Number(kpis.diaulos_sessions_count||0)>0?_s("mono",fmtInt(kpis.diaulos_sessions_count)+" sess."):null,Number(kpis.diaulos_pending_reply_count||0)>0?makeChip("Réponse attendue ("+fmtInt(kpis.diaulos_pending_reply_count)+")","warn"):null);
container.appendChild(db);
}
container.appendChild(_renderAxisAnalytics(met,scopedRecs,isNarrowed));
let wsRows=[];
if(!isNarrowed&&Array.isArray(met.by_project)&&met.by_project.length){
wsRows=met.by_project.map((p)=>({workspace:p.project||"(sans dépôt)",useful_tokens:Number(p.useful_tokens||0),sessions:p.sessions,share_pct:p.share_pct}));
}else if(!isNarrowed&&!scopedRecs.length&&Array.isArray(met.by_workspace)&&met.by_workspace.length){
wsRows=met.by_workspace.map((w)=>({workspace:w.workspace,useful_tokens:Number(w.useful_tokens||0),sessions:w.sessions,share_pct:w.share_pct}));
}else{
const pm=new Map();(scopedRecs||[]).forEach((r)=>{const p=String(r.project||r.repo||"(sans dépôt)"),c=pm.get(p)||{workspace:p,useful_tokens:0,sessions:0};c.useful_tokens+=_recUseful(r);c.sessions+=1;pm.set(p,c)});
const totU=Array.from(pm.values()).reduce((s,x)=>s+x.useful_tokens,0)||1;
wsRows=Array.from(pm.values()).sort((a,b)=>b.useful_tokens-a.useful_tokens).map((x)=>Object.assign({},x,{share_pct:(x.useful_tokens/totU)*100}));
}
const wsP=_sec(),wsH=_ph(),wsM=_ar();
_ap(wsM,makeChip(cnt+" session(s) unique(s)",""));
_ap(wsH,_pt("Par Dépôt"),wsM);_ap(wsP,wsH,renderWorkspaceBreakdown(wsRows,{limit:10}));container.appendChild(wsP);
}
function _sortRecords(records,mode){
const arr=(records||[]).slice();
if(mode==="useful_tokens")arr.sort((a,b)=>_recUseful(b)-_recUseful(a));
else if(mode==="max_context")arr.sort((a,b)=>Number(b.max_context_tokens||0)-Number(a.max_context_tokens||0));
else if(mode==="errors")arr.sort((a,b)=>(Number(b.error_steps||0)-Number(a.error_steps||0))||(Number(b.error_rate_pct||0)-Number(a.error_rate_pct||0)));
else if(mode==="latency")arr.sort((a,b)=>Number(b.latency_p95_ms||0)-Number(a.latency_p95_ms||0));
else arr.sort((a,b)=>String(b.ended_at||b.started_at||"").localeCompare(String(a.ended_at||a.started_at||"")));
return arr;
}
function _renderComparatorPanel(recs){
const list=Array.isArray(recs)?recs:[],panel=el("section","panel",null,{id:"g-metrics-comparator"}),head=_ph();
_ap(head,_pt("Comparateur A/B"),_actBtn("Fermer","toggle-compare"));panel.appendChild(head);
if(list.length<2){panel.appendChild(_emp("2 sessions enregistrées requises."));return panel}
const pick=(k,d)=>list.find((r)=>_recKey(r)===k||_cid(r)===k)||list[d];
const rA=pick(state.compareA,0),rB=pick(state.compareB,1),eA=_eff(rA),eB=_eff(rB),items=list.map((r)=>[_recKey(r),String(r.label||_cid(r)||_recKey(r))]),pr=_ar();
_ap(pr,_mkSel("g-cmp-a","Session A",items,_recKey(rA)),_mkSel("g-cmp-b","Session B",items,_recKey(rB)));panel.appendChild(pr);
const rows=[
["Efficacité %",eA.pct!=null?eA.pct:0,eB.pct!=null?eB.pct:0,fmtPct,1],["Tok/mut.",eA.tpm!=null?eA.tpm:0,eB.tpm!=null?eB.tpm:0,fmtTokens,0],
["Autocompacts",eA.auto,eB.auto,fmtInt,0],["Cache Hit",Number(rA.cache_hit_rate_pct||0),Number(rB.cache_hit_rate_pct||0),fmtPct,1],
["Contexte max",Number(rA.max_context_tokens||0),Number(rB.max_context_tokens||0),fmtTokens,0],["Tokens totaux",_recTot(rA),_recTot(rB),fmtTokens,0],
["Erreurs",Number(rA.error_steps||0),Number(rB.error_steps||0),fmtInt,0],["Durée",Number(_pick(rA.active_s,rA.wall_clock_s,rA.lifespan_s))||0,Number(_pick(rB.active_s,rB.wall_clock_s,rB.lifespan_s))||0,fmtDuration,0]
].map(([l,va,vb,f,hg])=>{const tr=el("tr"),df=vb-va,dTd=_td("num");_ap(tr,_td(null,l),_nm(f(va)),_nm(f(vb)));if(df===0)dTd.appendChild(_s("mono","0"));else{const good=hg?(df>0):(df<0);dTd.appendChild(makeChip((df>0?"+":"-")+f(Math.abs(df)),good?"ok":"warn"))}tr.appendChild(dTd);return tr});
panel.appendChild(_makeTable(["Indicateur","A","B","Delta (B - A)"],rows,[1,2,3]));return panel;
}
function _renderSessionInspector(agents,ag,idMap){
const pane=el("aside","drawer",null,{id:"g-session-inspector"});
if(!ag){
const head=_ph(),wsMap=new Map();head.appendChild(_pt("Synthèse agents ("+agents.length+")"));pane.appendChild(head);
agents.forEach((a)=>{if(!a)return;const ws=String(a.workspace||"workspace"),c=wsMap.get(ws)||{workspace:ws,useful_tokens:0,agents_count:0};c.useful_tokens+=(Number(a.input_tokens||0)+Number(a.output_tokens||0))||Number(a.useful_tokens||0);c.agents_count+=1;wsMap.set(ws,c)});
pane.appendChild(renderWorkspaceBreakdown(Array.from(wsMap.values()).sort((a,b)=>b.useful_tokens-a.useful_tokens),{limit:4}));return pane;
}
const errS=Number(_pick(ag.error_steps,ag.error_count))||0,anom=Number(_pick(ag.total_anomalies,errS))||0;
const agSt=(_lc(ag.status)==="error"||(ag.clean_termination===false&&errS>0)||ag.transcript_missing)?"error":(ag.clean_termination===false?"interrupted":"done");
const head=_ph(),tw=_ar();
_ap(tw,_pt(String(ag.role||ag.name||ag.id||"Agent")),renderStatusBadge(agSt),renderSourceBadge(ag.source||(Number(ag.depth)===0?"root":"")));
const gBtn=_actBtn("Vue globale","clear-session-agent");gBtn.addEventListener("click",()=>{state.sessionAgentId="__all__";_refreshSessionSlideOver()});
_ap(head,tw,gBtn);_ap(pane,head,renderFiliationLabel(ag,idMap),renderContextGauge(ag.max_context_tokens||0,ag.max_context_tokens||0,{label:"Pic contexte"}));
const agUse=(Number(ag.input_tokens||0)+Number(ag.output_tokens||0))||Number(ag.useful_tokens||0),dur=_agDur(ag);
const rows=[["Modèle",resolveAgentModel(ag)||"inconnu"],["Dépôt",String(ag.workspace||"—")],["Catégorie",ag.category?(ROLE_LABELS_FR[_lc(ag.category)]||String(ag.category)):"—"],["LLM / Outils",fmtInt(ag.llm_calls||0)+" LLM · Outils : "+fmtInt(resolveAgentToolCalls(ag))],["Tokens / Cache",fmtTokens(agUse)+" · "+fmtTokens(ag.cache_read_tokens||0)],["Durée",fmtDurPair(dur,ag.lifespan_s)]];
if(anom>0||errS>0)rows.push(["Anomalies",fmtInt(anom)+" ("+fmtInt(errS)+" err)"]);
if(_cid(ag))rows.push(["ID",_cid(ag)]);
pane.appendChild(_kvList(rows));
return pane;
}
function _slideHdr(title,extraBtns,closeAct){
const dH=_ph(),lt=_ar(),dB=_ar();
if(Array.isArray(state.slideStack)&&state.slideStack.length>1)lt.appendChild(_actBtn("← Retour","slideover-back"));
lt.appendChild(_pt(title));
(extraBtns||[]).forEach((b)=>b&&dB.appendChild(b));
dB.appendChild(_actBtn("Fermer",closeAct));
return _ap(dH,lt,dB);
}
function _populateSessionSlideOver(drawer,met,includeHeader){
if(state._lastDetailTarget!==state.sessionTarget){state._lastDetailTarget=state.sessionTarget;state.sessionAgentId="";state.sessionCollapsed={}}
const sd=state.sessionDetail,det=(sd&&sd.detail)||{},rec=(sd&&sd.record)||(met.records||[]).find((r)=>_recKey(r)===state.sessionTarget)||{};
const cid=_cid(sd)||_cid(rec),slug=String((sd&&sd.slug)||rec.detail_slug||state.sessionTarget||"");
const _vfPush=(u)=>_actBtn("Ouvrir .md","open-file",{"data-uri":u,"data-push":"1"});
if(includeHeader)drawer.appendChild(_slideHdr(String((sd&&sd.label)||rec.label||"Détail session"),[sd&&sd.report_md_uri?_vfPush(sd.report_md_uri):null],"close-session-detail"));
if(state.sessionDetailLoading){drawer.appendChild(_emp("Chargement..."));return}
const actRow=_ar(),dc=_liveDeltaCalls(rec),isArch=_lc((rec&&rec.status)||(sd&&sd.status)||"archived")!=="active";
const sessLbl=String((sd&&sd.label)||rec.label||""),uAttrs=_updAttrs(cid,slug||cid,sessLbl,slug),updBtn=_actBtn(_updLbl(dc),"metrics-cli-action",uAttrs,"btn-primary");
if(state.metricsActionInFlight)updBtn.disabled=true;
let roB=null;if(isArch&&(cid||slug)){roB=_actBtn("Reprendre en direct","metrics-cli-action",_cli("reopen",cid,slug||cid));if(state.metricsActionInFlight)roB.disabled=true}
const mdPushBtn=(met&&met.metrics_md_uri)?_actBtn("METRICS.md","open-file",{"data-uri":met.metrics_md_uri,"data-push":"1"}):null;
_ap(actRow,updBtn,(cid||slug)?_actBtn("Ouvrir cockpit","open-live-session",{"data-cid":cid||slug,"data-target":slug||cid}):null,roB,_actBtn("Éditer","toggle-session-edit",{},state.sessionEditOpen?"active":""),mdPushBtn,_actBtn("Supprimer","ask-remove-session",{"data-target":slug||cid},"btn-danger"),(!includeHeader&&sd&&sd.report_md_uri)?_vfPush(sd.report_md_uri):null);
drawer.appendChild(actRow);
const linkedAudits=(cid&&met&&met.audit_links_by_session&&Array.isArray(met.audit_links_by_session[cid]))?met.audit_links_by_session[cid]:[];
if(linkedAudits.length){
const la=_ar();la.appendChild(_s("kpi-lbl","Audits liés :"));
linkedAudits.slice(0,4).forEach((au)=>{if(!au)return;const aid=_audKey(au);if(aid)la.appendChild(_actBtn(String(au.title||aid),"read-audit",{"data-audit-id":aid,"data-push":"1"}))});
drawer.appendChild(la);
}
if(state.sessionDeleteConfirm&&state.pendingDeleteTarget===(slug||cid)){
drawer.appendChild(renderInlineConfirm({danger:true,message:"Supprimer session et rapports ?",confirmLabel:"Confirmer suppression",cancelLabel:"Annuler",confirmAttrs:Object.assign({"data-action":"metrics-cli-action"},_cli("remove",cid,slug||cid)),cancelAttrs:{"data-action":"cancel-remove-session"}}));
}
if(state.sessionEditOpen){
const form=el("form","panel",null,{id:"g-session-edit-form","data-target":slug||cid}),fB=_d("actions-row");form.appendChild(_d("kpi-lbl","Éditer la session"));
[["g-edit-label","Label",rec.label||""],["g-edit-project","Dépôt",rec.project||""],["g-edit-note","Note",rec.note||""]].forEach(([fid,ph,val])=>{const inp=el("input","input",null,{id:fid,type:"text",placeholder:ph,value:String(val),"aria-label":ph});inp.value=String(val);form.appendChild(inp)});
_ap(fB,el("button","btn btn-sm btn-primary","Sauvegarder",{type:"submit"}),_actBtn("Annuler","toggle-session-edit"));_ap(drawer,_ap(form,fB));
}
const isFallback=Boolean((sd&&(sd.source==="history_fallback"||sd.summary_only))||(det&&(det.source==="history_fallback"||det.summary_only)));
if(isFallback)drawer.appendChild(_d("notice info","history_fallback : synthèse métriques seule."));
const subTabs=_d("subtabs");[["summary","Synthèse"],["agents","Agents & Outils"],["diagnostic","Diagnostic"]].forEach(([id,l])=>subTabs.appendChild(_actBtn(l,"session-detail-sub",{"data-sub":id},state.sessionDetailSub===id?"active":"")));
const summary=det.summary||{},eff=det.efficiency_and_waste||{},agents=Array.isArray(det.agents)?det.agents:[],effM=_eff(det,summary,rec),effTop=_d("pill-list");
_compBadges(effM.auto,effM.man).forEach((b)=>effTop.appendChild(makeChip(b.label,b.tone)));
_ap(effTop,makeChip("Efficacité Token : "+(effM.pct!=null?fmtPct(effM.pct):"—"),effM.pct!=null?(effM.pct>=65?"ok":"warn"):""),effM.tpm!=null?makeChip(fmtTokens(effM.tpm)+" Tok/mut.",""):null);
_ap(drawer,subTabs,effTop);
const maxCtx=Number(_pick(eff.context_bloat&&eff.context_bloat.max_context_tokens_overall,det.max_context_tokens,rec.max_context_tokens))||0;
if(state.sessionDetailSub==="agents"){
if(!agents.length)drawer.appendChild(_d("empty","Aucun sous-agent."));
else{
drawer.appendChild(_d("kpi-sub mono",fmtInt(agents.length)+" agent(s)"));
const idMap={};agents.forEach((a)=>{if(!a)return;const l=String(a.role||a.name||a.type_name||_cid(a)||"");if(_cid(a)&&l)idMap[_cid(a)]=l;if(a.id&&l)idMap[String(a.id)]=l});
let selAg=null,selKey="";
if(state.sessionAgentId!=="__all__"){const tid=String(state.sessionAgentId||"");selAg=agents.find((a)=>a&&(String(a.id||"")===tid||_cid(a)===tid))||agents[0];if(selAg)selKey=String(selAg.id||_cid(selAg))}
_ap(drawer,_renderSessionInspector(agents,selAg,idMap),renderAgentTree(agents,{selectedId:selKey,collapsedIds:state.sessionCollapsed||{},sessionStartedAt:det.started_at||summary.started_at||rec.started_at||"",sessionLastTs:det.ended_at||summary.ended_at||rec.ended_at||"",selectAction:"select-session-agent",toggleAction:"toggle-session-tree",onSelect:(_a,k)=>{state.sessionAgentId=k;_refreshSessionSlideOver()},onToggle:(k)=>{state.sessionCollapsed=state.sessionCollapsed||{};state.sessionCollapsed[k]=!state.sessionCollapsed[k];_refreshSessionSlideOver()}}));
}
const byTool=(det.tool_usage&&det.tool_usage.by_tool)||{},tRows=Object.entries(byTool).map(([n,c])=>({label:n,value:typeof c==="object"?Number(c.calls||c.count||0):Number(c||0)})).filter((t)=>t.value>0).sort((a,b)=>b.value-a.value);
if(tRows.length)_ap(drawer,_pt("Outils utilisés"),_renderDistBars(tRows,{isTokens:false,limit:8}));
}else if(state.sessionDetailSub==="diagnostic"){
const dup=_pick(eff.duplicate_role_spawns&&eff.duplicate_role_spawns.duplicate_agent_count,rec.duplicate_spawns),rw=_pick(eff.rewind_waste&&eff.rewind_waste.rewind_calls,rec.rewind_calls),intr=_pick(eff.interrupted_agents&&eff.interrupted_agents.count,rec.interrupted_agents);
drawer.appendChild(_kvList([["Erreurs",fmtInt(_pick(summary.total_error_steps,rec.error_steps))+" ("+fmtPct(_pick(summary.error_rate_pct,rec.error_rate_pct))+")"],["Doublons",fmtInt(dup)],["Rewinds",fmtInt(rw)],["Interrompus",fmtInt(intr)],["Compactions",fmtInt(effM.comp)+" ("+fmtInt(effM.auto)+" auto · "+fmtInt(effM.man)+" /compact)"],["Raisonnement",fmtTokens(_pick(det.thinking_est_tokens,summary.thinking_est_tokens,rec.thinking_est_tokens))],["Pic contexte",fmtTokens(maxCtx)+(maxCtx>CTX_CRIT_TOKENS?" [Critique >200k]":(maxCtx>CTX_WARN_TOKENS?" [Alerte >128k]":""))],["Source",(sd&&sd.source)||"history"]]));
}else{
const inT=_pick(summary.input_tokens,rec.input_tokens),outT=_pick(summary.output_tokens,rec.output_tokens),caT=_pick(summary.cache_read_tokens,rec.cache_read_tokens),useful=(Number(inT)+Number(outT))||_recUseful(rec),sW=_opt(summary.wall_clock_s,rec.wall_clock_s,summary.lifespan_s,rec.lifespan_s),sA=_opt(summary.active_s,rec.active_s,summary.duration_s,rec.duration_s,sW),dia=_diaInfo(rec,det);
drawer.appendChild(renderContextGauge(maxCtx,maxCtx,{label:"Pic contexte"}));
const kvRows=[["Efficacité Token",(effM.pct!=null?fmtPct(effM.pct):"—")+" · "+(effM.tpm!=null?fmtTokens(effM.tpm)+" Tok/mut.":"—")],["Bascules & Spikes > 30k",fmtInt(effM.sw)+" basc. · "+fmtInt(effM.sp)+" spikes"+(effM.o250!=null?" · "+fmtPct(effM.o250)+" >= 250k":"")],["ID",cid||"—"],["Dépôt",rec.project||det.project||"—"],["Modèle",rec.primary_model||"—"],["Tokens utiles",fmtTokens(useful)+" (entrée "+fmtTokens(inT)+" · sortie "+fmtTokens(outT)+")"],["Cache lu",fmtTokens(caT)+" ("+fmtPct(_pick(summary.cache_hit_rate_pct,rec.cache_hit_rate_pct))+")"],["Appels / outils",fmtInt(_pick(summary.total_llm_calls,rec.llm_calls))+" / "+fmtInt(_pick(summary.total_tool_calls,rec.tool_calls))],["Durée / Parallèle",fmtDurPair(sA,sW)+" · "+Number(_pick(summary.parallelism_factor,rec.parallelism_factor,1)).toFixed(1)+"x"],["Latence p95",fmtLatency(_pick(det.latency_p95_ms,summary.latency_p95_ms,rec.latency_p95_ms))]];
if(effM.root!=null||effM.err.api_503||effM.err.hook_denial||effM.err.tool_error)kvRows.push(["Racine / Erreurs",(effM.root!=null?fmtPct(effM.root)+" · ":"")+_errLine(effM.err)]);
if(dia.total>0)kvRows.push(["Tours humain",fmtInt(dia.user_turns)],["Échanges pairs",fmtInt(dia.total)+" ("+fmtInt(dia.in_c)+" in · "+fmtInt(dia.out_c)+" out"+(dia.interruptions>0?" · "+fmtInt(dia.interruptions)+" interr.":"")+")"]);
drawer.appendChild(_kvList(kvRows));
if(dia.total>0&&dia.peers.length){
const dp=_sec(),dh=_ph(),dl=_d("pill-list"),pSet=new Set(dia.pending_peers.map(String));
_ap(dh,_pt("Pairs Diaulos"),dia.pending?makeChip("Réponse attendue","warn"):null);
dia.peers.slice(0,12).forEach((pr)=>{if(!pr||!pr.address)return;const ad=String(pr.address);dl.appendChild(makeChip(ad+(pr.kind==="remote"?" [distant]":"")+" · "+Number(pr.in_count||0)+" in / "+Number(pr.out_count||0)+" out",pSet.has(ad)?"warn":""))});
drawer.appendChild(_ap(dp,dh,dl));
}
if(rec.note)drawer.appendChild(_d("notice","Note : "+rec.note));
const ms=det.milestones||rec.milestones||{},sMode=_lc(det.session_mode||rec.session_mode||ms.session_mode||"cycle");
if(sMode==="continuous"&&Array.isArray(ms.phases)&&ms.phases.length&&typeof _renderContActivities==="function")drawer.appendChild(_renderContActivities(ms.phases,det.current_phase||rec.current_phase||"","",null,{ro:true,title:"Ventilation continue"}));
}
}
function _renderAuditMd(raw){
const box=_d("ws-list"),lines=String(raw||"").replace(/\r\n/g,"\n").split("\n");
box.style.gap="4px";
let inC=false,cBuf=[],ul=null;
const fUl=()=>{if(ul){box.appendChild(ul);ul=null}},fCode=()=>{const pre=el("pre","notice mono",cBuf.join("\n"));pre.style.whiteSpace="pre-wrap";pre.style.margin="4px 0";box.appendChild(pre);cBuf=[]};
lines.forEach((ln)=>{
if(/^\s*```/.test(ln)){fUl();if(inC){fCode();inC=false}else{inC=true;cBuf=[]}return}
if(inC){cBuf.push(ln);return}
const tr=ln.trim();if(!tr){fUl();return}
const hm=tr.match(/^(#{1,4})\s+(.+)$/);
if(hm){fUl();const lv=Math.min(4,hm[1].length+1),h=el("h"+lv,null,hm[2]);h.style.margin="6px 0 2px";box.appendChild(h);return}
const lm=tr.match(/^[-*]\s+(.+)$/);
if(lm){if(!ul){ul=el("ul");Object.assign(ul.style,{margin:"2px 0",paddingLeft:"18px"})}ul.appendChild(el("li",null,lm[1]));return}
fUl();const p=el("p","preview-text",tr);p.style.margin="2px 0";box.appendChild(p);
});
if(inC)fCode();fUl();
if(!box.children.length)box.appendChild(_d("empty","Contenu vide."));
return box;
}
function _populateAuditSlideOver(reader,includeHeader){
const ad=state.auditData;
if(includeHeader)reader.appendChild(_slideHdr((ad&&ad.title)?ad.title:"Lecture de l'audit",[ad&&ad.uri?_vf(ad.uri):null],"close-audit-reader"));
else if(ad&&ad.uri)reader.appendChild(_ap(_ar(),_vf(ad.uri)));
if(state.auditLoading){reader.appendChild(_d("empty","Chargement..."));return}
if(!ad||!ad.found){reader.appendChild(_d("notice warn",(ad&&ad.error)||"Audit introuvable."));return}
const meta=_d("actions-row");_ap(meta,ad.verdict?makeChip(ad.verdict,ad.verdict_tone||""):null,ad.workspace?makeChip(ad.workspace,"",true):null,ad.date?_s("mono",ad.date):null);
_ap(reader,meta,_renderAuditMd(ad.content||""));
}
function _populatePurgeSlideOver(drawer,met,includeHeader,curWs,scopedCount){
if(includeHeader)drawer.appendChild(_slideHdr("Vider les données",[],"close-metrics-purge"));
drawer.appendChild(_d("notice info","brain/ intact ; sessions masquées sauf activité."));
const totAll=Number((met&&met.total_records)!=null?met.total_records:scopedCount);
const cnts={workspace:scopedCount+" enr.",history:totAll+" total"};
_purgeScopes(curWs).forEach(([sc,lbl,desc])=>{
const box=_d("drawer"),hd=_ph(),lt=_ar(),btn=_actBtn("Purger","ask-metrics-purge",{"data-scope":sc},"btn-danger");if(state.metricsActionInFlight)btn.disabled=true;
_ap(box,_ap(hd,_ap(lt,_d("agent-role",lbl),makeChip(cnts[sc]||"","",true)),btn),_d("preview-text",desc),state.metricsPurgeScope===sc?renderInlineConfirm({danger:true,message:lbl+" ?",confirmLabel:"Confirmer purge",cancelLabel:"Annuler",confirmAttrs:{"data-action":"confirm-metrics-purge","data-scope":sc},cancelAttrs:{"data-action":"cancel-metrics-purge"}}):null);
drawer.appendChild(box);
});
}
function _syncMetricsSlideOver(container,met,curWs,scopedCount){
const hasHost=_hasSlideOverHost();let kind="",title="",renderFn=null;
if(state.metricsPurgeOpen){kind="purge";title="Vider les données";renderFn=(p,i)=>_populatePurgeSlideOver(p,met,i,curWs,scopedCount)}
else if(state.auditTarget||state.auditLoading){kind="audit";title=(state.auditData&&state.auditData.title)?state.auditData.title:"Lecture de l'audit";renderFn=(p,i)=>_populateAuditSlideOver(p,i)}
else if(state.sessionTarget){kind="session";const sd=state.sessionDetail,rec=(sd&&sd.record)||(met.records||[]).find((r)=>_recKey(r)===state.sessionTarget)||{};title=String((sd&&sd.label)||rec.label||"Détail session");renderFn=(p,i)=>_populateSessionSlideOver(p,met,i)}
if(renderFn){
if(hasHost){
const stack=Array.isArray(state.slideStack)?state.slideStack:(state.slideStack=[]);
const top=stack[stack.length-1];
if(kind==="session"&&stack.length>1&&top&&top._metricsKind==="markdown"){renderSlideOver();return}
const entry={_metricsKind:kind,title,render:(p)=>renderFn(p,false)};
if(kind==="audit"&&state._auditPushed&&stack.length>0){
if(top&&top._metricsKind==="audit")stack[stack.length-1]=entry;else stack.push(entry);
}else{
state.slideStack=[entry];
}
state.slideOver=state.slideStack[state.slideStack.length-1];
renderSlideOver();
}else{
const box=el("aside","slide-over");renderFn(box,true);container.appendChild(box);
}
}else if(hasHost&&state.slideOver&&state.slideOver._metricsKind){
state.slideStack=[];state.slideOver=null;renderSlideOver();
}
}
function _scrollToComparator(){
setTimeout(()=>{const cmp=typeof document!=="undefined"&&document.getElementById?document.getElementById("g-metrics-comparator"):null;if(cmp&&typeof cmp.scrollIntoView==="function")cmp.scrollIntoView({behavior:"smooth",block:"nearest"})},0);
}
function _renderSessionRow(r){
const target=_recKey(r),cid=_cid(r),isSel=state.sessionTarget===target,row=el("div","g-list-row panel-head"+(isSel?" selected":""));
row.style.cssText="padding:9px 12px;border-bottom:1px solid var(--g-border-soft)"+(isSel?";background:var(--g-accent-bg)":"");
const left=el("div",null,null,{role:"button",tabindex:"0","data-action":"open-session-detail","data-target":target});
left.style.cssText="display:flex;align-items:flex-start;gap:8px;flex:1 1 260px;min-width:0;cursor:pointer";
if(typeof CLICK_HANDLERS==="undefined")left.addEventListener("click",()=>{state.sessionTarget=target;if(typeof renderMetricsBodyOrFull==="function")renderMetricsBodyOrFull()});
const dot=el("span","tree-dot "+(r.status==="active"?"active":""));dot.style.marginTop="5px";
const info=_d(null);info.style.minWidth="0";
const titleLine=_d("pill-list"),maxCtx=Number(r.max_context_tokens||0),e=_eff(r),sMode=_lc(r.session_mode||(r.milestones&&r.milestones.session_mode)||"cycle"),isArchCard=_lc(r.status||"archived")!=="active",dia=_diaInfo(r);
titleLine.appendChild(_s("agent-role",String(r.label||cid||"Session")));
if(r.status==="active")titleLine.appendChild(makeChip("En cours","ok"));
if(maxCtx>CTX_CRIT_TOKENS)titleLine.appendChild(makeChip(">200k","error"));else if(maxCtx>CTX_WARN_TOKENS)titleLine.appendChild(makeChip(">128k","warn"));
if(sMode==="continuous")titleLine.appendChild(makeChip("Session continue","accent"));
if(e.auto>0||r.auto_compact_count!=null||r.efficiency!=null)titleLine.appendChild(makeChip("Autocompacts : "+fmtInt(e.auto),_autoTone(e.auto)));
if(e.man>0)titleLine.appendChild(makeChip("/compact : "+fmtInt(e.man),"accent"));
if(dia.total>0){titleLine.appendChild(makeChip("Diaulos · "+fmtInt(dia.peers.length||1)+" pair(s)","accent"));if(dia.pending)titleLine.appendChild(makeChip("Réponse attendue","warn"))}
if(r.primary_model)titleLine.appendChild(el("span","g-chip mono badge-model",shortModelName(r.primary_model)||String(r.primary_model),{title:String(r.primary_model)}));
if((Number(r.error_steps)||0)>0)titleLine.appendChild(makeChip(r.error_steps+" erreur(s)","error"));
const scopeLbl=(r.workspace&&r.project&&r.workspace!==r.project)?(r.workspace+" → "+r.project):(r.project||r.workspace||"(sans dépôt)");
const sub=_d("mono",scopeLbl+" · "+(sMode==="continuous"?"Continu":"Cycle")+" · "+fmtDate(r.ended_at||r.started_at));
info.appendChild(titleLine);info.appendChild(sub);
if(r.milestones&&Array.isArray(r.milestones.phases)&&r.milestones.phases.length){
const ps=r.milestones.phases,pt=ps.reduce((s,x)=>s+(Number(x.tokens)||0),0);
if(pt>0){const stp=_d("phase-strip");stp.style.marginTop="4px";ps.forEach((ph,i)=>{const v=Number(ph.tokens)||0;if(!v)return;const sg=_d("phase-seg",null,{title:String(ph.label||ph.id)+" : "+fmtTokens(v)+(ph.active_share_pct!=null?" ("+Math.round(ph.active_share_pct)+"% dur.)":"")});sg.style.width=Math.max(4,Math.round((v/pt)*100))+"%";sg.style.backgroundColor="var(--g-c"+((i%4)+1)+")";stp.appendChild(sg)});info.appendChild(stp)}
}
_ap(left,dot,info);
const right=_d("actions-row");right.style.justifyContent="flex-end";
const st=_d("agent-stats"),rW=_opt(r.wall_clock_s,r.lifespan_s),rD=_opt(r.active_s,r.duration_s,rW);
_ap(st,_s("num","Rendement : "+(e.pct!=null?fmtPct(e.pct):"—")),_s("num","Tok/mut. : "+(e.tpm!=null?fmtTokens(e.tpm):"—")),_s("num","Tokens : "+fmtTokens(_recTot(r)),{title:"Utiles : "+fmtTokens(_recUseful(r))}),_s("num","Cache : "+fmtPct(r.cache_hit_rate_pct||0)),_s("num","Contexte : "+fmtTokens(maxCtx)),dia.total>0?_s("num","Tours humain : "+fmtInt(dia.user_turns)):null,dia.total>0?_s("num","Échanges pairs : "+fmtInt(dia.total)+" ("+fmtInt(dia.in_c)+" in / "+fmtInt(dia.out_c)+" out)"):null,(Number(rD||0)>0||Number(rW||0)>0)?_s("num",fmtDurPair(rD,rW)):null);
const acts=_d("actions-row"),dc=_liveDeltaCalls(r),lbl=r.label?String(r.label):"",sl=r.detail_slug?String(r.detail_slug):"";
let roB=null;if(isArchCard&&(cid||target)){roB=_actBtn("Reprendre en direct","metrics-cli-action",_cli("reopen",cid,target));if(state.metricsActionInFlight)roB.disabled=true}
_ap(acts,_actBtn("Détail","open-session-detail",{"data-target":target},"btn-primary"),(cid||target)?_actBtn("Ouvrir cockpit","open-live-session",{"data-cid":cid||target,"data-target":target}):null,roB,_actBtn(_updLbl(dc),"metrics-cli-action",_updAttrs(cid,target,lbl,sl)));
if(state.compareOpen)[["A",state.compareA],["B",state.compareB]].forEach(([s,cur])=>{const b=_actBtn(s,"pin-compare",{"data-slot":s,"data-target":target,title:"Session "+s,"aria-label":"Comparer "+s+" : "+(lbl||target)},cur===target?"active":"");b.addEventListener("click",_scrollToComparator);acts.appendChild(b)});
_ap(right,st,acts);
return _ap(row,left,right);
}
function _renderActiveSessionsBanner(met,ws,repo){
const ps=(met&&met.pending_states)||{},rawA=Array.isArray(met&&met.active_sessions)?met.active_sessions:(Array.isArray(ps.active_sessions)?ps.active_sessions:null);
const allAct=rawA||(met&&met.active_captures&&typeof met.active_captures==="object"?Object.entries(met.active_captures).map(([c,v])=>Object.assign({conversation_id:c},v||{})):[]);
const act=allAct.filter((s)=>_matchesWs(s,ws,met)&&_matchesRepo(s,repo,met));
if(!act.length)return null;
const b=_d("notice info",null,{id:"g-metrics-active-banner"}),r=_ph(),lt=_ar(),rt=_ar();
_ap(lt,_s("kpi-lbl","Sessions actives ("+act.length+")"),makeChip("Hors KPIs archivés","accent"));
act.slice(0,4).forEach((s)=>{const c=_cid(s),e=_eff(s);_ap(rt,makeChip(String((s&&s.label)||(c?c.slice(0,8):"Active"))+(s&&s.project?" · "+s.project:""),_autoTone(e.auto)||"ok"),e.auto>0?makeChip("Autocompacts : "+fmtInt(e.auto),_autoTone(e.auto)):null,c?_actBtn("Ouvrir cockpit","open-live-session",{"data-cid":c,"data-target":c}):null)});
return _ap(b,_ap(r,lt,rt));
}
function _renderMetricsSessions(container,met,scopedRecs){
const q=String(state.metricsQ||"").trim(),list=scopedRecs.filter((r)=>_matchesQuery(r,q));
const totalM=Number(met.total_matching!=null&&scopedRecs.length===(met.records||[]).length?met.total_matching:list.length);
const curLim=Number((met.filters&&met.filters.limit)||(typeof state!=="undefined"&&state.metricsLimit)||100);
if(met.truncated)container.appendChild(_d("notice warn","Liste tronquée à 450 Ko ("+list.length+" / "+totalM+"). Affinez les filtres."));
if(state.compareOpen)container.appendChild(_renderComparatorPanel(list));
const sorted=_sortRecords(list,state.metricsSort);
if(!sorted.length){container.appendChild(renderEmptyState("Aucune session dans cette vue.",1));return}
const grp=el("div","g-list-group panel",null,{"data-ux-id":"historique.list"});
grp.style.cssText="padding:0;gap:0;overflow:hidden";
sorted.forEach((r)=>grp.appendChild(_renderSessionRow(r)));
container.appendChild(grp);
if(list.length||totalM>0){
const pg=_d("pagination-bar");pg.appendChild(_s("mono",list.length+" / "+totalM+" session(s)"));
if(totalM>list.length&&!met.truncated){
if(curLim<500){const lb=_actBtn("Charger plus (+100)","metrics-load-more",{},"btn-primary");if(state.metricsActionInFlight)lb.disabled=true;pg.appendChild(lb)}
else pg.appendChild(_s("kpi-sub","Plafond 500 atteint."));
}
container.appendChild(pg);
}
}
const _audModelsTxt=(lm)=>{const pm=(lm&&Array.isArray(lm.primary_models))?lm.primary_models:[];return pm.length?pm.slice(0,3).map((m)=>(shortModelName(m.model)||m.model)+" ("+Math.round(Number(m.share_pct||0))+"%)").join(" · "):"Aucun modèle lié"};
function _renderAuditComparator(audits){
const wrap=_d("drawer"),hd=_ph(),pr=_ar(),pick=(k,d)=>audits.find((a)=>_audKey(a)===k)||audits[d];
const aA=pick(state.auditCompareA,audits.length>1?1:0),aB=pick(state.auditCompareB,0),items=audits.map((a)=>[_audKey(a),(a.date?a.date+" · ":"")+String(a.title||_audKey(a))]);
_ap(pr,_s("kpi-lbl","Réf A"),_mkSel("g-audit-cmp-a","Réf A",items,_audKey(aA)),_s("kpi-lbl","Cible B"),_mkSel("g-audit-cmp-b","Cible B",items,_audKey(aB)));
_ap(wrap,_ap(hd,_pt("Comparateur d'Audits A vs B"),pr));
const lmA=(aA&&aA.linked_metrics)||{},lmB=(aB&&aB.linked_metrics)||{};
const aT=Number(lmA.avg_tokens_per_session||0),bT=Number(lmB.avg_tokens_per_session||0),aU=Number(lmA.avg_useful_tokens_per_session||0),bU=Number(lmB.avg_useful_tokens_per_session||0),aC=Number(lmA.avg_cache_hit_rate_pct||0),bC=Number(lmB.avg_cache_hit_rate_pct||0);
const pct=(x,y)=>x>0?Math.round(((y-x)/x)*100):(y>0?100:0),dT=pct(aT,bT),dU=pct(aU,bU),dC=+(bC-aC).toFixed(1),ks=_d("kpi-strip");
[["Moy. tokens / sess.",fmtTokens(aT)+" → "+fmtTokens(bT),(dT>0?"+":"")+dT+" %",dT<=0?"ok":"warn"],
["Moy. utiles / sess.",fmtTokens(aU)+" → "+fmtTokens(bU),(dU>0?"+":"")+dU+" %",dU<=0?"ok":"warn"],
["Cache Hit",fmtPct(aC)+" → "+fmtPct(bC),(dC>=0?"+":"")+dC+" pts",dC>=0?"ok":"warn"],
["Sessions liées",fmtInt(lmA.sessions_count||0)+" vs "+fmtInt(lmB.sessions_count||0),"Moyenne",""]
].forEach(([l,v,s,t])=>ks.appendChild(renderMetricKpiCard(l,v,s,t)));
const mb=_d("notice actions-row");_ap(mb,_s("kpi-lbl","Modèles dominants :"),makeChip("A : "+_audModelsTxt(lmA),""),_s("mono","→"),makeChip("B : "+_audModelsTxt(lmB),"accent"));
_ap(wrap,ks,mb);
const cA=lmA.by_category||{},cB=lmB.by_category||{},cats=Array.from(new Set(Object.keys(cA).concat(Object.keys(cB))));
if(cats.length){
const mx=Math.max(...cats.flatMap((c)=>[Number((cA[c]&&cA[c].avg_tokens_per_session)||0),Number((cB[c]&&cB[c].avg_tokens_per_session)||0)]),1),db=_d("ws-list");
cats.forEach((c,i)=>{const eA=cA[c]||{},eB=cB[c]||{};db.appendChild(renderAbCompareRow(String(eB.label||eA.label||ROLE_LABELS_FR[c]||c),Number(eA.avg_tokens_per_session||0),Number(eB.avg_tokens_per_session||0),mx,fmtTokens,{color:"var(--g-c"+((i%6)+1)+")"}))});
wrap.appendChild(db);
}else wrap.appendChild(_d("kpi-sub","Aucune ventilation par catégorie."));
return wrap;
}
function _renderMetricsAudits(container,met,scopedAuds){
const q=String(state.metricsQ||"").trim(),audits=scopedAuds.filter((a)=>_matchesQuery(a,q,[a.verdict,a.excerpt]));
const ap=_sec(),ah=_ph();ap.appendChild(_ap(ah,_pt("Audits ("+audits.length+")")));
if(met.index_audit){
const ic=_d("notice"),r=_ph(),bs=_ar();
_ap(bs,_actBtn("Lire","read-audit",{"data-audit-id":met.index_audit.audit_id||met.index_audit.rel_path},"btn-primary"),met.index_audit.uri?_vf(met.index_audit.uri):null);
ap.appendChild(_ap(ic,_ap(r,_s(null,"Index : "+(met.index_audit.title||met.index_audit.rel_path)),bs)));
}
if(!audits.length){ap.appendChild(renderEmptyState("Aucun audit agent dans audits/agents/.",1));container.appendChild(ap);return}
if(audits.length>=2){
const det=_mkFold("Comparateur d'Audits A vs B",_renderAuditComparator(audits),{id:"g-audit-cmp-fold"});
if(state.auditCompareOpen){det.open=true;det.setAttribute("open","")}
det.firstChild.appendChild(makeChip(state.auditCompareOpen?"Ouvert":"Replié","accent"));
det.addEventListener("toggle",()=>{state.auditCompareOpen=Boolean(det.open)});ap.appendChild(det);
}
const grid=_d("grid-cards");
audits.forEach((a)=>{
const aid=_audKey(a),lm=a.linked_metrics||{},card=el("article","agent-card"),hd=_d("agent-head"),pills=_d("pill-list"),acts=_ar();
_ap(hd,_d("agent-role",String(a.title||a.rel_path||"Audit")),makeChip(a.verdict||"—",a.verdict_tone||""));
[a.workspace||"workspace",a.date||"—",fmtBytes(a.size_bytes)].forEach((v)=>pills.appendChild(makeChip(String(v),"",true)));
if(lm.sessions_count>0)pills.appendChild(makeChip(lm.sessions_count+" sess. · moy "+fmtTokens(lm.avg_tokens_per_session||0),"accent"));
_ap(acts,_actBtn("Lire","read-audit",{"data-audit-id":aid},"btn-primary"),a.uri?_vf(a.uri):null);
if(audits.length>=2)[["A",state.auditCompareA],["B",state.auditCompareB]].forEach(([sl,cur])=>{const b=_actBtn(sl,"pin-audit-compare",{"data-slot":sl,"data-audit-id":aid,title:"Audit "+sl,"aria-label":"Comparer comme "+sl},cur===aid?"active":"");b.addEventListener("click",()=>{state.auditCompareOpen=true});acts.appendChild(b)});
grid.appendChild(_ap(card,hd,pills,a.excerpt?_d("preview-text",String(a.excerpt)):null,acts));
});
container.appendChild(_ap(ap,grid));
}
function renderMetricsContent(container){
const met=state.metrics;if(!met){container.appendChild(_emp("Chargement..."));return}
const wsList=_metricsWorkspaces(met),curWs=_activeMetricsWs(met),curRepo=_activeMetricsRepo();
const scopedRecs=_scopeRecords(met,curWs,curRepo),scopedAuds=_scopeAudits(met,curWs,curRepo,scopedRecs);
const totalM=Number(met.total_matching!=null&&scopedRecs.length===(met.records||[]).length?met.total_matching:scopedRecs.length);
const sub=state.metricsSub==="sessions"?"sessions":(state.metricsSub==="audits"?"audits":"overview");
const _reRender=()=>{const b=document.getElementById("g-metrics-content");if(b){clearNode(b);renderMetricsContent(b)}};
const wireFallback=(node,fn)=>{if(typeof CLICK_HANDLERS==="undefined"&&node)node.addEventListener("change",fn)};

// Étage 1 : Workspace selector + compteur + METRICS.md + Maintenance ⋯
const t1=_sec(),t1r=_ph(),t1l=_ar(),t1a=_ar();
t1.setAttribute("data-ux-id","historique.scope");t1a.style.position="relative";
const wsItems=wsList.map((w)=>[w,w+(met.default_workspace&&_lc(w)===_lc(met.default_workspace)?" (courant)":"")]);
const wsSel=_mkSel("g-metrics-ws","Choisir le workspace",wsItems.length?wsItems:[["","(aucun workspace)"]],curWs);
wireFallback(wsSel,()=>{state.metricsWorkspace=wsSel.value||"";state.metricsRepo="all";state.metricsProject="";_reRender()});
_ap(t1l,_s("kpi-lbl","Workspace"),wsSel,_s("kpi-sub mono",totalM+" session(s) · "+scopedAuds.length+" audit(s)"));
const mdBtn=_actBtn("METRICS.md","open-file",met.metrics_md_uri?{"data-uri":met.metrics_md_uri}:{});
if(!met.metrics_md_uri)mdBtn.disabled=true;
const maintBtn=_actBtn("Maintenance ⋯","toggle-metrics-menu",{"aria-expanded":state.metricsMenuOpen?"true":"false"});
if(typeof CLICK_HANDLERS==="undefined")maintBtn.addEventListener("click",()=>{state.metricsMenuOpen=!state.metricsMenuOpen;_reRender()});
_ap(t1a,mdBtn,maintBtn);
if(state.metricsMenuOpen){
const menu=_d("panel"),prgBtn=_actBtn("Vider les données","open-metrics-purge",{},"btn-danger");
menu.style.cssText="position:absolute;right:0;top:34px;z-index:20;min-width:180px;padding:6px;box-shadow:0 8px 24px rgba(0,0,0,.32)";
if(state.metricsActionInFlight)prgBtn.disabled=true;
if(typeof CLICK_HANDLERS==="undefined")prgBtn.addEventListener("click",()=>{state.metricsMenuOpen=false;state.metricsPurgeOpen=true;_reRender()});
menu.appendChild(prgBtn);t1a.appendChild(menu);
}
container.appendChild(_ap(t1,_ap(t1r,t1l,t1a)));

// Étage 2 : Sous-onglets Sessions (N) · Synthèse · Audits (M)
const t2=_d("actions-row",null,{"data-ux-id":"historique.tabs"}),st=_d("subtabs",null,{role:"tablist","aria-label":"Sections Historique"});
[["sessions","Sessions ("+totalM+")",sub==="sessions"],["overview","Synthèse",sub==="overview"],["audits","Audits ("+scopedAuds.length+")",sub==="audits"]].forEach(([id,l,a])=>st.appendChild(el("button","btn"+(a?" active":""),l,{type:"button",role:"tab","aria-selected":a?"true":"false","data-action":"metrics-sub","data-sub":id})));
container.appendChild(_ap(t2,st));

// Étage 3 : Filtre Dépôt (tous par défaut, sur les 3 sous-onglets) + recherche / tri / Comparer A/B / Index audits / Réinitialiser
const t3=_sec(),t3r=_ph(),t3l=_ar(),t3a=_ar();
t3.setAttribute("data-ux-id","historique.filters");
const repos=_metricsReposForWs(met,curWs),repoSel=_mkSel("g-metrics-project","Filtrer par dépôt",[["all","Tous les dépôts"]].concat(repos.map((r)=>[r,r])),curRepo);
wireFallback(repoSel,()=>{state.metricsRepo=repoSel.value||"all";state.metricsProject="";_reRender()});
_ap(t3l,_s("kpi-lbl","Dépôt"),repoSel);
if(sub==="sessions"||sub==="audits"){
const [sw,qi]=_mkSearch("g-metrics-q",sub==="audits"?"Rechercher un audit...":"Rechercher une session...",state.metricsQ,"Rechercher dans l'historique");
if(typeof CLICK_HANDLERS==="undefined")qi.addEventListener("input",()=>{state.metricsQ=qi.value||""});
t3l.appendChild(sw);
}
if(sub==="sessions"){
const sortSel=_mkSel("g-metrics-sort","Tri technique",[["date","Récentes"],["useful_tokens","Tokens utiles"],["max_context","Pic contexte"],["errors","Erreurs"],["latency","Latence p95"]],state.metricsSort);
wireFallback(sortSel,()=>{state.metricsSort=sortSel.value||"date"});
t3l.appendChild(sortSel);
_ap(t3a,_actBtn(state.compareOpen?"Fermer Comparer":"Comparer A/B","toggle-compare",{"aria-pressed":state.compareOpen?"true":"false",title:"Mode Comparer A/B"},state.compareOpen?"active":""));
}else if(sub==="audits"){
_ap(t3a,_actBtn(state.auditCompareOpen?"Fermer Comparer":"Comparer A/B","toggle-audit-compare",{"aria-pressed":state.auditCompareOpen?"true":"false"},state.auditCompareOpen?"active":""),met.index_audit?_actBtn("Index audits","read-audit",{"data-audit-id":met.index_audit.audit_id||met.index_audit.rel_path}):null);
}
const hasF=Boolean(curRepo!=="all"||state.metricsQ||(sub==="sessions"&&state.metricsSort!=="date"));
if(hasF){
const rstBtn=el("button","btn btn-sm btn-primary","Réinitialiser",{id:"g-metrics-reset",type:"button"});
rstBtn.addEventListener("click",()=>{
state.metricsRepo="all";state.metricsProject="";state.metricsQ="";state.metricsSort="date";state.metricsLimit=100;
if(typeof document!=="undefined"&&document.getElementById)[["g-metrics-project","all"],["g-metrics-q",""],["g-metrics-sort","date"]].forEach(([i,v])=>{const n=document.getElementById(i);if(n)n.value=v});
if(typeof loadMetricsState==="function"&&state.hostCaps&&state.hostCaps.serverTools)loadMetricsState(false,true);
else if(typeof renderActiveView==="function")renderActiveView();
else if(typeof renderMetricsBodyOrFull==="function")renderMetricsBodyOrFull();
});
t3a.appendChild(rstBtn);
}
container.appendChild(_ap(t3,_ap(t3r,t3l,t3a)));

const actB=_renderActiveSessionsBanner(met,curWs,curRepo);if(actB)container.appendChild(actB);
if(sub==="sessions")_renderMetricsSessions(container,met,scopedRecs);
else if(sub==="audits")_renderMetricsAudits(container,met,scopedAuds);
else _renderMetricsOverview(container,met,scopedRecs);
_syncMetricsSlideOver(container,met,curWs,totalM);
}
function renderMetricsUnifiedView(container){
const body=el("div","ws-list",null,{id:"g-metrics-content"});
body.style.gap="10px";renderMetricsContent(body);container.appendChild(body);
}
if(typeof document!=="undefined"&&typeof document.addEventListener==="function"){
const _deferRefMet=()=>setTimeout(()=>{if(!state.slideOver&&typeof renderMetricsBodyOrFull==="function"&&document.getElementById("g-metrics-content"))renderMetricsBodyOrFull()},0);
document.addEventListener("click",(ev)=>{
const t=ev.target&&ev.target.closest?ev.target.closest("[data-action]"):null,act=t&&t.getAttribute("data-action");
if(act==="close-slideover"){if(!(String(t.className||"").includes("slide-over-backdrop")&&ev.target!==t)){_clearMetricsSlideState();_deferRefMet()}}
else if(act==="select-tab"&&t.getAttribute("data-tab")!=="metrics"&&(state.slideOver||state.sessionTarget||state.auditTarget||state.metricsPurgeOpen)){_clearMetricsSlideState();state.slideOver=null}
});
document.addEventListener("keydown",(ev)=>{if(ev.key==="Escape"&&state.slideOver&&(state.sessionTarget||state.auditTarget||state.metricsPurgeOpen)){_clearMetricsSlideState();_deferRefMet()}});
}
"""
