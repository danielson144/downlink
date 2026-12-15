'use strict'
// Piggyback a fixed failure category on the next API call, never error text.
let uiFault = ''
window.addEventListener('error',()=>{uiFault='script'})
window.addEventListener('unhandledrejection',()=>{uiFault='promise'})
const $ = id => document.getElementById(id)
const moveyUrl = ['downlink','downlink.home.arpa'].includes(location.hostname)
  ? location.origin.replace('://downlink','://movey')+'/' : ''
if(moveyUrl){
  $('movey').href=moveyUrl
  $('movey').hidden=false
}
const paths = {
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
  tune:'M3 7h5m4 0h9M3 17h9m4 0h5M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M16 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  peers:'M15 20v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0M16 4a3.5 3.5 0 0 1 0 7m1 3a5 5 0 0 1 5 5v1',
  seeds:'M4 19h16M12 16V4m-5 5 5-5 5 5M3 13v6m18-6v6',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  file:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6M9 17h4',
  movey:'M2 19V4l10 10L22 4v15M7 17l5 5 5-5',
  close:'M6 6l12 12M18 6 6 18',
  folder:'M3 5a1 1 0 0 1 1-1h5l3 3h8a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z',
  down:'M12 3v13m-6-6 6 6 6-6M3 21h18',
  up:'M12 17V4m-6 6 6-6 6 6M3 21h18',
  history:'M4 5v5h5M4 10a9 9 0 1 1 1 7m7-10v6l4 2',
  settings:'M3 7h5m4 0h9M3 17h11m4 0h3M8 4h4v6H8zM14 14h4v6h-4z',
  plus:'M12 3v18M3 12h18',
  disk:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0'
}
const icon = name => '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>'
document.querySelectorAll('i').forEach(el=>{el.innerHTML=icon(el.dataset.icon)})
const esc = x => String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
function bytes(n) {
  if(n == null || n < 0) return '—'
  const k=Math.min(4,Math.floor(Math.log(Math.max(n,1))/Math.log(1024)))
  return +(n/1024**k).toFixed(k?2:0)+' '+['B','KB','MB','GB','TB'][k]
}
const duration = n => n==null?'—':n<60?n+'s':n<3600?Math.floor(n/60)+'m '+n%60+'s':Math.floor(n/3600)+'h '+Math.floor(n%3600/60)+'m'
const percent = p => Math.floor(100*p)+'%'
const bar = p => '<progress max="1" value="'+Number(p)+'"></progress>'
const line = (a,b) => '<div class="line"><span>'+esc(a)+'</span><span>'+esc(b)+'</span></div>'
let key=localStorage.keyToken || sessionStorage.keyToken, write=false, page='Transfers', filter='All'
let items=[], volumes=[], historyRows=[], online=false, selected=location.hash.slice(1), tab='Overview'
let currentFile, previewVersion=0, fileRows=[], sample=[], connected=false
function warn(msg='') {
  $('notice').hidden=!msg
  $('notice').textContent=msg
}
async function api(path,body,stream=false) {
  const headers=key?{Authorization:'Bearer '+key}:{'X-Downlink-Device':localStorage.manualLogin?'lan':'1'}
  if(uiFault) headers['X-Downlink-UI']=uiFault
  const res=await fetch('/api/v1/'+path,{headers,method:body?'POST':'GET',body})
  if(res.ok && uiFault===headers['X-Downlink-UI'])uiFault=uiFault==='stream'?'recovered':''
  if(res.status===401 && key){
    if(localStorage.keyToken===key)delete localStorage.keyToken
    if(sessionStorage.keyToken===key)delete sessionStorage.keyToken
  }
  if(res.status===401 && connected)location.reload()
  if(stream && res.ok) return res.body.pipeThrough(new TextDecoderStream()).getReader()
  const data=await res.json()
  if(!res.ok) throw Object.assign(Error(typeof data.detail==='string'?data.detail:'Check the request fields.'),{status:res.status})
  return data
}
function logout(){
  delete localStorage.keyToken
  delete sessionStorage.keyToken
  location.replace('/')
  location.reload()
}
$('logout').onclick=()=>{
  localStorage.manualLogin='1'
  logout()
}
async function showDevices(){
  if($('devices').hidden || !$('forgetDevice').hidden)return
  try{
    const list=await api('devices')
    $('deviceList').innerHTML=list.map(d=>'<div class="line"><span>'+esc(d.label)+'<br><small>Approved '+
      new Date(d.approved*1000).toLocaleDateString()+'</small></span><button data-revoke="'+Number(d.id)+'">Revoke</button></div>').join('')
  }catch(e){$('deviceMessage').textContent=e.message}
}
$('deviceList').onclick=async e=>{
  const id=e.target.dataset.revoke
  if(!id || !confirm('Revoke automatic access for this device?'))return
  try{await api('devices/'+id+'/revoke',{});await showDevices()}
  catch(e){$('deviceMessage').textContent=e.message}
}
$('approveDevice').onsubmit=async e=>{
  e.preventDefault()
  const body=new FormData()
  body.append('label',$('deviceName').value)
  try{
    await api('devices/approve',body)
    delete localStorage.manualLogin
    logout()
  }catch(e){$('deviceMessage').textContent=e.message}
}
$('forgetDevice').onclick=async()=>{
  if(!confirm('Require a key again on this device?'))return
  try{await api('devices/forget',{});logout()}
  catch(e){$('deviceMessage').textContent=e.message}
}
$('unlock').onsubmit=e=>{
  e.preventDefault()
  key=$('secret').value.trim()
  connect()
}
async function connect(initial=false){
  try {
    if(initial && key){
      const probe=await fetch('/api/v1/health',{headers:{'X-Downlink-Device':'lan'}})
      if(probe.ok && (await probe.json()).lan)key=''
    }
    let info=await api('health')
    if(key && info.scope==='write' && info.approval){
      const saved=key
      key=''
      try{
        info=await api('health')
        if(localStorage.keyToken===saved)delete localStorage.keyToken
        if(sessionStorage.keyToken===saved)delete sessionStorage.keyToken
      }catch{key=saved}
    }
    connected=true
    write=info.scope==='write'
    if(key){
      const storage=$('remember').checked || localStorage.keyToken?localStorage:sessionStorage
      storage.keyToken=key
    }
    $('secret').value=''
    $('login').hidden=true
    $('shell').hidden=false
    $('scope').textContent=write?'Read and write access':'Read-only access'
    if(info.device)$('scope').textContent=info.server?'Automatic access on this server':'Automatic access on this approved device'
    if(info.lan)$('scope').textContent='Home network access · All devices on this subnet can manage transfers and delete files.'
    $('logout').hidden=info.lan
    $('devices').hidden=info.lan || !write || !info.approval
    $('approveDevice').hidden=info.device
    $('forgetDevice').hidden=!info.device || info.server
    $('add').hidden=!write
    $('add').disabled=true
    render()
    refreshStorage()
    setInterval(refreshStorage,30000)
    listen()
  } catch(e){
    if(initial && key && e.status===401){
      key=''
      return connect(true)
    }
    if(initial && e.status!==401 && e.status!==403){
      $('offlineLogin').hidden=false
      setTimeout(()=>{ $('offlineLogin').hidden=true; connect(true) },4000)
      return
    }
    $('login').hidden=false
    $('retryDevice').hidden=!localStorage.manualLogin && e.status===401
    $('loginError').textContent=initial && !key && e.status===401?'':e.message
  }
}
function renderStorage(volume){
  const disk=$('disk')
  const label=esc(volume?.label??'Storage')
  if(!volume || volume.free==null || !(volume.total>0)){
    disk.innerHTML=label+'<b>'+(volume?'Unavailable':'Unconfigured')+'</b>'
    return
  }
  const {total,free}=volume
  const used=total-free
  const percentUsed=100*(used/total)
  const amount=(name,value)=>'<span>'+name+'<b>'+bytes(value)+'</b></span>'
  disk.innerHTML='<span class="driveName">'+icon('disk')+label+'</span><b>'+percentUsed.toFixed(1)+'% used</b>'+
    '<span class="capacityBar" role="meter" aria-label="'+label+' storage used" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+percentUsed.toFixed(1)+'" aria-valuetext="'+bytes(used)+' used of '+bytes(total)+'">'+
    '<span class="usedSpace" style="width:'+percentUsed+'%"></span><span class="freeSpace"></span></span>'+
    '<span class="capacityValues">'+amount('Used',used)+amount('Free',free)+amount('Total',total)+'</span>'
}
async function refreshStorage(){
  try {
    volumes=await api('storage')
    const v=volumes[0]
    renderStorage(v)
    $('locations').innerHTML=volumes.map(v=>line(v.label,v.free==null?'Unavailable':bytes(v.free)+' free of '+bytes(v.total))).join('')||'No destinations configured.'
    if($('modal').open) fillFolders($('destination').value)
    syncAddButton()
  } catch(e){warn(e.message)}
}
function graph(id,field){
  const max=Math.max(1,...sample.map(s=>s[field]))
  const points=sample.map((s,i)=>[140*i/Math.max(1,sample.length-1),40-38*s[field]/max].join(',')).join(' ')
  $(id).innerHTML=sample.length<2?'':'<polygon points="0,42 '+points+' 140,42" fill="currentColor" opacity=".14"/><polyline points="'+points+'" stroke="currentColor" stroke-width="2" fill="none"/>'
}
let launchpadFile, reviewTicket
function syncAddButton(){
  $('add').disabled=!online||!volumes.some(v=>v.free!=null)
  const launch = /^#review=([a-f0-9]{64})$/.exec(location.hash)
  if(!launch && location.hash!=='#add') return
  if(!write) return warn('Adding torrents requires a write key.')
  if(!$('add').disabled && !$('modal').open){
    history.replaceState(null,'',location.pathname)
    selected=''
    reviewTicket=launch?.[1]
    openAdd(launchpadFile)
    launchpadFile=undefined
  }
}
function searchLink(name){
  const title=name.replace(/[._]+/g,' ').trim()
  const query=title.split(/\s+(?=(?:2160p|1080[pi]|720p|480p|UHD|BluRay|WEB[- ]?DL|WEBRip|REPACK)\b)/i)[0]
  return '<a target="_blank" rel="noopener noreferrer" href="https://iptorrents.com/t?q='+encodeURIComponent(query)+'">'+icon('search')+'Search IPTorrents</a>'
}
const cleanupDuration=minutes=>minutes===1?'60 seconds':Number(minutes)+' minutes'
function showRemovals(data){
  const box=$('removals')
  const html=data.removals.map(r=>'<article><div><strong>'+esc(r.name)+'</strong><small>Removed after '+cleanupDuration(r.minutes)+
    ' at zero bytes</small>'+searchLink(r.name)+'</div>'+
    (write?'<button aria-label="Dismiss removal" data-dismiss="'+Number(r.id)+'">'+icon('close')+'</button>':'')+'</article>').join('')
  if(box.innerHTML!==html)box.innerHTML=html
  $('cleanupRule').textContent=data.cleanup_minutes?
    'Downloads that stay at zero bytes for '+cleanupDuration(data.cleanup_minutes)+' are canceled automatically.':'Off'
}
$('removals').onclick=async e=>{
  const button=e.target.closest('button[data-dismiss]')
  if(!button)return
  try{await api('removals/'+button.dataset.dismiss+'/dismiss',{});button.closest('article').remove()}
  catch(err){warn(err.message)}
}
function update(data){
  if(data.removals)showRemovals(data)
  online=!data.detail
  $('status').textContent=online?'Connected':'Engine offline'
  $('status').classList.toggle('live',online)
  warn(data.detail)
  syncAddButton()
  items=data.items||[]
  if(online) sample=[...sample.slice(-46),data]
  else sample=[]
  $('down').textContent=online?bytes(data.download)+'/s':'—'
  $('up').textContent=online?bytes(data.upload)+'/s':'—'
  graph('downloads','download')
  graph('uploads','upload')
  render()
}
async function listen(){
  while(true){
    try {
      const reader=await api('events',null,true)
      let buffer=''
      while(true){
        const {value,done}=await reader.read()
        if(done) break
        buffer+=value
        const events=buffer.split('\n\n')
        buffer=events.pop()
        for(const event of events) if(event.startsWith('data: ')) update(JSON.parse(event.slice(6)))
      }
    } catch {}
    uiFault ||= 'stream'
    update({detail:'Connection interrupted. Reconnecting…'})
    await new Promise(resolve=>setTimeout(resolve,4000))
  }
}
function match(t,f){
  return f==='All'||(f==='Completed'?t.progress===1:t.status===f)
}
function sourceSummary(t){
  if(t.status!=='Downloading')return ''
  const total=t.total_seeds==null?'unknown':Number(t.total_seeds)
  const active=t.active_peers==null?'unavailable':Number(t.active_peers)+(t.active_peers===1?' peer':' peers')
  return '<small class="sources">Seeders: '+Number(t.seeds)+' connected / '+total+' total · Downloading from: '+active+'</small>'
}
function mobileStats(t){
  const seed=t.status==='Seeding'
  if(!seed && t.status!=='Downloading')return ''
  const cell=(symbol,label,value)=>'<span><small>'+icon(symbol)+label+'</small><strong>'+esc(value)+'</strong></span>'
  const rate=cell(seed?'up':'down',seed?'Upload':'Download',bytes(seed?t.upload:t.download)+'/s')
  const seeds=cell('seeds','Seeders',t.seeds+' / '+(t.total_seeds??'\u2014'))
  const sending=t.active_peers==null?'\u2014':t.active_peers+(t.active_peers===1?' peer':' peers')
  const peers=cell('peers',seed?'Peers':'From',seed?t.peers:sending)
  return '<span class="mobileStats">'+rate+seeds+peers+'</span>'
}
function render(){
  if($('queue').hidden) return
  const field=$('sort').value
  const seeding=page==='Seeding'
  $('filters').hidden=$('moreFilters').hidden=seeding
  $('options').classList.toggle('custom',field!=='added')
  const extra=$('moreFilters').querySelector('[data-filter="'+filter+'"]')
  $('clearView').hidden=seeding || !extra || !$('viewOptions').hidden
  for(const button of viewButtons){
    const view=button.dataset.filter
    const count=items.filter(t=>match(t,view)).length
    button.lastElementChild.textContent=count
    button.setAttribute('aria-label',view+' ('+count+')')
    button.setAttribute('aria-pressed',String(view===filter))
    if(button===extra)$('clearView').firstElementChild.textContent=view+' ('+count+')'
  }
  const list=items.filter(t=>match(t,page==='Seeding'?'Seeding':filter)&&[t.name,t.category,t.tags].join(' ').toLowerCase().includes($('search').value.toLowerCase()))
  list.sort((a,b)=>field==='name'?a.name.localeCompare(b.name):b[field]-a[field])
  const focus=document.activeElement.dataset.key
  $('rows').innerHTML=list.map(t=>{
    const seed=t.status==='Seeding'
    const stats=mobileStats(t)
    const eta=stats && !seed && t.eta!=null?'<span class="remaining">'+icon('clock')+duration(t.eta)+'</span>':''
    return '<button class="grid row '+(selected===t.id?'selected':'')+'" aria-controls="inspect" aria-expanded="'+(selected===t.id)+'" data-key="'+esc(t.id)+'"><span class="identity"><b>'+esc(t.name)+'</b><small>'+bytes(t.size)+' · '+esc(t.status)+eta+'</small>'+sourceSummary(t)+'</span><span>'+percent(t.progress)+bar(t.progress)+'</span>'+stats+'<span><em class="'+(seed?'seed':'')+'">'+(seed?'↑':'↓')+'</em> '+bytes(seed?t.upload:t.download)+'/s</span><span>'+duration(t.eta)+'</span></button>'
  }).join('')||'<div class="empty"><h2>'+(online?(items.length?'No matching transfers':'No transfers yet'):'Waiting for the engine')+'</h2>'+(online?(items.length?'Change the search or filter.':write?'Drop a .torrent file or add a magnet link.':'Your transfers will appear here.'):'Live transfers will appear when connected.')+'</div>'
  if(focus) document.querySelector('[data-key="'+CSS.escape(focus)+'"]')?.focus({preventScroll:true})
  const row=list.find(t=>t.id===selected)
  $('inspect').hidden=!row
  if(row) inspect(row)
}
function inspect(t){
  const paused=t.status==='Paused'
  const actions=write?'<div class="actions"><button data-action="'+(paused?'resume':'pause')+'">'+(paused?'Resume':'Pause')+'</button><button data-action="recheck">Recheck</button><button data-action="delete">Delete</button></div>':''
  const imports=moveyUrl && t.progress===1 && /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/i.test(t.id)
    ? '<a class="movey transfer-imports" target="_blank" rel="noopener noreferrer" href="'+moveyUrl+'#transfer='+t.id+'">View imports in Movey ↗</a>' : ''
  const summary='<article><h2>'+esc(t.name)+'</h2><p class="muted">'+bytes(t.size)+' · '+esc(t.status)+' · '+percent(t.progress)+'</p>'+bar(t.progress)+imports+actions+'</article>'
  const tabs='<div class="tabs">'+['Overview','Files'].map(f=>'<button data-tab="'+f+'" class="'+(tab===f?'on':'')+'">'+f+'</button>').join('')+'</div>'
  const sources=t.status==='Downloading'
    ?line('Seeders connected / total',t.seeds+' / '+(t.total_seeds??'Unknown'))+
      line('Downloading from',t.active_peers==null?'Unavailable':t.active_peers+(t.active_peers===1?' peer':' peers')+' ('+t.active_seeds+(t.active_seeds===1?' seeder':' seeders')+')')
    :line('Seeders connected / total',t.seeds+' / '+(t.total_seeds??'Unknown'))+line('Connected peers',t.peers)
  const overview=line('Destination',t.destination)+line('Local ratio',t.ratio.toFixed(2))+line('Seeding time',duration(t.seconds))+sources+line('Downloaded / uploaded',bytes(t.downloaded)+' / '+bytes(t.uploaded))+line('Category',t.category||'—')+line('Tags',t.tags||'—')+line('Added',new Date(t.added*1000).toLocaleString())
  const files=fileRows.map(f=>'<div class="line"><span>'+esc(f.name)+'<br><small>'+bytes(f.size)+' · '+percent(f.progress)+'</small></span><select aria-label="Priority for '+esc(f.name)+'" data-index="'+Number(f.index)+'" '+(write?'':'disabled')+'>'+Object.entries({0:'Skip',1:'Normal',6:'High',7:'Maximum'}).map(([id,name])=>'<option value="'+id+'" '+(id==f.priority?'selected':'')+'>'+name+'</option>').join('')+'</select></div>').join('')
  if(!$('inspect').contains(document.activeElement)||document.activeElement.tagName!=='SELECT')
    $('inspect').innerHTML=summary+'<article>'+tabs+(tab==='Overview'?overview:files||'<p>Waiting for file metadata.</p>')+'</article>'
}
async function loadFiles(){
  const id=selected
  try{
    const data=await api('transfers/'+id)
    if(id===selected){fileRows=data.files;render()}
  } catch(e){warn(e.message)}
}
setInterval(()=>{if(tab==='Files'&&!$('inspect').hidden&&!$('queue').hidden&&online) loadFiles()},6000)
$('inspect').onchange=async e=>{
  const el=e.target
  el.blur()
  try{await api('transfers/'+selected+'/files/'+el.dataset.index+'?value='+el.value,{})}
  catch(err){warn(err.message)}
  await loadFiles()
}
$('inspect').onclick=async e=>{
  const {action,tab:choice}=e.target.dataset
  if(choice){tab=choice; render(); if(tab==='Files') loadFiles()}
  if(!action) return
  if(action==='delete'){
    const transfer=items.find(t=>t.id===selected)
    if(!transfer)return
    $('deleteName').textContent=transfer.name
    $('deletePath').textContent=transfer.destination
    $('deleteError').textContent=''
    $('deleteDialog').dataset.id=transfer.id
    $('deleteDialog').showModal()
    return
  }
  try{
    await api('transfers/'+selected+'/actions/'+action,{})
    update(await api('transfers'))
  }catch(err){warn(err.message)}
}
$('cancelDelete').onclick=()=>$('deleteDialog').close()
$('deleteDialog').oncancel=e=>{if($('confirmDelete').disabled)e.preventDefault()}
$('confirmDelete').onclick=async()=>{
  const dialog=$('deleteDialog')
  const id=dialog.dataset.id
  $('confirmDelete').disabled=$('cancelDelete').disabled=true
  try{
    await api('transfers/'+id+'/actions/delete?confirm=true',{})
    dialog.close()
    if(selected===id){
      selected='';tab='Overview';fileRows=[]
      history.replaceState(null,'',location.pathname+location.search)
    }
    update(await api('transfers'))
    refreshStorage()
  }catch(err){
    if(dialog.open)$('deleteError').textContent=err.message
    else warn(err.message)
  }finally{
    $('confirmDelete').disabled=$('cancelDelete').disabled=false
  }
}
$('rows').onclick=e=>{
  const row=e.target.closest('button')
  if(!row) return
  selected=selected===row.dataset.key?'':row.dataset.key
  history.replaceState(null,'',selected?'#'+selected:location.pathname+location.search)
  tab='Overview';fileRows=[];render()
  if(selected) $('inspect').scrollIntoView({block:'nearest'})
}
$('moreFilters').innerHTML=['Paused','Completed','Error','Queued','Checking','Moving']
  .map(view=>'<button data-filter="'+view+'">'+view+' <span></span></button>').join('')
