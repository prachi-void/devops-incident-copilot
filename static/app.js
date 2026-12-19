const $=s=>document.querySelector(s)
const icons={
  search:'M17 17l5 5 M19 11a8 8 0 1 1-16 0a8 8 0 1 1 16 0',
  spark:'M10 3Q10 12 1 13Q10 14 10 23Q11 14 20 13Q11 12 10 3M19 1v6m-3-3h6',
  send:'M12 20V4m-7 7 7-7 7 7',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  box:'M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10',
  scope:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 1v6m0 10v6M1 12h6m10 0h6',
  book:'M12 6Q6 3 2 5v15q5-2 10 1 5-3 10-1V5q-4-2-10 1v15',
  shield:'M12 2l9 4q0 13-9 16Q3 19 3 6zM8 12l3 3 5-6'
}
const icon=k=>'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[k]+'"/></svg>'
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon))
const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
let rows=[],item,tab=0,serial=0,timer
function error(e){
 const n=$('#notice')
 ;($('dialog[open]')||document.body).append(n)
 n.textContent=e.message;n.hidden=false;clearTimeout(timer);timer=setTimeout(()=>n.hidden=true,5500)
}
let identity
async function api(url,body,method='POST'){
 const r=await fetch('/api/'+url,!body?{}:{method,...(body instanceof FormData?{body}:{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})})
 if(r.status===401 && identity)location.reload()
 const j=await r.json()
 if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'Please check the supplied inputs.')
 return j
}
const badge=r=>'<span class="pill '+r.priority+'">'+r.priority+'</span>'
const date=t=>new Date(t).toLocaleString(undefined,{day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'})
function list(){
 const q=$('#filter').value.toLowerCase()
 const filtered=rows.filter(r=>Object.values(r).join(' ').toLowerCase().includes(q))
 $('#count').textContent=filtered.length
 $('nav').innerHTML=filtered.map(r=>'<button data-id="'+r.id+'" class="'+(item?.id===r.id?'active':'')+'"><div>'+badge(r)+' '+r.id+' <small>'+r.source+'</small></div><strong>'+esc(r.service)+'</strong></button>').join('')||'<p>No incidents found</p>'
}
$('#filter').oninput=list
$('nav').onclick=e=>{const id=e.target.closest('button')?.dataset.id;if(id)select(id).catch(error)}
async function select(id){
 const ticket=++serial
 const next=await api('incidents/'+id)
 if(ticket!==serial)return
 item=next;tab=0;$('#ask').reset();$('#useGroq').checked=false;$('#fallback').checked=false;mode();render()
}
const block=(title,key,body)=>'<section class="card"><h2>'+icon(key)+title+'</h2>'+body+'</section>'
function overview(r){
 return block('Likely cause','scope','<p>'+esc(r.hypothesis)+'</p><div class="snippet">'+r.findings.slice(-3).map(x=>'<div>'+esc(x)+'</div>').join('')+'</div>')+
 deliveryCard(r)+tools(r)+(Object.keys(r.advice||{}).length?block('Adapter review','spark',Object.entries(r.advice).map(([k,v])=>'<p>'+esc(k)+' · '+esc(v)+'</p>').join('')):'')+
 block('Diagnostic checklist','book','<ol>'+r.checks.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ol>')+
 block('Remediation review','shield','<p>'+esc(r.proposal||r.review)+'</p><small>Simulation only. No infrastructure changes.</small>'+
 (r.proposal && r.status==='Open' && ['admin','approver'].includes(identity.role)?'<div class="buttons"><button data-choice="no">Reject</button><button class="primary" data-choice="yes">Approve simulation</button></div>':'') )
}
function timeline(r){
 return r.events.map(([t,v])=>'<p><small>'+date(t)+'</small><br>'+esc(v)+'</p>').join('')
}
function panel(){
 document.querySelectorAll('#workspace .tabs button').forEach((b,i)=>{b.classList.toggle('selected',i===tab);b.onclick=()=>{tab=i;panel()}})
 $('#panel').innerHTML=[overview(item),block('Supplied evidence','box','<pre>'+esc(item.raw)+'</pre>'),block('Investigation history','scope',timeline(item))][tab]
}
function render(){
 const r=item;list();$('#workspace').hidden=false;$('#empty').hidden=true
 $('#number').textContent=r.id
 $('#badges').innerHTML=badge(r)+' <span class="pill status">'+r.status+'</span> <span class="pill">'+r.source+(r.source==='Demo'?' data':'')+'</span>'
 $('h1').textContent=r.signature
 $('#meta').innerHTML=icon('box')+esc(r.service)+' &nbsp; · &nbsp; '+date(r.created)
 panel()
 $('#chat').innerHTML='<div class="assistant">I can help you review '+r.id+'. Ask about the evidence, possible causes or next steps.</div>'+r.chat.map(m=>'<div class="'+m.role+'">'+esc(m.content)+'</div>').join('')
 suggestions()
 $('#scroll').scrollTop=$('#scroll').scrollHeight
}
$('#panel').onclick=async e=>{
 if(e.target.dataset.delivery)return reviewDelivery(e.target.dataset.delivery).catch(error)
 const c=e.target.dataset.choice;if(!c)return
 const id=item.id
 try{
 const result=await api('incidents/'+id+'/review',{approve:c==='yes'})
 rows=await api('incidents')
 if(id===item.id){item=result;render()}
 }catch(e){error(e)}
}
function suggestions(){
 const prompts=['What changed?','What should I check next?','Find runbooks','Find similar incidents']
 if($('#useGroq').checked)prompts.unshift('Analyze with Groq')
 $('#suggest').innerHTML=prompts.map(x=>'<button>'+x+'</button>').join('')
}
$('#suggest').onclick=e=>{
 if(!e.target.matches('button')||$('#ask textarea').disabled)return
 const label=e.target.textContent
 $('#ask textarea').value=label==='Analyze with Groq'?'Analyze this incident. Cite the evidence, rank likely causes, identify missing information and suggest safe checks before remediation.':label
 $('#ask').requestSubmit()
}
$('#ask textarea').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('#ask').requestSubmit()}}
$('#ask').onsubmit=async e=>{
 e.preventDefault()
 const input=$('#ask textarea'),question=input.value.trim(),id=item.id
 if(!question||input.disabled)return
 input.disabled=true;$('#ask button').disabled=true;$('#mode').textContent=$('#useGroq').checked?'Asking Groq…':'Checking…'
 try{
 const result=await api('incidents/'+id+'/chat',{question,groq:$('#useGroq').checked,fallback:$('#fallback').checked})
 if(item.id===id){input.value='';item=result;render()}
 }catch(e){error(e)}finally{input.disabled=false;$('#ask button').disabled=false;input.focus();mode()}
}
$('#new').onclick=()=>$('dialog').showModal()
$('#cancel').onclick=()=>$('dialog').close()
$('#intake').onsubmit=async e=>{
 e.preventDefault()
 const button=$('#intake .primary'),data=new FormData(e.target)
 if(!data.get('file').size)data.delete('file')
 button.disabled=true;button.textContent='Investigating…'
 try{
 const r=await api('incidents',data);rows=await api('incidents')
 $('dialog').close();e.target.reset();$('#filter').value='';await select(r.id)
 }catch(e){error(e)}finally{button.disabled=false;button.textContent='Investigate'}
}
$('#json').onclick=()=>{
 if(!item)return
 const a=document.createElement('a')
 a.href=URL.createObjectURL(new Blob([JSON.stringify(item,null,2)],{type:'application/json'}))
 a.download=item.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
$('#report').onclick=()=>{
 if(!item)return
 $('#paper').innerHTML='<b>Relay / '+item.id+' · Preliminary incident report</b>'+$('.heading').outerHTML+overview(item)+'<h2>Timeline</h2>'+timeline(item)+'<h2>Evidence</h2><pre>'+esc(item.raw)+'</pre>'
 window.print()
}
async function refresh(){
 rows=await api('incidents');list()
 if(!item&&rows.length)await select(rows[0].id)
 $('#empty').hidden=!!item
}
let provider
function tools(r){
 if(!r.tools)return ''
 return block('MCP evidence','box',r.tools.map(t=>'<details><summary>'+esc(t.server)+' <small>'+(t.ok?t.ms+' ms':'Failed')+'</small></summary><pre>'+esc(t.output)+'</pre></details>').join(''))
}
function mode(){
 $('#mode').textContent=$('#useGroq').checked?'Groq':provider?.mode||'Local rules'
 suggestions()
}
$('#useGroq').onchange=()=>{$('#fallback').checked=false;mode()}
$('#fallback').onchange=()=>{$('#useGroq').checked=false;mode()}
async function settings(){
 provider=await api('status')
 $('#connectors').textContent='Configured integrations - '+(Object.keys(provider.connectors).filter(key=>provider.connectors[key]).join(', ')||'none')
 $('#provider').textContent=provider.groq?'Groq connected':'Connect Groq'
 $('#cloud').hidden=!provider.groq
 $('#ifLocal').hidden=provider.mode!=='Local model'
 $('#fallback').checked=false
 $('#useGroq').checked=false
 $('#model').textContent='Model · '+provider.model
 $('#entry').hidden=provider.groq;$('#connected').hidden=!provider.groq
 $('#saveKey').textContent=provider.groq?'Disconnect':'Verify and connect'
 mode()
}
$('#provider').onclick=()=>$('#settings').showModal()
$('#settings').onclose=()=>$('#secret').value=''
$('#credentials').onsubmit=async e=>{
 e.preventDefault()
 const button=$('#saveKey');button.disabled=true;button.textContent='Please wait…'
 try{
 const r=await fetch('/api/groq/'+(provider.groq?'disconnect':'connect'),{method:'POST',body:$('#secret').value})
 $('#secret').value=''
 if(!r.ok)throw Error((await r.json()).detail)
 await settings();$('#settings').close()
 }catch(err){error(err)}finally{button.disabled=false;button.textContent=provider.groq?'Disconnect':'Verify and connect'}
}
$('#simulate').onclick=()=>{$('#outcome').textContent='';$('#lab').showModal()}
$('#replay').onsubmit=async e=>{
 e.preventDefault()
 const btn=$('#replay .primary');btn.disabled=true
 $('#outcome').textContent='Sending requests and checking the error rate…'
 try{
 const result=await api('simulations',{scenario:$('#scenario').value})
 if(!result.incident){$('#outcome').textContent='Healthy · 12 of 12 succeeded. No incident created.';return}
 $('#filter').value='';await refresh();await select(result.incident);$('#lab').close()
 }catch(err){error(err)}finally{btn.disabled=false}
}


let lookupVersion=0
async function lookup(){
 const version=++lookupVersion
 const query=$('#query').value.trim(), kind=$('#kind').value
 $('#searchStatus').textContent=query?'Searching and reranking…':'Loading sources…'
 $('#results').replaceChildren()
 const docs=query?await api('knowledge/search',{query,kind}):(await api('knowledge')).filter(d=>kind==='All'||kind===d.kind)
 if(version!==lookupVersion)return
 $('#searchStatus').textContent=docs.length?(docs.length+(query?' ranked matches · Hybrid search':' indexed sources')):'No matches found. Try a different phrase or filter.'
 $('#results').innerHTML=docs.map(d=>{
   const action=d.kind==='Incident'?'<button data-jump="'+esc(d.ref)+'">Open</button>':
    d.origin==='Upload' && identity.role==='admin'?'<button data-remove="'+esc(d.ref)+'">Remove</button>':''
   return '<section class="source">'+action+'<small>'+esc(d.kind)+' · '+esc(d.origin)+' · '+esc(d.ref)+
    (d.chunk?' · p.'+d.page+' · §'+d.chunk:'')+'</small><h3>'+esc(d.title)+'</h3>'+
    (d.text?'<p>'+esc(d.text)+'</p>':'')+'</section>'
 }).join('')
}
$('#openLibrary').onclick=()=>{
 $('#library').showModal()
 $('#query').focus()
 lookup().catch(error)
}
$('#closeLibrary').onclick=()=>$('#library').close()
$('#lookup').onsubmit=e=>{e.preventDefault();lookup().catch(error)}
$('#kind').onchange=()=>lookup().catch(error)
$('#query').onsearch=()=>{if(!$('#query').value)lookup().catch(error)}
$('#indexFile').onsubmit=async e=>{
 e.preventDefault()
 const button=$('#indexFile button')
 button.disabled=true;button.textContent='Indexing…'
 try{
 const result=await api('knowledge',new FormData(e.target))
 e.target.reset();$('#uploadBox').open=false;$('#lookup').reset()
 await lookup()
 $('#searchStatus').textContent='Indexed '+result.ref+' · Ready to search'
 }catch(err){error(err)}finally{button.disabled=false;button.textContent='Index document'}
}
$('#results').onclick=async e=>{
 const {jump,remove}=e.target.dataset
 try{
 if(jump){await select(jump);$('#library').close()}
 if(remove&&confirm('Remove this document from search? Previous reports and chats will retain saved excerpts.')){
   const res=await fetch('/api/knowledge/'+encodeURIComponent(remove),{method:'DELETE'})
   if(!res.ok)throw Error('Document could not be removed.')
   await lookup()
 }
 }catch(err){error(err)}
}
