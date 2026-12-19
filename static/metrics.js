let metrics, replayTab=false, inferenceTab=false, inferenceTicket=0
const pct=n=>n==null?'—':(n*100).toFixed(1)+'%'
const duration=n=>n==null?'—':(n>=1000?(n/1000).toFixed(2)+' s':Math.round(n)+' ms')
const usd=n=>n==null?'—':'$'+n.toFixed(6)
function cards(data){
 $('#numbers').innerHTML=data.map(([label,value,note])=>
  '<div><small>'+label+'</small><strong>'+value+'</strong><small>'+note+'</small></div>').join('')
}
function drawMetrics(){
 if(!metrics)return
 const ticket=++inferenceTicket
 $('#refreshMetrics').hidden=replayTab
 $('#evaluate').hidden=!replayTab
 document.querySelectorAll('#metricsTabs button').forEach((b,i)=>b.classList.toggle('selected',i===(replayTab?2:inferenceTab?1:0)))
 if(inferenceTab){
  $('#metricNote').textContent='Checking local server and adapter files…'
  cards([]);$('#traces').replaceChildren()
  api('inference').then(data=>{if(ticket===inferenceTicket)drawInference(data)}).catch(error)
  return
 }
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
   const label=(step.role||step.name).replaceAll('_',' ')
   const extra=step.input!=null?' · '+step.input+' in / '+step.output+' out · '+usd(step.usd):''
   const width=Math.max(1,Math.min(100,step.ms/(run.ms||1)*100))
   const left=Math.min(100-width,step.offset/(run.ms||1)*100)
   return '<div class="step"><span>'+esc(label)+(!step.ok?' · failed':'')+'</span><div><i class="'+(step.ok?step.category:'failed')+'" style="left:'+left+'%;width:'+width+'%"></i></div><small>'+duration(step.ms)+extra+'</small></div>'
  }).join('')
  return '<details><summary>'+esc(run.incident||'Incomplete')+' · '+esc(run.kind)+' · '+duration(run.ms)+(run.ok?'':' · failed')+' <small>'+date(run.started)+'</small></summary><small>Run '+esc(run.id)+(run.trace_id?' / Trace '+esc(run.trace_id):'')+'</small>'+steps+'</details>'
 }).join(''):'<p>Run a simulation or ask a question to capture your first trace.</p>')
}
async function loadMetrics(){
 metrics=await api('monitoring');drawMetrics()
}
$('#monitor').onclick=()=>{$('#metrics').showModal();loadMetrics().catch(error)}
$('#closeMetrics').onclick=()=>$('#metrics').close()
$('#refreshMetrics').onclick=()=>loadMetrics().catch(error)
document.querySelectorAll('#metricsTabs button').forEach((b,i)=>b.onclick=()=>{replayTab=i===2;inferenceTab=i===1;drawMetrics()})
$('#evaluate').onclick=async()=>{
 const btn=$('#evaluate')
 btn.disabled=true;btn.textContent='Running…'
 try{await api('evaluations',{});await loadMetrics()}catch(e){error(e)}
 finally{btn.disabled=false;btn.textContent='Run replays'}
}

function drawInference(data){
 const latest=data.benchmarks[0]
 $('#metricNote').textContent='vLLM '+(data.online?'online':'offline')+' · '+(data.live?'Specialists enabled':'Local rules for triage')
 const speed=value=>value==null?'—':value<10?value.toFixed(2)+' ms':duration(value)
 const info=latest?.summary
 cards([['Adapter files',data.adapters.length,'Verified locally'],
        ['Benchmark',latest?latest.backend.toUpperCase():'—','Most recent run'],
        ['Repeat request',speed(info?.repeat.response_ms),'Median end to end'],
        ['Switched request',speed(info?.switch.response_ms),'Median end to end']])
 $('#traces').innerHTML=data.reasons.map(reason=>'<p>'+esc(reason)+'</p>').join('')+
  data.adapters.map(row=>'<div class="case"><span class="pill">'+row.role.toUpperCase()+'</span><div>'+esc(row.model)+'<small>'+esc(row.base)+' · Rank '+row.rank+' · '+esc(row.run)+'</small></div><b>'+esc(row.profile==='trial'?'Trial only':row.selected&&data.live?'Live':'Inactive')+'</b></div>').join('')+
  data.benchmarks.map((r,i)=>{
   const s=r.summary
   return '<details '+(i?'':'open')+'><summary>'+esc(r.backend.toUpperCase())+' · '+date(r.created)+'</summary>'+
    ['a','b'].map(k=>'<div class="labelCount"><span>Adapter '+k.toUpperCase()+' · '+s[k].n+' samples</span><b>'+s[k].valid+' valid · '+s[k].exact+' exact · '+s[k].failed+' request errors</b></div>').join('')+
    '<p>'+ (r.backend==='cpu'?'Median adapter selection after a switch · '+speed(s.switch.selection_ms)+'. Shared CPU model with PEFT.':'vLLM reports request timings only. Internal selection time is unavailable.')+'</p>'+
    '<small>'+esc(r.pair.a.run)+' / '+esc(r.pair.b.run)+'</small></details>'
  }).join('')
}
