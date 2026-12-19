const signin=$('#signin')
const accountPanel=$('#accountPanel')
const roles=['viewer','engineer','approver','admin']
const roleOptions=current=>roles.map(role=>'<option '+(role===current?'selected':'')+'>'+role+'</option>').join('')
const formValues=form=>Object.fromEntries(new FormData(form))

function enter(user){
 identity=user
 document.body.dataset.role=user.role
 document.body.classList.remove('locked')
 $('#gate').hidden=true
 signin.reset()
 $('#account').textContent=user.name+' · '+user.role
 $('#profile').textContent='Signed in as '+user.name+' · '+user.role
 $('#adminTools').hidden=user.role!=='admin'
 if(['viewer','approver'].includes(user.role))$('#empty').textContent='No incidents yet.'
 settings().then(refresh).catch(error)
 setInterval(()=>refresh().catch(error),15000)
}
async function startSession(){
 const state=await api('auth/session')
 if(state.user)return enter(state.user)
 $('#bootstrap').hidden=!state.setup
 $('#setupCode').required=state.setup
 $('#welcome').textContent=state.setup?'Set up your workspace':'Sign in to your workspace'
 signin.elements.password.autocomplete=state.setup?'new-password':'current-password'
 const button=signin.querySelector('button')
 button.textContent=state.setup?'Create administrator':'Sign in'
 button.disabled=false
 signin.onsubmit=async event=>{
  event.preventDefault()
  button.disabled=true
  const data={name:signin.elements.username.value,password:signin.elements.password.value}
  if(state.setup)data.code=$('#setupCode').value
  try{enter(await api(state.setup?'auth/setup':'auth/login',data))}
  catch(e){$('#loginError').textContent=e.message}
  finally{button.disabled=false}
 }
}
$('#setupFile').onchange=async event=>{
 const file=event.target.files[0]
 $('#setupCode').value=''
 if(file && file.size<1024)$('#setupCode').value=(await file.text()).trim()
}
function action(fn){
 return async event=>{
  event.preventDefault()
  $('#feedback').textContent=''
  try{await fn(event.currentTarget)}
  catch(e){$('#feedback').textContent=e.message}
 }
}
$('#account').onclick=action(async()=>{
 accountPanel.showModal()
 if(identity.role==='admin')await members()
})
$('#exitPanel').onclick=()=>accountPanel.close()
accountPanel.onclose=()=>{
 accountPanel.querySelectorAll('form').forEach(form=>form.reset())
 accountPanel.querySelectorAll('details').forEach(panel=>panel.open=false)
}
$('#logout').onclick=action(async()=>{await api('auth/logout',{});location.reload()})
$('#changePassword').onsubmit=action(async form=>{
 await api('auth/password',formValues(form))
 form.reset()
 $('#feedback').textContent='Password updated. Other sessions were signed out.'
})
$('#invite select').innerHTML=roleOptions('viewer')
$('#invite').onsubmit=action(async form=>{
 await api('auth/users',formValues(form))
 form.reset()
 await members()
 $('#feedback').textContent='Account created.'
})
async function members(){
 const users=await api('auth/users')
 $('#members').innerHTML=users.map(user=>'<div class="member"><b>'+esc(user.name)+'</b>'+
 (user.name===identity.name?'Admin · You':'<select aria-label="Role">'+roleOptions(user.role)+'</select>'+
 '<label><input type="checkbox" '+(user.enabled?'checked':'')+'> Active</label><button>Save</button>')+'</div>').join('')
 for(const row of $('#members').children){
  const save=row.querySelector('button')
  if(save)save.onclick=action(async()=>{
   const name=row.querySelector('b').textContent
   await api('auth/users/'+encodeURIComponent(name),{role:row.querySelector('select').value,enabled:row.querySelector('input').checked},'PATCH')
   $('#feedback').textContent='Updated '+name+'. Previous sessions were revoked.'
   await members()
  })
 }
}
async function historyPage(before=0){
 const events=await api('auth/audit?before='+before)
 $('#history').insertAdjacentHTML(before?'beforeend':'afterbegin',events.map(e=>
  '<p><b>'+esc(e.actor)+'</b> · '+esc(e.action)+' '+esc(e.target)+'<br><small>'+date(e.created)+' · HTTP '+e.status+'</small></p>').join(''))
 $('#older').hidden=events.length<50
 $('#older').onclick=action(()=>historyPage(events.at(-1).id))
}
$('#latest').onclick=action(()=>{
 $('#history').replaceChildren()
 return historyPage()
})
$('#historyPanel').ontoggle=()=>{if($('#historyPanel').open)$('#latest').click()}
startSession().catch(e=>$('#loginError').textContent=e.message)
