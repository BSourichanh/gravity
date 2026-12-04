"""Reusable pure DOM/SVG chart components and French formatters (100% stdlib, zero innerHTML)."""

from __future__ import annotations

CHARTS_JS = r"""
const CTX_WARN_TOKENS=128000,CTX_CRIT_TOKENS=200000;
function fmtTokens(n,u){const v=Math.max(0,Number(n)||0),t=v>=1e6?(v/1e6).toFixed(1).replace(".",",")+" M":(v>=1e3?Math.round(v/1e3)+" k":String(Math.round(v)));return u?t+" tokens":t}
function fmtDuration(sec){
if(sec===null||sec===undefined||sec==="")return"—";
const num=Number(sec);if(!isFinite(num)||num<0)return"—";
const s=Math.round(num);if(s<60)return s+" s";
const m=Math.floor(s/60),rs=s%60;if(m<60)return m+" min"+(rs?" "+String(rs).padStart(2,"0")+" s":"");
const h=Math.floor(m/60),rm=m%60;return h+" h"+(rm?" "+String(rm).padStart(2,"0")+" min":"");
}
const _opt=(...xs)=>{for(const x of xs)if(x!=null)return x},_pick=(...xs)=>{const v=_opt(...xs);return v!=null?v:0};
const _lc=(v)=>String(v||"").toLowerCase(),_cid=(o)=>String((o&&o.conversation_id)||""),_ap=(p,...xs)=>{xs.forEach((x)=>x&&p.appendChild(x));return p};
const _wallStr=(a,w)=>{const n=Number(w);return(w!=null&&w!==""&&isFinite(n)&&n-Number(a||0)>=5)?fmtDuration(n):""};
function fmtDurPair(a,w){const t=fmtDuration(a),m=_wallStr(a,w);return m?t+" (mural "+m+")":t}
function fmtPct(n){const v=Number(n);return isFinite(v)?v.toFixed(1).replace(".",",")+" %":"0,0 %"}
function fmtLatency(ms){if(ms===null||ms===undefined||ms==="")return"—";const v=Number(ms);return(!isFinite(v)||v<0)?"—":(v>=1e3?(v/1e3).toFixed(1).replace(".",",")+" s":Math.round(v)+" ms")}
function fmtRelativeTime(raw,nowMs){
if(!raw)return"—";const t=Date.parse(String(raw));if(!isFinite(t))return fmtDate(raw);
const d=Math.max(0,Math.round(((typeof nowMs==="number"?nowMs:Date.now())-t)/1e3));
return d<10?"à l'instant":(d<60?"il y a "+d+" s":(d<3600?"il y a "+Math.floor(d/60)+" min":"il y a "+Math.floor(d/3600)+" h"));
}
function fmtTimeHms(raw){const s=String(raw||""),m=s.match(/[T ](\d{2}:\d{2}:\d{2})/);return m?m[1]:fmtDate(raw)}
function resolveWorkspaceKind(ws,k){return _lc(k||(/-(workshop|studio)$/.test(_lc(ws))?"atelier":"code"))}
function _kvList(pairs){const kv=el("div","kv-grid");(Array.isArray(pairs)?pairs:[]).forEach(([k,v])=>_ap(kv,el("div","kv-k",k),el("div","mono",v)));return kv}
function _mkCtas(c){
const xs=c===1?[["Rafraîchir","refresh"]]:(c===2?[["Rafraîchir","refresh","btn-primary"]]:(Array.isArray(c)?c:(c?[c]:[]))),r=el("div","actions-row");
xs.forEach((x)=>{if(x){const[l,a,k,at]=Array.isArray(x)?x:[x.label,x.action,x.cls,x.attrs];if(l&&a)r.appendChild(_vb(l,a,at,k))}});
return r.children.length?r:null;
}
function renderEmptyState(msg,ctas){
const w=el("div","empty");w.appendChild(el("div",null,String(msg||"Aucune donnée.")));
const r=_mkCtas(ctas);if(r){r.style.justifyContent="center";r.style.marginTop="8px";w.appendChild(r)}return w;
}
function renderNoticeWithCta(msg,tone,ctas){
const w=el("div","notice"+(tone?" "+tone:"")),row=el("div","panel-head"),r=_mkCtas(ctas);
_ap(row,el("span",null,String(msg||"")),r);return _ap(w,row);
}
function makeChip(l,t,mono){
const k=t==="info"?"accent":(t==="crit"||t==="danger"?"error":String(t||""));
const c=el("span","g-chip"+(k?" "+k:"")+(mono?" mono":""));
if(k==="ok"||k==="warn"||k==="error")c.appendChild(el("span","g-chip-dot",null,{"aria-hidden":"true"}));
c.appendChild(el("span",null,String(l==null?"":l)));
return c;
}
function renderWorkspaceKindBadge(){return null}
function renderStatusBadge(st){const m={active:["Actif","ok"],waiting:["En attente","warn"],error:["Erreur","error"],interrupted:["Interrompu","warn"]}[_lc(st||"done")];return makeChip(m?m[0]:"Terminé",m?m[1]:"")}
function resolveAgentModel(ag){
if(!ag||typeof ag!=="object")return"";
const isU=(v)=>!v||_lc(v).trim()==="unknown";
const dir=ag.model?String(ag.model).trim():"";if(!isU(dir))return dir;
if(ag.by_model&&typeof ag.by_model==="object"){
let best="",bc=-1,bt=-1;
Object.entries(ag.by_model).forEach(([n,i])=>{const k=String(n||"").trim();if(isU(k))return;const c=Number((i&&i.calls)||0),t=Number((i&&i.input_tokens)||0)+Number((i&&i.output_tokens)||0);if(c>bc||(c===bc&&t>bt)){best=k;bc=c;bt=t}});
if(best)return best;
}
return"";
}
function shortModelName(raw){
let s=String(raw||"").trim().replace(/^models\//,"").replace(/-20\d{6}$/,"");
if(!s||_lc(s)==="unknown")return"";
s=s.replace(/^claude-(sonnet|opus|haiku)-(\d+)[-.](\d+).*$/i,(_,f,a,b)=>(f[0].toUpperCase()+_lc(f.slice(1))+" "+a+"."+b))
  .replace(/^gemini-(\d+(?:\.\d+)?)-([a-z0-9-]+?)(?:-preview)?$/i,(_,v,r)=>"G"+v+" "+r.replace(/-/g," "))
  .replace(/^claude-/i,"Claude ").replace(/-preview$/i,"");
return s.length>20?s.slice(0,19)+"…":s;
}
function resolveAgentToolCalls(ag){return(ag&&typeof ag==="object")?Math.max(0,Number(_pick(ag.tool_calls_total,ag.tool_calls))||0):0}
function renderSourceBadge(s){const k=_lc(s).trim();if(!k)return null;const m={root:["Racine","accent"],swarm:["Swarm",""],subagent:["Subagent",""],workflow:["Workflow",""]}[k];return makeChip(m?m[0]:String(s),m?m[1]:"")}
function renderFiliationLabel(ag,idMap){
if(!ag||typeof ag!=="object")return null;
const hasD=ag.depth!==null&&ag.depth!==undefined&&ag.depth!==""&&isFinite(Number(ag.depth)),d=hasD?Math.max(0,Math.round(Number(ag.depth))):null,pid=ag.parent_id?String(ag.parent_id):"";
const pn=ag.parent_name?String(ag.parent_name):(pid&&idMap&&idMap[pid]?String(idMap[pid]):(pid?pid.slice(0,8):""));
if(!pn&&d===null)return null;const p=[];if(pn)p.push("↳ "+pn);if(d!==null)p.push((!pn&&d>0?"↳ ":"")+"N"+d);return el("div","agent-filiation mono",p.join(" · "));
}
function renderSparkline(vals,opts){
const pts=(Array.isArray(vals)?vals:[]).map(Number).filter(isFinite);if(pts.length<2)return null;
const o=opts||{},w=76,h=22,mn=Math.min(...pts),mx=Math.max(...pts),sp=mx-mn||1;
const coords=pts.map((v,i)=>(2+(i/(pts.length-1))*(w-4)).toFixed(1)+","+(h-2-((v-mn)/sp)*(h-4)).toFixed(1));
const col=o.color||"var(--g-accent)",svg=svgEl("svg",{class:"sparkline",viewBox:"0 0 "+w+" "+h,role:"img","aria-label":o.label||"Tendance"});
svg.appendChild(svgEl("polyline",{fill:"none",stroke:col,"stroke-width":"1.6","stroke-linecap":"round","stroke-linejoin":"round",points:coords.join(" ")}));
const last=coords[coords.length-1].split(",");svg.appendChild(svgEl("circle",{cx:last[0],cy:last[1],r:"2.2",fill:col}));return svg;
}
function renderContextGauge(curT,maxT,opts){
const o=opts||{},cur=Math.max(0,Number(curT)||0),peak=Math.max(cur,Number(maxT)||0),lim=Math.max(CTX_CRIT_TOKENS,Number(o.limit)||CTX_CRIT_TOKENS),ref=cur>0?cur:peak;
const pct=Math.min(100,Math.round((ref/lim)*100)),lvl=ref>CTX_CRIT_TOKENS?"crit":(ref>CTX_WARN_TOKENS?"warn":"ok"),w=el("div","ctx-gauge"),h=el("div","ctx-gauge-head");
_ap(h,el("span",null,(o.label||"Contexte")+" : "+fmtTokens(cur)+(peak>cur?" (pic "+fmtTokens(peak)+")":"")),lvl==="crit"?makeChip("Critique >200k","error"):(lvl==="warn"?makeChip("Alerte >128k","warn"):el("span","mono",fmtPct(pct))));
const tr=el("div","ctx-track",null,{role:"progressbar","aria-valuenow":String(Math.round(ref)),"aria-valuemin":"0","aria-valuemax":String(lim)}),fl=el("div","ctx-fill "+lvl);
fl.style.width=pct+"%";return _ap(w,h,_ap(tr,fl));
}
function renderStackedBars(segs,opts){
const o=opts||{},items=(Array.isArray(segs)?segs:[]).filter((s)=>s&&Number(s.value)>0),tot=items.reduce((a,s)=>a+(Number(s.value)||0),0),w=el("div","stack-wrap");
if(o.title)w.appendChild(_ap(el("div","panel-head"),el("span","kpi-lbl",o.title),el("span","mono",fmtTokens(tot,true))));
if(!items.length||tot<=0){w.appendChild(el("div","empty",o.emptyLabel||"Aucune consommation mesurée."));return w}
const bar=el("div","stack-bar"),leg=el("div","stack-legend");
items.forEach((s,i)=>{
const v=Number(s.value)||0,pct=(v/tot)*100,col=s.color||("var(--g-c"+((i%6)+1)+")"),sl=el("div","stack-seg",null,{title:String(s.label||"")+" : "+fmtTokens(v,true)+" ("+fmtPct(pct)+")"});
sl.style.width=Math.max(1.5,pct).toFixed(2)+"%";sl.style.backgroundColor=col;bar.appendChild(sl);
const lg=el("span","legend-item"),dot=el("span","legend-dot");dot.style.backgroundColor=col;
leg.appendChild(_ap(lg,dot,el("span",null,String(s.label||"")+" : "+fmtTokens(v)+" ("+Math.round(pct)+"%)")));
});
return _ap(w,bar,leg);
}
function renderWorkspaceBreakdown(workspaces,opts){
const o=opts||{},rows=Array.isArray(workspaces)?workspaces.slice():[],w=el("div","ws-list");
if(!rows.length){w.appendChild(el("div","empty",o.emptyLabel||"Aucun dépôt détecté."));return w}
const mV=(r)=>Number(r.useful_tokens||r.tokens||r.total_tokens||0),mx=Math.max(...rows.map(mV),1);
rows.slice(0,o.limit||8).forEach((r,idx)=>{
const val=mV(r),pct=Math.max(val>0?4:0,Math.round((val/mx)*100)),row=el("div","ws-row"),hd=el("div","ws-row-head"),lt=el("div","ws-name-wrap");
const cnt=r.agents_count!=null?(r.agents_count+" agent(s)"):(r.sessions!=null?(r.sessions+(r.share_pct!=null?" sess.":" session(s)")):"");
lt.appendChild(el("span","mono",String(r.workspace||r.project||"workspace")));
const tr=el("div","ws-bar-track"),fl=el("div","ws-bar-fill");fl.style.width=pct+"%";fl.style.backgroundColor=idx===0?"var(--g-accent)":"var(--g-fg-sec)";
w.appendChild(_ap(row,_ap(hd,lt,el("span","mono num",fmtTokens(val)+(r.share_pct!=null?" ("+fmtPct(r.share_pct)+")":"")+(cnt?" · "+cnt:""))),_ap(tr,fl)));
});
return w;
}
const _autoTone=(a)=>a>=3?"error":(a>=1?"warn":"");
const _compBadges=(a,m)=>[{label:"Autocompacts : "+fmtInt(a),tone:_autoTone(a)},{label:"/compact : "+fmtInt(m),tone:m>0?"info":""}];
const _errLine=(eb)=>"API 503 : "+fmtInt((eb&&eb.api_503)||0)+" · Hooks : "+fmtInt((eb&&eb.hook_denial)||0)+" · Outils : "+fmtInt((eb&&eb.tool_error)||0);
function _eff(o,f,g){
const e=[o,f,g].map((x)=>x&&x.efficiency).find((x)=>x&&typeof x==="object")||{};
const q=(k)=>_opt(o&&o[k],e[k],f&&f[k],g&&g[k]),p=(k)=>{const v=q(k);return v!=null?v:0},a=Number(p("auto_compact_count"))||0,m=Number(p("manual_compact_count"))||0,t=Number(e.total_new_tokens)||0,mt=Number(e.mutation_count)||0,o2=q("turns_over_250k_pct"),rt=q("root_token_share_pct");
return{auto:a,man:m,comp:Number(p("compaction_count"))||(a+m),pct:e.efficiency_pct!=null?Number(e.efficiency_pct):(t>0?+((Number(e.productive_new_tokens)||0)/t*100).toFixed(1):null),tpm:e.new_tokens_per_mutation!=null?Number(e.new_tokens_per_mutation):(mt>0&&t>0?Math.round(t/mt):null),sw:Number(p("model_switch_count"))||0,sp:Number(p("cache_spike_count"))||0,o250:o2!=null?Number(o2):null,root:rt!=null?Number(rt):null,err:e.error_breakdown||{},cs:e.context_series,lc:e.last_context_tokens};
}
function renderMetricKpiCard(lbl,val,sub,toneOrOpts){
const o=typeof toneOrOpts==="string"?{tone:toneOrOpts}:(toneOrOpts||{}),c=el("div","kpi-card"+(o.tone?" "+o.tone:"")),top=el("div","kpi-top");
top.appendChild(el("div","kpi-lbl",lbl));
const bs=(Array.isArray(o.badges)?o.badges:[o.badge,o.badge2]).filter((b)=>b&&b.label);
if(bs.length===1)top.appendChild(makeChip(bs[0].label,bs[0].tone||""));
else if(bs.length>1){const bw=el("div","pill-list");bs.forEach((b)=>bw.appendChild(makeChip(b.label,b.tone||"")));top.appendChild(bw)}
c.appendChild(top);
const mid=el("div","kpi-top");mid.appendChild(el("div","kpi-val num",val));
if(Array.isArray(o.series)&&o.series.length>=2){const sp=renderSparkline(o.series,{label:lbl,color:o.seriesColor});if(sp)mid.appendChild(sp)}
c.appendChild(mid);if(sub)c.appendChild(el("div","kpi-sub",sub));if(o.sub2)c.appendChild(el("div","kpi-sub",o.sub2));return c;
}
function renderAbCompareRow(lbl,va,vb,mx,fmtFn,opts){
const o=opts||{},row=el("div","ab-row"),hd=el("div","ws-row-head"),right=el("div","actions-row");
const d=va>0?Math.round(((vb-va)/va)*100):(vb>0?100:0),dGood=o.higherGood?(d>=0):(d<=0),col=o.color||"var(--g-accent)";
_ap(right,el("span","mono num","A: "+fmtFn(va)),el("span","mono num","B: "+fmtFn(vb)),makeChip((d>0?"+":"")+d+"%",dGood?"ok":"warn",true));
_ap(row,_ap(hd,el("span","agent-role",lbl),right));
[["A",va,"a"],["B",vb,"b"]].forEach(([tag,v,cls])=>{
const ln=el("div","ab-line"),tr=el("div","ab-track"),fl=el("div","ab-fill "+cls);
fl.style.width=(mx>0?Math.max(v>0?3:0,Math.round((v/mx)*100)):0)+"%";fl.style.backgroundColor=col;
row.appendChild(_ap(ln,el("span","ab-tag",tag),_ap(tr,fl)));
});
return row;
}
function renderInlineConfirm(opts){
const o=opts||{},box=el("div","inline-confirm"+(o.danger?" danger":"")),btns=el("div","inline-confirm-actions"),ok=el("button","btn btn-sm "+(o.danger?"btn-danger":"btn-primary"),o.confirmLabel||"Confirmer",Object.assign({type:"button"},o.confirmAttrs||{})),no=el("button","btn btn-sm",o.cancelLabel||"Annuler",Object.assign({type:"button"},o.cancelAttrs||{}));
if(typeof o.onConfirm==="function")ok.addEventListener("click",o.onConfirm);if(typeof o.onCancel==="function")no.addEventListener("click",o.onCancel);
return _ap(box,el("span",null,String(o.message||"Confirmer cette action ?")),_ap(btns,ok,no));
}
const _agDur=(ag)=>ag?Math.max(0,Number(_pick(ag.active_s,ag.duration_s,ag.lifespan_s))||0):0;
const _pMs=(r)=>{if(!r)return NaN;const t=Date.parse(String(r));return isFinite(t)?t:NaN};
function buildAgentHierarchy(agents,opts){
const o=opts||{},list=Array.isArray(agents)?agents.filter(Boolean):[],nodes=[],byId={},idMap={},roots=[];
list.forEach((ag,idx)=>{
const ac=_cid(ag),key=String((ag&&(ag.id||ac))||("ag-"+idx)),lbl=String(ag.role||ag.name||ag.type_name||key),n={key,ag,idx,depth:Number(ag.depth)||0,children:[]};
nodes.push(n);byId[key]=n;if(ag.id){byId[String(ag.id)]=n;idMap[String(ag.id)]=lbl}if(ac){byId[ac]=n;idMap[ac]=lbl}
});
const hasCyc=(c,p)=>{for(let x=p,s=new Set([c]);x;x=x.parent){if(s.has(x))return true;s.add(x)}return false};
nodes.forEach((n)=>{const p=n.ag.parent_id?byId[String(n.ag.parent_id)]:null;if(p&&p!==n&&!hasCyc(n,p)){n.parent=p;p.children.push(n)}else{n.parent=null;roots.push(n)}});
const setD=(n,d)=>{n.depth=n.ag.depth!=null?Math.max(d,Math.round(Number(n.ag.depth)||0)):d;n.children.sort((a,b)=>(_pMs(a.ag.started_at)||a.idx)-(_pMs(b.ag.started_at)||b.idx)||(a.idx-b.idx));n.children.forEach((c)=>setD(c,n.depth+1))};
roots.forEach((r)=>setD(r,0));
let minMs=_pMs(o.sessionStartedAt),maxMs=_pMs(o.sessionLastTs),maxDur=1;
nodes.forEach((n)=>{
const dur=_agDur(n.ag);if(dur>maxDur)maxDur=dur;
const s=_pMs(n.ag.started_at||n.ag.first_ts);let e=_pMs(n.ag.last_ts||n.ag.ended_at);if(isFinite(s)&&(!isFinite(e)||e<s))e=s+dur*1e3;
n.startMs=s;n.endMs=e;if(isFinite(s)&&(!isFinite(minMs)||s<minMs))minMs=s;if(isFinite(e)&&(!isFinite(maxMs)||e>maxMs))maxMs=e;
});
const hasTimeline=isFinite(minMs)&&isFinite(maxMs)&&maxMs>=minMs,flat=[],walk=(n)=>{flat.push(n);n.children.forEach(walk)};roots.forEach(walk);
return{roots,nodes,flat,byId,idMap,hasTimeline,minMs,maxMs,spanMs:hasTimeline?Math.max(1e3,maxMs-minMs):0,maxDur};
}
function filterAgentHierarchy(tree,phaseFilter,searchQuery){
const pf=_lc(phaseFilter).trim(),q=_lc(searchQuery).trim(),hasFilter=Boolean(pf||q),directMatch=new Set(),keepKeys=new Set();
(tree.nodes||[]).forEach((n)=>{
const ag=n.ag||{},ph=_lc(ag.phase).trim(),pOk=!pf||ph===pf||(Array.isArray(ag.phases)&&ag.phases.includes(pf));
const qOk=!q||[ag.role,ag.name,ag.type_name,ag.phase,resolveAgentModel(ag),ag.source,ag.workspace,ag.task_title,ag.id].some((v)=>_lc(v).includes(q));
if(pOk&&qOk){directMatch.add(n.key);for(let cur=n;cur;cur=cur.parent)keepKeys.add(cur.key)}
});
return{hasFilter,directMatch,keepKeys};
}
function renderTimelineBar(ag,spanInfo){
const info=spanInfo||{hasTimeline:false,minMs:NaN,spanMs:0,maxDur:1},err=Number(ag&&_pick(ag.error_steps,ag.error_count))||0;
const st=_lc((ag&&ag.status)||(ag&&ag.clean_termination===false?(err>0?"error":"interrupted"):"done")),dur=_agDur(ag||{});
const rawSpans=Array.isArray(ag&&ag.active_spans)?ag.active_spans.filter((p)=>Array.isArray(p)&&p.length>=2&&isFinite(Number(p[0]))&&isFinite(Number(p[1]))):[];
const dTxt=fmtDuration(dur),mTxt=_wallStr(dur,ag&&ag.lifespan_s);
const tr=el("div","gantt-track g-gantt-track"),bars=[];
if(rawSpans.length){
const spanS=(info.hasTimeline&&info.spanMs>0)?(info.spanMs/1e3):Math.max(info.maxDur||1,...rawSpans.map((p)=>Math.max(Number(p[0]),Number(p[1]))),1);
rawSpans.forEach((p)=>{
const s0=Math.max(0,Number(p[0])),e0=Math.max(s0,Number(p[1]));
const l=Math.max(0,Math.min(97,(s0/spanS)*100)),w=Math.max(2,Math.min(100-l,((e0-s0)/spanS)*100));
bars.push({l,w});
});
if(bars.length>1){
const minL=Math.min(...bars.map((b)=>b.l)),maxR=Math.max(...bars.map((b)=>b.l+b.w));
const life=el("div","g-gantt-lifespan");life.style.left=minL.toFixed(1)+"%";life.style.width=Math.max(2,maxR-minL).toFixed(1)+"%";tr.appendChild(life);
}
bars.forEach((bx)=>{const b=el("div","gantt-bar g-gantt-bar "+st);b.style.left=bx.l.toFixed(1)+"%";b.style.width=bx.w.toFixed(1)+"%";tr.appendChild(b)});
}else{
let l=0,w=6;const s=ag&&ag.startMs!=null?ag.startMs:_pMs(ag&&ag.started_at);
if(info.hasTimeline&&isFinite(s)){
let e=ag&&ag.endMs!=null?ag.endMs:_pMs(ag.last_ts||ag.ended_at);if(!isFinite(e)||e<s)e=s+dur*1e3;
l=Math.max(0,Math.min(95,((s-info.minMs)/info.spanMs)*100));w=Math.max(3,Math.min(100-l,((e-s)/info.spanMs)*100));
}else w=dur>0?Math.max(5,Math.min(100,Math.round((dur/(info.maxDur||1))*100))):4;
const b=el("div","gantt-bar g-gantt-bar "+st);b.style.left=l.toFixed(1)+"%";b.style.width=w.toFixed(1)+"%";tr.appendChild(b);
}
const tip="Actif : "+dTxt+(mTxt?" · Mural : "+mTxt:"")+(bars.length>1?" ("+bars.length+" créneaux)":"");
return _ap(el("div","gantt-mini",null,{title:tip}),tr,el("div","gantt-time",dTxt));
}
function renderAgentTree(agents,opts){
const o=opts||{},tree=o.tree||buildAgentHierarchy(agents,o),wrap=el("div","tree-wrap",null,{role:"tree"});
if(!tree.roots.length){wrap.appendChild(el("div","empty",o.emptyLabel||"Aucun agent détecté."));return wrap}
const flt=o.filter||filterAgentHierarchy(tree,o.phaseFilter,o.searchQuery);
if(!flt.keepKeys.size){wrap.appendChild(el("div","empty","Aucun agent trouvé."));return wrap}
const col=o.collapsedIds||{},isCol=(k)=>(col instanceof Set?col.has(k):Boolean(col[k])),selId=String(o.selectedId||""),selAct=o.selectAction||"select-live-agent",togAct=o.toggleAction||"toggle-live-tree";
const countDesc=(n)=>n.children.reduce((s,c)=>(flt.keepKeys.has(c.key)?s+1+countDesc(c):s),0);
const addN=(n,isRoot)=>{
const ag=n.ag,err=Number(_pick(ag.error_count,ag.error_steps))||0,st=_lc(ag.status||(ag.clean_termination===false?(err>0?"error":"interrupted"):"done"));
const isSel=selId===n.key||(ag.id&&selId===String(ag.id))||(_cid(ag)&&selId===_cid(ag));
const visKids=n.children.filter((c)=>flt.keepKeys.has(c.key)),collapsed=visKids.length>0&&isCol(n.key)&&!flt.hasFilter;
const isDim=flt.hasFilter&&!flt.directMatch.has(n.key),branch=el("div",isRoot?"tree-root":"tree-branch"),item=el("div","tree-item");
const rowAttrs=Object.assign({"data-action":selAct,"data-agent-id":n.key,role:"treeitem",tabindex:"0","aria-selected":isSel?"true":"false"},visKids.length?{"aria-expanded":collapsed?"false":"true"}:{});
const row=el("div","tree-row status-"+st+" depth-"+Math.min(n.depth,4)+(isSel?" selected":"")+(isDim?" dimmed":""),null,rowAttrs);
if(typeof o.onSelect==="function"){
row.addEventListener("click",()=>o.onSelect(ag,n.key));
row.addEventListener("keydown",(ev)=>{if(ev&&(ev.key==="Enter"||ev.key===" "||ev.key==="Spacebar")){if(ev.preventDefault)ev.preventDefault();o.onSelect(ag,n.key)}});
}
const ind=el("div","tree-indent"),main=el("div","tree-main"),head=el("div","tree-head"),mod=resolveAgentModel(ag),hidCnt=collapsed?countDesc(n):0;
let chev;
if(visKids.length){
chev=el("button","tree-toggle",collapsed?"▸":"▾",{type:"button","data-action":togAct,"data-agent-id":n.key,"aria-expanded":collapsed?"false":"true","aria-label":collapsed?"Déplier":"Replier",title:collapsed?"Déplier":"Replier"});
if(typeof o.onToggle==="function")chev.addEventListener("click",(ev)=>{if(ev&&ev.stopPropagation)ev.stopPropagation();o.onToggle(n.key)});
}else chev=el("span","tree-chev-gap",null,{"aria-hidden":"true"});
_ap(head,chev,el("span","tree-dot "+st),el("span","agent-role",String(ag.role||ag.name||ag.id||"Agent")),renderSourceBadge(ag.source||(n.depth===0?"root":"")),mod?el("span","g-chip mono badge-model",shortModelName(mod),{title:mod}):null,st!=="done"?renderStatusBadge(st):null,hidCnt>0?el("span","g-chip mono tree-count","+"+hidCnt,{title:hidCnt+" sous-agent(s) replié(s)"}):null,err>0?makeChip(err+" err","error"):null);
const meta=el("div","tree-meta"),useful=Number(ag.useful_tokens||0)||((Number(ag.input_tokens)||0)+(Number(ag.output_tokens)||0)),ctx=Number(ag.context_tokens||ag.max_context_tokens||0);
_ap(meta,ag.phase?el("span","mono",String(ag.phase)):null,ag.workspace?el("span","mono",String(ag.workspace)):null,useful>0?el("span","mono num",fmtTokens(useful)+" utiles"):null,ctx>0?el("span","mono num","Contexte "+fmtTokens(ctx)):null,el("span","mono num",fmtInt(ag.llm_calls||0)+" LLM · "+fmtInt(resolveAgentToolCalls(ag))+" outils"),ag.task_title?el("span","preview-text",String(ag.task_title)):null);
_ap(row,_ap(ind,_ap(main,head,meta)),renderTimelineBar({...ag,startMs:n.startMs,endMs:n.endMs},tree));
branch.appendChild(_ap(item,row));
if(visKids.length&&!collapsed){const kw=el("div","tree-children");visKids.forEach((c)=>kw.appendChild(addN(c,false)));branch.appendChild(kw)}
return branch;
};
tree.roots.filter((r)=>flt.keepKeys.has(r.key)).forEach((r)=>wrap.appendChild(addN(r,true)));
return wrap;
}
"""