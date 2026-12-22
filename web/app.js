'use strict';
const $=id=>document.getElementById(id), main=$('main'), modal=$('modal');
const demo=location.protocol==='file:', clock=()=>Math.floor(Date.now()/1000);
let state, page='Overview', tab='All apps', query='', sort='', descending=true, span=300;
let chosen=new Set(), points=[], dialogAction, timeout, busy=false, stale=false;
const esc=s=>String(s??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const ico=(name,c='')=>`<svg viewBox="0 0 24 24" class="ico ${c}" aria-hidden="true">${icons[name]||icons.Box}</svg>`;
const btn=(act,label,icon='',cls='')=>`<button data-act="${act}" class="${cls}">${icon?ico(icon):''}${label}</button>`;
const byte=n=>{if(n==null)return '—';let i=0;while(n>=1000&&i<4){n/=1000;i++}return (i?Number(n.toFixed(n>=100?0:n>=10?1:2)):n)+' '+['B','KB','MB','GB','TB'][i]};
const speed=n=>n==null?'—':byte(n)+'/s';
const elapsed=s=>s<0||!Number.isFinite(s)?'—':s<60?s+'s':s<3600?Math.floor(s/60)+'m '+s%60+'s':Math.floor(s/3600)+'h '+Math.floor(s/60)%60+'m';
const metrics=rows=>rows.map(([a,b])=>`<div><small>${a}</small><strong>${esc(b)}</strong></div>`).join('');
const grid=rows=>`<div class="grid">${rows.map(([a,b])=>`<div><small>${a}</small><b>${esc(b)}</b></div>`).join('')}</div>`;
const statusColor=a=>a.error?'red':a.route==='VPN'?'mint':a.route==='Direct'||a.route==='Unavailable'?'lite':'warn';
function toast(msg){$('toast').textContent=msg;$('toast').hidden=false;clearTimeout(timeout);timeout=setTimeout(()=>$('toast').hidden=true,4400)}
function show(title,body,action){
  dialogAction=action;
  modal.innerHTML=`<div class="between"><h2>${esc(title)}</h2><button class="ghost" aria-label="Close" data-act="close">${ico('X')}</button></div>${body}<p class="red" role="alert" id="error"></p>`;
  if(!modal.open)modal.showModal();
}
modal.onclose=()=>{if(!modal.open){modal.innerHTML='';dialogAction=null}};
function confirmChange(title,message,label,action){
  show(title,`<p>${esc(message)}</p><div class="actions">${btn('close','Cancel')}${btn('confirm',label,'','primary')}</div>`,action)
}
const failedIcons=new Set();
document.addEventListener('error',e=>{
 const img=e.target;
 if(img.matches?.('.flag'))img.remove();
 if(img.matches?.('.casa-icon')){failedIcons.add(img.src);img.remove()}
},true);
// Some Compose installs only expose the CasaOS icon in x-casaos.
function casaMain(a){
 if(a?.service==='core-billionmail'&&/^(?:docker\.io\/)?billionmail\/core(?:[:@]|$)/i.test(a.image)){
  return {...a,title:'BillionMail',icon:a.icon||'https://www.billionmail.com/logo.png'}
 }
 return null
}
const projectOf=a=>a.displayProject??a.project;
function serviceLabel(a){
 return a.service==='certbot'&&/^(?:docker\.io\/)?certbot\/certbot(?:[:@]|$)/.test(a.image)?'Certificate renewal':''
}
function appIcon(a,fallback){
 a=casaMain(a)||a;
 if(!a?.icon||failedIcons.has(a.icon))return fallback;
 return `<span class="brand-icon">${fallback}<img loading="lazy" class="casa-icon" alt="" referrerpolicy="no-referrer" src="${esc(a.icon)}"></span>`
}
const tunnels=()=>state.tunnels||[];
const tunnel=id=>tunnels().find(t=>t.id===id);
const profileName=id=>id==='blocked'?'Awaiting assignment':tunnel(id)?.profile.name||state.profile?.name||'Default';
function linkedApps(id){
 return state.apps.filter(a=>a.selected&&(a.slot===id||a.backup===id))
}
function profileApps(t){
 const id=t.id, linked=linkedApps(id), options=state.apps.filter(a=>!a.reason&&!linked.includes(a));
 const rows=linked.map(a=>{
  const role=a.slot===id?'Primary':'Backup';
  const route=a.route==='VPN'?(a.active===id?(a.accepting?'Two-way VPN':'Active'):'Using '+profileName(a.active)):a.route;
  return `<div class="linked-app" data-container="${esc(a.name)}">
   ${appIcon(a,emblem(a))}<div><b>${esc(a.name)}</b><small>${role} · ${esc(route)}</small></div>
   ${btn('linkedDetails','Details','ChevronRight','ghost')}</div>`
 }).join('');
 show('Apps · '+t.profile.name,`<div class="linked-list">${rows||'<p>No apps use this VPN yet.</p>'}</div>
 ${options.length?`<label class="field">Assign an app<select id="candidate"><option value="">Select a running app…</option>${options.map(a=>`<option value="${esc(a.name)}">${esc(a.name)} · ${esc(a.selected?profileName(a.slot):a.route)}</option>`).join('')}</select></label>
 <div class="actions">${btn('close','Close')}${btn('review:'+id,'Review route','Cable','primary')}</div>`:'<p>There are no other supported apps to assign.</p>'}`);
 if($('candidate')){
  const review=modal.querySelector('[data-act^="review:"]');
  review.disabled=true;
  $('candidate').onchange=()=>{review.disabled=!$('candidate').value}
 }
}
const defaultId=()=>state.defaultSlot??'0';
function deletion(t){
 const other=orderedTunnels().filter(x=>x.id!==t.id), last=!other.length, revision=state.revision;
 const linked=linkedApps(t.id), primary=linked.filter(a=>a.slot===t.id), backup=linked.filter(a=>a.backup===t.id);
 const options=other.map(x=>`<option value="${x.id}">${esc(x.profile.name)} · ${esc(x.status)}</option>`).join('');
 const list=apps=>apps.map(a=>esc(a.name)).join(', ');
 const promote=!last&&t.id===defaultId();
 show('Delete '+t.profile.name+'?',`<section class="delete-vpn">
 <p>${last?'This is your last VPN. Wayline will return to the import screen.':'The saved WireGuard configuration will be deleted.'}
 ${t.mappings?.length?'Its inbound rules will be removed. Provider settings stay unchanged.':''}</p>
 ${promote?`<label class="field">New default VPN<select id="nextDefault">${options}</select></label>`:''}
 ${backup.length?`<p class="notice">Automatic failover will be turned off for ${list(backup)}. Their primary routes will stay in place.</p>`:''}
 ${primary.length?`<div class="affected"><small>Assigned apps · ${primary.length}</small><div>${list(primary)}</div></div>
 <label class="field">What happens to these apps?<select id="disposition">
 <option value="block">Block internet until reassigned</option>
 ${last?'':'<option value="move">Reassign to another VPN</option>'}
 <option value="direct">Use direct internet</option></select></label>
 <div id="moveTo" hidden><label class="field">New primary VPN<select id="destination">${options}</select></label></div>
 <p id="deleteImpact"></p>
 <label hidden class="risk" id="directRisk"><input type="checkbox" id="allowDirect"> I understand these apps can expose my normal public IP.</label>`:''}
 <div class="actions">${btn('close','Cancel')}${btn('confirm','Delete VPN','','danger')}</div></section>`,
 ()=>change('remove',{slot:t.id,revision,confirm:true,default:$('nextDefault')?.value,action:$('disposition')?.value||'block',
 destination:$('destination')?.value,allowDirect:$('allowDirect')?.checked===true}));
 if(!primary.length)return;
 const impact=()=>{
  const action=$('disposition').value, direct=action==='direct';
  $('moveTo').hidden=action!=='move';
  $('directRisk').hidden=!direct;
  $('deleteImpact').className=direct?'notice':'';
  $('deleteImpact').textContent=direct?'VPN Guard and any Wayline startup isolation will be removed. Docker apps with no network remain isolated.':action==='move'?
   'Guard will be enabled. Inbound access will not transfer. A backup matching the new primary will be cleared.':
   'Guard will stay on. These apps will remain blocked even after a new VPN is imported. Use Choose VPN in app details to reconnect them.';
  modal.querySelector('[data-act=confirm]').disabled=direct&&!$('allowDirect').checked;
 };
 $('disposition').onchange=()=>{$('allowDirect').checked=false;impact()};
 $('allowDirect').onchange=impact;impact()
}
const portStates={
 receiving:['Receiving traffic','Traffic reached the app in the last 15 seconds.'],
 idle:['Idle','No new inbound packets in the last 15 seconds.'],
 waiting:['Waiting for traffic','No allowed traffic yet. Check the VPN provider’s forwarding rule and source filter.'],
 closed:['Application unavailable','No matching listener detected on the app port.'],
 stopped:['Application unavailable','The container is stopped or missing. Its port rule is saved.'],
 paused:['Inbound paused','Check the primary VPN, Guard and failover status.'],
 unknown:['Listener unknown','The app’s sockets could not be checked.']
};
function portTime(t){
 if(!t)return '—';
 const d=new Date(t*1000);
 return esc(d.toLocaleString(undefined,{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}))
}
function diagnosticRow(r){
 const [label,hint]=portStates[r.status]||portStates.unknown;
 const unmatched=r.proto==='udp'&&r.rx>0&&!r.tx;
 const tcp=r.proto==='tcp', count=n=>n.toLocaleString(), pair=(x,y)=>`<small>${ico('ArrowDown','down')} ${x} &nbsp; ${ico('ArrowUp','up')} ${y}</small>`;
 return `<article class="port-data">
  <div class="port-line"><b>${esc(r.proto.toUpperCase())} ${r.port}</b><span>→</span><strong>${esc(r.name)}:${r.target}</strong>
   <span class="port-status ${r.status}" title="${esc(hint)}"><i class="dot"></i>${label}</span></div>
  <div class="port-stats">
   <div><small>${tcp?'Last connection':'Last datagram'}</small><b>${portTime(tcp?r.lastConnection:r.lastTraffic)}</b><small>${tcp?count(r.opened)+' confirmed':'UDP · connectionless'}</small></div>
   <div><small>Last inbound packet</small><b>${portTime(r.lastTraffic)}</b><small>${r.lastTraffic?elapsed(Math.max(0,clock()-r.lastTraffic))+' ago':'None observed'}</small></div>
   <div><small>Packets</small><b>${count(r.rx+r.tx)}</b>${pair(count(r.rx),count(r.tx))}</div>
   <div><small>Transferred</small><b title="${count(r.rxBytes+r.txBytes)} bytes">${byte(r.rxBytes+r.txBytes)}</b>${pair(byte(r.rxBytes),byte(r.txBytes))}</div>
  </div>
  ${['receiving','idle'].includes(r.status)?'':'<small class="port-hint">'+esc(hint)+'</small>'}
  ${unmatched?'<small class="port-hint">No matching UDP replies observed. If a reply is expected, check that the app responds from the address and port that received the datagram.</small>':''}
 </article>`
}
function syncPorts(){
 const box=$('portLive');
 if(!modal.open||!box)return;
 const t=tunnel(box.dataset.slot), m=t?.meter;
 if(!t){box.textContent='VPN removed. Close this panel.';return}
 $('portMeta').innerHTML=`<span>${esc(t.exit?.ip||t.profile.address)}</span> · ${stale||!state.docker?'Offline':t.status==='Connected'?'Primary connected':'Inbound paused'}`;
 if(box.hidden)return;
 if(stale||!state.docker){box.innerHTML='<div class="notice">Live diagnostics unavailable. Waiting for Wayline and Docker.</div>';return}
 if(m?.error){box.innerHTML='<div class="notice">Counters unavailable. Wayline will retry automatically.</div>';return}
 if(!t.mappings?.length){box.innerHTML='<p>No inbound ports configured. Open Port settings to add a mapping.</p>';return}
 if(!m){box.innerHTML='<p>Waiting for the first sample…</p>';return}
 const all=t.mappings[0].proto==='all';
 const rows=m.rows.map(diagnosticRow).join('');
 const empty=all?'All ports · '+esc(t.mappings[0].name)+' · '+(m.since?'No listeners or traffic detected yet.':'Inbound paused. Check the app and its primary tunnel.'):'No saved ports.';
 box.innerHTML=`<div class="meter-heading"><small>${m.since?'Session from '+portTime(m.since):'No active forwarding'}</small><small>Updated ${portTime(m.sampled)}</small></div>
 ${rows||'<p>'+empty+'</p>'}
 ${m.full||m.total>m.rows.length?'<div class="notice">Showing the most recent ports. Some counters may be unavailable.</div>':''}
 <small class="meter-note">${ico('ArrowDown','down')} To app &nbsp; ${ico('ArrowUp','up')} Replies &nbsp;·&nbsp; IPv4 traffic after filtering, including headers. Times are sampled about every 3 seconds. Counters reset when active forwarding changes or Wayline restarts.${all?' All-ports counters expire after 24 hours of inactivity.':''}</small>`
}


function stackPorts(anchor,preferred){
 const members=state.apps.filter(a=>projectOf(a)===projectOf(anchor));
 if(members.every(a=>a.reason&&!a.selected)){
  const rows=members.map(a=>`<div><b>${esc(a.displayService||a.service||a.name)}</b><small>${esc(restriction(a))}</small></div>`).join('');
  return show('VPN routing unavailable',`<p>None of the services in ${esc(projectOf(anchor))} can be routed separately right now. Wayline needs a running service with its own network and no network administration privileges.</p><section class="stack-reasons">${rows}</section><div class="actions">${btn('close','Close','','primary')}</div>`)
 }
 if(!tunnels().length)return importForm();
 const revision=state.revision;
 const profiles=tunnels().filter(t=>members.some(a=>a.selected&&a.slot===t.id));
 const t=profiles.find(v=>v.id===preferred)||profiles[0];
 const allowed=a=>t&&a.id&&a.selected&&a.guard&&!a.reason&&a.slot===t?.id;
 const assigned=members.filter(allowed);
 const rules=t?.mappings||[];
 const exclusive=rules.find(r=>r.proto==='all');
 const keep=rules.filter(r=>!assigned.some(a=>a.name===r.name&&a.id===r.id));
 const left=members.filter(a=>!allowed(a));
 const title=members.map(casaMain).find(Boolean)?.title||projectOf(anchor).charAt(0).toUpperCase()+projectOf(anchor).slice(1);
 const options=profiles.map(v=>`<option value="${esc(v.id)}" ${v===t?'selected':''}>${esc(v.profile.name)}</option>`).join('');
 const unassigned=left.map(a=>`<div class="between" data-container="${esc(a.name)}"><span>${esc(a.name)}</span>${a.reason?`<small>${esc(restriction(a))}</small>`:btn('assign:'+state.apps.indexOf(a),'Choose VPN','Cable','ghost')}</div>`).join('');
 const unavailable=left.length?`<details class="other-services" ${!assigned.length?'open':''}><summary>Other services (${left.length})</summary>${unassigned}</details>`:'';
 const guardNotice=keep.length?`<p>${keep.length} other port mapping${keep.length===1?'':'s'} on this VPN will stay unchanged.</p>`:'';
 show('Two-way VPN · '+title,`<section class="ports stack-editor">
 ${t?`<div class="between"><select aria-label="Primary VPN" id="stackSlot" ${profiles.length===1?'disabled':''}>${options}</select><span class="port-meta"><span>${esc(t.exit?.ip||t.profile.address)}</span> · ${t.status==='Connected'?'Connected':'Inbound paused'}</span></div>`:''}
 ${exclusive?`<div class="notice">All ports belong to ${esc(exclusive.name)}. To share this VPN, switch to selected ports in Inbound ports.</div>`:assigned.length?`<p>Choose which services can receive connections. Expand a service to edit its ports. Switching it off removes its inbound rules when saved. Outbound routing stays unchanged.</p>
 <div id="stackList"></div>${guardNotice}
 <div class="notice">An empty source allows any IPv4 address. Your provider must forward each VPN port. Keep database and admin ports private.</div>`:'<p>Choose a primary VPN with Guard enabled for each service you want to share.</p>'}
 ${unavailable}
 <div class="actions">${t?btn('ports:'+t.id,'Inbound ports','Cable','ghost'):''}${btn('close','Cancel')}${!exclusive&&assigned.length?btn('confirm','Save mappings','','primary'):''}</div>
 </section>`,async()=>{
   if(exclusive||!assigned.length)return;
   const next=keep.slice(), used=new Map(keep.map(r=>[r.proto+r.port,r.name]));
   for(const {app,sw,body} of editors){
    if(sw.getAttribute('aria-checked')!=='true')continue;
    const rows=body.querySelectorAll('.stack-map');
    if(!rows.length)throw Error('Add a port for '+app.name+' or switch off inbound access.');
    for(const row of rows){
     const proto=row.querySelector('select').value,port=row.querySelector('.external').valueAsNumber,target=row.querySelector('.internal').valueAsNumber;
     const source=row.querySelector('.source').value.trim()||'0.0.0.0/0';
     if(![port,target].every(n=>Number.isInteger(n)&&n>=1&&n<=65535))throw Error('Enter both ports for '+app.name+' (1–65535).');
     const key=proto+port;
     if(used.has(key))throw Error(proto.toUpperCase()+' '+port+' is already assigned to '+used.get(key)+'. Choose a different VPN port for '+app.name+'.');
     used.set(key,app.name);
     next.push({name:app.name,id:app.id,proto,port,target,source})
    }
   }
   await change('ports',{slot:t.id,revision,rules:next})
 });
 const editors=[];
 if(!t)return;
 const slot=$('stackSlot');
 slot.onchange=()=>stackPorts(anchor,slot.value);
 if(exclusive)return;
 const changed=()=>{slot.disabled=true;$('error').textContent=''};
 for(const app of assigned){
  const existing=rules.filter(r=>r.id===app.id&&r.name===app.name);
  const card=document.createElement('div');card.className='stack-card';
  card.innerHTML=`<div class="between"><button class="stack-edit ghost" type="button" aria-expanded="false">${ico('ChevronRight')}<span><b>${esc(app.service||app.name)}</b><small>${esc(app.name)}</small></span><span class="port-list"></span></button><button type="button" class="switch" role="switch" aria-label="Inbound for ${esc(app.name)}" aria-checked="${!!existing.length}"></button></div>
   <div class="stack-body" hidden><div class="stack-fields"></div><div class="port-chips"></div></div>`;
  $('stackList').append(card);
  const sw=card.querySelector('.switch'),body=card.querySelector('.stack-body'),fields=body.firstElementChild,head=card.querySelector('.stack-edit'),chips=body.lastElementChild;
  editors.push({app,sw,body});
  const enabled=()=>sw.getAttribute('aria-checked')==='true';
  const expand=open=>{body.hidden=!open;head.setAttribute('aria-expanded',String(open))};
  const summarise=()=>{
   const labels=[...fields.children].map(row=>{
    const p=row.querySelector('.external').value,a=row.querySelector('.internal').value;
    return row.querySelector('select').value.toUpperCase()+' '+(p||'…')+(p!==a?' → '+(a||'…'):'')
   });
   const out=card.querySelector('.port-list');
   out.textContent=enabled()?labels.join(' · ')||'Choose ports':existing.length?'Will close':'Outbound only';
   out.classList.toggle('mint',enabled());
   out.classList.toggle('warn',!enabled()&&!!existing.length)
  };
  const add=(r={})=>{
   const row=document.createElement('div');row.className='stack-map';
   row.innerHTML=`<label>Protocol<select><option value="tcp">TCP</option><option value="udp">UDP</option></select></label>
    <label>VPN port<input type="number" min="1" max="65535" class="external" value="${r.port||''}"></label>
    <label>App port<input type="number" min="1" max="65535" class="internal" value="${r.target||''}"></label>
    <label>Source IPv4<input class="source" placeholder="Any" value="${esc(r.source==='0.0.0.0/0'?'':r.source)}"></label>
    <button class="ghost" type="button" aria-label="Remove mapping">${ico('X')}</button>`;
   fields.append(row);
   row.querySelector('select').value=r.proto||'tcp';
   row.querySelector('button').onclick=()=>{row.remove();if(!fields.children.length)sw.setAttribute('aria-checked','false');changed();summarise()};
   row.oninput=()=>{changed();sw.setAttribute('aria-checked','true');summarise()};
   sw.setAttribute('aria-checked','true');summarise()
  };
  existing.forEach(add);
  const chip=(label,r)=>{
   const b=document.createElement('button');b.type='button';b.textContent=label;
   b.onclick=()=>{changed();add(r);if(!r)fields.lastElementChild.querySelector('.external').focus()};chips.append(b)
  };
  chip('+ Custom port');
  for(const proto of ['tcp','udp'])for(const port of (app.stats?.listening?.[proto]||[]))
   chip('+ '+proto.toUpperCase()+' '+port,{proto,port,target:port});
  head.onclick=()=>expand(body.hidden);
  sw.onclick=()=>{changed();sw.setAttribute('aria-checked',String(!enabled()));expand(enabled());summarise()};
  summarise()
 }
}
function portManager(t,settingsFirst=false){
 const revision=state.revision, original=t.mappings||[];
 const eligible=state.apps.filter(a=>a.selected&&a.guard&&a.slot===t.id&&a.id&&!a.reason);
 const apps=new Map(eligible.map(a=>[a.id,a]));
 const mode=original[0]?.proto==='all'?'all':original.length?'mapped':'off';
 const status=t.status==='Connected'?'Primary connected':'Inbound paused';
 show('Inbound ports · '+t.profile.name,`<section class="ports">
  <div class="port-meta" id="portMeta"><span>${esc(t.exit?.ip||t.profile.address)}</span> · ${status}</div>
  <div class="port-tabs"><button id="liveTab">${ico('Activity')}Live diagnostics</button><button id="settingsTab">${ico('SlidersHorizontal')}Port settings</button></div>
  <div id="portLive" data-slot="${t.id}"></div>
  <div id="portSettings">
  <p>Map ports delivered by your VPN provider to ports inside guarded containers. LAN port settings stay unchanged.</p>
  <label class="field">Inbound access<select id="portMode"><option value="off">Outbound only</option><option value="mapped">Selected ports · share this VPN</option><option value="all">All TCP and UDP ports · one app</option></select></label>
  <div id="ruleEditor"><div id="portRows"></div>
   <div class="between"><button type="button" id="addPort">+ Add mapping</button>${btn('profileApps:'+t.id,'Assign apps','LayoutDashboard','ghost')}</div>
   <p>Use the container’s listening port. A blank source accepts any IPv4 address. Use a single IP or a CIDR network to limit access.</p>
  </div>
  <div id="allEditor"><label class="field">Allow every port to<select id="allOwner"></select></label></div>
  <div id="inboundNotice" class="notice"></div>
  <div class="actions">${btn('close','Cancel')}${btn('confirm','Save ports','','primary')}</div></div></section>`,async()=>{
   const current=$('portMode').value;
   const rules=[];
   if(current==='all'){
    const a=apps.get($('allOwner').value);
    if(!a)throw Error('Choose an eligible app.');
    rules.push({name:a.name,id:a.id,proto:'all'})
   }else if(current==='mapped'){
    const used=new Set();
    for(const row of $('portRows').children){
     const a=apps.get(row.querySelector('.port-app').value);
     const proto=row.querySelector('.proto').value,port=row.querySelector('.external').valueAsNumber,target=row.querySelector('.internal').valueAsNumber;
     const source=row.querySelector('.source').value.trim()||'0.0.0.0/0';
     if(!a)throw Error('Choose an eligible app for each row.');
     if(![port,target].every(n=>Number.isInteger(n)&&n>=1&&n<=65535))throw Error('Enter port numbers from 1 to 65535.');
     if(used.has(proto+port))throw Error(proto.toUpperCase()+' '+port+' is already used. Give each app its own VPN port.');
     used.add(proto+port);
     rules.push({name:a.name,id:a.id,proto,port,target,source})
    }
    if(!rules.length)throw Error('Add a mapping or choose Outbound only.');
   }
   await change('ports',{slot:t.id,revision,rules})
  });
 const choices=id=>'<option value="">Choose app…</option>'+[...apps.values()].map(a=>`<option value="${esc(a.id)}" ${a.id===id?'selected':''}>${esc(a.name)}</option>`).join('')+
   (id&&!apps.has(id)?'<option value="" selected>Unavailable · remove or replace</option>':'');
 $('portMode').value=mode;
 $('allOwner').innerHTML=choices(mode==='all'?original[0].id:'');
 const add=(r={})=>{
  const row=document.createElement('div');row.className='mapping';
  row.innerHTML=`<label class="field">Application<select class="port-app">${choices(r.id)}</select></label>
   <label class="field">Protocol<select class="proto"><option value="tcp">TCP</option><option value="udp">UDP</option></select></label>
   <label class="field">VPN port<input type="number" min="1" max="65535" class="external" placeholder="80" value="${r.port||''}"></label>
   <label class="field">App port<input type="number" min="1" max="65535" class="internal" placeholder="8080" value="${r.target||''}"></label>
   <label class="field">Source IPv4<input class="source" placeholder="Any" value="${r.source==='0.0.0.0/0'?'':esc(r.source)}"></label>
   <button type="button" class="ghost red" title="Remove mapping" aria-label="Remove mapping">${ico('X')}</button>
   <small class="listening"></small>`;
  row.querySelector('.proto').value=r.proto||'tcp';
  row.querySelector('button').onclick=()=>row.remove();
  const suggest=()=>{
   const app=apps.get(row.querySelector('.port-app').value), proto=row.querySelector('.proto').value;
   const found=app?.stats?.listening?.[proto]||[];
   row.querySelector('.listening').textContent=app?(found.length?'Detected '+proto.toUpperCase()+' ports · '+found.join(', '):'No listening '+proto.toUpperCase()+' ports detected. Check the app settings.'):'';
  };
  row.onchange=suggest;suggest();$('portRows').append(row)
 };
 for(const r of original)if(r.proto!=='all')add(r);
 const display=()=>{
  const value=$('portMode').value;
  $('ruleEditor').hidden=value!=='mapped';$('allEditor').hidden=value!=='all';
  if(value==='mapped'&&!$('portRows').children.length)add();
  const noApps=!eligible.length&&value!=='off';
  $('inboundNotice').textContent=noApps?'Assign a running app to this primary VPN with Guard enabled first.':value==='all'?
   'Anyone reaching this VPN can access every listening TCP and UDP service in the selected app, including admin ports. This replaces all individual mappings.':
   value==='off'?'Saving will close all inbound access through this VPN.':
   'Only listed ports will be allowed. Your provider must forward each VPN port. Inbound access pauses during failover.';
  const save=modal.querySelector('[data-act=confirm]');
  save.disabled=noApps;save.textContent=value==='all'?'Allow all VPN ports':value==='off'?'Close inbound access':'Save mappings'
 };
 $('addPort').onclick=()=>add();$('portMode').onchange=display;display();
 const selectPane=live=>{
  $('portLive').hidden=!live;$('portSettings').hidden=live;
  $('liveTab').setAttribute('aria-pressed',live);
  $('settingsTab').setAttribute('aria-pressed',!live);
  $('error').hidden=live;
  syncPorts()
 };
 $('liveTab').onclick=()=>selectPane(true);
 $('settingsTab').onclick=()=>selectPane(false);
 selectPane(!settingsFirst&&original.length>0)
}
function profileControls(t){
 return `<div class="profile-actions">
  ${btn('health:'+t.id,'Health','Activity')}
  ${btn('profileApps:'+t.id,'Apps','LayoutDashboard')}
  ${btn('ports:'+t.id,'Ports'+(t.mappings?.length?' · '+(t.mappings[0].proto==='all'?'All':t.mappings.length):''),'Cable')}
  ${btn('manage:'+t.id,'Manage','Settings','manage-vpn')}
 </div>`
}
function wireGuardPage(title){
 const total=tunnels().length, connected=tunnels().filter(t=>t.status==='Connected').length;
 const desc=total?`${total} profile${total===1?'':'s'} &nbsp;·&nbsp; ${connected} connected`:'Import a WireGuard configuration to get started.';
 return title(desc,total?btn('import','Add profile','Upload','primary'):'')+
 `<div class="cards overview-grid profile-grid">${overviewTiles()}</div>
 <div class="foot profile-help"><span>${ico('ShieldCheck')} &nbsp;Set VPN Guard and strict startup per app.</span>
 <div class="flex">${btn('help','VPN Guard','','ghost')}${btn('startup','Strict startup','','ghost')}</div></div>`
}
function power(slot){
 const t=tunnel(slot);
 if(!t)return toast('This profile is no longer available.');
 if(!t.on)return change('power',{slot,on:true});
 return confirmChange('Pause '+t.profile.name+'?','This pauses the primary even if a backup is configured. Guarded apps will be blocked. Apps with Guard off will use the normal connection.','Pause tunnel',()=>change('power',{slot,on:false}))
}
function routing(names,preferred){
 const a=state.apps.find(a=>a.name===names[0]), primary=preferred||tunnel(a?.slot)?.id||defaultId(), single=names.length===1;
 const options=selected=>tunnels().map(t=>`<option value="${t.id}" ${t.id===selected?'selected':''}>${esc(t.profile.name)} · ${esc(t.status)}</option>`).join('');
 const inbound=single?`<div class="inbound">
 <div class="between"><div><h3 id="twLabel">Two-way VPN</h3><small>All inbound TCP and UDP ports</small></div>
 <button class="switch" type="button" role="switch" aria-labelledby="twLabel" aria-checked="${!!a.twoWay&&primary===a.slot}" id="twoWay"></button></div>
 <p id="twInfo"></p><button type="button" id="openInbound" hidden>Manage inbound ports</button></div>`:'<p>Use Two-way VPN on the stack row to choose services and ports. Changing the primary removes its old inbound assignment.</p>';
 show('Choose VPN route',`<p>${esc(names.join(', '))}</p>
 <label class="field">Primary VPN<select id="primaryVPN">${options(primary)}</select></label>
 <label class="field">Automatic failover<select id="backupVPN"><option value="">Off</option>${options(single?a?.backup:'')}</select></label>
 <p>Guard stays on. Outbound traffic returns to the primary after recovery. Pausing the primary blocks traffic.</p>
 ${inbound}
 <div class="actions">${btn('close','Cancel')+btn('confirm','Enable VPN + Guard','ShieldCheck','primary')}</div>`,
 ()=>change('routes',{names,enabled:true,guard:true,slot:$('primaryVPN').value,backup:$('backupVPN').value,
 ...(single?{twoWay:$('twoWay').getAttribute('aria-checked')==='true',id:a.id}:{})}));
 const toggle=$('twoWay');
 const describe=()=>{
  if(!single)return;
  const moving=(a.twoWay||a.mapped)&&a.slot!==$('primaryVPN').value;
  const owner=state.apps.find(b=>b.twoWay&&b.slot===$('primaryVPN').value&&b.name!==a.name);
  const shared=tunnel($('primaryVPN').value)?.mappings?.some(r=>r.proto!=='all');
  toggle.disabled=!!owner||!!shared;
  $('openInbound').hidden=!(owner||shared);
  $('openInbound').onclick=()=>portManager(tunnel($('primaryVPN').value),true);
  if(owner||shared)toggle.setAttribute('aria-checked','false');
  const on=toggle.getAttribute('aria-checked')==='true';
  $('twInfo').className=on?'warn':'';
  $('twInfo').textContent=shared?'Selected ports are managed under WireGuard → Ports. Saving keeps the mappings for this VPN.':owner?'All ports are assigned to '+owner.name+'. Turn off two-way access there first.':on?
   'Anyone who can reach this VPN address could access every listening TCP and UDP service in this app, including unpublished admin ports. Only the primary accepts inbound traffic. Your provider must support it.':
   'Outbound only. To share an address, assign the app here and add individual mappings under WireGuard → Ports.';
  if(moving){
   $('twInfo').className='warn';
   $('twInfo').textContent='Changing the primary VPN removes inbound access on '+profileName(a.slot)+'. '+$('twInfo').textContent;
  }
  modal.querySelector('[data-act="confirm"]').textContent=on?'Allow all VPN ports':'Enable VPN + Guard'
 };
 if(toggle)toggle.onclick=()=>{toggle.setAttribute('aria-checked',String(toggle.getAttribute('aria-checked')!=='true'));describe()};
 const restrict=()=>{for(const o of $('backupVPN').options){o.disabled=o.value===$('primaryVPN').value;if(o.disabled&&o.selected)$('backupVPN').value=''}};
 $('primaryVPN').onchange=()=>{restrict();toggle?.setAttribute('aria-checked','false');describe()};restrict();describe()
}
function startup(a){
 if(!a)return show('Strict startup',`<p>Open an app’s details and turn on Strict startup. Wayline isolates the app from Docker’s internet route and keeps its existing LAN ports available through a private relay.</p><p>Strict startup covers restarts. Wayline restores it automatically when it recognises a replacement. A new container can briefly use Docker’s internet connection before detection.</p>`);
 if(a.mode==='none')return show('Isolated by Docker','<p>This app was created with networking disabled. It already starts offline and has no original published ports to restore.</p>');
 if(!a.selected||!a.guard)return show('Enable VPN Guard first',`<p>Choose a VPN with Guard on, then turn on strict startup when the route is ready.</p><div class="actions">${btn('close','Cancel')+btn('assign:'+state.apps.indexOf(a),'Choose VPN','Cable','primary')}</div>`);
 const on=!a.managed;
 return confirmChange(on?'Enable strict startup?':'Restore Docker networking?',a.name+' · '+(on?
  'Wayline moves this container to an isolated network and relays its published IPv4 ports for LAN access. Connections may briefly drop. Selected local app links use private relays. Other services lose direct access. Wayline restores this setting on recognised replacements after detection.':
  'Wayline restores the original networks and published ports. VPN Guard stays on, but the next startup can use direct internet before Wayline attaches.'),
  on?'Enable strict startup':'Restore networks',()=>change('startup',{name:a.name,id:a.id,enabled:on}))
}

async function verifyApp(a){
 show('Verify IP & DNS',`<p>Checking ${esc(a.name)} through its current network namespace…</p>`);
 const panel=modal.firstElementChild;
 const r=await api('verify',{name:a.name});
 if(!r||panel!==modal.firstElementChild||!modal.open)return;
 const compare=(one,two)=>!one||!two?'Inconclusive':one===two?'Match':'Mismatch';
 const ip=compare(r.ip,r.expected), dns=!r.resolver?'Inconclusive':r.forwarded?'Via VPN':'Check route';
 show('IP & DNS · '+a.name,`<p>${esc(profileName(a.active))} · ${new Date(r.time*1000).toLocaleTimeString()}</p>
 <h3 class="${ip==='Match'?'mint':'warn'}">Public IP · ${ip}</h3>
 ${grid([['App exit',r.ip||'Unavailable'],['VPN exit',r.expected||'Unavailable']])}
 <h3 class="${dns==='Match'?'mint':'warn'}">DNS path · ${dns}</h3>
 ${grid([['App resolver exit',r.resolver||'Unavailable'],['VPN resolver exit',r.reference||'Unavailable'],['App nameserver',r.dns],['VPN upstream',r.upstream]])}
 <p>Wayline checks ipify and watches for this app’s DNS traffic leaving through its VPN to the configured upstream during an Akamai lookup. Resolver pools can return different exit IPs. This sample cannot rule out other leaks or encrypted DNS.</p>
 <div class="actions">${btn('close','Done')+btn('verify:'+state.apps.findIndex(v=>v.id===a.id&&v.name===a.name),'Check again','RefreshCw','primary')}</div>`)
}
let period='week',historyName='',series=[],historyAt=0,historyId=0;
async function loadHistory(){
 const id=++historyId;
 historyAt=clock();
 try{
 const result=await api('history',{period,name:historyName});
 if(!result||id!==historyId||!state)return;
 series=result.points;
 if(page==='History')render()
 }catch(e){toast(e.message)}
}
function historyView(){
 const peak=Math.max(1,...series.map(s=>Math.max(s.rx,s.tx)));
 const label=s=>new Date(s.time*1000).toLocaleString('en-GB',period==='day'?{hour:'2-digit',minute:'2-digit',timeZone:'UTC'}:{day:'numeric',month:'short',timeZone:'UTC'});
 const total=k=>byte(series.reduce((n,s)=>n+s[k],0));
 return `<section class="card pad history"><div class="between">
 <select aria-label="Application history" id="historyName"><option value="">All applications</option>${state.apps.map(a=>`<option ${a.name===historyName?'selected':''} value="${esc(a.name)}">${esc(a.name)}</option>`).join('')}</select>
 <div class="flex">${[['day','Day'],['week','Week'],['month','Month']].map(([id,name])=>btn('period:'+id,name,'',period===id?'primary':'ghost')).join('')}</div></div>
 <div class="metrics"><div><small>${ico('ArrowDown','down')} Download</small><b>${total('rx')}</b></div><div><small>${ico('ArrowUp','up')} Upload</small><b>${total('tx')}</b></div></div>
 <div class="bars">${series.map((s,i)=>`<button data-act="bucket:${i}" title="${label(s)} UTC · ↓ ${byte(s.rx)} · ↑ ${byte(s.tx)}"><i style="height:${100*s.rx/peak}%"></i><i style="height:${100*s.tx/peak}%"></i></button>`).join('')}</div>
 <div class="axes">${series.filter((_,i)=>i===0||i===Math.floor(series.length/2)||i===series.length-1).map(s=>`<span>${label(s)}</span>`).join('')}</div>
 <p>${period==='day'?'24 hourly':period==='week'?'7 daily':'30 daily'} totals in UTC, including the current interval. Select a bar for details. Includes all non-loopback traffic, including direct and LAN transfers.</p></section>`
}

function emblem(a){
 const k=(a.image+' '+a.name).toLowerCase(), glyph=(bg,svg)=>`<span class="logo" style="background:${bg}"><svg viewBox="0 0 40 40" aria-hidden="true">${svg}</svg></span>`;
 if(k.includes('qbittorrent'))return glyph('#3478c2','<circle cx="20" cy="20" r="17" fill="#2663a7" stroke="#8abce9"/><text x="7" y="26" font-size="20" fill="#fff" font-family="Arial">qb</text>');
 if(k.includes('plex'))return glyph('#272c31','<path d="M14 6h8l9 14-9 14h-8l9-14z" fill="#fabe40"/>');
 if(k.includes('jellyfin'))return glyph('#22283c','<path d="M20 7 Q23 7 33 30 Q25 34 7 30 Q16 7 20 7Z M20 17l-5 10h10z" fill-rule="evenodd" fill="#a38aff"/><path d="m7 30 8-3h10l8 3q-10 4-26 0" fill="#38c7f2"/>');
 if(k.includes('sonarr')||k.includes('radarr'))return glyph('#262e39',`<circle cx="20" cy="20" r="13" fill="none" stroke="${k.includes('sonarr')?'#40c8f6':'#f9ca46'}" stroke-width="4" stroke-dasharray="29 12" transform="rotate(-30 20 20)"/><path d="M20 9l3 8 8 3-8 3-3 8-3-8-8-3 8-3z" fill="white"/>`);
 if(k.includes('prowlarr'))return glyph('#362b2a','<path d="m7 8 10 5h6l10-5-3 17-10 9-10-9z" fill="#f78341"/><path d="m9 15 11 9 11-9-4 10-7 6-7-6z" fill="#fff"/><path d="M16 26h8l-4 5z" fill="#372924"/>');
 if(k.includes('nextcloud'))return glyph('#1379b2','<g fill="none" stroke="white" stroke-width="2.7"><circle cx="20" cy="20" r="6.5"/><circle cx="8.5" cy="20" r="3.5"/><circle cx="31.5" cy="20" r="3.5"/></g>');
 const hue=[...a.name].reduce((n,c)=>(n*31+c.charCodeAt())%360,0);
 return `<span class="logo" style="color:hsl(${hue} 75% 75%);background:hsl(${hue} 38% 20%)">${ico(/db|sql|redis/.test(k)?'Database':/file|sync/.test(k)?'Folder':'Box')}</span>`
}
function art(id){
 let lines='';
 for(let i=0;i<41;i++){
   let y=98+i*4.2;
   lines+=`<path d="M-30 ${y+10} C100 ${y-99} 134 ${y+134-i*4} 228 ${y-10} S350 ${y-72-i*2} 445 ${y-52}" stroke="url(#wave-${id})" stroke-width=".85" opacity="${.8-i*.013}"/>`
 }
 return `<svg class="art" viewBox="0 0 400 260" preserveAspectRatio="none" fill="none" aria-hidden="true"><defs><linearGradient id="wave-${id}" x2="1" y2=".2"><stop stop-color="#3585c6"/><stop offset=".6" stop-color="${colour(id)}"/><stop offset="1" stop-color="${colour(id)}"/></linearGradient><radialGradient id="glow-${id}"><stop stop-color="${colour(id)}" stop-opacity=".16"/><stop offset="1" stop-color="${colour(id)}" stop-opacity="0"/></radialGradient></defs><ellipse cx="280" cy="139" rx="145" ry="139" fill="url(#glow-${id})"/>${lines}</svg>`;
}
function exitDetails(t,ok){
 const p=t.profile;
 const report=ok&&!stale?t.exit:null;
 const ready=report?.status==='ready';
 const last=report?.previous;
 const ip=ready?report.ip:last?last.ip:report?.status==='checking'?'Checking…':ok?'Unavailable':'—';
 const place=ready?[report.city,report.country].filter(Boolean).join(', '):'';
 const location=last?'Last verified '+new Date(last.checked*1000).toLocaleTimeString()+' · Retrying':place||(ready?'Location unavailable':!ok?'Waiting for tunnel':stale?'Connection lost':report?.status==='checking'?'Looking up location…':'Lookup unavailable · retrying');
 const title=ready?'Approximate location · Checked '+new Date(report.checked*1000).toLocaleTimeString():'Lookup uses the WireGuard interface';
 return `<div class="exit-details">
  <div class="addresses">${metrics([['WireGuard IP',p.address],[last?'Last known VPN IP':'Public VPN IP',ip]])}</div>
  <div class="exit-place ${place?'':'lite'}" title="${esc(title)}">
    <svg viewBox="0 0 24 24" class="ico" aria-hidden="true"><path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.6"/></svg>
    <span>${esc(location)}</span>${report?.offlineGeo||last?.offlineGeo?'<a class="at-source" target="_blank" rel="noopener noreferrer" href="https://db-ip.com/">DB-IP</a>':''}
  </div>
  ${tileRates(t)}
  <div class="timings"><span>Uptime <b>${t.since?elapsed(state.time-t.since):'—'}</b></span><span>Handshake <b>${t.handshake?elapsed(state.time-t.handshake)+' ago':'—'}</b></span><span title="Successful internet checks in the last 24 hours">24h reliability <b>${quality(t.health)}</b></span></div>
 </div>`
}

function quality(h){
 return h?.samples?`${h.reliability}%`:'—'
}
function tileHealth(t){
 const h=t.health||{}, bad=h.state==='Degraded', live=t.status==='Connected';
 const label=stale?'Offline':bad?'Degraded':h.state==='Checking'?'Checking':t.status;
 const ms=live&&!stale&&h.ms?`${h.ms} ms`:'—';
 return `<div class="flex health"><span class="pill ${!live||bad||stale?'warn':''}"><i class="dot"></i>${esc(label)}</span>
 ${live?`<span class="latency" title="${esc(h.target?'TCP connection to '+h.target:'Internet checks pending or disabled')}">${ico('Activity')}${h.enabled===false?'WG only':ms}</span>`:''}</div>`
}
function tileRates(t){
 const rates=points.at(-1)?.rates[t.id], linked=state.apps.filter(a=>a.selected&&a.slot===t.id);
 const assigned=new Set(linked.map(a=>projectOf(a)?'g:'+projectOf(a):'a:'+a.name)).size;
 return `<div class="tile-rates">
 <span title="Download · active apps">${ico('ArrowDown','down')}${speed(!stale?rates?.down:null)}</span>
 <span title="Upload · active apps">${ico('ArrowUp','up')}${speed(!stale?rates?.up:null)}</span>
 <button data-act="assigned:${t.id}" title="${linked.length} assigned containers · ${esc(t.profile.name)}">${ico('LayoutDashboard')}${assigned} app${assigned===1?'':'s'}</button></div>`
}
function hero(t=tunnel(defaultId())||state){
 const p=t.profile, ok=t.status==='Connected', id=esc(t.id??'0');
 const action=esc((t.on?'Pause':'Connect')+' tunnel · '+p?.name);
 const drag=tunnels().length>1, manager=page==='WireGuard';
 const code=ok&&!stale&&(t.exit?.code||t.exit?.previous?.code);
 const flag=/^[A-Z]{2}$/.test(code)?`<img class="flag" draggable="false" alt="" src="flags/${code.toLowerCase()}.svg">`:'';
 return `<section style="--vpn:${colour(id)}" aria-label="${esc(p?.name||'Import WireGuard')}" class="card hero ${ok?'':'inactive'}" ${p?'data-tile="'+id+'"':''}>${art(id)}
 <div class="between">${tileHealth(t)}${p?`<div class="flex tile-tools">
 ${drag?`<span draggable="true" class="grip" title="Drag to reorder">⠿</span>`:''}
 ${manager?(id===defaultId()?'<span class="default-vpn">Default</span>':''):`<button class="ghost more" data-act="manage:${id}" aria-label="Manage ${esc(p.name)}" title="Manage VPN">•••</button>`}
 <button class="power" title="${action}" aria-label="${action}" data-act="toggle:${id}">${ico('Power')}</button></div>`:''}</div>
 <h2>${p?`<button data-act="health:${id}" class="vpn-name" title="View tunnel health">${flag}<span>${esc(p.name)}</span></button>`:'Connect WireGuard'}</h2>
 ${p?`<div class="endpoint flex">${ico('Globe')}${esc(p.endpoint)}</div>${exitDetails(t,ok)}${manager?profileControls(t):''}`:`<p>Drop a .conf here or paste a profile to begin.</p><div style="margin-top:20px">${btn('import','Import configuration','Upload','primary')}</div>`}</section>`;
}
function healthPanel(t){
 const h=t.health||{}, id=t.id, active=state.apps.filter(a=>a.route==='VPN'&&a.active===id).length;
 const blocked=state.apps.filter(a=>a.selected&&a.slot===id&&a.route==='Blocked').length;
 const rows=[['DNS',t.profile.dns],['MTU',t.profile.mtu],['Internet check',stale?'Offline':h.state||t.status],['TCP latency',h.ms?h.ms+' ms':'—'],['Test destination',h.target||'—'],['Last check',h.checked?new Date(h.checked*1000).toLocaleTimeString():'—'],
 ['24h success rate',quality(h)],['Checks in 24h',h.samples||0],['Consecutive failures',h.failures||0],['Recovery attempts',h.attempts||0],['Active apps',active],['Blocked apps',blocked]];
 const message=h.state==='Degraded'?'A check failed. The tunnel stays up during retries.':t.status==='Reconnecting'||t.status==='Error'?'Trying to restore this tunnel. Guarded apps wait or use their configured backup.':t.status==='Paused'?'Paused by you. Automatic recovery is suspended.':'';
 show(t.profile.name,`<div class="health-detail" data-health="${id}">${message?`<div class="notice">${message}</div>`:''}${grid(rows)}<p>Latency measures TCP connection time through this VPN. Reliability counts successful checks over the last 24 hours, excluding pauses and time when Wayline was offline.</p><div class="actions">${btn('manage:'+id,'Manage VPN','Settings')}${btn('assigned:'+id,'View apps','LayoutDashboard','primary')}</div></div>`)
}
function manage(t){
 const id=t.id, index=orderedTunnels().findIndex(x=>x.id===id);
 show('Manage · '+t.profile.name,`<div class="profile-info"><small>DNS ${esc(t.profile.dns)} &nbsp;·&nbsp; MTU ${esc(t.profile.mtu)}</small>${t.profile.managedRoutes?'<p>Wayline manages routing. Provider route commands were skipped.</p>':''}</div><form id="vpnPrefs">
 <label class="field">Profile name<input required maxlength="60" id="vpnName" value="${esc(t.profile.name)}"></label>
 <div class="between prefs"><label class="flex">Tile and graph colour<input aria-label="Tile and graph colour" id="vpnColour" type="color" value="${colour(id)}"></label>
 <div class="flex">${index>0?btn('earlier:'+id,'Move earlier'):''}${index<tunnels().length-1?btn('later:'+id,'Move later'):''}</div></div>
 <label class="flex prefs"><input type="checkbox" id="vpnChecks" ${t.health?.enabled===false?'':'checked'}> Monitor internet connectivity</label>
 <p>Checks Cloudflare over TLS every 20 seconds, with Google as a fallback. Three failed checks trigger recovery. Turn off for private tunnels to use WireGuard handshake checks alone.</p>
 <div class="actions">${btn('close','Cancel')}${btn('saveprefs:'+id,'Save changes','','primary')}</div>
 </form>
 <div class="manage-actions">${btn('health:'+id,'Health','Activity')}${t.on?btn('reconnect:'+id,'Reconnect','RefreshCw'):btn('toggle:'+id,'Connect','Power')}${btn('replace:'+id,'Replace')}${btn('ports:'+id,'Inbound ports','Cable')}</div>
 <div class="between danger-zone"><small>${id===defaultId()?'Default VPN':'VPN profile'}</small>${btn('remove:'+id,'Delete VPN','','danger')}</div>`);
 for(const button of $('vpnPrefs').querySelectorAll('button'))button.type='button';
 $('vpnPrefs').onsubmit=e=>{e.preventDefault();$('vpnPrefs').querySelector('[data-act^="saveprefs:"]').click()}
}
let dragging='',assignedTo='';
function reorder(id,at){
 const order=orderedTunnels().map(t=>t.id), from=order.indexOf(id);
 if(from<0||at<0||at>=order.length||from===at)return;
 order.splice(from,1);order.splice(at,0,id);
 return change('order',{slot:id,order})
}
document.addEventListener('dragstart',e=>{
 if(!e.target.matches('.grip'))return;
 dragging=e.target.closest('[data-tile]').dataset.tile;
 e.dataTransfer.setData('text/plain',dragging);
 e.dataTransfer.effectAllowed='move';
});
function stopDrag(){dragging='';document.querySelectorAll('.over-tile').forEach(e=>e.classList.remove('over-tile'))}
document.addEventListener('dragend',stopDrag);
document.addEventListener('dragover',e=>{
 if(!dragging)return;
 const card=e.target.closest('[data-tile]');
 document.querySelectorAll('[data-tile]').forEach(el=>el.classList.toggle('over-tile',el===card&&el.dataset.tile!==dragging))
});
document.addEventListener('drop',async e=>{
 if(!dragging)return;
 const dest=e.target.closest('[data-tile]')?.dataset.tile, id=dragging;
 stopDrag();
 try{await reorder(id,orderedTunnels().findIndex(t=>t.id===dest))}catch(e){toast(e.message)}
});
function overviewTiles(){
 // Edits can move a panel to the end of the response until the next scan.
 const ordered=orderedTunnels();
 return ordered.length?ordered.map(hero).join(''):hero();
}
// Keep a colour tied to the WireGuard slot even when another profile is removed.
const colours=['#50e3c2','#b499ff','#ffbb60','#69baff','#ff829a','#c5e56a','#f18cfa','#56dfef',
 '#ff9966','#8b9cff','#93dfaa','#f9d66a','#e197c7','#61a2db','#d1b493','#9bd8d0'];
const colour=id=>tunnel(id)?.colour||colours[Number(id)]||colours[0];
const orderedTunnels=()=>{
 const rank=id=>state.order?.includes(id)?state.order.indexOf(id):16+Number(id);
 return [...tunnels()].sort((a,b)=>rank(a.id)-rank(b.id))
};
let solo='';
function sampleTraffic(){
 const rates=Object.fromEntries(tunnels().map(t=>[t.id,{down:0,up:0}]));
 for(const app of state.apps){
  const rate=rates[app.active];
  if(app.route!=='VPN'||!app.stats||!rate)continue;
  rate.down+=app.stats.down||0;
  rate.up+=app.stats.up||0;
 }
 return {t:state.time,rates}
}
function plotLine(data,id,key,width,max){
 const c=colour(id), upload=key==='up';
 let prev, d='';
 for(const p of data){
  const rate=p.rates[id];
  if(!rate){prev=null;continue}
  const x=Math.max(0,width-(state.time-p.t)*width/span),y=116-rate[key]/max*112;
  if(!prev||p.t-prev.t>30)d+='M'+x+' '+y;
  else{
   const mid=(x+prev.x)/2;
   d+=' C'+mid+' '+prev.y+','+mid+' '+y+','+x+' '+y;
  }
  prev={x,y,t:p.t}
 }
 if(!d)return '';
 return `<path fill="none" d="${d}" stroke="${c}" stroke-width="${upload?1.7:2}" ${upload?'stroke-dasharray="5 4"':''} vector-effect="non-scaling-stroke"/>`+
  (prev?`<circle cx="${prev.x}" cy="${prev.y}" r="3" fill="${c}"/>`:'')
}
function graph(){
 const width=Math.max(240,main.clientWidth-(matchMedia('(max-width:1080px)').matches?42:52));
 const data=points.filter(p=>p.t>state.time-span),last=data.at(-1)?.rates||{};
 const profiles=orderedTunnels(), total={down:0,up:0};
 if(!tunnel(solo)||profiles.length<2)solo='';
 const visible=profiles.filter(t=>!solo||t.id===solo);
 let max=1000;
 for(const t of profiles){
  total.down+=last[t.id]?.down||0;
  total.up+=last[t.id]?.up||0;
 }
 for(const t of visible)for(const p of data){
  const r=p.rates[t.id];
  if(r)max=Math.max(max,r.down,r.up)
 }
 let svg=[0,29,58,87,116].map(y=>`<path d="M0 ${y}H${width}" stroke="#2b3542" stroke-dasharray="3 5"/>`).join('');
 for(const t of visible)for(const key of ['down','up'])svg+=plotLine(data,t.id,key,width,max*1.12);
 const legend=profiles.length?`<div class="vpn-legend" role="group" aria-label="Graph profiles">
  ${profiles.length>1?`<button data-act="solo:all" aria-pressed="${!solo}">All VPNs</button>`:''}
  ${profiles.map(t=>{
   const name=esc(t.profile.name),r=last[t.id]||{down:0,up:0};
   const text=`<i class="dot" style="color:${colour(t.id)}"></i><span>${name}</span>`;
   return profiles.length===1?`<span class="legend-name">${text}</span>`:
    `<button data-act="solo:${esc(t.id)}" aria-pressed="${solo===t.id}" title="${name} · ↓ ${speed(r.down)} · ↑ ${speed(r.up)}">${text}</button>`
  }).join('')}
  ${solo?`<small>↓ ${speed(last[solo]?.down||0)} &nbsp; ↑ ${speed(last[solo]?.up||0)}</small>`:''}
 </div>`:'';
 return `<section class="card chart"><div class="between"><h2>VPN traffic</h2><select aria-label="Chart range" id="span">${[60,300,900].map(n=>`<option value="${n}" ${n===span?'selected':''}>Last ${n/60} min</option>`).join('')}</select></div>
 <div class="metrics" title="Totals for all VPNs">${[['down','Download'],['up','Upload']].map(([k,l])=>`<div><small><i class="line-key ${k}"></i>${l}</small><b>${speed(total[k])}</b></div>`).join('')}</div>
 ${legend}<div class="plot"><svg viewBox="0 0 ${width} 119" preserveAspectRatio="none" role="img" aria-label="VPN traffic by profile. Solid lines show download and dashed lines show upload.">${svg}</svg></div>
 <div class="axes">${[5,4,3,2,1].map(i=>`<span>${elapsed(i*span/5).replace(' 0s','')}</span>`).join('')}<span>Now</span></div></section>`
}

const value=(a,k)=>!a.stats?-1:k==='total'?a.stats.rx+a.stats.tx:k==='connections'?a.stats.tcp+a.stats.udp:a.stats[k];
const expanded=new Set(), filterOverrides=new Map();
function isOpen(project){
 return assignedTo||query.trim()||tab!=='All apps' ? (filterOverrides.get(project)??true) : expanded.has(project)
}
function groups(){
 const projects=new Map(), result=[];
 for(const a of state.apps){
  const project=projectOf(a);
  if(!project){result.push({members:[a]});continue}
  if(!projects.has(project)){
   const group={project,members:[]};
   projects.set(project,group);
   result.push(group)
  }
  projects.get(project).members.push(a)
 }
 const needle=query.trim().toLowerCase();
 const byValue=(a,b)=>(descending?-1:1)*(value(a,sort)-value(b,sort));
 for(const g of result){
  g.stack=g.members.length>1;
  g.matches=g.members.filter(a=>
   (!assignedTo||a.selected&&a.slot===assignedTo)&&
   [a.name,a.image,a.service,a.project,a.displayService,a.displayProject].some(field=>field?.toLowerCase().includes(needle))&&
   (tab==='All apps'||(tab==='VPN'?a.selected:tab==='Direct'?a.route==='Direct':a.guard))
  );
  if(sort)g.matches.sort(byValue);
  g.stats=null;
  for(const a of g.matches){
   if(!a.stats)continue;
   g.stats??={};
   for(const k of ['rx','tx','down','up','tcp','udp'])g.stats[k]=(g.stats[k]||0)+a.stats[k]
  }
 }
 return sort?result.sort(byValue):result
}
function trafficCells(s){
 const rate=k=>`<td><small class="mobile">${k==='down'?'Download':'Upload'}</small><span class="rate">${ico(k==='down'?'ArrowDown':'ArrowUp',k)} ${speed(s?.[k])}</span></td>`;
 return `${rate('down')}${rate('up')}<td><small class="mobile">Usage</small>${s?byte(s.rx+s.tx):'—'}</td><td><small class="mobile">Connections</small>${s?s.tcp+s.udp:'—'}</td>`
}
function checkGroup(members,attr,label){
 const names=members.filter(a=>!a.reason), picked=names.filter(a=>chosen.has(a.name)).length;
 return `<input type="checkbox" aria-label="${esc(label)}" ${attr} ${!names.length?'disabled':picked===names.length?'checked':picked?'data-partial':''}>`
}
function stackRow(g){
 const {project,matches,members}=g, open=isOpen(project), id=state.apps.indexOf(members.find(a=>casaMain(a))||members[0]);
 const primary=members.map(casaMain).find(Boolean);
 const name=primary?.title||project[0].toUpperCase()+project.slice(1);
 const online=matches.filter(a=>a.route==='VPN').length;
 const inbound=members.filter(a=>a.mapped||a.twoWay).length;
 const lanCount=state.local?.rules.filter(r=>r.enabled&&members.some(a=>a.id===r.id)).length||0;
 const guarded=matches.filter(a=>a.guard&&!a.error&&!a.reason).length;
 const warning=matches.some(a=>a.error||a.route==='Blocked'||a.route==='Fallback'||(a.selected&&a.reason&&!stopped(a)));
 const count=matches.length===members.length?members.length:matches.length+' of '+members.length;
 const unavailable=members.every(a=>a.reason&&!a.selected);
 const action=`data-act="stack:${id}" aria-expanded="${open}"`;
 return `<tr class="stack ${open?'expanded':''}">
  <td>${unavailable?`<button class="stack-info" data-act="stackPorts:${id}" aria-label="Why VPN routing is unavailable for ${esc(name)}">${ico('Info')}</button>`:checkGroup(matches,`data-stack="${id}"`,'Select matching services in '+name)}</td>
  <td><button class="rowtitle" ${action}>${appIcon(members.find(a=>a.icon)||primary,'<span class="logo">'+ico('Layers')+'</span>')}<span><b title="${esc(project)}">${esc(name)}</b><small>${count} services ${ico('ChevronDown')}</small></span></button></td>
  <td><button class="stack-summary ${warning?'warn':online?'mint':''}" ${action}>${warning?ico('CircleAlert'):''}${unavailable?'Unavailable':online+' via VPN'}</button>${btn('stackPorts:'+id,unavailable?'Why?':'Two-way VPN'+(inbound?' · '+inbound:''),'','stack-inbound'+(inbound?' mint':''))}</td>
  <td><button class="stack-summary ${guarded?'mint':''}" ${action}>${ico('ShieldCheck')}${guarded} guarded</button>${btn('netGroup:'+id,'Network access'+(lanCount?' · '+lanCount:''),'','stack-inbound'+(lanCount?' mint':''))}</td>
  ${trafficCells(g.stats)}
  <td><button class="ghost" aria-label="${open?'Collapse':'Expand'} ${esc(name)}" ${action}>${ico('ChevronDown')}</button></td>
 </tr>`
}
function serviceRow(a,group){
 const i=state.apps.indexOf(a), label=stopped(a)?'Stopped':a.reason?a.state==='running'?(a.mode==='host'?'Unsupported · Host network':sharedParent(a)?'Shared network':a.reason.startsWith('Requires an unprivileged')?'Manages own network':'Unsupported'):a.reason:a.route==='VPN'?((a.accepting?'Two-way · ':a.backup&&a.active===a.backup?'Backup · ':a.strict?'Strict · ':'Via VPN · ')+profileName(a.active)):a.route;
 const nested=group.stack;
 let name=a.name;
 if(nested&&a.service&&group.members.filter(b=>b.service===a.service).length===1){
   const suffix='-'+a.project;
   name=a.service.endsWith(suffix)&&a.service.length>suffix.length?a.service.slice(0,-suffix.length):a.service
 }
 return `<tr class="${nested?'service ':''}${chosen.has(a.name)?'picked':''}"><td><input aria-label="Select ${esc(a.name)}" type="checkbox" data-pick="${i}" ${chosen.has(a.name)?'checked':''} ${a.reason?'disabled':''}></td>
  <td><button data-act="app:${i}" class="rowtitle">${appIcon(a,emblem(a))}<span><b title="${esc(a.name)}">${esc(a.displayService||name)}</b><small title="${esc(restriction(a))}"><i class="dot ${statusColor(a)}"></i>${esc(label)}</small></span></button></td>
  <td><button class="switch" role="switch" aria-checked="${a.selected}" data-act="route:${i}" aria-label="VPN for ${esc(a.name)}" ${a.reason&&!a.selected?'disabled':''}></button></td>
  <td>${a.selected?`<button class="shield ${a.guard?'':'off'}" aria-label="VPN Guard for ${esc(a.name)}" aria-pressed="${a.guard}" data-act="guard:${i}" ${a.reason?'disabled':''}>${ico(a.guard?'ShieldCheck':'ShieldOff')}${a.guard?'On':'Off'}</button>`:'<span class="dash">—</span>'}</td>
  ${trafficCells(a.stats)}
  <td><button class="ghost" aria-label="Details for ${esc(a.name)}" data-act="app:${i}">${ico('ChevronRight')}</button></td></tr>`
}

function table(){
 const apps=groups(), list=apps.filter(g=>g.matches.length);
 const filters=['All apps','VPN','Direct','Guarded'];
 const header=`<div class="between panelhead"><div class="flex"><h2>Applications</h2><span class="count">${apps.length}</span><small>${state.apps.length} containers</small>${btn('groups','Groups','Layers','group-btn')}</div><div class="actions"><div class="tabs">${filters.map(t=>btn('tab:'+t,t,'',t===tab?'active':'')).join('')}</div><label class="search">${ico('Search')}<input type="search" aria-label="Search apps" id="search" value="${esc(query)}" placeholder="Search apps…"></label></div></div>`;
 const bulk=chosen.size?`<div class="strip">${chosen.size} container${chosen.size===1?"":"s"} selected<div class="actions">${btn('batch','Route via VPN','ShieldCheck','primary')}${btn('direct','Use direct')}${btn('clear','Clear','','ghost')}</div></div>`:'';
 const th=(label,k,i,c)=>`<th>${btn('sort:'+k,(i?ico(i,c):'')+label+(sort===k?ico(descending?'ArrowDown':'ArrowUp'):''),'','clear')}</th>`;
 const head=`<thead><tr><th>${checkGroup(list.flatMap(g=>g.matches),'id="all"','Select all matching containers, including collapsed services')}</th><th>Application</th><th>Use VPN</th><th>VPN Guard</th>${th('Download','down','ArrowDown','down')}${th('Upload','up','ArrowUp','up')}${th('Usage','total')}${th('Connections','connections')}<th></th></tr></thead>`;
 const rows=list.map(g=>{
   const children=!g.stack||isOpen(g.project)?g.matches.map(a=>serviceRow(a,g)).join(''):'';
   return (g.stack?stackRow(g):'')+children
 }).join('');
 const filter=assignedTo?`<div class="strip">Assigned to ${esc(profileName(assignedTo))}${btn('unfilter','Show all apps','X','ghost')}</div>`:'';
 return header+filter+bulk+(rows?`<table>${head}<tbody>${rows}</tbody></table>`:`<p class="empty">${state.apps.length?'No apps match your filters.':'Waiting for Docker containers…'}</p>`)
}
function stopped(a){return a.state==='exited'&&[0,143].includes(a.exitCode)&&!a.error}
function sharedParent(a){
 if(!a.mode?.startsWith('container:'))return '';
 const id=a.mode.slice(10);
 const owner=state.apps.find(b=>b.id===id||b.name===id);
 return owner?.name||'another container'
}
function restriction(a){
 if(a.state==='missing')return 'Container missing. Wayline keeps settings for recognised apps for 24 hours during updates.';
 if(stopped(a))return 'Stopped · exit code '+a.exitCode+(a.selected?' · VPN assignment saved':'');
 if(a.reason && a.mode==='host' && a.state==='running')
  return 'This app shares the host network. Wayline needs a separate Docker bridge to route only this app through a VPN.';
 if(a.reason&&a.state==='running'&&sharedParent(a))
  return 'Shares the network of '+sharedParent(a)+'. Its traffic follows that container.';
 if(a.reason==='Requires an unprivileged app with its own network namespace')
  return 'This container can manage its own network. Wayline cannot safely take over its routing.';
 return a.reason||a.error;
}
function details(a){
 const s=a.stats,i=state.apps.indexOf(a);
 const route=[
  ['Route',a.route],['Active VPN',a.route==='VPN'?profileName(a.active):'—'],
  ['VPN Guard',a.guard?(a.route==='VPN'||a.route==='Blocked'?'On':'Requested'):'Off'],['Startup',a.strict?(a.lan||state.local?.rules.some(r=>r.id===a.id&&r.status==='Listening')?'Strict + LAN':'Strict'):'Standard'],
  ['Primary VPN',a.selected?profileName(a.slot):'—'],['Failover',a.backup?profileName(a.backup):'Off'],
  ['State',a.state],['Network',a.networks.join(', ')||a.mode]
 ];
 const usage=s?[
  ['Downloaded',byte(s.rx)],['Uploaded',byte(s.tx)],['Download rate',speed(s.down)],['Upload rate',speed(s.up)],
  ['TCP established',s.tcp],['UDP sockets',s.udp],['Packets received',s.packetsIn.toLocaleString()],['Packets sent',s.packetsOut.toLocaleString()]
 ]:[];
 show(a.name,`<section class="app-details" data-container="${esc(a.name)}">
 <p class="detail-image">${esc(a.image)}${a.twoWay||a.mapped?'<span class="direction">'+(a.accepting?(a.twoWay?'Two-way VPN · All ports':a.mapped+' port mapping'+(a.mapped===1?'':'s')):'Inbound paused')+'</span>':''}</p>
 ${a.held?'<div class="notice">Waiting for a VPN. Guard stays on until you choose a route or explicitly return to direct access.</div>':''}
 ${a.reason||a.error?`<div class="notice ${stopped(a)?'information':''}">${esc(restriction(a))}</div>`:''}
 ${a.recoveryConflict&&!a.reason?btn('discardOld','Review replacement','Refresh'):''}
 ${grid(route)}
 ${s?`<div class="between detail-heading"><h3>Traffic</h3><small>${s.drops.toLocaleString()} dropped packets &nbsp;·&nbsp; ${s.errors.toLocaleString()} interface errors</small></div>
 ${grid(usage)}<small>All non-loopback interfaces · Counters reset when an interface is recreated.</small>`:''}
 <div class="actions">${`<button role="switch" aria-checked="${!!a.strict}" class="strict-toggle" data-act="startup" ${a.reason?'disabled':''}>Strict startup<span class="switch" aria-checked="${!!a.strict}"></span></button>`+btn('network:'+i,'Network access','')+btn('usage:'+i,'History','Activity')+(a.route==='VPN'?btn('verify:'+i,'Verify IP & DNS','Globe'):'')+(!a.reason&&state.profile?btn('assign:'+i,'Choose VPN','Cable','primary'):'')}</div></section>`)
}

function notifications(){return state.notifications||[]}
function bell(){
 const count=notifications().filter(n=>!n.read&&!n.dismissed).length;
 return `<button class="ghost bell" data-act="inbox" aria-label="Notifications, ${count} unread" title="Notifications">
 <svg viewBox="0 0 24 24" class="ico" aria-hidden="true"><path d="M6 9a6 6 0 0 1 12 0c0 6 3 6 3 8H3c0-2 3-2 3-8M10 21a4 4 0 0 0 4 0"/></svg>
 ${count?'<span>'+count+'</span>':''}</button>`
}
function banners(){
 const problem=stale?'Connection lost. Showing the last known status.':state.issue;
 const system=problem?`<div class="notice">${ico('CircleAlert')}${esc(problem)}</div>`:'';
 return system+notifications().filter(n=>!n.dismissed&&n.kind!=='info').map(n=>
   `<div class="notice app-alert">${ico('CircleAlert')}<span><b>${esc(n.name)}</b> · ${esc(n.message)}</span>
    <button class="ghost" data-act="dismiss:${n.id}" aria-label="Dismiss ${esc(n.name)}" title="Dismiss notification">${ico('X')}</button></div>`).join('')
}
function inboxContent(){
 const list=notifications(), active=list.filter(n=>!n.dismissed), hidden=list.filter(n=>n.dismissed);
 const row=n=>{
  const info=n.kind==='info', missing=n.kind==='missing';
  return `<article class="bulletin ${info?'information':''}">
   <span class="bulletin-icon">${ico(info?'Info':'CircleAlert')}</span>
   <div><div class="between"><b>${esc(n.name)}</b><small>${esc(new Date(n.since*1000).toLocaleString(undefined,{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}))}</small></div>
   <div class="bulletin-msg">${esc(n.message)}${missing?'<br>Settings for recognised apps are kept for 24 hours while Docker updates them.':''}</div>
   <div class="bulletin-actions">${n.dismissed?btn('restore:'+n.id,'Restore','RefreshCw'):btn('dismiss:'+n.id,'Dismiss','X')}
   ${missing?'<button class="forget" data-act="forget:'+n.id+'" '+(stale||!state.docker||!state.revision?'disabled':'')+'>Forget application</button>':''}</div></div>
   </article>`
 };
 return `<div class="inbox-summary"><b>${active.length} active</b><small>Dismissal keeps VPN settings and Guard unchanged.</small></div>
 ${active.map(row).join('')||'<div class="inbox-empty">'+ico('CircleCheck','mint')+' No active notifications</div>'}
 ${hidden.length?`<details id="dismissed"><summary>Dismissed (${hidden.length})</summary>${hidden.map(row).join('')}</details>`:''}
 <small class="inbox-footer">Resolved issues clear automatically. If the same issue returns, you’ll get a new notification.</small>`
}
function syncInbox(){
 const box=$('inbox');
 if(!box||!modal.open)return;
 const html=inboxContent();
 if(box.innerHTML===html||box._content===html)return;
 const opened=$('dismissed')?.open;
 box.innerHTML=html;box._content=html;
 if(opened&&$('dismissed'))$('dismissed').open=true
}
async function acknowledge(action,ids){
 if(!ids.length)return;
 const result=await api('notifications',{action,ids});
 if(!result||!state)return;
 for(const n of notifications().filter(n=>ids.includes(n.id))){
  n.read=true;
  if(action!=='read')n.dismissed=action==='dismiss'
 }
 render();syncInbox();
 if(!modal.open&&action==='dismiss')toast('Dismissed. You can restore it in Notifications.')
}
function forgetApplication(id){
 const n=notifications().find(n=>n.id===id&&n.kind==='missing');
 if(!n||!state.revision||!state.docker||stale)throw Error('Refresh and check that the container is still missing.');
 const data={id,name:n.name,revision:state.revision};
 confirmChange('Forget application?',n.name+' is missing from Docker. Remove its saved VPN assignment, Guard and any remaining port rules? A replacement with this name will no longer inherit protection. VPN profiles and bandwidth history will stay.','Forget application',()=>change('forget',data))
}


const guardText='VPN Guard blocks direct egress while attached. Bridge apps can send traffic before Wayline starts. Turn on Strict startup in the app details to isolate it before it starts and keep its published LAN ports. VPN routing replaces Docker DNS and blocks outbound IPv6.';
function render(){
 if(!state||dragging)return;
 if(!tunnel(assignedTo))assignedTo='';
 let p=state.profile, all=state.apps, vpn=all.filter(a=>a.route==='VPN').length, guarded=all.filter(a=>a.guard&&!a.reason&&!a.error).length;
 const focus=document.activeElement?.id==='search', at=focus?$('search').selectionStart:0;
 if(['span','historyName'].includes(document.activeElement?.id)&&!stale)return;
 $('nav').innerHTML=[['Overview','LayoutDashboard'],['Network','Globe'],['WireGuard','Cable'],['History','Activity'],['Activity','Layers']].map(([l,i])=>btn('page:'+l,l,i,page===l?'active':'')).join('');
 $('right').innerHTML=`<div class="hint"><i class="dot ${stale||!state.docker?'red':'green'}"></i><span>${demo?'Demo data':stale?'Offline':state.docker?'Docker connected':'Docker offline'}</span></div>${bell()}<button class="ghost" aria-label="Settings" data-act="settings">${ico('Settings')}</button>`;
 const alert=banners();
 const title=(desc,action)=>`<div class="title"><div><h1>${page}</h1><p>${desc}</p></div>${action||''}</div>${alert}`;
 if(page==='Overview'){
  main.innerHTML=title(`${vpn} via VPN &nbsp;·&nbsp; ${guarded} guarded &nbsp;·&nbsp; ${all.filter(a=>a.route==='Direct').length} direct`,btn('import','Import config','Upload',p?'primary':''))+
  `<div class="cards overview-grid">${overviewTiles()}${graph()}</div><section class="card panel" id="panel">${table()}</section><div class="foot"><span>${ico('RefreshCw')} &nbsp;Auto-discovery every few seconds</span>${btn('help','How VPN Guard works','ShieldCheck','ghost')}</div>`;
  for(const box of main.querySelectorAll('[data-partial]'))box.indeterminate=true;
  if(focus){$('search').focus({preventScroll:true});$('search').setSelectionRange(at,at)}
 }else if(page==='Network'){
  atlas.render(title);
 }else if(page==='WireGuard'){
  main.innerHTML=wireGuardPage(title);
 }else if(page==='History'){
  main.innerHTML=title('Bandwidth across direct and VPN connections.','')+historyView();
  if(clock()-historyAt>=30)loadHistory();
 }else{
  main.innerHTML=title('Recent changes and connection events since the controller started.')+`<div class="card pad">${state.events.map(e=>`<div class="event"><small>${new Date(e.time*1000).toLocaleString()}</small>${ico('Activity','mint')}<span>${esc(e.message)}</span></div>`).join('')||'No events yet.'}</div>`;
 }
}
let editing='new';
function importForm(file,slot='new'){
 editing=slot;
 show('Import WireGuard',`<p>${demo?'Offline demo. Use sample data only. ':''}${slot!=='new'?'This replaces '+esc(profileName(slot))+' for its assigned apps. '+(state.apps.some(a=>(a.twoWay||a.mapped)&&a.slot===slot)?'Two-way access will be turned off. ':''):state.profile?'Adds a separate tunnel. Existing routes stay unchanged. ':''}One peer must route all IPv4 traffic. Wayline handles routing and skips recognised provider routing commands. Other scripts are disabled.</p>
 <label class="field">Profile name<input id="name" maxlength="60" placeholder="e.g. Amsterdam 01"></label>
 <label class="upload" tabindex="0" id="zone">${ico('Upload')}Drop your .conf file or click to browse<small>WireGuard configuration · up to 32 KiB</small><input hidden type="file" accept=".conf,.txt" id="file"></label>
 <div class="between" id="configSummary" hidden><span class="mint">Configuration loaded</span><button class="ghost" data-act="reveal">Show configuration</button></div><label class="field" id="configField">Or paste configuration<textarea id="config" rows="6" placeholder="[Interface]&#10;PrivateKey = …&#10;Address = …&#10;&#10;[Peer]" spellcheck="false" autocomplete="off"></textarea></label><small>Only the first IPv4 DNS is used. If omitted, DNS defaults to 1.1.1.1 through the tunnel.</small>
 <div class="actions">${btn('close','Cancel')}${btn('save','Save & connect','Check','primary')}</div>`);
 if(slot!=='new')$('name').value=profileName(slot);
 $('zone').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('file').click()}};
 $('file').onchange=e=>readFile(e.target.files[0]);
 $('config').onpaste=()=>{const field=$('config');setTimeout(()=>{if(field.isConnected&&field.value)hideConfig()},0)};
 if(file)readFile(file)
}
function hideConfig(){
 $('configField').hidden=true;
 $('configSummary').hidden=false;
 $('configSummary').querySelector('button').textContent='Show configuration'
}
async function readFile(file){
 if(!file)return;
 if(file.size>32768){$('error').textContent='Choose a file up to 32 KiB.';return}
 const field=$('config');
 try{field.value=await file.text();if(field.isConnected){hideConfig();$('name').value=file.name.replace(/\.(conf|txt)$/i,'');$('error').textContent=''}}catch{$('error').textContent='Could not read file.'}
}
document.ondragover=e=>{e.preventDefault();$('zone')?.classList.add('over')};
document.ondragleave=()=>$('zone')?.classList.remove('over');
document.ondrop=e=>{e.preventDefault();if(!state)return;$('zone')?.classList.remove('over');let f=e.dataTransfer.files[0];if(f)$('config')?readFile(f):importForm(f)};