const viewButtons=document.querySelectorAll('[data-filter]')
function reveal(control,open){
  $(control).setAttribute('aria-expanded',String(open))
  $($(control).getAttribute('aria-controls')).hidden=!open
}
function chooseView(view){
  filter=view
  reveal('options',false)
  render()
  const active=$('filters').querySelector('[aria-pressed=true]')
  ;(active||$('clearView')).focus({preventScroll:true})
}
viewButtons.forEach(button=>button.onclick=()=>chooseView(button.dataset.filter))
$('clearView').onclick=()=>chooseView('All')
$('options').onclick=()=>{
  reveal('options',$('viewOptions').hidden)
  render()
}
$('findTransfers').onclick=()=>{
  const open=$('search').hidden
  reveal('findTransfers',open)
  if(open)$('search').focus()
  else {$('search').value='';render()}
}
$('queue').addEventListener('keydown',e=>{
  if(e.key!=='Escape')return
  if(!$('viewOptions').hidden){$('options').click();$('options').focus()}
  else if(!$('search').hidden){$('findTransfers').click();$('findTransfers').focus()}
})
$('sort').value=localStorage.order||'added'
$('sort').onchange=()=>{localStorage.order=$('sort').value;render()}
$('search').oninput=render
function showHistory(){
  $('log').innerHTML=historyRows.filter(r=>r.name.toLowerCase().includes($('find').value.toLowerCase())).map(r=>line(r.name,r.action+' · '+new Date(r.time*1000).toLocaleString())+(r.action.startsWith('Auto-removed')?searchLink(r.name):'')).join('')||'<p>No matching actions.</p>'
}
$('find').oninput=showHistory
document.querySelectorAll('nav button').forEach(btn=>btn.onclick=async()=>{
  page=btn.dataset.page
  reveal('options',false)
  if(!$('search').value)reveal('findTransfers',false)
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b===btn))
  $('heading').textContent=page
  $('movey').hidden=!moveyUrl || !['Transfers','Seeding'].includes(page)
  $('history').hidden=page!=='History'
  $('settings').hidden=page!=='Settings'
  $('queue').hidden=$('overview').hidden=['History','Settings'].includes(page)
  if(page==='Settings')showDevices()
  if(page==='History'){
    try{historyRows=await api('history');showHistory()}catch(e){warn(e.message)}
  }else render()
})
function appearance(){
  document.documentElement.classList.toggle('violet',$('accent').value==='purple')
  document.body.classList.toggle('compact',$('compact').checked)
  localStorage.accent=$('accent').value
  localStorage.compact=$('compact').checked
}
$('accent').value=localStorage.accent||'teal'
$('compact').checked=localStorage.compact==='true'
$('accent').onchange=$('compact').onchange=appearance
appearance()
function source(){
  const body=new FormData()
  if(reviewTicket) body.append('ticket',reviewTicket)
  else if(currentFile) body.append('file',currentFile)
  else body.append('magnet',$('magnet').value.trim())
  return body
}
let ready=false
function showFolder(){
  const v=volumes.find(v=>v.label===$('destination').value)
  $('savePath').textContent=v?.path || v?.label || 'No destination'
  $('capacity').textContent=v?[v===volumes[0]?'Default':'',v.label,v.free==null?'Unavailable':bytes(v.free)+' free'].filter(Boolean).join(' · '):''
  $('start').disabled=!ready || v?.free==null
}
function toggleFolders(open){
  $('destination').hidden=!open
  $('changeFolder').setAttribute('aria-expanded',String(open))
  $('changeFolder').textContent=open?'Done':'Change'
}
function fillFolders(label){
  const select=$('destination')
  select.replaceChildren(...volumes.map(v=>{
    const option=new Option(v.label+' · '+(v.free==null?'Unavailable':v.path || bytes(v.free)+' free'),v.label)
    option.disabled=v.free==null
    return option
  }))
  if(label)select.value=label
  else select.selectedIndex=0
  $('changeFolder').hidden=volumes.length<2
  showFolder()
}
$('changeFolder').onclick=()=>{
  toggleFolders($('destination').hidden)
  if(!$('destination').hidden)$('destination').focus()
}
$('destination').onchange=()=>{showFolder();toggleFolders(false);$('changeFolder').focus()}
function previewMarkup(meta){
  const name='<strong>'+esc(meta.name)+'</strong>'
  if(meta.size==null)return name+'<small>Size and files will appear after metadata loads.</small>'
  const files=meta.files.map(f=>{
    const relative=f.name.startsWith(meta.name+'/')?f.name.slice(meta.name.length+1):f.name
    return line(relative,bytes(f.size))
  }).join('')
  return name+'<details><summary>'+meta.files.length+(meta.files.length===1?' file':' files')+' · '+bytes(meta.size)+'</summary><div class="contents">'+files+'</div></details>'
}
async function preview(){
  const version=++previewVersion
  $('problem').textContent=''
  $('preview').textContent=''
  $('sourceFields').hidden=!!reviewTicket
  $('replaceSource').hidden=true
  ready=false
  $('start').disabled=true
  if(!reviewTicket&&!currentFile&&!$('magnet').value.trim())return
  try{
    const meta=await api('preview',source())
    if(version!==previewVersion)return
    $('preview').innerHTML=previewMarkup(meta)
    if(currentFile){
      $('sourceFields').hidden=true
      $('replaceSource').hidden=false
    }
    ready=true
    showFolder()
  }catch(e){if(version===previewVersion)$('problem').textContent=e.message}
}
function openAdd(file){
  $('submit').reset()
  $('modalBody').scrollTop=0
  currentFile=file
  toggleFolders(false)
  fillFolders()
  $('start').textContent='Start download'
  $('modal').showModal()
  preview()
}
$('add').onclick=()=>openAdd()
$('close').onclick=()=>$('modal').close()
$('modal').onclose=()=>{
  if(reviewTicket){
    api('launch/cancel',source()).catch(()=>{})
    reviewTicket=undefined
  }
  previewVersion++;currentFile=null;$('submit').reset();$('preview').textContent=''
}
$('replaceSource').onclick=()=>{
  currentFile=null
  $('file').value=''
  preview()
  $('file').focus()
}
$('file').onchange=()=>{currentFile=$('file').files[0];$('magnet').value='';preview()}
$('magnet').oninput=()=>{currentFile=null;$('file').value='';preview()}
$('paused').onchange=()=>{$('start').textContent=$('paused').checked?'Add paused':'Start download'}
document.ondragover=e=>e.preventDefault()
document.ondrop=e=>{
  e.preventDefault()
  if(!connected||!write||$('add').disabled)return
  if(e.dataTransfer.files.length!==1){warn('Drop one .torrent file at a time.');return}
  openAdd(e.dataTransfer.files[0])
}
$('submit').onsubmit=async e=>{
  e.preventDefault()
  if($('start').disabled)return
  const body=source()
  body.append('destination',$('destination').value)
  body.append('paused',$('paused').checked)
  ready=false
  $('start').disabled=true
  try{
    const result=await api('transfers',body)
    reviewTicket=undefined
    selected=result.id
    history.replaceState(null,'','#'+selected)
    tab='Overview';fileRows=[];filter='All';$('search').value=''
    $('modal').close()
    document.querySelector('nav button').click()
    warn('Submitted to the engine. Waiting for confirmation…')
    const fresh=await api('transfers')
    update(fresh)
    if(!fresh.items.some(t=>t.id===selected)) warn('Submitted. Waiting for the engine to list this transfer.')
  }catch(e){
    if(!$('modal').open) warn(e.message)
    else { $('problem').textContent=e.message;ready=true;showFolder() }
  }
}
// A dropped file is only a preview. Submission still requires the user's click.
if(location.hash==='#drop' && window.opener){
  const sender=window.opener
  function receiveDrop(event){
    if(event.source!==sender || !['http://launchpad','http://launchpad.home.arpa'].includes(event.origin))return
    if(event.data?.type!=='launchpad:torrent')return
    const file=event.data.file
    if(!(file instanceof File) || !/\.torrent$/i.test(file.name) || !file.size || file.size>=5*1024**2)return
    window.removeEventListener('message',receiveDrop)
    sender.postMessage('downlink:received',event.origin)
    window.opener=null
    launchpadFile=file
    history.replaceState(null,'','#add')
    if(connected)syncAddButton()
  }
  window.addEventListener('message',receiveDrop)
  // This signal contains no file, login state or credentials.
  sender.postMessage('downlink:ready','*')
}
window.addEventListener('hashchange',()=>{if(connected)syncAddButton()})
$('retryDevice').onclick=()=>{
  delete localStorage.manualLogin
  key=''
  connect()
}
connect(true)
