let metrics, replayTab=false
const pct=n=>n==null?'—':(n*100).toFixed(1)+'%'
const duration=n=>n==null?'—':(n>=1000?(n/1000).toFixed(2)+' s':Math.round(n)+' ms')
const usd=n=>n==null?'—':'$'+n.toFixed(6)
function cards(data){
 $('#numbers').innerHTML=data.map(([label,value,note])=>
  '<div><small>'+label+'</small><strong>'+value+'</strong><small>'+note+'</small></div>').join('')
}
function drawMetrics(){
 if(!metrics)return
 $('#refreshMetrics').hidden=replayTab
 $('#evaluate').hidden=!replayTab
 document.querySelectorAll('#metricsTabs button').forEach((b,i)=>b.classList.toggle('selected',Boolean(i)===replayTab))
 if(replayTab){
  const ev=metrics.evaluations[0]
  $('#metricNote').textContent=ev?'Last replay · '+date(ev.created):'Local synthetic cases'
  if(!ev){cards([]);$('#traces').textContent='Run the evaluation to test classification and runbook retrieval.';return}
  const eligible=ev.cases.filter(c=>c.target).length
  cards([['Classification',pct(ev.accuracy),ev.cases.length+' synthetic cases'],
         ['Recall @ 3',pct(ev.recall),eligible+' expected runbooks'],
         ['MRR @ 3',ev.mrr.toFixed(3),'Mean reciprocal rank'],
         ['MCP failures',ev.cases.filter(c=>!c.tools_ok).length,'Cases with tool errors']])
  $('#traces').innerHTML='<p>These checks compare rule-based incident labels and retrieval against fixed examples. They do not measure production root-cause accuracy.</p>'+
    ev.cases.map(c=>'<div class="case"><span class="pill '+(c.expected===c.actual && (!c.target||c.rank) && c.tools_ok?'status':'P1')+'">'+esc(c.service)+'</span><div>'+esc(c.actual)+(c.expected!==c.actual?' · expected '+esc(c.expected):'')+'<small>'+(c.target?esc(c.target)+' · '+(c.rank?'Rank '+c.rank:'Missed'):'No runbook expected')+(c.tools_ok?'':' · Tool error')+'</small></div><small>'+duration(c.ms)+'</small></div>').join('')
  return
 }
 const s=metrics.summary
 $('#metricNote').textContent='Last '+s.runs+' runs · LangSmith '+metrics.langsmith
 cards([['Investigation p95',duration(s.p95),s.failed+' failed runs overall'],
        ['MCP error rate',pct(s.calls?s.errors/s.calls:null),s.errors+' of '+s.calls+' calls'],
        ['Model p95',duration(s.model_p95),s.models+' model calls'],
        ['Reported tokens',s.reported?(s.input+s.output).toLocaleString():'—',s.reported?s.input+' in · '+s.output+' out':'No token data']])
 const usage=Object.entries(metrics.usage).map(([id,u])=>'<div class="case"><b>'+esc(id)+'</b><div>'+u.reported+'/'+u.calls+' calls reported usage</div><small>'+(u.reported?u.tokens:'—')+' tokens · '+usd(u.usd)+'</small></div>').join('')
 $('#traces').innerHTML='<p>Estimated model cost · '+usd(s.usd)+' <small>Requires configured rates and token counts.</small></p>'+
 (usage?'<details><summary>Model usage by incident</summary>'+usage+'</details>':'')+
 (metrics.runs.length?metrics.runs.slice(0,50).map(run=>{
  const steps=run.steps.map(step=>{
   const label=step.name.replaceAll('_',' ')
   const extra=step.input!=null?' · '+step.input+' in / '+step.output+' out · '+usd(step.usd):''
   const width=Math.max(1,Math.min(100,step.ms/(run.ms||1)*100))
   const left=Math.min(100-width,step.offset/(run.ms||1)*100)
   return '<div class="step"><span>'+esc(label)+(!step.ok?' · failed':'')+'</span><div><i class="'+(step.ok?step.category:'failed')+'" style="left:'+left+'%;width:'+width+'%"></i></div><small>'+duration(step.ms)+extra+'</small></div>'
  }).join('')
  return '<details><summary>'+esc(run.incident||'Incomplete')+' · '+esc(run.kind)+' · '+duration(run.ms)+(run.ok?'':' · failed')+' <small>'+date(run.started)+'</small></summary>'+steps+'</details>'
 }).join(''):'<p>Run a simulation or ask a question to capture your first trace.</p>')
}
async function loadMetrics(){
 metrics=await api('monitoring');drawMetrics()
}
$('#monitor').onclick=()=>{$('#metrics').showModal();loadMetrics().catch(error)}
$('#closeMetrics').onclick=()=>$('#metrics').close()
$('#refreshMetrics').onclick=()=>loadMetrics().catch(error)
document.querySelectorAll('#metricsTabs button').forEach((b,i)=>b.onclick=()=>{replayTab=Boolean(i);drawMetrics()})
$('#evaluate').onclick=async()=>{
 const btn=$('#evaluate')
 btn.disabled=true;btn.textContent='Running…'
 try{await api('evaluations',{});await loadMetrics()}catch(e){error(e)}
 finally{btn.disabled=false;btn.textContent='Run replays'}
}