const tokenCommand='docker exec wayline cat /data/admin-token';
function login(){
 atlas.clear();
 state=null;modal.close();$('nav').innerHTML=$('right').innerHTML='';
 chosen.clear();assignedTo=solo='';points=[];page='Overview';query='';tab='All apps';
 main.innerHTML=`<form id="login" class="card pad form login">
 <h2>Sign in to Wayline</h2><p>Use your password or sign in with the admin token from your server.</p>
 <label class="field">Password or admin token<input type="password" autocomplete="current-password" required id="token" autocapitalize="none" spellcheck="false"></label>
 <p class="red" id="error" role="alert"></p><button class="primary">Sign in</button>
 <div class="recovery"><h3>First sign-in or forgotten password?</h3>
 <p>Run this command on the Docker host and paste the token above.</p><code>${tokenCommand}</code>
 <p>After signing in, open Settings to set or replace your password.</p></div></form>`;
 $('login').onsubmit=async e=>{
  e.preventDefault();const submit=e.currentTarget.querySelector('button');
  submit.disabled=true;$('error').textContent='';
  try{await api('login',{token:$('token').value});$('token').value='';await refresh()}
  catch(e){if($('error'))$('error').textContent=e.message}
  finally{submit.disabled=false}
 }
}
function settingsPanel(){
 const enabled=state.auth?.hasPassword;
 const security=demo?'<p>Sign-in settings are available on the installed server.</p>':`
  <div class="between"><h3>Sign-in</h3><small class="mint">${enabled?'Password and token':'Token only'}</small></div>
  <p>${enabled?'Use either your password or the admin token to sign in.':'Set an optional password for everyday access.'} The admin token always works for recovery.</p>
  <div class="flex">${btn('password',enabled?'Change password':'Set password','LockKeyhole','primary')}${enabled?btn('removePassword','Remove password','','ghost'):''}</div>`;
 show('Settings',`<p>Wayline · 0.7.0 test</p>${grid([['Appearance','Dark'],['Discovery','Automatic'],['Server',demo?'Offline demo':location.hostname],['Session',demo?'Simulated':'12 hours']])}<h3>Automatic restore</h3><p>Wayline remembers VPN routes and local ports for 24 hours after an app disappears. It checks the app name or Compose service, replica and image repository before restoring access. Review any mismatches in Applications.</p>${security}<div class="actions">${demo?btn('reset','Reset demo','RefreshCw'):btn('logout','Sign out','LogOut')}</div>`);
}
function passwordPanel(remove){
 const auth=state.auth;
 const title=remove?'Remove password':auth.hasPassword?'Change password':'Set password';
 show(title,`<form id="passwordForm">
 <p>${remove?'You’ll need the Docker admin token for future sign-ins.':'Choose a password with 12 to 256 characters. The admin token will still work.'} Other sessions will be signed out.</p>
 ${auth.verify?`<label class="field">${auth.hasPassword?'Current password or admin token':'Admin token'}<input id="current" type="password" autocomplete="current-password" required></label>`:''}
 ${remove?'':`<label class="field">New password<input id="newPassword" type="password" autocomplete="new-password" minlength="12" required></label>
 <label class="field">Confirm new password<input id="confirmPassword" type="password" autocomplete="new-password" minlength="12" required></label>`}
 <div class="recovery"><small>Retrieve the recovery token on your server</small><code>${tokenCommand}</code></div>
 <div class="actions"><button type="button" data-act="settings">Cancel</button><button id="savePassword" class="${remove?'red':'primary'}">${remove?'Remove password':'Save password'}</button></div>
 </form>`);
 const form=$('passwordForm');
 form.querySelector('input, #savePassword').focus();
 form.onsubmit=async e=>{
  e.preventDefault();
  const submit=$('savePassword'),error=$('error');
  const data={remove,current:$('current')?.value};
  if(!remove){
   data.password=$('newPassword').value;data.confirm=$('confirmPassword').value;
   if(data.password!==data.confirm){error.textContent='The passwords do not match.';return}
  }
  submit.disabled=true;error.textContent='';
  try{
   const result=await api('password',data);
   if(!result)return;
   state.auth=result.auth;
   form.reset();if(form.isConnected)modal.close();
   toast(remove?'Password removed. Use the admin token to sign in.':'Password saved. The admin token still works.');
   await refresh()
  }catch(e){
   if(!auth.verify&&state?.auth?.verify&&form.isConnected)passwordPanel(remove);
   if(form.isConnected)error.textContent=e.message;
  }finally{submit.disabled=false}
 }
}

