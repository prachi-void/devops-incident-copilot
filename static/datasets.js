(()=>{
 const modal=$('#datasets'), release=$('#release'), message=$('#dataMessage')
 const splitNames=['train','validation','test']
 let adapter='a', split='train', row=0, manifest, version=0
 const path=()=> 'datasets/'+encodeURIComponent(release.value)
 const file=s=>manifest.files['adapter_'+adapter+'/'+s+'.jsonl']
 const report=e=>{message.textContent=e.message}
 async function listRuns(){
  const current=path()
  const runs=await api(current+'/runs')
  if(current!==path())return
  const accuracy=x=>x==null?'—':(x*100).toFixed(1)+'%'
  const details=m=>m?esc(m.loss)+' · '+accuracy(m.token_accuracy):'—'
  const generated=(m,key)=>m?.generation?esc(m.generation[key])+'/'+esc(m.generation.examples):'—'
  $('#runResults').innerHTML=runs.map(r=>
   '<section class="source"><span class="pill status">'+esc(r.stage)+'</span> <b>'+esc(r.method)+' · Adapter '+esc(r.adapter.toUpperCase())+'</b>'+
   '<p>'+esc(r.base)+' · '+esc(r.profile)+' · '+esc(r.device||'Preparing')+' · '+esc(r.step||0)+' steps</p>'+
   '<small>'+esc(r.run)+' · '+esc(r.train_rows||0)+' training rows · '+esc(r.validation_rows||0)+' validation rows</small>'+
   (r.error?'<p>'+esc(r.error)+' · Check training console</p>':'')+
   '<div class="labelCount">Baseline · loss / accuracy <b>'+details(r.baseline)+'</b></div>'+
   '<div class="labelCount">Adapter · loss / accuracy <b>'+details(r.adapted)+'</b></div>'+
   (r.baseline?.generation?['schema_valid','exact'].map((key,i)=>
    '<div class="labelCount">'+(i?'Exact JSON':'Schema valid')+' · baseline → adapter <b>'+generated(r.baseline,key)+' → '+generated(r.adapted,key)+'</b></div>').join(''):'')+
   '</section>').join('')||'<p>No runs for this release. Start a training profile with python -m relay.ml.finetune.</p>'
  $('#trainRuns summary').textContent='Fine-tuning runs · '+runs.length
 }
 $('#refreshRuns').onclick=()=>listRuns().catch(report)
 async function example(){
  const ticket=++version
  const sample=await api(path()+'/preview?adapter='+adapter+'&split='+split+'&row='+row)
  if(ticket!==version)return
  $('#rowLabel').textContent='Example '+(row+1)+' of '+file(split).rows+' · '+split
  $('#prevRow').disabled=row===0
  $('#nextRow').disabled=row+1>=file(split).rows
  $('#sample').innerHTML=sample.messages.map(m=>{
   let text=m.content
   if(text.startsWith('{')){try{text=JSON.stringify(JSON.parse(text),null,2)}catch{}}
   if(m.role==='system')return '<details><summary>System instruction</summary><p>'+esc(text)+'</p></details>'
   return '<div><small>'+(m.role==='user'?'Input':'Expected output')+'</small><pre>'+esc(text)+'</pre></div>'
  }).join('')
 }
 function render(){
  row=0
  document.querySelectorAll('#adapterTabs button').forEach((b,i)=>b.classList.toggle('selected',i===(adapter==='b'?1:0)))
  $('#splits').innerHTML=splitNames.map(s=>'<button data-split="'+s+'" aria-pressed="'+(s===split)+'">'+s+' <strong>'+file(s).rows.toLocaleString()+'</strong></button>').join('')
  const services=Object.keys(manifest.services).filter(s=>manifest.services[s]===split)
  $('#dataChecks div').innerHTML='<p>'+manifest.checks.map(x=>'✓ '+esc(x)).join(' · ')+'</p><p>Services · '+services.map(esc).join(', ')+'</p>'+
   Object.entries(file(split).labels).map(([label,n])=>'<div class="labelCount"><span>'+esc(label)+'</span><b>'+n+'</b></div>').join('')
  example().catch(report)
 }
 async function load(){
  $('#dataView').hidden=true
  const ticket=++version
  if(!release.value){message.textContent='Generate the first release to inspect examples.';return}
  const data=await api(path())
  if(ticket!==version)return
  manifest=data
  $('#runResults').replaceChildren()
  listRuns().catch(report)
  $('#seed').value=data.seed
  $('#dataView').hidden=false
  $('#downloadData').href='/api/'+path()+'/download'
  message.textContent=Object.values(data.files).reduce((t,f)=>t+f.rows,0).toLocaleString()+' rows · '+data.checks.length+' automated checks passed · Split by service'
  render()
 }
 async function refreshData(selected){
  const names=await api('datasets')
  release.replaceChildren(...names.map(name=>new Option(name,name)))
  if(selected)release.value=selected
  await load()
 }
 $('#openData').onclick=()=>{modal.showModal();refreshData().catch(report)}
 $('#closeData').onclick=()=>modal.close()
 release.onchange=()=>load().catch(report)
 $('#generateData').onsubmit=async e=>{
  e.preventDefault()
  const button=$('#generateData button')
  button.disabled=true;release.disabled=true;$('#dataView').hidden=true;version++
  message.textContent='Generating and auditing examples…'
  try{
   const result=await api('datasets',{seed:Number($('#seed').value)})
   await refreshData(result.name)
  }catch(e){report(e)}finally{button.disabled=false;release.disabled=false}
 }
 $('#verifyData').onclick=async e=>{
  const name=release.value
  e.target.disabled=true;message.textContent='Rebuilding and comparing every file…'
  try{
   await api(path()+'/verify',{})
   if(name===release.value)message.textContent='Verified · All six JSONL files and the manifest match the regenerated release.'
  }catch(err){report(err)}finally{e.target.disabled=false}
 }
 document.querySelectorAll('#adapterTabs button').forEach((b,i)=>b.onclick=()=>{adapter=i?'b':'a';render()})
 $('#splits').onclick=e=>{const value=e.target.closest('button')?.dataset.split;if(value){split=value;render()}}
 $('#prevRow').onclick=()=>{if(row>0){row--;example().catch(report)}}
 $('#nextRow').onclick=()=>{if(row+1<file(split).rows){row++;example().catch(report)}}
})()
