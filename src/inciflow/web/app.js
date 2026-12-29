"use strict";
const $=id=>document.getElementById(id);
let token="",selected=null,offset=0,limit=25,last=null,busy=false,requestId=0;
const fmt=n=>n==null?"—":Number(n).toLocaleString(undefined,{maximumFractionDigits:2});
const date=v=>v?new Date(v).toLocaleString():"—";
const name=v=>String(v||"—").replaceAll("_"," ");
function el(tag,txt,cls){const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e;}
function add(parent,...children){parent.append(...children);return parent}
function pill(v){return el("span",name(v),"pill "+String(v||"").replace(/[^a-z_]/g,""))}
function note(message,error=false){$("notice").hidden=false;$("notice").textContent=message;$("notice").className="notice"+(error?" error":"")}
async function api(path,method="GET",data){const response=await fetch("/api/v1"+path,{method,headers:{Authorization:"Bearer "+token,...(data?{"Content-Type":"application/json"}:{})},body:data?JSON.stringify(data):undefined,cache:"no-store"});const json=await response.json().catch(()=>({}));if(!response.ok)throw Error(typeof json.detail==="string"?json.detail:"Request failed: "+response.status);return json;}
function labelValue(label,value,cls="stat"){return add(el("div",undefined,cls),el("span",label),el(cls==="metric"?"strong":"b",value))}
function render(d){
 last=d;const m=d.metrics,st=m.stages; $("sessionInfo").textContent=d.reviewer+" · "+(d.ai_mode==="demo"?"Offline baseline":"Groq")+" · "+(d.writes_enabled?"Live writes enabled":"Simulation only");
 $("seed").hidden=false;
 $("metrics").replaceChildren(labelValue("Total issues",fmt(m.issues),"metric"),labelValue("Open issues",fmt(m.open),"metric"),labelValue("Awaiting review",fmt(st.pending_review||0),"metric"),labelValue("Completed plans",fmt(st.completed||0),"metric"));
 const statuses=["untriaged","pending_review","approved","completed","rejected","executing","failed","stale"];
 $("pipeline").replaceChildren(...statuses.map(s=>{const n=st[s]||0; // set width using native progress element, avoiding dynamic stylesheet content
 const progress=document.createElement("progress");progress.max=Math.max(1,m.issues);progress.value=n;progress.className="progress";
 return add(el("div",undefined,"bar-row"),el("span",name(s)),progress,el("span",fmt(n),"num"));}));
 $("healthMetrics").replaceChildren(add(el("div",undefined,"stat-grid"),
 labelValue("Avg analysis latency",m.avg_analysis_ms==null?"—":fmt(m.avg_analysis_ms)+" ms"),
 labelValue("Plans generated",fmt(m.plans_generated)),
 labelValue("Model tokens",(m.input_tokens==null&&m.output_tokens==null)?"—":fmt((m.input_tokens||0)+(m.output_tokens||0))),
 labelValue("Estimated model cost",m.estimated_cost_usd==null?"—":"$"+Number(m.estimated_cost_usd).toFixed(6)),
 labelValue("Expired approvals",fmt(m.expired_reviews)),
 labelValue("Failed / uncertain",fmt((m.actions.failed||0)+(m.actions.uncertain||0)))));
 const old=$("repo").value;$("repo").replaceChildren(new Option("All repositories",""),...d.repositories.map(r=>new Option(r,r)));$("repo").value=d.repositories.includes(old)?old:"";
 $("total").textContent=fmt(d.total)+" matching issues"; $("page").textContent=d.total?fmt(offset+1)+"–"+fmt(Math.min(offset+limit,d.total))+" of "+fmt(d.total):"0";
 $("prev").disabled=offset===0;$("next").disabled=offset+limit>=d.total;
 $("issues").replaceChildren(...d.issues.map(i=>{
   const tr=el("tr");if(i.id===selected)tr.className="selected";
   const link=el("button","#"+i.number+" · "+i.title,"issue-link");link.addEventListener("click",()=>openIssue(i.id));
   const cell=add(el("td"),link,el("div",i.repository+" · "+i.state,"issue-meta"));
   const stageCell=add(el("td"),pill(i.stage));if(i.stage!=="untriaged"&&!i.current)stageCell.append(el("div","Source changed","issue-meta"));
   return add(tr,cell,stageCell,add(el("td"),pill(i.priority||"—")));
 }));
 if(!d.issues.length){const td=el("td","No matching issues. Load demo issues or sync GitHub.","blank");td.colSpan=3;$("issues").append(add(el("tr"),td))}
 const timeline=(arr,container,body)=>container.replaceChildren(...(arr.length?arr.map(e=>add(el("div",undefined,"timeline"),el("span",undefined,"dot"),body(e))):[el("p","No records yet.","blank")]));
 timeline(d.events,$("events"),e=>add(el("div"),el("b",name(e.type)),el("small",e.actor+" · "+date(e.created_at))));
 timeline(d.syncs,$("syncs"),e=>add(el("div"),pill(e.status),el("small",e.entity+" · "+date(e.last_synced)),...(e.error?[el("small",e.error)]:[])));
}
async function load(){const id=++requestId;const p=new URLSearchParams({search:$("search").value,state:$("state").value,stage:$("stage").value,repository:$("repo").value,offset,limit});const d=await api("/dashboard?"+p);if(id===requestId)render(d);return d}
function list(items){return add(el("ol"),...items.map(x=>el("li",x)))}
function section(parent,title,child){parent.append(el("h3",title),child)}
function renderDetail(d){
 const panel=$("detail");panel.replaceChildren(el("h2","#"+d.number+" · "+d.title),el("p",d.repository,"muted"),add(el("div"),pill(d.state),...(d.labels||[]).map(pill)));
 const cv=el("a","Validate code proposal","workspace-link"); cv.href="/code-validation?issue="+encodeURIComponent(d.id);panel.append(add(el("div",undefined,"actions"),cv));
 section(panel,"Issue report",el("div",d.body||"No description supplied.","body"));
 const plan=d.plan;
 const differentModel=plan?.payload?.metrics?.provider&&(plan.payload.metrics.provider!==(last?.ai_mode==="groq"?"groq":"offline-rule-baseline"));
 if(!plan||!d.source_current||differentModel){if(plan)panel.append(el("p",differentModel?"Analysis mode changed; generate a fresh plan with the selected provider.":"Issue source has changed; generate a fresh plan.","warning"));
  if(d.state==="open"){const b=el("button",plan?"Re-triage issue":"Generate triage plan","primary");b.onclick=()=>act("/issues/"+d.id+"/triage",{});panel.append(add(el("div",undefined,"actions"),b))}
 }
 if(plan&&!plan.payload?.recommendation){panel.append(el("p","Legacy plan record; re-triage to use the current decision workflow.","warning"));}
 if(plan&&plan.payload?.recommendation){
  const p=plan.payload,r=p.recommendation,ap=plan.approval;
  panel.append(el("h3","Resolution plan · v"+plan.version),add(el("div"),pill(plan.status),pill(r.category),pill(r.severity),pill(r.priority)),el("p","Confidence: "+Math.round(r.confidence*100)+"% · "+p.metrics.provider,"muted"),el("p",r.rationale));
  section(panel,"Hypotheses",list(r.findings.map(f=>f.hypothesis+" ["+f.evidence_ids.join(", ")+"]")));
  section(panel,"Evidence",add(el("div"),...p.evidence.map(e=>add(el("div",undefined,"evidence"),el("strong",e.id+" · "+name(e.type)),el("small",e.ref,"muted"),el("p",e.excerpt)))));
  section(panel,"Investigation steps",list(r.steps));
  section(panel,"Missing information",list(r.missing_information));
  section(panel,"Exact proposed GitHub comment",el("div",p.action.body,"action-preview"));
  panel.append(el("p","Plan hash: "+plan.sha256,"muted small"));
  if(ap)panel.append(el("p","Review: "+name(ap.status)+" · expires "+date(ap.expires_at),"muted small"));
  if(ap?.comment)panel.append(el("p","Reviewer note: "+ap.comment));
  const active=d.source_current&&d.state==="open"&&ap&&new Date(ap.expires_at)>new Date();
  if(active&&plan.status==="pending_review"){
    const input=el("textarea");input.placeholder="Optional review note";input.maxLength=1000;panel.append(input);
    const approve=el("button","Approve exact comment","primary"),reject=el("button","Reject","danger");
    approve.onclick=()=>{if(confirm("Approve this exact version and proposed comment? No GitHub write occurs yet."))act("/plans/"+plan.id+"/review",{sha256:plan.sha256,decision:"approve",comment:input.value||null})};
    reject.onclick=()=>act("/plans/"+plan.id+"/review",{sha256:plan.sha256,decision:"reject",comment:input.value||null});
    panel.append(add(el("div",undefined,"actions"),approve,reject));
  }
  if(d.source_current&&d.state==="open"&&["pending_review","approved","rejected"].includes(plan.status)){
    const toggle=el("button","Edit / resubmit comment"), editor=el("textarea"), save=el("button","Create new plan version","primary");
    editor.value=p.action.body;editor.maxLength=4500;editor.setAttribute("aria-label","Revised GitHub comment");
    const editbox=add(el("div"),editor,save);editbox.hidden=true;
    toggle.onclick=()=>{editbox.hidden=!editbox.hidden};
    save.onclick=()=>{if(confirm("Create a new immutable plan version requiring fresh approval?"))act("/plans/"+plan.id+"/revise",{sha256:plan.sha256,body:editor.value})};
    panel.append(add(el("div",undefined,"actions"),toggle),editbox);
  }
  if(active&&plan.status==="approved"){
    const sim=el("button","Simulate approved action","primary");
    sim.onclick=()=>{if(confirm("Record simulated execution? GitHub will not be changed."))act("/plans/"+plan.id+"/execute",{sha256:plan.sha256,simulate:true})};
    const controls=add(el("div",undefined,"actions"),sim);
    if(last?.writes_enabled&&d.repository!=="inciflow-demo/sample-issues"){
      const live=el("button","Post approved comment to GitHub","danger");live.onclick=()=>{if(confirm("Post this exact approved comment to "+d.repository+" issue #"+d.number+" now?"))act("/plans/"+plan.id+"/execute",{sha256:plan.sha256,simulate:false})};controls.append(live);
    }panel.append(controls);
  }
 }
 if(d.jobs.length)section(panel,"Triage jobs",add(el("div"),...d.jobs.map(j=>el("p",name(j.status)+" · "+j.attempts+"/"+j.max_attempts+" attempts"+(j.error?" · "+j.error:""),"muted small"))));
 if(d.actions.length)section(panel,"Execution history",add(el("div"),...d.actions.map(a=>add(el("div",undefined,"timeline"),pill(a.status),add(el("div"),el("b",a.result?.mode||"Awaiting reconciliation"),el("small",a.result?.posted===true?"GitHub comment "+a.result.github_comment_id:a.result?.posted===false?"No GitHub comment posted":"Outcome not verified"),el("small",date(a.created_at)))))));
}
async function openIssue(id){selected=id;try{const d=await api("/issues/"+id);if(selected===id)renderDetail(d);if(last)render(last)}catch(e){note(e.message,true)}}
async function act(path,data){if(busy)return;busy=true;try{note("Working…");const result=await api(path,"POST",data);note("Workflow: "+name(result.status)+(result.error?" · "+result.error:""),["failed","retry_deferred","uncertain"].includes(result.status));await load();if(selected)await openIssue(selected)}catch(e){note(e.message,true)}finally{busy=false}}
$("login").onsubmit=async e=>{e.preventDefault();token=$("token").value;try{await load();$("token").value="";$("gate").hidden=true;$("app").hidden=false;$("loginError").textContent=""}catch(e){token="";$("loginError").textContent=e.message}};
$("logout").onclick=()=>location.reload();$("refresh").onclick=async()=>{try{await load();if(selected)await openIssue(selected);note("Workspace refreshed")}catch(e){note(e.message,true)}};
$("seed").onclick=()=>act("/demo/seed",{});
for(const id of ["repo","state","stage"]){$(id).onchange=()=>{offset=0;load().catch(e=>note(e.message,true))}}
let debounce;$("search").oninput=()=>{clearTimeout(debounce);debounce=setTimeout(()=>{offset=0;load().catch(e=>note(e.message,true))},250)};
$("prev").onclick=()=>{offset=Math.max(0,offset-limit);load().catch(e=>note(e.message,true))};
$("next").onclick=()=>{offset+=limit;load().catch(e=>note(e.message,true))};
