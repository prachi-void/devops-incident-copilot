const deliveryNames={slack:'Slack message',draft:'GitHub draft PR'}

function deliveryCard(r){
 const buttons=[]
 const lines=[]
 if(r.resolved_at)lines.push('<p>Alert recovered · '+date(r.resolved_at)+'</p>')
 for(const [key,label] of Object.entries(deliveryNames)){
  const sent=r.actions?.[key]
  if(sent){
   const result=sent.result||'Waiting for confirmation'
   const link=key==='draft' && sent.state==='sent' && result.startsWith('https://github.com/')
   lines.push('<p><b>'+label+'</b> · '+esc(sent.actor)+' · '+esc(sent.state)+'<br>'+
    (link?'<a target="_blank" rel="noopener noreferrer" href="'+esc(result)+'">Open draft on GitHub</a>':esc(result))+'</p>')
  }else if(provider?.connectors?.[key] && ['approver','admin'].includes(identity.role)){
   buttons.push('<button data-delivery="'+key+'">Preview '+label+'</button>')
  }
 }
 if(!buttons.length && !lines.length)return ''
 return block('External actions','send',lines.join('')+'<div class="buttons">'+buttons.join('')+'</div>')
}

async function reviewDelivery(action){
 const id=item.id
 const path='incidents/'+id+'/actions/'+action
 const preview=await api(path)
 if(item.id!==id)return
 const panel=$('#delivery')
 $('#deliveryTitle').textContent=deliveryNames[action]+' · '+id
 $('#deliveryPlan').textContent=(preview.context[1]?'Alert recovered '+date(preview.context[1])+'\n':'')+JSON.stringify(preview.plan,null,2)
 const send=$('#approveDelivery')
 send.disabled=false
 send.textContent=action==='slack'?'Approve and send':'Approve and create draft'
 send.onclick=async()=>{
  send.disabled=true
  try{
   const updated=await api(path,{approve:true,revision:preview.revision})
   if(item.id===id){item=updated;render()}
   panel.close()
  }catch(e){panel.close();error(e)}
 }
 panel.showModal()
}

async function watchIncidents(){
 let cursor=''
 while(identity){
  try{
   const next=await api('changes?after='+encodeURIComponent(cursor))
   if(cursor!==next.revision){
    await refresh()
    const current=item
    if(current){
     const updated=await api('incidents/'+current.id)
     if(item===current && JSON.stringify(current)!==JSON.stringify(updated)){
      item=updated
      render()
     }
    }
    cursor=next.revision
   }
   $('#streamState').textContent='Live updates'
  }catch(e){
   $('#streamState').textContent='Reconnecting…'
   await new Promise(resolve=>setTimeout(resolve,5000))
  }
 }
}