let authEpoch=0,authUpdating=false;
async function api(op,data){
 if(demo)return simulate(op,data);
 const mutation=['login','logout','password'].includes(op);
 if(mutation){authEpoch++;authUpdating=true}
 const epoch=authEpoch;
 try{return await sendRequest(op,data,epoch)}
 finally{if(mutation&&epoch===authEpoch)authUpdating=false}
}
async function sendRequest(op,data,epoch){
 const r=await fetch('/api/'+op,{method:data?'POST':'GET',headers:{'Content-Type':'application/json','X-Wayline':'1'},body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(12000)});
 if(epoch!==authEpoch)return null;
 if(r.status===401&&op!=='login'){login();return null}
 if(!r.headers.get('content-type')?.includes('json'))throw Error('Request failed. Check the server and configuration size.');
 const result=await r.json();if(!r.ok)throw Error(result.error||'Request failed.');return result
}
async function refresh(){
 if(busy||authUpdating)return;
 const epoch=authEpoch;
 busy=true;
 try{
  let next=await api('state');if(!next||epoch!==authEpoch)return;
  if(state){
   // Reused slots must not inherit samples from a removed or replaced tunnel.
   for(const t of state.tunnels||[]){
    const other=next.tunnels?.find(n=>n.id===t.id);
    if(!other||other.profile.endpoint!==t.profile.endpoint||other.profile.address!==t.profile.address){
     for(const p of points)delete p.rates[t.id];
     if(solo===t.id)solo='';
    }
   }
  }
  for(const a of next.apps)a.displayService=serviceLabel(a);
  state=next;stale=!!next.time&&clock()-next.time>30&&!demo;
  if(!stale&&state.docker){
   const detail=modal.querySelector('.app-details[data-container]');
   if(detail&&!state.apps.some(a=>a.name===detail.dataset.container))modal.close();
   if(historyName&&!state.apps.some(a=>a.name===historyName)){
    historyName='';series=[];historyAt=0;historyId++
   }
  }
  if(state.time&&state.time!==points.at(-1)?.t)points.push(sampleTraffic());
  points=points.filter(p=>p.t>=state.time-900);
  chosen=new Set([...chosen].filter(n=>state.apps.some(a=>a.name===n&&!a.reason)));
  render();
  if(page==='Network')atlas.poll();
  syncInbox();syncPorts();syncNetwork();
  const openHealth=modal.open&&modal.querySelector('[data-health]');
  if(openHealth){
   const t=tunnel(openHealth.dataset.health);
   if(t)healthPanel(t);else modal.close()
  }
 }catch(e){stale=true;if(state){render();syncPorts()}else if(!$('login'))main.innerHTML='<p class="empty">Waiting for Wayline…</p>';console.error(e.message)}finally{busy=false}
}
async function change(op,data){
 const result=await api(op,data);if(!result)return;
 chosen.clear();modal.close();if(op==='logout'){login();return}
 toast(demo?'Demo updated':op==='groups'?'Application groups saved':op==='lan'?'LAN access saved':op==='discardOld'?'Previous settings discarded':op==='forget'?'Saved VPN assignment removed':op==='remove'?'VPN deleted':op==='ports'?'Inbound settings saved':['preferences','order'].includes(op)?'Changes saved':op==='startup'?data.enabled?'Strict startup enabled':'Docker networks restored':'Request saved. Checking the route…');
 await refresh();if(!demo)setTimeout(refresh,1100)
}
function routes(names,enabled,guard=true,guardOnly=false){
 if(enabled&&!state.profile)return importForm();
 if(enabled&&names.some(n=>state.apps.some(a=>a.name===n&&a.held)))return routing(names);
 if(enabled&&!guardOnly&&tunnels().length>1)return routing(names);
 if(enabled&&!guard&&state.apps.some(a=>names.includes(a.name)&&(a.strict||a.backup)))return toast('Strict startup and automatic failover require Guard.');
 if(!enabled&&state.apps.some(a=>names.includes(a.name)&&a.managed))return toast('Turn off Strict startup first to restore the original networks.');
 if(!enabled&&state.apps.some(a=>names.includes(a.name)&&a.strict))return confirmChange('Remove VPN route?','Strict apps will remain isolated. Bridge apps will use direct networking.','Remove route',()=>change('routes',{names,enabled:false,guard:false}));
 let action=()=>change('routes',{names,enabled,guard});
 if(enabled&&guard&&guardOnly)return action();
 confirmChange(!enabled?'Return to direct routing?':guard?'Route through WireGuard?':'Allow direct fallback?',
  names.join(', ')+' · '+(!enabled?'These apps will use the normal connection immediately. VPN Guard will be removed.':guard?guardText:'If the tunnel is paused or stale, this app may expose your normal IP address.'),!enabled?'Use direct':guard?'Enable VPN + Guard':'Allow fallback',action)
}
document.addEventListener('click',async e=>{
 const stack=e.target.closest('tr.stack');
 const b=e.target.closest('button[data-act]')||
  (stack&&!e.target.closest('button,input,label,a,select,textarea')&&!window.getSelection().toString()&&stack.querySelector('button.rowtitle'));
 if(!b){
  const tile=e.target.closest('[data-tile]');
  if(tile&&!e.target.closest('.grip')&&!window.getSelection().toString())healthPanel(tunnel(tile.dataset.tile));
  return
 }
 const [op,id]=b.dataset.act.split(':');
 const row=b.closest('[data-container]');
 const a=row?state.apps.find(v=>v.name===row.dataset.container):state?.apps[id];
 if(row&&!a){modal.close();return toast('Application list changed. Reopen the app.')}
 try{
  if(op==='close')return modal.close();
  if(op==='inbox'){
   show('Notifications','<section id="inbox"></section>');syncInbox();
   return await acknowledge('read',notifications().filter(n=>!n.read).map(n=>n.id))
  }
  if(op==='dismiss'||op==='restore')return await acknowledge(op,[id]);
  if(op==='forget')return forgetApplication(id);
  if(op==='confirm'){
   b.disabled=true;
   try{return await dialogAction()}finally{b.disabled=false}
  }
  if(op==='page'){if(id!=='Network')atlas.clear();page=id;render();return}
  if(op==='discardOld'&&a?.recoveryConflict){
   const data={name:a.name,id:a.id,revision:state.revision};
   return confirmChange('Treat this as a new app?',a.name+' now uses '+a.image+'. Wait if an update is still running. Starting fresh discards the old LAN ports, VPN assignments and inbound access.'+(a.selected?' Guard will block internet until you choose a route.':''),'Discard old settings',()=>change('discardOld',data))
  }
  if(op==='startup')return startup(a);
  if(op==='profileApps')return profileApps(tunnel(id));
  if(op==='linkedDetails')return details(a);
  if(op==='review'){
   const picked=state.apps.find(app=>app.name===$('candidate').value&&!app.reason);
   if(!picked||!tunnel(id))throw Error('The app or VPN has changed. Reopen Apps and try again.');
   return routing([picked.name],id)
  }
  if(op==='health')return healthPanel(tunnel(id));
  if(op==='manage')return manage(tunnel(id));
  if(op==='saveprefs')return await change('preferences',{slot:id,name:$('vpnName').value.trim(),colour:$('vpnColour').value,monitor:$('vpnChecks').checked});
  if(op==='earlier'||op==='later')return await reorder(id,orderedTunnels().findIndex(t=>t.id===id)+(op==='earlier'?-1:1));
  if(op==='assigned'||op==='unfilter'){
   chosen.clear();assignedTo=id||'';tab='All apps';page='Overview';query='';filterOverrides.clear();
   modal.close();render();$('panel').scrollIntoView();return
  }
  if(op==='reconnect')return confirmChange('Reconnect '+profileName(id)+'?','This briefly interrupts connections on this tunnel. Apps with Guard off may use your regular internet connection.','Reconnect',()=>change('reconnect',{slot:id}));
  if(op==='toggle')return await power(id);
  if(op==='replace')return importForm(null,id);
  if(op==='remove'||op==='ports'){
   const t=tunnel(id);
   if(!t||(!demo&&!state.revision))throw Error('Updating VPN status. Try again in a moment.');
   return op==='remove'?deletion(t):portManager(t)
  }
  if(op==='verify')return await verifyApp(a);
  if(op==='assign')return routing([a.name]);
  if(op==='period'||op==='usage'){
   if(a&&op==='usage'){historyName=a.name;modal.close();page='History'}
   if(op==='period')period=id;
   series=[];return await loadHistory()
  }
  if(op==='bucket'){
   const point=series[id];
   return show(new Date(point.time*1000).toUTCString(),grid([['Download',byte(point.rx)],['Upload',byte(point.tx)]]))
  }
  if(op==='groups')return groupsPanel();
  if(op==='settings')return settingsPanel();
  if(op==='password'||op==='removePassword')return passwordPanel(op==='removePassword');
  if(op==='reset')return location.reload();
  if(op==='logout')return await change('logout',{});
  if(op==='help')return show('How VPN Guard works',`<p>${guardText}</p><p>Guard is on by default when routing an app. With Guard off, fallback starts when the tunnel is paused, unavailable or has no recent handshake. Connected means WireGuard has a recent handshake. The latency indicator reports a separate internet check. Open a VPN tile for details.</p><p>Usage includes local traffic. Each line shows app traffic on the active VPN, including failover. Select a VPN name to isolate it. Download is solid and upload is dashed. The header totals include all VPNs.</p>`);
  if(op==='app'||op==='netDetails')return details(a);
  if(op==='network')return networkAccess(a);
  if(op==='netGroup')return networkAccess(a,true);
  if(op==='netStack')return stackPorts(a,a.slot);
  if(op==='netVpn')return portManager(tunnel(a.slot),true);
  if(op==='stackPorts'&&a&&projectOf(a))return stackPorts(a);
  if(op==='stack'){
   const project=projectOf(a), open=!isOpen(project);
   if(assignedTo||query.trim()||tab!=='All apps')filterOverrides.set(project,open);
   else if(open)expanded.add(project);else expanded.delete(project);
   render();return
  }
  if(op==='tab'){if(id==='All apps')assignedTo='';filterOverrides.clear();tab=id;chosen.clear();render();return}
  if(op==='clear'){chosen.clear();render();return}
  if(op==='sort'){descending=sort===id?!descending:true;sort=id;render();return}
  if(op==='import')return importForm();
  if(op==='reveal'){
   $('configField').hidden=!$('configField').hidden;
   b.textContent=$('configField').hidden?'Show configuration':'Hide configuration';return
  }
  if(op==='save'){b.disabled=true;return await change('profile',{slot:editing,config:$('config').value,name:$('name').value.trim()||'WireGuard'})}
  if(op==='solo'){solo=id==='all'||solo===id?'':id;render();return}



  if(op==='route'&&a.state==='missing')return forgetApplication(notifications().find(n=>n.name===a.name)?.id);
  if(op==='route')return routes([a.name],!a.selected);
  if(op==='guard'&&a.held)return state.profile?routing([a.name]):importForm();
  if(op==='guard')return await routes([a.name],true,!a.guard,true);
  if(op==='batch'||op==='direct')return routes([...chosen],op==='batch')
 }catch(e){b.disabled=false;if(modal.open){$('error').textContent=e.message;$('error').scrollIntoView({block:'nearest'})}else toast(e.message)}
});
document.addEventListener('input',e=>{if(e.target.id==='search'){query=e.target.value;filterOverrides.clear();render()}});
document.addEventListener('change',e=>{
 const el=e.target;
 if(el.id==='historyName'){historyName=el.value;el.blur();series=[];loadHistory();return}
 if(el.id==='span'){span=Number(el.value);el.blur();render();return}
 let targets;
 if(el.id==='all')targets=groups().flatMap(g=>g.matches);
 else if(el.hasAttribute('data-stack')){
  const project=projectOf(state.apps[el.dataset.stack]);
  targets=groups().find(g=>g.project===project)?.matches
 }else if(el.hasAttribute('data-pick'))targets=[state.apps[el.dataset.pick]];
 if(targets){
  for(const a of targets.filter(a=>!a.reason))el.checked?chosen.add(a.name):chosen.delete(a.name);
  render()
 }
});
function simulate(op,data){
 const now=clock();
 if(!state){
  state={on:true,docker:true,since:now-19453,status:'Connected',profile:{name:'Amsterdam 01',endpoint:'nl-01.example.net:51820',address:'10.64.32.8',dns:'10.64.0.1',mtu:1380},
   apps:['qBittorrent','Prowlarr','Sonarr','Radarr','Plex','Jellyfin','Nextcloud','Redis'].map((name,i)=>({
    name,image:name.toLowerCase()+':latest',mode:'bridge',networks:['bridge'],state:'running',selected:i<4,guard:i<3,
    stats:{rx:[35490,2860,10750,6810,5840,3920,8070,120][i]*1e6,tx:[9840,116,270,350,32170,9700,780,27][i]*1e6,tcp:[124,9,14,7,31,6,10,3][i],udp:[18,3,4,2,5,3,4,0][i],packetsIn:875239-i*54834,packetsOut:281943-i*17083,drops:i,errors:0}
   })),events:[{message:'Tunnel · Connected',time:now-19453},{message:'Controller started',time:now-19500}]};
  for(const [i,service] of ['web','worker','database'].entries()){
   const sample=state.apps[i+4];
   state.apps.push({...sample,name:'photos-'+service+'-1',project:'photos',service,image:'photos/'+service,stats:{...sample.stats}})
  }
  for(let i=300;i>0;i--){
   const t=300-i;
   points.push({t:now-i*3,rates:{
    '0':{down:1e6*(8+2.4*Math.sin(t*.25)+1.8*Math.cos(t*.49)+1.1*Math.sin(t*.13)+2.5*Math.sin(t*1.67)**4),up:1e6*(2.8+.6*Math.cos(t*.35)+.5*Math.sin(t*.81))},
    '1':{down:1e6*(4.8+1.7*Math.sin(t*.19)+1.2*Math.cos(t*.35)+1.1*Math.sin(t*1.3)**4),up:1e6*(1.2+.6*Math.cos(t*.45)+.2*Math.sin(t*.81))}
   }})
  }
 }
 if(!state.tunnels){
  state.tunnels=[
   {id:'0',profile:state.profile,on:true,since:state.since},
   {id:'1',profile:{...state.profile,name:'Stockholm 02',endpoint:'se-02.example.net:51820',address:'10.96.0.5'},on:true,since:now-2540}
  ];
  for(const a of state.apps){a.id='demo-'+a.name;a.stats.listening={tcp:[a.name==='Prowlarr'?9696:8080],udp:[9000]};a.active=a.slot=['Sonarr','Radarr'].includes(a.name)?'1':'0';a.backup=''}
 }
 state.local??={hosts:[{host:'192.168.56.10',network:'192.168.56.0/24',dev:'eth0'}],published:[],rules:[]};
 if(op==='groups')for(const item of data.changes){
  const a=state.apps.find(a=>a.id===item.id);a.groupOverride=item.group;a.displayProject=item.group??a.project
 }
 for(const a of state.apps){
  a.communication??={enabled:false,options:state.apps.filter(t=>t!==a&&(a.project?t.project===a.project:t.name==='Prowlarr')).map(t=>({name:t.name,key:t.id,label:a.project?'Docker network · all TCP/UDP ports':'192.168.56.10 · TCP 9696',suggested:true}))};
  a.communication.available=!!a.selected;
 }
 if(op==='communication')for(const r of data.changes){
  const c=state.apps.find(a=>a.id===r.id).communication;c.enabled=r.enabled;
  if(r.enabled){c.saved=true;for(const o of c.options)o.selected=r.targets.includes(o.key)}
 }
 if(op==='lan')state.local.rules=[...state.local.rules.filter(r=>r.id!==data.id),...data.rules.map(r=>({...r,name:data.name,id:data.id,status:r.enabled?'Listening':'Off',metrics:{}}))];
 if(!state.notifications&&location.hash==='#notifications'){
  state.revision='demo';
  state.notifications=['missing','info'].map((kind,i)=>{
   const name=i?'example-worker':'example-mail',id='sample'+i;
   state.apps.push({name,id:i?'demo-worker':'',selected:true,guard:true,slot:'0',active:'0',backup:'',reason:i?'Exited':'Container missing',exitCode:i?143:null,state:i?'exited':'missing',networks:[],mode:'—',image:i?'worker:latest':'Saved rule',stats:null});
   return {id,kind,name,since:now-45-i*600,message:i?'Stopped · VPN assignment saved':'Container missing · VPN assignment saved'}
  })
 }
 if(op==='notifications')return {ok:true};
 if(op==='forget'){
  state.apps=state.apps.filter(a=>a.name!==data.name);
  state.notifications=state.notifications.filter(n=>n.id!==data.id)
 }
 if(op==='history')return {points:Array.from({length:{day:24,week:7,month:30}[data.period]},(_,i)=>({time:now-({day:23,week:6,month:29}[data.period]-i)*(data.period==='day'?3600:86400),rx:Math.floor(3e9*(1+Math.sin(i*3.1+.4))),tx:Math.floor(1e9*(1+Math.cos(i*2.4)))}))};
 if(op==='verify')return {forwarded:true,ip:'203.0.113.42',expected:'203.0.113.42',resolver:'192.0.2.3',reference:'192.0.2.3',dns:'127.0.0.11',upstream:state.profile.dns,time:now};
 if(op==='preferences'){
  const t=tunnel(data.slot);t.profile.name=data.name;t.colour=data.colour;t.monitor=data.monitor
 }
 if(op==='order')state.order=data.order;
 if(op==='reconnect')tunnel(data.slot).since=now;
 if(op==='remove'||op==='profile'){
  for(const p of points)delete p.rates[data.slot];
 }
 if(op==='ports')tunnel(data.slot).mappings=data.rules;
 if(op==='remove'){
  for(const a of state.apps){
   if(a.backup===data.slot)a.backup='';
   if(!a.selected||a.slot!==data.slot)continue;
   if(data.action==='direct'){a.selected=a.guard=a.managed=a.strict=a.held=false}
   else{
    a.guard=true;a.slot=a.active=data.action==='move'?data.destination:'blocked';
    a.held=a.slot==='blocked';if(a.held||a.slot===a.backup)a.backup=''
   }
  }
  state.tunnels=state.tunnels.filter(t=>t.id!==data.slot);
  state.order=state.order?.filter(id=>id!==data.slot);
  if(data.slot===defaultId())state.defaultSlot=data.default||'0'
 }
 if(op==='profile'){
  if(!data.config.includes('[Interface]')||!data.config.includes('[Peer]'))throw Error('Include [Interface] and [Peer] in the sample profile.');
  const profile={address:'10.0.0.1',dns:'1.1.1.1',mtu:1380,endpoint:'demo.example:51820',...state.profile,name:data.name};
  if(data.slot==='new'){
   const id=Array.from({length:16},(_,i)=>String(i)).find(i=>!tunnel(i));
   if(!id)throw Error('Up to 16 profiles are supported.');
   state.tunnels.push({id,profile,on:true,status:'Connected'})
  }else Object.assign(tunnel(data.slot),{profile,on:true,since:now,mappings:[]})
 }
 if(op==='startup'){
  const a=state.apps.find(v=>v.name===data.name);
  a.strict=a.managed=a.lan=data.enabled
 }
 if(op==='routes')for(let a of state.apps.filter(a=>data.names.includes(a.name))){
  const slot=data.slot||tunnel(a.slot)?.id||defaultId();
  for(const t of state.tunnels)if(t.id!==slot||!data.enabled||!data.guard||data.twoWay!==undefined)
   t.mappings=t.mappings?.filter(r=>r.name!==a.name||data.enabled&&data.guard&&t.id===slot&&r.proto!=='all');
  if(data.twoWay)tunnel(slot).mappings=[{name:a.name,id:a.id,proto:'all'}];
  a.slot=a.active=slot;a.held=false;a.backup=data.backup||'';a.selected=data.enabled;a.guard=a.selected&&data.guard
 }
 if(op==='power'){const t=tunnel(data.slot);t.on=data.on;t.since=t.on?now:0;if(t.id==='0'){state.on=data.on;state.since=data.on?now:0}}
 if(op!=='state')state.events.unshift({time:now,message:op==='forget'?data.name+' · VPN assignment removed':op==='routes'?data.names.join(', ')+' · '+(data.enabled?data.guard?'VPN + Guard':'VPN, fallback allowed':'Direct'):op==='power'?data.on?'Tunnel connected':'Tunnel paused':'Profile imported'});
 state.time=now;
 for(const t of state.tunnels){
  if(t.mappings?.length){
   const rows=t.mappings.flatMap((rule,i)=>(rule.proto==='all'?['tcp','udp']: [rule.proto]).map(proto=>{
    const port=rule.port||(proto==='udp'?9000:8080), traffic=t.on&&i===0;
    return {name:rule.name,proto,port,target:rule.target||port,status:!t.on?'paused':traffic?'receiving':'waiting',
     rx:traffic?2854+now%1000:0,tx:traffic?934:0,rxBytes:traffic?340381+now%1000*1024:0,txBytes:traffic?7378942:0,
     opened:traffic&&proto==='tcp'?18:0,lastTraffic:traffic?now-2:null,lastConnection:traffic&&proto==='tcp'?now-37:null}
   }));
   t.meter={rows,sampled:now,since:t.on?t.since:null,total:rows.length}
  }
  t.since=t.on?t.since||now:0;
  t.handshake=t.on?now-((now-t.since)%93):0;
  t.status=t.on?'Connected':'Paused';
  const se=t.id==='1';
  t.health={enabled:t.monitor!==false,state:!t.on?'Paused':t.monitor===false?'Handshake only':'Healthy',ms:t.on&&t.monitor!==false?(se?43:24):null,checked:now-7,target:'cloudflare-dns.com',samples:t.monitor===false?0:290,reliability:se?99.66:100};
  t.exit=t.on?{status:'ready',code:se?'SE':'NL',ip:'203.0.113.'+(42+Number(t.id)),city:se?'Stockholm':'Amsterdam',country:se?'Sweden':'Netherlands',checked:now}:null;
 }
 Object.assign(state,tunnel(defaultId())||{profile:null,status:'No profile',on:false,exit:null});
 state.apps.forEach((a,i)=>{
  const rules=tunnel(a.slot)?.mappings?.filter(r=>r.name===a.name)||[];
  a.twoWay=rules.some(r=>r.proto==='all');a.mapped=a.twoWay?0:rules.length;
  a.accepting=!!rules.length&&!!tunnel(a.slot)?.on;
  if(a.reason){a.route='Unavailable';return}
  a.route=a.selected?tunnel(a.slot)?.on?'VPN':a.guard?'Blocked':'Fallback':'Direct';
  let f=a.route==='Blocked'?0:1+.15*Math.sin(now/6+i);
  a.stats.down=Math.round(f*[8240000,765000,1620000,912000,235000,104000,78300,2600,39100,22000,1200][i]);
  a.stats.up=Math.round(f*[2850000,186000,295000,125000,6210000,250000,34500,4500,30000,12300,900][i]);
 });return state
}
refresh();setInterval(()=>{if(!$('login')&&!document.hidden)refresh()},3000);

