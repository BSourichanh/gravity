"""SEP-1865 bridge and state controller for the Gravity MCP App (100% stdlib, zero innerHTML)."""

from __future__ import annotations

APP_JS = r"""
const PROTOCOL_VERSION="2026-01-26",LIVE_POLL_MS=2000,RPC_TIMEOUT_MS=15000;
const state={hostCaps:{},hostCtx:{},layoutMode:"wide",overview:null,live:null,metrics:null,architect:null,moduleCache:{},moduleLoading:{},activeTab:"live",selectedWs:"",selectedAtelier:"",livePhaseFilter:"",liveSearchQ:"",liveUi:{paused:false,selectedSessionId:"",selectedAgentId:"",collapsedAgents:{},breakdownOpen:false,eventFilter:"",actionInFlight:false,lastUpdatedAt:"",fullConversation:false},metricsWorkspace:"",_metricsHydratedWs:"",metricsRepo:"all",metricsProject:"",metricsQ:"",metricsLimit:100,metricsAxis:"model",metricsSub:"overview",metricsSort:"date",metricsActionInFlight:false,metricsMenuOpen:false,metricsPurgeOpen:false,metricsPurgeScope:"",compareOpen:false,compareA:"",compareB:"",auditCompareOpen:false,auditCompareA:"",auditCompareB:"",architectSub:"projects",sessionTarget:"",sessionDetail:null,sessionDetailLoading:false,sessionDetailSub:"summary",sessionEditOpen:false,sessionDeleteConfirm:false,pendingDeleteTarget:"",auditTarget:"",auditData:null,auditLoading:false,_auditPushed:false,slideStack:[],slideOver:null,toast:null,loading:true,hasToolResult:false,inflight:{},reqSeq:{}};
let rpcId=1,fallbackTimer=null,livePollTimer=null,freshnessTimer=null,metricsSearchTimer=null,globalSearchTimer=null,toastTimer=null,lastTabsKey="",resizeObs=null,colorMedia=null,colorMediaHandler=null,slideOverOpener=null,busyCount=0;
const pendingRpc=new Map(),byId=(id)=>document.getElementById(id),attr=(n,k)=>(n&&n.getAttribute&&n.getAttribute(k))||"";
const escCss=(v)=>(typeof CSS!=="undefined"&&typeof CSS.escape==="function")?CSS.escape(String(v)):String(v).replace(/["\\]/g,"\\$&");
const postToHost=(p)=>window.parent.postMessage(p,"*"),sendNotification=(m,p)=>postToHost({jsonrpc:"2.0",method:m,params:p||{}});
const sendRequest=(m,p,ms)=>new Promise((resolve,reject)=>{
const id=rpcId++,to=Math.max(100,Number(ms)||RPC_TIMEOUT_MS);
const timer=setTimeout(()=>{if(pendingRpc.has(id)){pendingRpc.delete(id);reject(new Error("Délai dépassé ("+m+")"))}},to);
pendingRpc.set(id,{resolve,reject,timer});
postToHost({jsonrpc:"2.0",id,method:m,params:p||{}});
});
const callServerTool=(name,args)=>sendRequest("tools/call",{name,arguments:args||{}});

function cleanupResources(){
[fallbackTimer,metricsSearchTimer,globalSearchTimer,toastTimer].forEach((t)=>{if(t)clearTimeout(t)});
[livePollTimer,freshnessTimer].forEach((t)=>{if(t)clearInterval(t)});
fallbackTimer=null;livePollTimer=null;freshnessTimer=null;metricsSearchTimer=null;globalSearchTimer=null;toastTimer=null;
pendingRpc.forEach((e)=>{if(e&&e.timer)clearTimeout(e.timer);if(e&&typeof e.reject==="function")e.reject(new Error("Ressource démontée"))});
pendingRpc.clear();
if(resizeObs&&typeof resizeObs.disconnect==="function"){resizeObs.disconnect();resizeObs=null}
if(colorMedia&&colorMediaHandler){if(colorMedia.removeEventListener)colorMedia.removeEventListener("change",colorMediaHandler);else if(colorMedia.removeListener)colorMedia.removeListener(colorMediaHandler);colorMediaHandler=null}
state.inflight={};busyCount=0;
}
function syncBusyUi(){
const busy=busyCount>0,rb=byId("g-refresh-btn"),main=byId("g-content");
if(rb){rb.disabled=busy;rb.setAttribute("aria-busy",busy?"true":"false");rb.textContent=busy?"Chargement…":"Rafraîchir"}
if(main)main.setAttribute("aria-busy",busy?"true":"false");
[["g-live-session","live"],["g-metrics-ws","metrics"],["g-metrics-project","metrics"],["g-arch-ws","architect"]].forEach(([id,ch])=>{const n=byId(id);if(n)n.setAttribute("aria-busy",state.inflight[ch]?"true":"false")});
}
function syncNavOverflow(){
const nb=byId("g-tablist"),nm=byId("g-nav-main");
if(!nb||!nm||!nb.classList||typeof nb.classList.toggle!=="function")return;
nb.classList.toggle("overflow",(nm.scrollWidth||0)>(nm.clientWidth||0)+2&&((nm.scrollLeft||0)+(nm.clientWidth||0)<(nm.scrollWidth||0)-2));
}
function updateLayoutMode(){
const prev=state.layoutMode,ctx=state.hostCtx||{},dm=String(ctx.displayMode||"").toLowerCase(),root=byId("root");
const w=(ctx.containerDimensions&&Number(ctx.containerDimensions.width))||(root&&root.clientWidth)||window.innerWidth||0;
const mode=((w>0&&w<760)||dm.includes("aux")||dm.includes("compact"))?"compact":"wide";
state.layoutMode=mode;document.documentElement.dataset.layout=mode;if(root)root.dataset.layout=mode;
syncNavOverflow();
if(prev==="compact"&&mode==="wide"&&state.slideOver&&state.slideOver._liveAgent){state.slideOver=null;renderSlideOver()}
}
function captureFocusAndScroll(){
const act=document.activeElement,sc={},insp=byId("g-live-inspector"),evBox=insp&&insp.querySelector?insp.querySelector(".inspector-events"):null;
if(evBox)sc["g-live-inspector"]=evBox.scrollTop||0;
return{scrollX:window.scrollX||0,scrollY:window.scrollY||0,scrollers:sc,id:(act&&act.id)||"",action:attr(act,"data-action"),target:attr(act,"data-target"),tab:attr(act,"data-tab"),agentId:attr(act,"data-agent-id"),phase:attr(act,"data-phase"),evKind:attr(act,"data-ev-kind"),selStart:(act&&typeof act.selectionStart==="number")?act.selectionStart:null,selEnd:(act&&typeof act.selectionEnd==="number")?act.selectionEnd:null};
}
const _focus=(n)=>{if(n&&typeof n.focus==="function"){try{n.focus({preventScroll:true})}catch(_){n.focus()}}};
function restoreFocusAndScroll(snap){
if(!snap)return;
if(snap.scrollers&&snap.scrollers["g-live-inspector"]!=null){const i=byId("g-live-inspector"),b=i&&i.querySelector?i.querySelector(".inspector-events"):null;if(b)b.scrollTop=snap.scrollers["g-live-inspector"]}
let t=snap.id?byId(snap.id):null;
if(!t&&snap.action){
let s='[data-action="'+escCss(snap.action)+'"]';
if(snap.target)s+='[data-target="'+escCss(snap.target)+'"]';
if(snap.tab)s+='[data-tab="'+escCss(snap.tab)+'"]';
if(snap.agentId)s+='[data-agent-id="'+escCss(snap.agentId)+'"]';
if(snap.phase)s+='[data-phase="'+escCss(snap.phase)+'"]';
if(snap.evKind!==undefined&&snap.evKind!=="")s+='[data-ev-kind="'+escCss(snap.evKind)+'"]';
if(document.querySelector)try{t=document.querySelector(s)}catch(_){t=null}
}
if(t&&t!==document.activeElement&&typeof t.focus==="function"){_focus(t);if(snap.selStart!==null&&typeof t.setSelectionRange==="function"){try{t.setSelectionRange(snap.selStart,snap.selEnd!==null?snap.selEnd:snap.selStart)}catch(_){}}}
if(typeof window.scrollTo==="function")window.scrollTo(snap.scrollX,snap.scrollY);
}
function renderToast(){
const slot=byId("g-toast-slot");if(!slot)return;clearNode(slot);if(!state.toast)return;
const t=el("div","toast"+(state.toast.isError?" error":""));t.appendChild(el("span",null,state.toast.msg));
const btns=el("div","actions-row");
if(typeof state.toast.retry==="function")btns.appendChild(el("button","btn btn-sm btn-primary","Réessayer",{type:"button","data-action":"retry-toast"}));
btns.appendChild(el("button","btn btn-sm","OK",{type:"button","data-action":"close-toast"}));
t.appendChild(btns);slot.appendChild(t);
}
function showToast(msg,isError,opts){
if(toastTimer){clearTimeout(toastTimer);toastTimer=null}
state.toast={msg:String(msg||""),isError:Boolean(isError),retry:(opts&&typeof opts.retry==="function")?opts.retry:null};renderToast();
if(!isError)toastTimer=setTimeout(()=>{state.toast=null;toastTimer=null;renderToast()},3500);
}
function applyHostContext(ctx){
if(!ctx||typeof ctx!=="object")return;state.hostCtx=Object.assign({},state.hostCtx,ctx);
if(ctx.theme==="light"||ctx.theme==="dark"){document.documentElement.dataset.theme=ctx.theme;document.documentElement.style.colorScheme=ctx.theme}
else if(!document.documentElement.dataset.theme&&window.matchMedia&&window.matchMedia("(prefers-color-scheme: light)").matches){document.documentElement.dataset.theme="light"}
const vars=ctx.styles&&ctx.styles.variables;
if(vars&&typeof vars==="object"){const st=document.documentElement.style;for(const[k,v]of Object.entries(vars))if(typeof k==="string"&&k.startsWith("--")&&typeof v==="string")st.setProperty(k,v)}
const fCss=ctx.styles&&ctx.styles.css&&ctx.styles.css.fonts;
if(typeof fCss==="string"&&fCss.trim()){let s=byId("g-host-fonts");if(!s){s=el("style",null,null,{id:"g-host-fonts"});document.head.appendChild(s)}s.textContent=fCss}
updateLayoutMode();
}
function extractStructured(res){
if(!res||typeof res!=="object")return null;
if(res.structuredContent&&typeof res.structuredContent==="object")return res.structuredContent;
if(Array.isArray(res.content))for(const b of res.content)if(b&&b.type==="text"&&typeof b.text==="string"&&b.text.trim().startsWith("{")){try{return JSON.parse(b.text)}catch(_){}}
return null;
}
function getActiveTabObj(){const tabs=(state.overview&&state.overview.tabs)||[];return tabs.find((t)=>t.id===state.activeTab)||tabs[0]||{id:"live",kind:"live",label:"Session"}}
function resolveInitialTab(view,moduleId){
const tabs=(state.overview&&state.overview.tabs)||[],v=String(view||"live").toLowerCase();
if(v==="module"&&moduleId){const m=tabs.find((t)=>t.module_id===moduleId||t.id===moduleId);if(m)return m.id}
if(v==="workflow"||v==="live"){const m=tabs.find((t)=>t.id==="live"||t.kind==="live");return m?m.id:"live"}
if(v==="metrics"||v==="architect"||v==="overview"){const m=tabs.find((t)=>t.id===v||t.kind===v);if(m)return m.id}
const d=tabs.find((t)=>t.id==="live"||t.kind==="live");return d?d.id:((tabs[0]&&tabs[0].id)||"live");
}
function applyInitialMetricsSub(raw){
const s=String(raw||"").trim().toLowerCase();
if(s==="pending")state.metricsSub="sessions";
else if(s==="compare"){state.metricsSub="sessions";state.compareOpen=true}
else if(s==="overview"||s==="sessions"||s==="audits")state.metricsSub=s;
}
function _syncMetricsWsFromPayload(met){
if(!met||typeof met!=="object")return;
const wsList=Array.isArray(met.workspaces)?met.workspaces:[];
const fWs=String((met.filters&&met.filters.workspace)||"").trim();
if(!state.metricsWorkspace){
state.metricsWorkspace=fWs||String(met.default_workspace||wsList[0]||"");
}else if(wsList.length&&!wsList.some((w)=>String(w||"").toLowerCase()===String(state.metricsWorkspace||"").toLowerCase())){
state.metricsWorkspace=fWs||String(met.default_workspace||wsList[0]||state.metricsWorkspace);
}
}
function hydrateInitialPayload(sc){
if(!sc||typeof sc!=="object")return;
if(sc.overview&&typeof sc.overview==="object")state.overview=sc.overview;else if(sc.doctor&&sc.tabs)state.overview=sc;
if(sc.live&&typeof sc.live==="object"){state.live=sc.live;state.liveUi.lastUpdatedAt=new Date().toISOString()}
const initWs=typeof sc.initial_workspace==="string"?sc.initial_workspace.trim():"";
const initRepo=typeof sc.initial_repo==="string"?sc.initial_repo.trim():"";
const initProj=typeof sc.initial_project==="string"?sc.initial_project.trim():"";
if(initWs)state.metricsWorkspace=initWs;
if(initRepo){state.metricsRepo=initRepo;state.metricsProject=""}
else if(initProj){state.metricsProject=initProj;if(!state.metricsRepo||state.metricsRepo==="all")state.metricsRepo=initProj}
if(sc.metrics&&typeof sc.metrics==="object"){
state.metrics=sc.metrics;
const fWs=String((sc.metrics.filters&&sc.metrics.filters.workspace)||"").trim();
let crossWs=false;
if(!initWs&&(initRepo||initProj)){
const tgt=(initRepo||initProj).toLowerCase();
const rbw=sc.metrics.repos_by_workspace;
const wsMatches=(rbw&&typeof rbw==="object")?Object.keys(rbw).filter((w)=>Array.isArray(rbw[w])&&rbw[w].some((r)=>String(r||"").toLowerCase()===tgt)):[];
if(wsMatches.length===1)state.metricsWorkspace=wsMatches[0];
else if(fWs)state.metricsWorkspace=fWs;
else{state.metricsWorkspace="";crossWs=true}
}
if(!crossWs)_syncMetricsWsFromPayload(sc.metrics);
state._metricsHydratedWs=(!fWs&&(initWs||initRepo||initProj))?String(state.metricsWorkspace||""):"";
}
if(sc.architect&&typeof sc.architect==="object")state.architect=sc.architect;
if(typeof sc.initial_ws==="string")state.selectedWs=sc.initial_ws;
if(typeof sc.initial_atelier==="string")state.selectedAtelier=sc.initial_atelier;
applyInitialMetricsSub(sc.initial_metrics_sub);
if(sc.module_info&&sc.module_info.module_id)state.moduleCache[sc.module_info.module_id]=sc.module_info;
state.activeTab=resolveInitialTab(sc.initial_view,sc.initial_module_id);
if(typeof sc.initial_target==="string"&&sc.initial_target){
if(state.activeTab==="live")state.liveUi.selectedSessionId=sc.initial_target;
else if(state.activeTab==="metrics"){state.metricsSub="sessions";state.sessionTarget=sc.initial_target}
}
state.loading=false;ensureActiveTabLoaded(false);render();
if(state.activeTab==="metrics"&&state.sessionTarget&&!state.sessionDetail&&state.hostCaps.serverTools)openSessionDetail(state.sessionTarget);
}
async function runChannel(ch,silent,fn){
if(!state.hostCaps.serverTools||(silent&&state.inflight[ch]))return;
const seq=(state.reqSeq[ch]||0)+1;state.reqSeq[ch]=seq;state.inflight[ch]=true;
if(!silent)busyCount++;
syncBusyUi();
try{return await fn(seq)}finally{
if(state.reqSeq[ch]===seq)state.inflight[ch]=false;
if(!silent)busyCount=Math.max(0,busyCount-1);
syncBusyUi();
}
}
const isStale=(ch,seq)=>state.reqSeq[ch]!==seq;
function loadChannelState(ch,tool,args,silent,errLbl,onSc){
return runChannel(ch,silent,async(seq)=>{
const retry=()=>loadChannelState(ch,tool,args,false,errLbl,onSc);
try{
const res=await callServerTool(tool,args);if(isStale(ch,seq))return;
const sc=extractStructured(res);
if(res&&res.isError){
const txt=(sc&&(sc.error||sc.message))||(res.content&&res.content[0]&&res.content[0].text)||"Erreur serveur";
if(!silent)showToast(errLbl+" : "+txt,true,{retry});
return;
}
if(sc&&sc.changed!==false&&!sc.unchanged)onSc(sc);
}catch(err){if(!silent)showToast(errLbl+" : "+err.message,true,{retry})}finally{if(ch==="overview")state.loading=false}
});
}
const _sig=(s,o)=>(s&&o&&o.signature)||"";
const loadOverview=(s)=>loadChannelState("overview","gravity_get_overview",{since_signature:_sig(s,state.overview)},s,"Erreur Système",(sc)=>{state.overview=sc;render()});
const loadMetricsState=(s,co)=>loadChannelState("metrics","gravity_get_metrics_state",{workspace:state.metricsWorkspace||"",repo:state.metricsRepo||"all",project:state.metricsProject||"",q:state.metricsQ||"",limit:state.metricsLimit||100,since_signature:_sig(s,state.metrics)},s,"Erreur Historique",(sc)=>{state.metrics=sc;state._metricsHydratedWs="";_syncMetricsWsFromPayload(sc);renderHeader();if(getActiveTabObj().kind==="metrics"){if(co&&byId("g-metrics-content"))renderMetricsBodyOrFull();else renderActiveView()}});
const loadLiveSession=(s)=>loadChannelState("live","gravity_get_live_session",{session_id:state.liveUi.selectedSessionId||"",ws:state.selectedWs||"",since_signature:_sig(s,state.live),include_events:true,full_conversation:Boolean(state.liveUi.fullConversation)},s,"Erreur Session",(sc)=>{state.live=sc;state.liveUi.lastUpdatedAt=new Date().toISOString();renderHeader();if(getActiveTabObj().kind==="live"){renderActiveView(Boolean(s));if(state.slideOver&&state.slideOver._liveAgent)openLiveInspectorSlideOver()}});
const loadArchitectState=(s)=>loadChannelState("architect","gravity_get_architect_state",{atelier:state.selectedAtelier||"",ws:state.selectedWs||"",since_signature:_sig(s,state.architect)},s,"Erreur Projets",(sc)=>{state.architect=sc;renderHeader();if(getActiveTabObj().kind==="architect")renderActiveView()});
function loadModuleInfo(mid,force){
if(!mid||(state.moduleCache[mid]&&!force))return;const ch="mod:"+mid;
return runChannel(ch,false,async(seq)=>{
state.moduleLoading[mid]=true;if(getActiveTabObj().module_id===mid)renderActiveView();
try{
const res=await callServerTool("gravity_get_module_info",{module_id:mid});if(isStale(ch,seq))return;
const sc=extractStructured(res);
if(sc)state.moduleCache[mid]=sc;else if(res&&res.isError)state.moduleCache[mid]={found:false,module_id:mid,error:(res.content&&res.content[0]&&res.content[0].text)||"Module introuvable"};
}catch(err){showToast("Erreur module : "+err.message,true,{retry:()=>loadModuleInfo(mid,true)})}finally{state.moduleLoading[mid]=false;if(getActiveTabObj().module_id===mid)renderActiveView()}
});
}
function openSubResource(ch,tool,args,loadKey,errLbl,onOk){
if(!state.hostCaps.serverTools){showToast("serverTools indisponible.",true);return}
return runChannel(ch,false,async(seq)=>{
state[loadKey]=true;renderMetricsBodyOrFull();
try{
const res=await callServerTool(tool,args);if(isStale(ch,seq))return;const sc=extractStructured(res);
if(res&&res.isError&&(!sc||!sc.found))showToast((sc&&sc.error)||(res.content&&res.content[0]&&res.content[0].text)||"Introuvable",true);
else if(sc)onOk(sc);
}catch(err){showToast(errLbl+" : "+err.message,true)}finally{if(!isStale(ch,seq)){state[loadKey]=false;renderMetricsBodyOrFull()}}
});
}
const _clrDel=()=>{state.sessionDeleteConfirm=false;state.pendingDeleteTarget=""};
function _clearSel(){state.sessionTarget="";state.sessionDetail=null;state.sessionDetailLoading=false;state.sessionEditOpen=false;state.metricsMenuOpen=false;state.metricsPurgeOpen=false;state.metricsPurgeScope="";state.auditTarget="";state.auditData=null;state.auditLoading=false;state._auditPushed=false;state.reqSeq.audit=(state.reqSeq.audit||0)+1;state.reqSeq.detail=(state.reqSeq.detail||0)+1;_clrDel();state.slideStack=[];state.slideOver=null}
function openSessionDetail(target){
if(!target)return;_clearSel();state.sessionTarget=target;
return openSubResource("detail","gravity_get_session_detail",{target},"sessionDetailLoading","Détail session",(sc)=>{state.sessionDetail=sc});
}
function openAuditReader(auditId,push){
if(!auditId)return;
if(push&&state.slideStack.length>0){state._auditPushed=true}
else{_clearSel()}
state.auditTarget=auditId;state.auditData=null;
return openSubResource("audit","gravity_read_audit",{path:auditId},"auditLoading","Lecture audit",(sc)=>{state.auditData=sc});
}
async function dispatchMetricsCliAction(params){
if(!state.hostCaps.serverTools){showToast("serverTools indisponible.",true);return}
const act=String((params&&params.action)||"");
state.metricsActionInFlight=true;state.liveUi.actionInFlight=true;renderActiveView();
try{
const res=await callServerTool("gravity_metrics_action",params),sc=extractStructured(res);
if((res&&res.isError)||(sc&&sc.ok===false)){
showToast((sc&&sc.message)||(res&&res.content&&res.content[0]&&res.content[0].text)||"Action échouée",true);
if(act==="purge"||act==="remove"||act==="record"){
if(act==="remove")_clearSel();
await loadMetricsState(false,false);if(getActiveTabObj().kind==="live")await loadLiveSession(false);
}
}else{
if(act==="purge"||act==="remove"){
_clearSel();state.live=null;
if(act==="purge"||(state.liveUi.selectedSessionId&&(state.liveUi.selectedSessionId===params.target||state.liveUi.selectedSessionId===params.conversation_id)))_resetLiveUi("");
}else if(act==="reopen"){const cid=(sc&&sc.conversation_id)||params.conversation_id||params.target||"";_clearSel();_resetLiveUi(cid);state.activeTab=resolveInitialTab("live");renderHeader()}
else if(act==="update-meta"){state.sessionEditOpen=false;const ns=(sc&&((sc.record&&sc.record.detail_slug)||sc.detail_slug))||"";if(ns)state.sessionTarget=ns}
showToast((sc&&sc.message)||"Action exécutée.",false);await loadMetricsState(false,false);
if(act==="purge"||act==="remove"||act==="reopen"||getActiveTabObj().kind==="live")await loadLiveSession(false);
else if(state.sessionTarget&&(act==="update"||act==="update-meta"))await openSessionDetail(state.sessionTarget);
}
}catch(err){showToast("Action Historique : "+err.message,true)}finally{state.metricsActionInFlight=false;state.liveUi.actionInFlight=false;renderActiveView();if(!state.slideOver)renderSlideOver()}
}
function _copyText(txt){
const s=String(txt||"");if(!s)return;
const ok=()=>showToast("Chemin copié.",false);
if(typeof navigator!=="undefined"&&navigator.clipboard&&typeof navigator.clipboard.writeText==="function")navigator.clipboard.writeText(s).then(ok,()=>showToast("Chemin : "+s,false));
else showToast("Chemin : "+s,false);
}
async function openMarkdownFile(uri,opts){
if(!uri){showToast("Fichier Markdown introuvable.",true);return}
const push=Boolean(opts&&opts.push);
if(!push){
try{const res=await sendRequest("com.google.antigravity/toggle-aux-pane",{tabType:"fileView",uri});if(res&&!res.isError)return}catch(_){}
}
if(!state.hostCaps.serverTools){showToast("Ouverture .md indisponible sur cette surface.",false);return}
try{
const res=await callServerTool("gravity_read_markdown_file",{uri}),sc=extractStructured(res);
if((res&&res.isError)||!sc||!sc.found){showToast((sc&&sc.error)||(res&&res.content&&res.content[0]&&res.content[0].text)||"Ouverture fichier refusée par l'hôte.",true);return}
const fp=String(sc.path||uri);
const entry={_metricsKind:"markdown",title:String(sc.title||"Fichier Markdown"),render:(p)=>{
const bar=el("div","actions-row");bar.appendChild(el("span","mono md-path",fp));
bar.appendChild(el("button","btn btn-sm","Copier le chemin",{type:"button","data-action":"copy-path","data-path":fp}));
p.appendChild(bar);
if(sc.truncated)p.appendChild(el("div","notice warn","Contenu tronqué à 128 Ko."));
const body=typeof _renderAuditMd==="function"?_renderAuditMd(sc.content||""):el("pre","notice mono",String(sc.content||""));
body.className=(body.className?body.className+" ":"")+"md-preview";p.appendChild(body);
}};
if(push&&state.slideStack.length>0)state.slideStack.push(entry);else state.slideStack=[entry];
state.slideOver=entry;renderSlideOver();
}catch(err){showToast("Ouverture .md : "+err.message,true)}
}
function renderMetricsBodyOrFull(){const b=byId("g-metrics-content");if(b&&typeof renderMetricsContent==="function"){const s=captureFocusAndScroll();clearNode(b);renderMetricsContent(b);restoreFocusAndScroll(s)}else renderActiveView()}
function ensureActiveTabLoaded(f){
const t=getActiveTabObj();
if(t.kind==="live"&&(f||!state.live))loadLiveSession(false);
else if(t.kind==="metrics"){
const curWs=String(state.metricsWorkspace||"").trim();
const fWs=String((state.metrics&&state.metrics.filters&&state.metrics.filters.workspace)||"").trim();
const needWs=Boolean(curWs&&fWs.toLowerCase()!==curWs.toLowerCase()&&String(state._metricsHydratedWs||"").toLowerCase()!==curWs.toLowerCase());
if(f||!state.metrics||(needWs&&!state.inflight.metrics))loadMetricsState(false,false);
}else if(t.kind==="architect"&&(f||!state.architect))loadArchitectState(false);
else if(t.kind==="generic"&&t.module_id&&(f||!state.moduleCache[t.module_id]))loadModuleInfo(t.module_id,Boolean(f));
}
function refreshCurrentTab(){
const t=getActiveTabObj();
if(t.kind==="live")loadLiveSession(false);else if(t.kind==="metrics")loadMetricsState(false,false);else if(t.kind==="architect")loadArchitectState(false);else if(t.kind==="generic"&&t.module_id)loadModuleInfo(t.module_id,true);else loadOverview(false);
}
function navigateTo(view,patch){
if(patch&&typeof patch==="object")Object.assign(state,patch);
state.slideStack=[];state.slideOver=null;state.activeTab=resolveInitialTab(view,patch&&patch.moduleId);
ensureActiveTabLoaded(Boolean(patch&&(patch.metricsWorkspace!==undefined||patch.metricsRepo!==undefined||patch.metricsProject!==undefined||patch.selectedAtelier!==undefined||patch.selectedWs!==undefined)));render();
}
function ensureShell(root){
if(byId("g-content"))return;clearNode(root);
const hd=el("header","shell-head",null,{id:"g-shell-head"}),tb=el("div","topbar"),br=el("div","brand");
br.appendChild(el("span","brand-dot ok",null,{id:"g-brand-dot"}));br.appendChild(el("span","brand-title","Gravity"));br.appendChild(el("span","brand-sub","Initialisation...",{id:"g-brand-sub"}));
tb.appendChild(br);
const navBox=el("div","nav-box",null,{id:"g-tablist",role:"tablist","aria-label":"Navigation Gravity"}),nm=el("nav","tabs nav-main",null,{id:"g-nav-main"});
nm.addEventListener("scroll",syncNavOverflow,{passive:true});
navBox.appendChild(nm);
tb.appendChild(navBox);tb.appendChild(el("div","nav-sys",null,{id:"g-nav-sys"}));
hd.appendChild(tb);root.appendChild(hd);
root.appendChild(el("div",null,null,{id:"g-toast-slot",role:"status","aria-live":"polite","aria-atomic":"true"}));
root.appendChild(el("main",null,null,{id:"g-content",role:"tabpanel"}));
root.appendChild(el("div",null,null,{id:"g-slideover"}));
if(typeof ResizeObserver==="function")try{if(resizeObs)resizeObs.disconnect();resizeObs=new ResizeObserver(updateLayoutMode);resizeObs.observe(root)}catch(_){}
}
function renderHeader(){
const ov=state.overview,doc=(ov&&ov.doctor)||{},tabs=(ov&&ov.tabs)||[{id:"live",kind:"live",label:"Session"}];
const dot=byId("g-brand-dot");if(dot)dot.className="brand-dot "+String(doc.status||"ok");
const sub=byId("g-brand-sub");if(sub)sub.textContent=ov?"":"Initialisation...";
const nb=byId("g-tablist"),nm=byId("g-nav-main"),ns=byId("g-nav-sys");if(!nm||!ns)return;
const tk=tabs.map((t)=>t.id+":"+(t.label||"")).join("|");
if(tk!==lastTabsKey){
lastTabsKey=tk;clearNode(nm);clearNode(ns);
if(nb){const oldSys=byId("g-tab-overview");if(oldSys&&oldSys.parentNode===nb)nb.removeChild(oldSys)}
let sys=null;
const mkTab=(t,cls)=>{const b=el("button",cls,null,{id:"g-tab-"+t.id,type:"button",role:"tab","aria-selected":"false","aria-controls":"g-content",tabindex:"-1","data-action":"select-tab","data-tab":t.id,"data-tab-kind":t.kind||""});b.appendChild(el("span",null,t.label||t.id));return b};
tabs.forEach((t)=>{
if(t.id==="overview"||t.kind==="core"){sys=t;return}
nm.appendChild(mkTab(t,"tab-btn"));
});
if(sys)(nb||ns).appendChild(mkTab(Object.assign({},sys,{label:sys.label||"Système"}),"tab-btn tab-sys"));
ns.appendChild(el("button","btn btn-sm","Rafraîchir",{id:"g-refresh-btn",type:"button","data-action":"refresh"}));
}
const lv=state.live,lErr=(lv&&lv.available&&lv.summary)?(Number(lv.summary.error_count)||Number(lv.summary.error_agents)||0):0;
const docSt=String(doc.status||"ok").toLowerCase(),sysTone=(docSt==="error"||Number(doc.invalid_count||0)>0)?"error":(docSt==="warn"?"warn":"ok");
document.querySelectorAll('[data-action="select-tab"]').forEach((b)=>{
const tid=attr(b,"data-tab"),tkind=attr(b,"data-tab-kind"),a=tid===state.activeTab;
b.setAttribute("aria-selected",a?"true":"false");b.setAttribute("tabindex",a?"0":"-1");
b.className="tab-btn"+(String(b.className||"").includes("tab-sys")?" tab-sys":"")+(a?" active":"");
Array.from(b.children||[]).forEach((c)=>{if(attr(c,"data-tab-ind")==="1"&&b.removeChild)b.removeChild(c)});
if(tkind==="live"&&lErr>0)b.appendChild(el("span","tab-badge error",lErr>99?"99+":String(lErr),{"data-tab-ind":"1","aria-label":lErr+" erreur(s)"}));
else if(tid==="overview"||tkind==="core")b.appendChild(el("span","tab-dot "+sysTone,null,{"data-tab-ind":"1","aria-hidden":"true"}));
});
const main=byId("g-content");if(main)main.setAttribute("aria-labelledby","g-tab-"+state.activeTab);
syncBusyUi();syncNavOverflow();
}
const _getFocusables=(root)=>{
if(!root||!root.querySelectorAll)return[];
return Array.from(root.querySelectorAll('button:not([disabled]),[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'));
};
function _popSlideOver(){
if(state.slideStack.length>1){
state.slideStack.pop();
const top=state.slideStack[state.slideStack.length-1]||null;
state.slideOver=top;
if(top&&top._metricsKind==="session"){state.auditTarget="";state.auditData=null;state._auditPushed=false}
renderSlideOver();
return;
}
_clearSel();renderSlideOver();
}
function renderSlideOver(){
const slot=byId("g-slideover");if(!slot)return;
const wasOpen=Boolean(slot.firstChild);
if(!state.slideOver){
state.slideStack=[];clearNode(slot);
if(wasOpen)_focus(slideOverOpener);
slideOverOpener=null;return;
}
if(!state.slideStack.length||state.slideStack[state.slideStack.length-1]!==state.slideOver)state.slideStack=[state.slideOver];
const stack=state.slideStack,top=stack[stack.length-1];
if(!wasOpen)slideOverOpener=document.activeElement||null;
clearNode(slot);
const bd=el("div","slide-over-backdrop",null,{"data-action":"close-slideover"}),p=el("aside","slide-over",null,{role:"dialog","aria-modal":"true","aria-labelledby":"g-slideover-title",tabindex:"-1"}),h=el("div","panel-head"),left=el("div","actions-row");
h.style.cssText="position:sticky;top:0;z-index:2;background:var(--g-bg);padding-bottom:8px;border-bottom:1px solid var(--g-border-soft)";
if(stack.length>1)left.appendChild(el("button","btn btn-sm","← Retour",{type:"button","data-action":"slideover-back"}));
left.appendChild(el("div","panel-title",String(top.title||"Détail"),{id:"g-slideover-title"}));
h.appendChild(left);
h.appendChild(el("button","btn btn-sm","Fermer",{type:"button","data-action":"close-slideover"}));
p.appendChild(h);if(typeof top.render==="function")top.render(p);bd.appendChild(p);slot.appendChild(bd);
if(!wasOpen){const fcs=_getFocusables(p);_focus(fcs[0]||p)}
}
function openLiveInspectorSlideOver(){
if(typeof _renderLiveInspector!=="function"||!state.live)return;
const slot=byId("g-slideover"),wasOpen=Boolean(slot&&slot.firstChild),snap=wasOpen?captureFocusAndScroll():null;
const lv=state.live,sel=lv.selected_session||{},agents=Array.isArray(lv.agents)?lv.agents:[];
const treeObj=buildAgentHierarchy(agents,{sessionStartedAt:sel.session_started_at||lv.session_started_at||"",sessionLastTs:sel.session_last_ts||lv.session_last_ts||""});
let ag=null;
if(state.liveUi.selectedAgentId!=="__all__"&&agents.length){
const tid=String(state.liveUi.selectedAgentId||"");
ag=agents.find((a)=>a&&(String(a.id||"")===tid||String(a.conversation_id||"")===tid))||null;
}
state.slideOver={_liveAgent:true,title:ag?String(ag.role||ag.id||"Inspecteur agent"):"Flux & Activité session",render:(p)=>{
p.appendChild(_renderLiveInspector(agents,ag,lv.recent_events||[],treeObj.idMap,{},Object.assign({},state.liveUi,{inSlideOver:true})));
}};
renderSlideOver();if(snap)restoreFocusAndScroll(snap);
}
function renderActiveView(fromPoll){
const main=byId("g-content");if(!main)return;
const t=getActiveTabObj(),liveUiArg=Object.assign({},state.liveUi,{phaseFilter:state.livePhaseFilter,searchQuery:state.liveSearchQ,compact:state.layoutMode==="compact"});
if((t.kind==="live"||t.kind==="workflow")&&typeof renderLiveView==="function"&&!(state.loading&&!state.overview)){
const tb=byId("g-live-toolbar"),bd=byId("g-live-body");
if(tb&&bd&&main.firstChild===tb){
const snap=captureFocusAndScroll();
renderLiveView(main,state.live,liveUiArg,{isPoll:Boolean(fromPoll)});
restoreFocusAndScroll(snap);
return;
}
}
const snap=captureFocusAndScroll();clearNode(main);
if(state.loading&&!state.overview)main.appendChild(el("div","empty","Connexion au serveur MCP Gravity..."));
else{
if(t.kind==="live"||t.kind==="workflow"){if(typeof renderLiveView==="function")renderLiveView(main,state.live,liveUiArg,{});else main.appendChild(el("div","empty","Vue Session indisponible."))}
else if(t.kind==="metrics"){if(typeof renderMetricsUnifiedView==="function")renderMetricsView(main);else main.appendChild(el("div","empty","Vue Historique indisponible."))}
else if(t.kind==="architect")renderArchitectView(main);
else if(t.kind==="generic")renderModuleView(main,t);
else renderOverviewView(main);
}
restoreFocusAndScroll(snap);
}
function render(){const r=byId("root");if(!r)return;updateLayoutMode();ensureShell(r);renderHeader();renderToast();renderActiveView();renderSlideOver()}
document.addEventListener("toggle",(ev)=>{if(ev&&ev.target&&ev.target.id==="g-live-breakdown")state.liveUi.breakdownOpen=Boolean(ev.target.open)},true);
document.addEventListener("submit",(ev)=>{const f=ev.target;if(!f||f.id!=="g-session-edit-form")return;ev.preventDefault();const v=(id)=>{const n=byId(id);return n?n.value:""};dispatchMetricsCliAction({action:"update-meta",target:attr(f,"data-target")||state.sessionTarget,label:v("g-edit-label"),project:v("g-edit-project"),note:v("g-edit-note")})});
const _resetLiveUi=(sid)=>{state.liveUi.selectedSessionId=sid||"";state.liveUi.selectedAgentId="";state.liveUi.collapsedAgents={};state.liveUi.fullConversation=false;state.livePhaseFilter=""};
const CLICK_HANDLERS={
"select-tab":(t)=>{const nt=attr(t,"data-tab")||"live";if(nt!==state.activeTab||(nt!=="metrics"&&(state.slideOver||state.sessionTarget||state.auditTarget||state.metricsPurgeOpen)))_clearSel();state.activeTab=nt;ensureActiveTabLoaded(false);render()},
"refresh":refreshCurrentTab,
"close-toast":()=>{state.toast=null;renderToast()},
"retry-toast":()=>{const fn=state.toast&&state.toast.retry;state.toast=null;renderToast();if(typeof fn==="function")fn()},
"close-slideover":(t,ev)=>{if(!(t.classList&&t.classList.contains("slide-over-backdrop")&&ev&&ev.target!==t)){_clearSel();renderSlideOver();if(byId("g-metrics-content"))renderMetricsBodyOrFull()}},
"slideover-back":()=>_popSlideOver(),
"nav-projects":()=>navigateTo("architect"),
"nav-history":(t)=>{const ws=attr(t,"data-workspace"),repo=attr(t,"data-repo")||attr(t,"data-project"),patch={metricsSub:"sessions"};if(ws)patch.metricsWorkspace=ws;if(repo){patch.metricsRepo=repo;patch.metricsProject=""}navigateTo("metrics",patch)},
"open-history":()=>navigateTo("metrics",{metricsSub:"sessions"}),
"toggle-live-pause":()=>{state.liveUi.paused=!state.liveUi.paused;renderActiveView()},
"select-live-agent":(t)=>{const aid=attr(t,"data-agent-id");if(!aid)return;if(state.layoutMode==="compact"){state.liveUi.selectedAgentId=aid;openLiveInspectorSlideOver();renderActiveView()}else{const cur=state.liveUi.selectedAgentId,ags=(state.live&&Array.isArray(state.live.agents))?state.live.agents:[],defId=(!cur&&ags[0])?String(ags[0].id||ags[0].conversation_id||""):"";state.liveUi.selectedAgentId=(cur===aid||(cur===""&&defId===aid))?"__all__":aid;renderActiveView()}},
"open-live-inspector":()=>{state.liveUi.selectedAgentId="__all__";openLiveInspectorSlideOver()},
"live-clear-agent":()=>{state.liveUi.selectedAgentId="__all__";if(state.slideOver&&state.slideOver._liveAgent)openLiveInspectorSlideOver();renderActiveView()},
"filter-live-events":(t)=>{state.liveUi.eventFilter=attr(t,"data-ev-kind")||"";if(state.slideOver&&state.slideOver._liveAgent)openLiveInspectorSlideOver();renderActiveView()},
"toggle-live-tree":(t)=>{const aid=attr(t,"data-agent-id");if(aid){state.liveUi.collapsedAgents[aid]=!state.liveUi.collapsedAgents[aid];renderActiveView()}},
"toggle-live-all":(t)=>{const ids=attr(t,"data-ids").split(",").filter(Boolean),anyCol=Object.values(state.liveUi.collapsedAgents||{}).some(Boolean);state.liveUi.collapsedAgents={};if(!anyCol)ids.forEach((id)=>{state.liveUi.collapsedAgents[id]=true});renderActiveView()},
"filter-live-phase":(t)=>{const p=attr(t,"data-phase");state.livePhaseFilter=(state.livePhaseFilter===p?"":p);renderActiveView()},
"live-metrics-action":(t)=>{const p={action:attr(t,"data-metrics-action")||"record",conversation_id:attr(t,"data-cid")},tg=attr(t,"data-target"),lbl=attr(t,"data-label"),sl=attr(t,"data-slug")||attr(t,"data-detail-slug");if(tg)p.target=tg;if(lbl)p.label=lbl;if(sl){p.slug=sl;p.detail_slug=sl}dispatchMetricsCliAction(p)},
"toggle-live-full":()=>{state.liveUi.fullConversation=!state.liveUi.fullConversation;loadLiveSession(false)},
"live-reset-session":()=>{_resetLiveUi("");loadLiveSession(false)},
"open-live-session":(t)=>{const cid=attr(t,"data-cid")||attr(t,"data-target");if(!cid)return;_clearSel();_resetLiveUi(cid);state.activeTab=resolveInitialTab("live");render();loadLiveSession(false)},
"metrics-load-more":()=>{state.metricsLimit=Math.min(500,(Number(state.metricsLimit)||100)+100);loadMetricsState(false,true)},
"metrics-axis":(t)=>{state.metricsAxis=attr(t,"data-axis")||"model";renderMetricsBodyOrFull()},
"metrics-sub":(t)=>{state.metricsSub=attr(t,"data-sub")||"overview";state.metricsMenuOpen=false;_clrDel();renderMetricsBodyOrFull()},
"toggle-metrics-menu":()=>{state.metricsMenuOpen=!state.metricsMenuOpen;renderMetricsBodyOrFull()},
"toggle-compare":()=>{state.compareOpen=!state.compareOpen;renderMetricsBodyOrFull()},
"toggle-audit-compare":()=>{state.auditCompareOpen=!state.auditCompareOpen;renderMetricsBodyOrFull()},
"pin-compare":(t)=>{const sl=attr(t,"data-slot"),tg=attr(t,"data-target");if(sl==="A")state.compareA=tg;else if(sl==="B")state.compareB=tg;state.compareOpen=true;renderMetricsBodyOrFull()},
"pin-audit-compare":(t)=>{const sl=attr(t,"data-slot"),aid=attr(t,"data-audit-id");if(sl==="A")state.auditCompareA=aid;else if(sl==="B")state.auditCompareB=aid;renderMetricsBodyOrFull()},
"open-session-detail":(t)=>{const tg=attr(t,"data-target");if(tg)openSessionDetail(tg)},
"close-session-detail":()=>{_clearSel();renderMetricsBodyOrFull()},
"session-detail-sub":(t)=>{state.sessionDetailSub=attr(t,"data-sub")||"summary";renderMetricsBodyOrFull()},
"toggle-session-edit":()=>{state.sessionEditOpen=!state.sessionEditOpen;renderMetricsBodyOrFull()},
"ask-remove-session":(t)=>{const tg=attr(t,"data-target")||state.sessionTarget;if(!tg)return;state.sessionDeleteConfirm=true;state.pendingDeleteTarget=tg;renderMetricsBodyOrFull()},
"cancel-remove-session":()=>{_clrDel();renderMetricsBodyOrFull()},
"open-metrics-purge":()=>{_clearSel();state.metricsPurgeOpen=true;renderMetricsBodyOrFull()},
"close-metrics-purge":()=>{_clearSel();renderMetricsBodyOrFull()},
"ask-metrics-purge":(t)=>{const sc=attr(t,"data-scope");if(sc){state.metricsPurgeScope=sc;renderMetricsBodyOrFull()}},
"cancel-metrics-purge":()=>{state.metricsPurgeScope="";renderMetricsBodyOrFull()},
"confirm-metrics-purge":(t)=>{const sc=attr(t,"data-scope"),ws=String((t&&t.dataset&&t.dataset.workspace)||attr(t,"data-workspace")||state.metricsWorkspace||"").trim();if(["workspace","history"].includes(sc))dispatchMetricsCliAction({action:"purge",scope:sc,workspace:sc==="workspace"?ws:"",confirm:true})},
"metrics-cli-action":(t)=>{const ca=attr(t,"data-cli-action"),ws=attr(t,"data-workspace"),cid=attr(t,"data-cid"),tg=attr(t,"data-target"),lbl=attr(t,"data-label"),sl=attr(t,"data-slug")||attr(t,"data-detail-slug"),p={action:ca,conversation_id:cid,target:tg||cid};if(ws)p.workspace=ws;if(lbl)p.label=lbl;if(sl){p.slug=sl;p.detail_slug=sl}if(ca==="remove")p.purge_reports=true;dispatchMetricsCliAction(p)},
"read-audit":(t)=>openAuditReader(attr(t,"data-audit-id"),attr(t,"data-push")==="1"),
"close-audit-reader":()=>{if(state._auditPushed)_popSlideOver();else{_clearSel();renderMetricsBodyOrFull()}},
"open-file":(t)=>openMarkdownFile(attr(t,"data-uri"),{push:attr(t,"data-push")==="1"}),
"copy-path":(t)=>_copyText(attr(t,"data-path")),
"architect-sub":(t)=>{state.architectSub=attr(t,"data-sub")||"projects";renderActiveView()}
};
document.addEventListener("click",(ev)=>{const t=ev.target&&ev.target.closest?ev.target.closest("[data-action]"):null;if(t){const fn=CLICK_HANDLERS[attr(t,"data-action")];if(fn)fn(t,ev)}});
document.addEventListener("keydown",(ev)=>{
const tgt=ev.target,ae=document.activeElement,tag=ae&&ae.tagName;
if(ev.key==="/"){
if(ev.ctrlKey||ev.metaKey||ev.altKey)return;
if(tag==="INPUT"||tag==="TEXTAREA"||tag==="SELECT"||(ae&&ae.isContentEditable))return;
const inp=byId("g-live-q")||byId("g-metrics-q")||(document.querySelector&&document.querySelector("[data-global-search]"));
if(inp&&typeof inp.focus==="function"){if(ev.preventDefault)ev.preventDefault();inp.focus()}
return;
}
if(ev.key==="Tab"&&state.slideOver){
const slot=byId("g-slideover"),dlg=slot&&slot.querySelector?slot.querySelector(".slide-over"):null;
if(dlg){
const fcs=_getFocusables(dlg);
if(!fcs.length){if(ev.preventDefault)ev.preventDefault();if(dlg.focus)dlg.focus();return}
const first=fcs[0],last=fcs[fcs.length-1],inside=dlg.contains?dlg.contains(ae):false;
if(ev.shiftKey&&(ae===first||!inside)){if(ev.preventDefault)ev.preventDefault();last.focus()}
else if(!ev.shiftKey&&(ae===last||!inside)){if(ev.preventDefault)ev.preventDefault();first.focus()}
}
return;
}
const tabEl=(tgt&&attr(tgt,"data-action")==="select-tab")?tgt:(ae&&attr(ae,"data-action")==="select-tab"?ae:null);
if(tabEl&&(ev.key==="ArrowRight"||ev.key==="ArrowLeft"||ev.key==="Home"||ev.key==="End")){
const all=Array.from(document.querySelectorAll?document.querySelectorAll('[data-action="select-tab"]'):[]),i=all.indexOf(tabEl);
if(i>=0&&all.length){
if(ev.preventDefault)ev.preventDefault();
const ni=ev.key==="Home"?0:(ev.key==="End"?all.length-1:(ev.key==="ArrowRight"?(i+1)%all.length:(i-1+all.length)%all.length));
const nx=all[ni];if(nx){CLICK_HANDLERS["select-tab"](nx);if(nx.focus)nx.focus()}
}
return;
}
if((ev.key==="Enter"||ev.key===" "||ev.key==="Spacebar")&&tgt&&tgt.tagName!=="BUTTON"&&tgt.tagName!=="A"&&tgt.tagName!=="INPUT"&&tgt.tagName!=="SELECT"&&tgt.tagName!=="TEXTAREA"){
const act=attr(tgt,"data-action"),fn=act?CLICK_HANDLERS[act]:null;
if(fn){if(ev.key!=="Enter"&&ev.preventDefault)ev.preventDefault();fn(tgt,ev);return}
}
if(ev.key!=="Escape")return;
if(state.slideOver){_clearSel();renderSlideOver();if(byId("g-metrics-content"))renderMetricsBodyOrFull()}else if(state.auditTarget){state.auditTarget="";state.auditData=null;renderMetricsBodyOrFull()}else if(state.sessionTarget){state.sessionTarget="";state.sessionDetail=null;renderMetricsBodyOrFull()}
});
const _chgMap={"g-metrics-sort":["metricsSort","date"],"g-cmp-a":["compareA",""],"g-cmp-b":["compareB",""],"g-audit-cmp-a":["auditCompareA",""],"g-audit-cmp-b":["auditCompareB",""]};
document.addEventListener("change",(ev)=>{
const n=ev.target;if(!n||!n.id)return;
if(n.id==="g-live-session"){_resetLiveUi(n.value||"");loadLiveSession(false)}
else if(n.id==="g-metrics-ws"){state.metricsWorkspace=n.value||"";state._metricsHydratedWs="";state.metricsRepo="all";state.metricsProject="";state.metricsLimit=100;_clearSel();loadMetricsState(false,true)}
else if(n.id==="g-metrics-project"){state.metricsRepo=n.value||"all";state.metricsProject="";state.metricsLimit=100;_clearSel();loadMetricsState(false,true)}
else if(n.id==="g-arch-ws"){state.selectedAtelier=n.value||"";loadArchitectState(false)}
else if(_chgMap[n.id]){const[k,d]=_chgMap[n.id];state[k]=n.value||d;renderMetricsBodyOrFull()}
});
document.addEventListener("input",(ev)=>{
const n=ev.target;if(!n)return;
if(n.id==="g-metrics-q"){state.metricsQ=n.value||"";state.metricsLimit=100;if(metricsSearchTimer)clearTimeout(metricsSearchTimer);metricsSearchTimer=setTimeout(()=>{metricsSearchTimer=null;loadMetricsState(false,true)},220);return}
if(n.id==="g-live-q"){state.liveSearchQ=n.value||"";if(globalSearchTimer)clearTimeout(globalSearchTimer);globalSearchTimer=setTimeout(()=>{globalSearchTimer=null;renderActiveView()},150);return}
if(attr(n,"data-global-search")==="1"){if(n.id==="g-arch-q")state.architectQ=n.value||"";if(globalSearchTimer)clearTimeout(globalSearchTimer);globalSearchTimer=setTimeout(()=>{globalSearchTimer=null;renderActiveView()},180)}
});
window.addEventListener("resize",updateLayoutMode);
window.addEventListener("message",(ev)=>{
if(!ev||(window.parent&&ev.source!==window.parent))return;
const m=ev.data;if(!m||typeof m!=="object")return;
if(m.id!==undefined&&m.id!==null&&pendingRpc.has(m.id)&&!m.method){const e=pendingRpc.get(m.id);pendingRpc.delete(m.id);if(e.timer)clearTimeout(e.timer);if(m.error)e.reject(new Error(m.error.message||JSON.stringify(m.error)));else e.resolve(m.result);return}
if(m.method==="ui/resource-teardown"){cleanupResources();if(m.id!==undefined&&m.id!==null)postToHost({jsonrpc:"2.0",id:m.id,result:{}});return}
if(m.id!==undefined&&m.id!==null&&m.method){postToHost(m.method==="ping"?{jsonrpc:"2.0",id:m.id,result:{}}:{jsonrpc:"2.0",id:m.id,error:{code:-32601,message:"Method not found"}});return}
if(m.method==="ui/notifications/host-context-changed")applyHostContext(m.params||{});
else if(m.method==="ui/notifications/tool-input"){
const a=(m.params&&m.params.arguments)||{};
if(typeof a.workspace==="string")state.metricsWorkspace=a.workspace.trim();if(typeof a.repo==="string")state.metricsRepo=a.repo.trim()||"all";if(typeof a.project==="string"){state.metricsProject=a.project.trim();if(!a.repo&&a.project.trim())state.metricsRepo=a.project.trim()}if(typeof a.ws==="string")state.selectedWs=a.ws.trim();if(typeof a.atelier==="string")state.selectedAtelier=a.atelier.trim();
applyInitialMetricsSub(a.metrics_sub);if(typeof a.view==="string"&&state.overview){state.activeTab=resolveInitialTab(a.view,a.module_id);render()}
}else if(m.method==="ui/notifications/tool-result"){
state.hasToolResult=true;if(fallbackTimer){clearTimeout(fallbackTimer);fallbackTimer=null}
const sc=extractStructured(m.params);if(sc)hydrateInitialPayload(sc);else loadOverview(false);
}else if(m.method==="ui/notifications/tool-cancelled"){state.loading=false;render()}
});
const isLiveArchived=()=>Boolean(state.live&&state.live.selected_session&&(state.live.selected_session.archived||state.live.selected_session.archive_only));
async function initBridge(){
try{
if(window.matchMedia){
colorMedia=window.matchMedia("(prefers-color-scheme: light)");
if(colorMedia){
colorMediaHandler=(e)=>{const ht=state.hostCtx&&state.hostCtx.theme;if(ht!=="light"&&ht!=="dark"){document.documentElement.dataset.theme=e.matches?"light":"dark";document.documentElement.style.colorScheme=e.matches?"light":"dark"}};
if(colorMedia.addEventListener)colorMedia.addEventListener("change",colorMediaHandler);
else if(colorMedia.addListener)colorMedia.addListener(colorMediaHandler);
}
}
const ver=(typeof APP_VERSION==="string"&&APP_VERSION)?APP_VERSION:"0.4.0";
const res=await sendRequest("ui/initialize",{appInfo:{name:"gravity",version:ver},appCapabilities:{},protocolVersion:PROTOCOL_VERSION});
state.hostCaps=(res&&res.hostCapabilities)||{};applyHostContext((res&&res.hostContext)||{});sendNotification("ui/notifications/initialized",{});
if(!state.hasToolResult)fallbackTimer=setTimeout(()=>{if(!state.hasToolResult&&state.hostCaps.serverTools){const p=loadOverview(false);if(p&&p.then)p.then(()=>{if(!state.hasToolResult&&state.overview)ensureActiveTabLoaded(false)})}else if(!state.hasToolResult){state.loading=false;render()}},450);
livePollTimer=setInterval(()=>{if(document.visibilityState==="visible"&&state.hostCaps.serverTools&&!state.inflight.live&&!state.liveUi.paused&&!isLiveArchived()&&getActiveTabObj().kind==="live")loadLiveSession(true)},LIVE_POLL_MS);
freshnessTimer=setInterval(()=>{if(document.visibilityState!=="visible"||!document.querySelectorAll||typeof fmtRelativeTime!=="function")return;document.querySelectorAll("[data-freshness]").forEach((n)=>{n.textContent=attr(n,"data-archive")==="1"?"Archivée (pause)":(attr(n,"data-paused")==="1"?"En pause":("Fraîcheur : "+fmtRelativeTime(attr(n,"data-ts"))))})},1000);
}catch(err){state.loading=false;showToast("Initialisation pont MCP App échouée : "+err.message,true)}
}
initBridge();
"""
