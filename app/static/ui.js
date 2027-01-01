const $ = id => document.getElementById(id)
let revision, busy=false, csrf, timer, dirty=false, previous=''
function toast(message){
  const out=document.querySelector('output')
  out.hidden=false
  out.textContent=message
  clearTimeout(timer)
  timer=setTimeout(()=>out.hidden=true,5000)
}
function signedOut(){
  csrf=null
  $('loading').hidden=true
  $('dashboard').hidden=$('exit').hidden=true
  $('login').hidden=false
}
async function request(path, data){
  const r=await fetch('/api/'+path,data===undefined?{}:{
    method:'POST',headers:{'X-Manager':'1',...(revision===undefined?{}:{'If-Match':String(revision)}),'X-CSRF':csrf||'','Content-Type':data instanceof File?'application/octet-stream':'application/json'},
    body:data instanceof File?data:JSON.stringify(data)
  })
  if(r.status===401) signedOut()
  if(!r.ok){
    const detail=(await r.json().catch(()=>({}))).detail
    throw Error(typeof detail==='string'?detail:r.status===413?'File too large':'Request rejected. Check your input.')
  }
  return r.json()
}
function node(tag,text){
  const el=document.createElement(tag)
  el.textContent=text
  return el
}
function item(...children){
  const el=document.createElement('div')
  el.className='item'
  el.append(...children)
  return el
}
function render(s){
  $('loading').hidden=true
  csrf=s.csrf
  $('dashboard').hidden=$('exit').hidden=false
  $('login').hidden=true
  $('notice').hidden=!s.initial
  $('version').textContent='SERVER / V'+s.version
  $('status').textContent='● Online'
  $('live').textContent='3s refresh'
  const p=s.process,u=s.updates
  const minutes=Math.max(0,Math.floor((Date.now()/1000-p.started)/60))
  $('uptime').textContent=Math.floor(minutes/60)+'h '+minutes%60+'m'
  $('process').textContent='PID '+p.pid+' · '+p.state+' · Firmware '+(p.firmware||'unset')
  $('tag').textContent=s.pin.release||'No release'
  $('sha').title=s.pin.commit
  $('sha').textContent=s.pin.commit.slice(0,12)
  $('checked').textContent=''+(u.checked?'Last synchronized '+new Date(u.checked*1000).toLocaleString():'No checks yet')
  const changed=u.latest&&(u.latest.commit!==s.pin.commit||u.latest.release!==s.pin.release)
  $('update').textContent=!s.config.check_updates?'Checks disabled':u.error?'Check failed':!u.latest?'Waiting for GitHub':changed?'Update available':'Pin is current'
  $('current').textContent=u.latest?'Latest · '+(u.latest.release||'—')+' / '+u.latest.commit.slice(0,12):'Manual approval required for releases'
  $('update').className=changed||u.error?'warn':''
  if(!dirty){
    revision=s.revision
    $('firmware').value=s.config.firmware
    $('check').checked=s.config.check_updates
    const names=new Set(s.networks.map(n=>n.name))
    if(s.config.interface)names.add(s.config.interface)
    $('network').replaceChildren(new Option('Unassigned',''),...[...names].map(n=>new Option(n,n)))
    $('network').value=s.config.interface
  }
  $('sample').textContent='Container · '+new Date(s.updated*1000).toLocaleTimeString()+' · '+(s.selected||'No selection')
  $('warnings').replaceChildren(...s.warnings.map(text=>node('div',text)))
  $('interfaces').replaceChildren(...s.networks.map(n=>{
    const block=node('div','')
    const label=node('b',n.name+(n.name===p.interface?' · selected':''))
    block.append(item(label,node('small',(n.up?'Up':'Down')+' · MTU '+n.mtu)))
    for(const [key,value] of [['MAC',n.mac],['IPv4',n.ipv4.join(', ')],['IPv6',n.ipv6.join(', ')]]){
      const row=node('div','')
      row.append(node('small',key),node('code',value||'—'))
      block.append(row)
    }
    return block
  }))
  $('capacity').textContent=s.files.length+' / 128 files · '+(s.files.reduce((a,f)=>a+f.size,0)/1048576).toFixed(2)+' / 32 MiB · Storage only'
  if(previous!==JSON.stringify(s.files)){
    previous=JSON.stringify(s.files)
    $('files').replaceChildren(...s.files.map(f=>{
      const del=node('button','Delete')
      del.onclick=()=>confirm('Delete '+f.name+'?')&&run('delete?name='+encodeURIComponent(f.name),{})
      const hash=node('code',f.digest.slice(0,16)+'…')
      hash.title=f.digest
      const arch=node('small',f.machine?f.machine+' · '+f.bits+' bit · '+f.endian+' endian':f.status)
      if(!f.machine)arch.className='warn'
      return item(node('b',f.name),arch,hash,node('small',f.size+' bytes'),del)
    }))
  }
  if(!s.files.length)$('files').replaceChildren(node('p','No files yet. Upload an ELF up to 8 MiB to archive it.'))
  $('logs').textContent=s.logs.map(e=>new Date(e.time*1000).toLocaleString()+'  '+e.level.toUpperCase()+'  '+e.message).join('\n')
}
async function refresh(){
  try{render(await request('state'))}catch{
    $('status').textContent='Disconnected'
    $('live').textContent='Paused'
    if(!csrf)signedOut()
  }
}
async function run(path,data){
  if(busy)return
  busy=true
  document.querySelectorAll('button').forEach(button=>button.disabled=true)
  try{
    await request(path,data)
    if(['logout','password'].includes(path)){location.replace('/');return}
    if(["config","config/import","restore","login"].includes(path))dirty=false
    await refresh()
    if(path!=='login')toast('Changes saved')
  }catch(e){toast(e.message)}
  finally{
    busy=false
    document.querySelectorAll('button').forEach(button=>button.disabled=false)
  }
}
$('login').onsubmit=e=>{e.preventDefault();run('login',{password:$('pass').value});$('pass').value=''}
$('exit').onclick=()=>run('logout',{})
$('password').onsubmit=e=>{e.preventDefault();run('password',{password:$('newpass').value});$('newpass').value=''}
$('settings').oninput=()=>dirty=true
$('settings').onsubmit=e=>{
  e.preventDefault()
  run('config',{firmware:$('firmware').value,interface:$('network').value,check_updates:$('check').checked})
}
$('add').onclick=()=>$('file').click()
$('restore').onclick=()=>$('backup').click()
for(const id of ['file','backup'])$(id).onchange=e=>{
  const file=e.target.files[0]
  if(file&&(id==='file'||confirm('Replace all settings and files with this backup?')))run(id==='file'?'upload?name='+encodeURIComponent(file.name):'restore',file)
  e.target.value=''
}
refresh()
setInterval(()=>{if(csrf&&!busy&&!document.hidden)refresh()},3000)
$('import').onclick=()=>$('settingsFile').click()
$('settingsFile').onchange=e=>{
  const file=e.target.files[0]
  if(file&&confirm('Replace the current settings?'))run('config/import',file)
  e.target.value=''
}
