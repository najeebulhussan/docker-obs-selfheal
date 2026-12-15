'use strict';
const $ = id => document.getElementById(id);
const icons = {
  pulse:'M2 13h5l3-9 4 16 3-10 2 3h3', grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  activity:'M2 12h4l4-8 4 16 4-8h4', server:'M3 4h18v6H3zM3 14h18v6H3zM7 7h1m-1 10h1',
  calendar:'M4 5h16v16H4zM4 10h16M8 3v4m8-4v4M8 14h2m4 0h2m-8 3h2',
  layers:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3',arrow:'M4 12h16m-6-6 6 6-6 6',
  right:'M9 6l6 6-6 6', refresh:'M20 4v6h-6m6 0a8 8 0 1 0-1 7',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5', search:'M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0Zm-2 6 5 5',
  check:'M4 12l5 5L20 6', circle:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM7 12l3 3 6-6',
  time:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2', close:'M6 6l12 12M6 18 18 6',
  alert:'M12 3 2 21h20L12 3ZM12 9v4m0 3v1',bell:'M4 17h16l-2-3V9a6 6 0 0 0-12 0v5zM10 20q2 2 4 0'
};
const icon = name => '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="'+icons[name]+'"/></svg>';
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const esc = s => String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pretty = s => s.replaceAll('_',' ').replace(/^\w/,c=>c.toUpperCase());
const fmt = t => new Date(t*1000).toISOString().slice(11,19);
const stamp = t => new Date(t*1000).toISOString().slice(0,19).replace('T',' ');
const idText = id => 'INC-'+String(id).padStart(4,'0');
const title = {overview:'Incident overview',incidents:'Incidents',services:'Services',maintenance:'Maintenance'};
const health = n => ({1:'healthy',0:'failed'})[n]||'unknown';
const preview = window.training;
let state, token='', page='overview', stale=false, sequence=0, timer, notice, busy=false;
function tone(value){
  if (['healthy','verified','resolved','resumed','cleared'].includes(value)) return 'ok';
  if (['failed','timeout','error','denied','circuit_open'].includes(value)) return 'bad';
  if (['waiting','manual','holding','uncertain'].includes(value)) return 'warn';
  if (['active','approved','verifying','requested','applied','dispatching'].includes(value)) return 'info';
  return '';
}
function badge(value) {
  return '<span class="badge '+tone(value)+'"><i class="dot"></i>'+esc(pretty(value))+'</span>';
}
function flash(text){
  clearTimeout(notice); $('toast').textContent=text; $('toast').hidden=false;
  notice=setTimeout(()=>$('toast').hidden=true,4200);
}
async function api(path, body){
  const controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),8500);
  try {
    const headers={Authorization:'Bearer '+token};
    if(body) headers['Content-Type']='application/json';
    const res=await fetch('/api/'+path,{method:body?'POST':'GET',headers,signal:controller.signal,
      body:body?JSON.stringify(body):undefined,cache:'no-store',redirect:'error'});
    if(!res.ok) throw new Error(String(res.status));
    return await res.json();
  } finally { clearTimeout(timeout); }
}
function lock(error=''){
  clearInterval(timer); sequence++; token=''; state=null; $('key').value='';
  $('workspace').hidden=true; $('login').hidden=false; $('detail').close();
  for(const name of ['summary','map','requests','rows','detail']) $(name).replaceChildren();
  $('problem').textContent=error; $('key').focus();
}
async function load(){
  if(!preview && !token) return;
  const current=++sequence;
  try{
    const data=preview ? preview.read() : await api('state');
    if(current!==sequence) return;
    state=data; stale=false;
    $('login').hidden=true; $('workspace').hidden=false; $('banner').hidden=true;
    $('connection').textContent=preview?'Interactive demo':'Live';
    $('connection').className='good'; $('clock').textContent=fmt(state.now)+' UTC';
    render();
  } catch(e){
    if(current!==sequence) return;
    if(e.message==='401'||!state) return lock(e.message==='401'?'Key rejected. Check the operator key.':'Unable to connect. Check the listener.');
    stale=true; $('connection').textContent='Disconnected'; $('connection').className='bad';
    $('banner').hidden=false; $('banner').textContent='Showing the last snapshot. Changes are disabled until the connection returns.';
  }
}
$('unlock').onsubmit=async e=>{
  e.preventDefault();token=$('key').value.trim();$('key').value='';
  await load();if(state){navigate('overview');timer=setInterval(load,5000);}
};
$('logout').onclick=()=>preview?location.reload():lock();
$('refresh').onclick=load;
function navigate(next){
  page=next;
  $('breadcrumb').textContent=pretty(page);
  $('title').textContent=title[page];
  $('overview').hidden=page!=='overview';
  $('more').hidden=page!=='overview';
  $('find').value='';
  const inventory=['services','maintenance'].includes(page);
  $('listTitle').textContent=inventory?(page==='maintenance'?'Maintenance windows':'Service inventory'):(page==='overview'?'Recent incidents':'Incident history');
  const options=inventory?['healthy','failed','unknown','paused']:['waiting','verified','resolved','timeout','denied','observed','maintenance'];
  $('filter').innerHTML='<option value="">All statuses</option>'+options.map(s=>'<option value="'+s+'">'+pretty(s)+'</option>').join('');
  document.querySelectorAll('nav button').forEach(b=>{
    if(b.dataset.page===page)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
  });
  render();window.scrollTo(0,0);
}
function render(){
  if(!state)return;
  const s=state.services, tickets=state.incidents, waiting=tickets.filter(r=>r.state==='waiting');
  const healthy=s.filter(r=>r.health===1).length;
  const count=tickets.filter(r=>r.state==='verified').length;
  const paused=s.filter(r=>r.until).length;
  const stats=[
    ['Healthy services',healthy,'of '+s.length,'server','ok'],
    ['Failed checks',s.filter(r=>r.health===0).length,s.filter(r=>r.health===-1).length+' unknown','activity','bad'],
    ['Pending approvals',waiting.length,'in queue','time','warn'],
    ['Verified restarts',count,'in history','circle','ok']
  ];
  $('summary').innerHTML=stats.map(([name,n,caption,i,c])=>'<div class="stat"><div class="statLabel">'+name+'<span class="'+c+'">'+icon(i)+'</span></div><strong>'+n+'</strong><small>'+caption+'</small></div>').join('');
  $('foot').textContent=paused+' in maintenance · Latest 100 records from 7 days';
  if(page==='overview'){
    mapView();
    $('pending').textContent=waiting.length;
    const queue=waiting.map(r=>'<article class="request"><div class="row">'+badge('waiting')+'<time>'+Math.max(0,Math.ceil((r.expires-state.now)/60))+' min left</time></div><h3>Restart '+esc(r.service)+'?</h3><p>Health checks returned HTTP 5xx for at least 20 seconds. Review this incident before acting.</p><div class="actions"><button data-info="'+r.id+'">Details</button><button class="primary" data-review="'+r.id+'">Review '+icon('arrow')+'</button></div></article>').join('');
    replaceStable('requests',queue||empty('No requests waiting','Services in manual mode will appear here after a sustained failure.'));
    $('logHealth').textContent='Loki · '+pretty(health(state.sources.loki));
  }
  renderRows();
}
function empty(head,desc){
  return '<div class="empty">'+icon('circle')+'<strong>'+head+'</strong><span>'+desc+'</span></div>';
}
function replaceStable(id,html){
  const el=$(id);
  if(el._markup!==html || !el.childNodes.length){
    const focused=el.contains(document.activeElement)?document.activeElement.dataset:null;
    el.innerHTML=html;el._markup=html;
    if(focused) for(const b of el.querySelectorAll('button')){
      if(JSON.stringify(b.dataset)===JSON.stringify(focused)){b.focus({preventScroll:true});break;}
    }
  }
}
function mapView(){
  const src=state.sources;
  function node(name,n,i,kind=''){
    const c=n===1?'ok':n===0?'bad':'muted';
    return '<div class="node '+kind+(n===0?' unhealthy':'')+'">'+icon(i)+'<div><b title="'+esc(name)+'">'+esc(name)+'</b><small><i class="dot '+c+'"></i>'+pretty(health(n))+'</small></div></div>';
  }
  const shown=[...state.services].sort((a,b)=>Number(a.health===1)-Number(b.health===1)).slice(0,4);
  $('map').innerHTML='<svg class="wires" aria-hidden="true"></svg><div class="mapGroup">'+node('Prometheus',src.prometheus,'activity')+node('Alertmanager',src.alertmanager,'bell')+'</div><div class="mapGroup">'+node('Listener',src.listener,'pulse','core')+'</div><div class="mapGroup">'+shown.map(r=>node(r.name,r.health,'server')).join('')+'</div>';
  draw();
}
function draw(){
  if(page!=='overview'||!$('map').offsetWidth)return;
  const groups=$('map').querySelectorAll('.mapGroup');
  if(!groups.length)return;
  const box=$('map').getBoundingClientRect(), rel=el=>{
    const r=el.getBoundingClientRect();
    return {x:r.left-box.left,y:r.top-box.top,w:r.width,h:r.height};
  };
  const [a,b]=[...groups[0].children].map(rel), hub=rel(groups[1].firstChild);
  let path='<path d="M'+(a.x+a.w/2)+' '+(a.y+a.h)+' V'+b.y+'"/>';
  function connect(left,right,alert){
    const x=left.x+left.w,y=left.y+left.h/2,end=right.y+right.h/2,mid=(x+right.x)/2;
    path+='<path class="'+(alert?'alert':'')+'" d="M'+x+' '+y+' C'+mid+' '+y+' '+mid+' '+end+' '+right.x+' '+end+'"/>';
  }
  connect(b,hub,false);
  for(const n of groups[2].children)connect(hub,rel(n),n.classList.contains('unhealthy'));
  $('map').querySelector('svg').innerHTML=path;
}
new ResizeObserver(draw).observe($('map'));
$('find').oninput=renderRows;
$('filter').onchange=renderRows;
function renderRows(){
  const q=$('find').value.trim().toLowerCase(),f=$('filter').value;
  const inventory=['services','maintenance'].includes(page);
  const columns=inventory?['Service','Health','Policy','Maintenance','Attempts','Manage']:['Incident','Service','Action','Status','Updated (UTC)','Report'];
  let list;
  if(inventory){
    const items=state.services.filter(r=>r.name.includes(q)&&(!f||f===health(r.health)||(f==='paused'&&r.until)));
    if(page==='maintenance')items.sort((a,b)=>(b.until||0)-(a.until||0));
    list=items.map(r=>['<strong>'+esc(r.name)+'</strong>',badge(health(r.health)),badge(r.mode),
      r.until?'Until '+fmt(r.until)+' UTC':'Off',r.attempts===null?'Lab':r.attempts+' / 2',
      '<button data-window="'+esc(r.name)+'">'+icon('calendar')+(r.until?'Resume':'Pause')+'</button>']);
  }else{
    const items=state.incidents.filter(r=>(r.service+' '+idText(r.id)+' '+r.action).toLowerCase().includes(q)&&(!f||f===r.state||f===r.action));
    list=items.slice(0,page==='overview'?6:100).map(r=>[
      '<span class="mono">'+idText(r.id)+'</span>','<strong>'+esc(r.service)+'</strong>',esc(pretty(r.action)),badge(r.state),
      '<time class="mono">'+stamp(r.changed).slice(5)+'</time>','<button class="link" data-info="'+r.id+'">Details '+icon('right')+'</button>']);
  }
  const html='<table><thead><tr>'+columns.map(c=>'<th scope="col">'+c+'</th>').join('')+'</tr></thead><tbody>'+list.map(row=>'<tr>'+row.map(cell=>'<td>'+cell+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
  replaceStable('rows',list.length?html:empty(q||f?'No matches':'No incidents recorded',q||f?'Change the search or status filter.':'New alerts and maintenance activity will appear here.'));
}
function dialog(title,body){
  const d=$('detail');
  d.innerHTML='<div class="row"><h2 id="dialogTitle">'+esc(title)+'</h2><button aria-label="Close" data-close>'+icon('close')+'</button></div>'+body;
  if(!d.open)d.showModal();
  d.querySelector('button').focus();
}
function details(r,review){
  if(!r)return flash('This incident changed. Refresh to see its current state.');
  const timeline='<ol class="timeline">'+r.events.map(e=>'<li><time class="mono">'+fmt(e.at)+'</time>'+esc(pretty(e.step))+'</li>').join('')+'</ol>';
  const desc='<div class="row"><strong>'+esc(r.service)+' · '+esc(pretty(r.action))+'</strong>'+badge(r.state)+'</div><p class="explain">Started '+stamp(r.started)+' UTC</p>';
  const control=r.state==='waiting'?'<p class="explain">Approval requests one restart of '+esc(r.service)+'. The listener will recheck health and restart limits. The request expires at '+fmt(r.expires)+' UTC.</p><div class="actions"><button class="danger" data-deny="'+r.id+'">Deny</button><button class="primary" data-approve="'+r.id+'">Approve restart</button></div>':'';
  dialog((review?'Review · ':'')+idText(r.id),desc+timeline+control+'<p class="explain" id="feedback" role="alert"></p><button data-download="'+r.id+'">'+icon('download')+'Download report</button>');
}
function windowDialog(name){
  const r=state.services.find(s=>s.name===name);
  if(!r)return;
  const msg=r.until?'Resume automatic decisions now? The current window ends at '+fmt(r.until)+' UTC.':'Pause new repairs and cancel pending approvals. Probes and ongoing verification continue.';
  dialog('Maintenance · '+name,'<p class="explain">'+msg+'</p>'+(r.until?'':'<label for="duration">Window length</label><select id="duration"><option value="15">15 minutes</option><option value="30">30 minutes</option><option value="60">1 hour</option><option value="120">2 hours</option></select>')+'<div class="actions"><button data-close>Cancel</button><button class="primary" data-save="'+esc(name)+'">'+(r.until?'Resume decisions':'Start maintenance')+'</button></div><p role="alert" id="feedback"></p>');
}
async function decide(body){
  if(stale||busy)return;
  busy=true;
  const dialog=$('detail');
  dialog.querySelectorAll('button').forEach(b=>b.disabled=true);
  try {
    const res=preview?preview.apply(body):await api('decision',body);
    dialog.close();flash('Decision recorded · '+pretty(res.result));await load();
  } catch(e){
    const msg=e.message==='409'?'The request changed or expired. Review the latest status.':'Unable to confirm the decision. Check incident history before retrying.';
    if($('feedback'))$('feedback').textContent=msg;else flash(msg);
    await load();
  } finally{busy=false;dialog.querySelectorAll('button').forEach(b=>b.disabled=false);}
}
function download(one){
  const lines=['# Selfheal incident report','',preview?'Synthetic training data':'Local operator snapshot',
    'Generated '+stamp(state.now)+' UTC', '', '## Service status',''];
  for(const s of state.services)lines.push('- '+s.name+' · '+health(s.health)+' · '+s.mode+(s.until?' · paused until '+stamp(s.until):''));
  for(const r of one?[one]:state.incidents){
    lines.push('','## '+idText(r.id)+' · '+r.service+' · '+r.action,'','Started '+stamp(r.started)+' UTC','',
      'Last recorded state — '+pretty(r.state),'','### Timeline','');
    for(const e of r.events)lines.push('- '+stamp(e.at)+' UTC · '+pretty(e.step));
    if(r.state==='verified')lines.push('','The guard reported a new boot and two successful probes.');
    if(r.state==='timeout')lines.push('','Inspect process logs and health checks before another restart.');
  }
  if(!one)lines.push('','Includes up to 100 incidents from the last seven days.');
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([lines.join('\n')+'\n'],{type:'text/markdown'}));
  a.download='selfheal-'+(one?idText(one.id):Math.floor(state.now))+'.md';
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);
}
$('export').onclick=()=>download();
document.addEventListener('click',e=>{
  const b=e.target.closest('button');
  if(!b||!state)return;
  const d=b.dataset, find=id=>state.incidents.find(r=>r.id===Number(id));
  if(d.page)navigate(d.page);
  if('close' in d)$('detail').close();
  if(d.info||d.review)details(find(d.info||d.review),!!d.review);
  if(d.window)windowDialog(d.window);
  if(d.download)download(find(d.download));
  if(d.approve||d.deny)decide({action:d.approve?'approve':'deny',id:Number(d.approve||d.deny)});
  if(d.save)decide({action:'maintenance',service:d.save,minutes:Number($('duration')?.value||0)});
});
if(preview){
  $('mode').textContent='Synthetic data';$('logout').innerHTML=icon('refresh')+'Reset demo';
  load().then(()=>navigate('overview'));timer=setInterval(load,5000);
}
