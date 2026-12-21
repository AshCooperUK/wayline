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
 if(img.matches?.('.casa-icon')){failedIcons.add(img.src);img.remove()}
},true);
function appIcon(a,fallback){
 if(!a?.icon||failedIcons.has(a.icon))return fallback;
 return `<span class="brand-icon">${fallback}<img loading="lazy" class="casa-icon" alt="" referrerpolicy="no-referrer" src="${esc(a.icon)}"></span>`
}
const tunnels=()=>state.tunnels||[];
const tunnel=id=>tunnels().find(t=>t.id===id);
const profileName=id=>tunnel(id)?.profile.name||state.profile?.name||'Default';
function profileList(){
 return tunnels().map(t=>`<article class="vpnrow"><div><small class="${t.status==='Connected'?'mint':'lite'}">${esc(t.status)}${t.id==='0'?' · Default':''}</small>
 <h3>${esc(t.profile.name)}</h3><p>${esc(t.exit?.ip||t.profile.address)} · ${esc([t.exit?.city,t.exit?.country].filter(Boolean).join(', ')||t.profile.endpoint)}</p>
 <small>DNS ${esc(t.profile.dns)} · ${state.apps.filter(a=>a.selected&&a.slot===t.id).length} assigned</small>${t.profile.managedRoutes?'<p>Wayline manages routing. Provider route commands were skipped.</p>':''}</div>
 <div class="flex">${btn('toggle:'+t.id,t.on?'Pause':'Connect','Power')+btn('replace:'+t.id,'Replace')+(t.id!=='0'?btn('remove:'+t.id,'Remove','','ghost'):'')}</div></article>`).join('')
}
function power(slot){
 const t=tunnel(slot);
 if(!t)return toast('This profile is no longer available.');
 if(!t.on)return change('power',{slot,on:true});
 return confirmChange('Pause '+t.profile.name+'?','This pauses the primary even if a backup is configured. Guarded apps will be blocked. Apps with Guard off will use the normal connection.','Pause tunnel',()=>change('power',{slot,on:false}))
}
function routing(names){
 const a=state.apps.find(a=>a.name===names[0]), primary=a?.slot||'0', single=names.length===1;
 const options=selected=>tunnels().map(t=>`<option value="${t.id}" ${t.id===selected?'selected':''}>${esc(t.profile.name)} · ${esc(t.status)}</option>`).join('');
 const inbound=single?`<div class="inbound">
 <div class="between"><div><h3 id="twLabel">Two-way VPN</h3><small>All inbound TCP and UDP ports</small></div>
 <button class="switch" type="button" role="switch" aria-labelledby="twLabel" aria-checked="${!!a.twoWay}" id="twoWay"></button></div>
 <p id="twInfo"></p></div>`:'<p>Set two-way access individually in each app. Changing the primary removes its old inbound assignment.</p>';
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
  const owner=state.apps.find(b=>b.twoWay&&b.slot===$('primaryVPN').value&&b.name!==a.name);
  toggle.disabled=!!owner;
  if(owner)toggle.setAttribute('aria-checked','false');
  const on=toggle.getAttribute('aria-checked')==='true';
  $('twInfo').className=on?'warn':'';
  $('twInfo').textContent=owner?'All ports are assigned to '+owner.name+'. Turn off two-way access there first.':on?
   'Anyone who can reach this VPN address could access every listening TCP and UDP service in this app, including unpublished admin ports. Only the primary accepts inbound traffic. Your provider must support it.':
   'Outbound only. One app per VPN profile can accept incoming connections.';
  modal.querySelector('[data-act="confirm"]').textContent=on?'Allow all VPN ports':'Enable VPN + Guard'
 };
 if(toggle)toggle.onclick=()=>{toggle.setAttribute('aria-checked',String(toggle.getAttribute('aria-checked')!=='true'));describe()};
 const restrict=()=>{for(const o of $('backupVPN').options){o.disabled=o.value===$('primaryVPN').value;if(o.disabled&&o.selected)$('backupVPN').value=''}};
 $('primaryVPN').onchange=()=>{restrict();toggle?.setAttribute('aria-checked','false');describe()};restrict();describe()
}
function startup(a){
 if(!a)return show('Strict startup',`<p>Open an app’s details and turn on Strict startup. Wayline isolates the app from Docker’s internet route and keeps its existing LAN ports available through a private relay.</p><p>Strict mode applies to this container, including restarts. Turn it off before updates that recreate the container, then enable it for the new container.</p>`);
 if(a.mode==='none')return show('Isolated by Docker','<p>This app was created with networking disabled. It already starts offline and has no original published ports to restore.</p>');
 if(!a.selected||!a.guard)return show('Enable VPN Guard first',`<p>Choose a VPN with Guard on, then turn on strict startup when the route is ready.</p><div class="actions">${btn('close','Cancel')+btn('assign:'+state.apps.indexOf(a),'Choose VPN','Cable','primary')}</div>`);
 const on=!a.managed;
 return confirmChange(on?'Enable strict startup?':'Restore Docker networking?',a.name+' · '+(on?
  'Wayline moves this container to an isolated network and relays its published IPv4 ports for LAN access. Connections may briefly drop. Other Docker services will lose direct access. Turn this off before replacing the container.':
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
 const ip=ready?report.ip:report?.status==='checking'?'Checking…':ok?'Unavailable':'—';
 const place=ready?[report.city,report.country].filter(Boolean).join(', '):'';
 const location=place||(ready?'Location unavailable':!ok?'Waiting for tunnel':stale?'Connection lost':report?.status==='checking'?'Looking up location…':'Lookup unavailable · retrying');
 const title=ready?'Approximate location · Checked '+new Date(report.checked*1000).toLocaleTimeString():'Lookup uses the WireGuard interface';
 return `<div class="exit-details">
  <div class="addresses">${metrics([['WireGuard IP',p.address],['Public VPN IP',ip]])}</div>
  <div class="exit-place ${place?'':'lite'}" title="${esc(title)}">
    <svg viewBox="0 0 24 24" class="ico" aria-hidden="true"><path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.6"/></svg>
    <span>${esc(location)}</span>
  </div>
  <div class="timings"><span>Uptime <b>${t.since?elapsed(state.time-t.since):'—'}</b></span><span>Handshake <b>${t.handshake?elapsed(state.time-t.handshake)+' ago':'—'}</b></span></div>
 </div>`
}

function hero(t=tunnel('0')||state){
 const p=t.profile, ok=t.status==='Connected', id=esc(t.id??'0');
 const action=esc((t.on?'Pause':'Connect')+' tunnel · '+p?.name);
 return `<section style="--vpn:${colour(id)}" class="card hero ${ok?'':'inactive'}">${art(id)}<div class="between"><span class="pill ${ok?'':'warn'}"><i class="dot"></i>${esc(t.status)}</span>${p?`<button class="power" title="${action}" aria-label="${action}" data-act="toggle:${id}">${ico('Power')}</button>`:''}</div>
 <h2>${esc(p?.name||'Connect WireGuard')}</h2>
 ${p?`<div class="endpoint flex">${ico('Globe')}${esc(p.endpoint)}</div>${exitDetails(t,ok)}`:`<p>Drop a .conf here or paste a profile to begin.</p><div style="margin-top:20px">${btn('import','Import configuration','Upload','primary')}</div>`}</section>`;
}
function overviewTiles(){
 // Edits can move a panel to the end of the response until the next scan.
 const ordered=orderedTunnels();
 return ordered.length?ordered.map(hero).join(''):hero();
}
// Keep a colour tied to the WireGuard slot even when another profile is removed.
const colours=['#50e3c2','#b499ff','#ffbb60','#69baff','#ff829a','#c5e56a','#f18cfa','#56dfef',
 '#ff9966','#8b9cff','#93dfaa','#f9d66a','#e197c7','#61a2db','#d1b493','#9bd8d0'];
const colour=id=>colours[Number(id)]||colours[0];
const orderedTunnels=()=>[...tunnels()].sort((a,b)=>Number(a.id)-Number(b.id));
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
 return query.trim()||tab!=='All apps' ? (filterOverrides.get(project)??true) : expanded.has(project)
}
function groups(){
 const projects=new Map(), result=[];
 for(const a of state.apps){
  if(!a.project){result.push({members:[a]});continue}
  if(!projects.has(a.project)){
   const group={project:a.project,members:[]};
   projects.set(a.project,group);
   result.push(group)
  }
  projects.get(a.project).members.push(a)
 }
 const needle=query.trim().toLowerCase();
 const byValue=(a,b)=>(descending?-1:1)*(value(a,sort)-value(b,sort));
 for(const g of result){
  g.stack=g.members.length>1;
  g.matches=g.members.filter(a=>
   [a.name,a.image,a.service,a.project].some(field=>field?.toLowerCase().includes(needle))&&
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
 const {project,matches,members}=g, open=isOpen(project), id=state.apps.indexOf(members[0]);
 const name=project[0].toUpperCase()+project.slice(1);
 const online=matches.filter(a=>a.route==='VPN').length;
 const guarded=matches.filter(a=>a.guard&&!a.error&&!a.reason).length;
 const warning=matches.some(a=>a.error||a.route==='Blocked'||a.route==='Fallback'||(a.selected&&a.reason));
 const count=matches.length===members.length?members.length:matches.length+' of '+members.length;
 const action=`data-act="stack:${id}" aria-expanded="${open}"`;
 return `<tr class="stack ${open?'expanded':''}">
  <td>${checkGroup(matches,`data-stack="${id}"`,'Select matching services in '+name)}</td>
  <td><button class="rowtitle" ${action}>${appIcon(members.find(a=>a.icon),'<span class="logo">'+ico('Layers')+'</span>')}<span><b title="${esc(project)}">${esc(name)}</b><small>${count} services ${ico('ChevronDown')}</small></span></button></td>
  <td><button class="stack-summary ${warning?'warn':online?'mint':''}" ${action}>${warning?ico('CircleAlert'):''}${online} via VPN</button></td>
  <td><button class="stack-summary ${guarded?'mint':''}" ${action}>${ico('ShieldCheck')}${guarded} guarded</button></td>
  ${trafficCells(g.stats)}
  <td><button class="ghost" aria-label="${open?'Collapse':'Expand'} ${esc(name)}" ${action}>${ico('ChevronDown')}</button></td>
 </tr>`
}
function serviceRow(a,group){
 const i=state.apps.indexOf(a), label=a.reason?a.state==='running'?(a.mode==='host'?'Unsupported · Host network':'Unsupported'):a.reason:a.route==='VPN'?((a.accepting?'Two-way · ':a.backup&&a.active===a.backup?'Backup · ':a.strict?'Strict · ':'Via VPN · ')+profileName(a.active)):a.route;
 const nested=group.stack;
 let name=a.name;
 if(nested&&a.service&&group.members.filter(b=>b.service===a.service).length===1){
   const suffix='-'+a.project;
   name=a.service.endsWith(suffix)&&a.service.length>suffix.length?a.service.slice(0,-suffix.length):a.service
 }
 return `<tr class="${nested?'service ':''}${chosen.has(a.name)?'picked':''}"><td><input aria-label="Select ${esc(a.name)}" type="checkbox" data-pick="${i}" ${chosen.has(a.name)?'checked':''} ${a.reason?'disabled':''}></td>
  <td><button data-act="app:${i}" class="rowtitle">${appIcon(a,emblem(a))}<span><b title="${esc(a.name)}">${esc(name)}</b><small title="${esc(restriction(a))}"><i class="dot ${statusColor(a)}"></i>${esc(label)}</small></span></button></td>
  <td><button class="switch" role="switch" aria-checked="${a.selected}" data-act="route:${i}" aria-label="VPN for ${esc(a.name)}" ${a.reason&&!a.selected?'disabled':''}></button></td>
  <td>${a.selected?`<button class="shield ${a.guard?'':'off'}" aria-label="VPN Guard for ${esc(a.name)}" aria-pressed="${a.guard}" data-act="guard:${i}" ${a.reason?'disabled':''}>${ico(a.guard?'ShieldCheck':'ShieldOff')}${a.guard?'On':'Off'}</button>`:'<span class="dash">—</span>'}</td>
  ${trafficCells(a.stats)}
  <td><button class="ghost" aria-label="Details for ${esc(a.name)}" data-act="app:${i}">${ico('ChevronRight')}</button></td></tr>`
}

function table(){
 const apps=groups(), list=apps.filter(g=>g.matches.length);
 const filters=['All apps','VPN','Direct','Guarded'];
 const header=`<div class="between panelhead"><div class="flex"><h2>Applications</h2><span class="count">${apps.length}</span><small>${state.apps.length} containers</small></div><div class="actions"><div class="tabs">${filters.map(t=>btn('tab:'+t,t,'',t===tab?'active':'')).join('')}</div><label class="search">${ico('Search')}<input type="search" aria-label="Search apps" id="search" value="${esc(query)}" placeholder="Search apps…"></label></div></div>`;
 const bulk=chosen.size?`<div class="strip">${chosen.size} container${chosen.size===1?"":"s"} selected<div class="actions">${btn('batch','Route via VPN','ShieldCheck','primary')}${btn('direct','Use direct')}${btn('clear','Clear','','ghost')}</div></div>`:'';
 const th=(label,k,i,c)=>`<th>${btn('sort:'+k,(i?ico(i,c):'')+label+(sort===k?ico(descending?'ArrowDown':'ArrowUp'):''),'','clear')}</th>`;
 const head=`<thead><tr><th>${checkGroup(list.flatMap(g=>g.matches),'id="all"','Select all matching containers, including collapsed services')}</th><th>Application</th><th>Use VPN</th><th>VPN Guard</th>${th('Download','down','ArrowDown','down')}${th('Upload','up','ArrowUp','up')}${th('Usage','total')}${th('Connections','connections')}<th></th></tr></thead>`;
 const rows=list.map(g=>{
   const children=!g.stack||isOpen(g.project)?g.matches.map(a=>serviceRow(a,g)).join(''):'';
   return (g.stack?stackRow(g):'')+children
 }).join('');
 return header+bulk+(rows?`<table>${head}<tbody>${rows}</tbody></table>`:`<p class="empty">${state.apps.length?'No apps match your filters.':'Waiting for Docker containers…'}</p>`)
}
function restriction(a){
 if(a.reason && a.mode==='host' && a.state==='running')
  return 'This app shares the host network. Wayline needs a separate Docker bridge to route only this app through a VPN.';
 return a.reason||a.error;
}
function details(a){
 const s=a.stats,i=state.apps.indexOf(a);
 const route=[
  ['Route',a.route],['Active VPN',a.route==='VPN'?profileName(a.active):'—'],
  ['VPN Guard',a.guard?(a.route==='VPN'||a.route==='Blocked'?'On':'Requested'):'Off'],['Startup',a.strict?(a.lan?'Strict + LAN':'Strict'):'Standard'],
  ['Primary VPN',a.selected?profileName(a.slot):'—'],['Failover',a.backup?profileName(a.backup):'Off'],
  ['State',a.state],['Network',a.networks.join(', ')||a.mode]
 ];
 const usage=s?[
  ['Downloaded',byte(s.rx)],['Uploaded',byte(s.tx)],['Download rate',speed(s.down)],['Upload rate',speed(s.up)],
  ['TCP established',s.tcp],['UDP sockets',s.udp],['Packets received',s.packetsIn.toLocaleString()],['Packets sent',s.packetsOut.toLocaleString()]
 ]:[];
 show(a.name,`<section class="app-details" data-container="${esc(a.name)}">
 <p class="detail-image">${esc(a.image)}${a.twoWay?'<span class="direction">'+(a.accepting?'Two-way VPN · All ports':'Inbound paused')+'</span>':''}</p>
 ${a.reason||a.error?`<div class="notice">${esc(restriction(a))}</div>`:''}
 ${grid(route)}
 ${s?`<div class="between detail-heading"><h3>Traffic</h3><small>${s.drops.toLocaleString()} dropped packets &nbsp;·&nbsp; ${s.errors.toLocaleString()} interface errors</small></div>
 ${grid(usage)}<small>All non-loopback interfaces · Counters reset when an interface is recreated.</small>`:''}
 <div class="actions">${`<button role="switch" aria-checked="${!!a.strict}" class="strict-toggle" data-act="startup" ${a.reason?'disabled':''}>Strict startup<span class="switch" aria-checked="${!!a.strict}"></span></button>`+btn('usage:'+i,'History','Activity')+(a.route==='VPN'?btn('verify:'+i,'Verify IP & DNS','Globe'):'')+(!a.reason&&state.profile?btn('assign:'+i,'Choose VPN','Cable','primary'):'')}</div></section>`)
}

const guardText='VPN Guard blocks direct egress while attached. Bridge apps can send traffic before Wayline starts. Turn on Strict startup in the app details to isolate it before it starts and keep its published LAN ports. VPN routing replaces Docker DNS and blocks outbound IPv6.';
function render(){
 if(!state)return;
 let p=state.profile, all=state.apps, vpn=all.filter(a=>a.route==='VPN').length, guarded=all.filter(a=>a.guard&&!a.reason&&!a.error).length;
 const focus=document.activeElement?.id==='search', at=focus?$('search').selectionStart:0;
 if(['span','historyName'].includes(document.activeElement?.id)&&!stale)return;
 $('nav').innerHTML=[['Overview','LayoutDashboard'],['WireGuard','Cable'],['History','Activity'],['Activity','Layers']].map(([l,i])=>btn('page:'+l,l,i,page===l?'active':'')).join('');
 $('right').innerHTML=`<div class="hint"><i class="dot ${stale||!state.docker?'red':'green'}"></i><span>${demo?'Demo data':stale?'Offline':state.docker?'Docker connected':'Docker offline'}</span></div><button class="ghost" aria-label="Settings" data-act="settings">${ico('Settings')}</button>`;
 const warnings=[stale?'Connection lost. Showing the last known status.':state.issue,...all.filter(a=>a.error).map(a=>a.name+' · '+a.error),...all.filter(a=>a.selected&&a.reason).map(a=>a.name+' · '+a.reason+' · protection unverified')].filter(Boolean);
 const alert=warnings.map(m=>`<div class="notice">${ico('CircleAlert')}${esc(m)}</div>`).join('');
 const title=(desc,action)=>`<div class="title"><div><h1>${page}</h1><p>${desc}</p></div>${action||''}</div>${alert}`;
 if(page==='Overview'){
  main.innerHTML=title(`${vpn} via VPN &nbsp;·&nbsp; ${guarded} guarded &nbsp;·&nbsp; ${all.filter(a=>a.route==='Direct').length} direct`,btn('import','Import config','Upload',p?'primary':''))+
  `<div class="cards overview-grid">${overviewTiles()}${graph()}</div><section class="card panel" id="panel">${table()}</section><div class="foot"><span>${ico('RefreshCw')} &nbsp;Auto-discovery every few seconds</span>${btn('help','How VPN Guard works','ShieldCheck','ghost')}</div>`;
  for(const box of main.querySelectorAll('[data-partial]'))box.indeterminate=true;
  if(focus){$('search').focus({preventScroll:true});$('search').setSelectionRange(at,at)}
 }else if(page==='WireGuard'){
  main.innerHTML=title('Assign a primary and optional backup from each app’s details.',btn('import','Add profile','Upload','primary'))+
  `<div class="cards">${hero()}<section class="card pad"><h2>VPN profiles</h2>${profileList()||'<p>Import your first WireGuard profile.</p>'}</section></div>
  <section class="card pad"><div class="between"><h2>VPN Guard</h2>${btn('startup','Strict startup','ShieldCheck')}</div><p>${guardText}</p><p>Wayline checks the approximate public location through each tunnel every five minutes. Backup profiles stay connected. A lost handshake expires after 190 seconds.</p></section>`;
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
 show('Import WireGuard',`<p>${demo?'Offline demo. Use sample data only. ':''}${slot!=='new'?'This replaces '+esc(profileName(slot))+' for its assigned apps. ':state.profile?'Adds a separate tunnel. Existing routes stay unchanged. ':''}One peer must route all IPv4 traffic. Wayline handles routing and skips recognised provider routing commands. Other scripts are disabled.</p>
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
 state=null;modal.close();$('nav').innerHTML=$('right').innerHTML='';
 chosen.clear();solo='';points=[];page='Overview';query='';tab='All apps';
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
 show('Settings',`<p>Wayline · 0.3.2 beta</p>${grid([['Appearance','Dark'],['Discovery','Automatic'],['Server',demo?'Offline demo':location.hostname],['Session',demo?'Simulated':'12 hours']])}${security}<div class="actions">${demo?btn('reset','Reset demo','RefreshCw'):btn('logout','Sign out','LogOut')}</div>`);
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
    if(!other||other.profile.endpoint!==t.profile.endpoint||other.profile.address!==t.profile.address||other.profile.name!==t.profile.name){
     for(const p of points)delete p.rates[t.id];
     if(solo===t.id)solo='';
    }
   }
  }
  state=next;stale=!!next.time&&clock()-next.time>30&&!demo;
  if(state.time&&state.time!==points.at(-1)?.t)points.push(sampleTraffic());
  points=points.filter(p=>p.t>=state.time-900);
  chosen=new Set([...chosen].filter(n=>state.apps.some(a=>a.name===n&&!a.reason)));
  render()
 }catch(e){stale=true;if(state)render();else if(!$('login'))main.innerHTML='<p class="empty">Waiting for Wayline…</p>';console.error(e.message)}finally{busy=false}
}
async function change(op,data){
 const result=await api(op,data);if(!result)return;
 chosen.clear();modal.close();if(op==='logout'){login();return}
 toast(demo?'Demo updated':op==='startup'?data.enabled?'Strict startup enabled':'Docker networks restored':'Request saved. Checking the route…');
 await refresh();if(!demo)setTimeout(refresh,1100)
}
function routes(names,enabled,guard=true,guardOnly=false){
 if(enabled&&!state.profile)return importForm();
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
 const b=e.target.closest('button[data-act]');if(!b)return;
 const [op,id]=b.dataset.act.split(':');
 const row=b.closest('[data-container]');
 const a=row?state.apps.find(v=>v.name===row.dataset.container):state?.apps[id];
 if(row&&!a){modal.close();return toast('Application list changed. Reopen the app.')}
 try{
  if(op==='close')return modal.close();
  if(op==='confirm'){b.disabled=true;return await dialogAction()}
  if(op==='page'){page=id;render();return}
  if(op==='startup')return startup(a);
  if(op==='toggle')return await power(id);
  if(op==='replace')return importForm(null,id);
  if(op==='remove')return confirmChange('Remove profile?',profileName(id),'Remove',()=>change('remove',{slot:id}));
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
  if(op==='settings')return settingsPanel();
  if(op==='password'||op==='removePassword')return passwordPanel(op==='removePassword');
  if(op==='reset')return location.reload();
  if(op==='logout')return await change('logout',{});
  if(op==='help')return show('How VPN Guard works',`<p>${guardText}</p><p>Guard is on by default when routing an app. With Guard off, fallback starts when the tunnel is paused, unavailable or has no recent handshake. Connected means WireGuard has a recent handshake. It cannot guarantee the provider has internet access.</p><p>Usage includes local traffic. Each line shows app traffic on the active VPN, including failover. Select a VPN name to isolate it. Download is solid and upload is dashed. The header totals include all VPNs.</p>`);
  if(op==='app')return details(a);
  if(op==='stack'){
   const project=a.project, open=!isOpen(project);
   if(query.trim()||tab!=='All apps')filterOverrides.set(project,open);
   else if(open)expanded.add(project);else expanded.delete(project);
   render();return
  }
  if(op==='tab'){filterOverrides.clear();tab=id;chosen.clear();render();return}
  if(op==='clear'){chosen.clear();render();return}
  if(op==='sort'){descending=sort===id?!descending:true;sort=id;render();return}
  if(op==='import')return importForm();
  if(op==='reveal'){
   $('configField').hidden=!$('configField').hidden;
   b.textContent=$('configField').hidden?'Show configuration':'Hide configuration';return
  }
  if(op==='save'){b.disabled=true;return await change('profile',{slot:editing,config:$('config').value,name:$('name').value.trim()||'WireGuard'})}
  if(op==='solo'){solo=id==='all'||solo===id?'':id;render();return}



  if(op==='route')return routes([a.name],!a.selected);
  if(op==='guard')return await routes([a.name],true,!a.guard,true);
  if(op==='batch'||op==='direct')return routes([...chosen],op==='batch')
 }catch(e){b.disabled=false;if(modal.open)$('error').textContent=e.message;else toast(e.message)}
});
document.addEventListener('input',e=>{if(e.target.id==='search'){query=e.target.value;filterOverrides.clear();render()}});
document.addEventListener('change',e=>{
 const el=e.target;
 if(el.id==='historyName'){historyName=el.value;el.blur();series=[];loadHistory();return}
 if(el.id==='span'){span=Number(el.value);el.blur();render();return}
 let targets;
 if(el.id==='all')targets=groups().flatMap(g=>g.matches);
 else if(el.hasAttribute('data-stack')){
  const project=state.apps[el.dataset.stack].project;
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
  for(const a of state.apps){a.active=a.slot=['Sonarr','Radarr'].includes(a.name)?'1':'0';a.backup=''}
 }
 if(op==='history')return {points:Array.from({length:{day:24,week:7,month:30}[data.period]},(_,i)=>({time:now-({day:23,week:6,month:29}[data.period]-i)*(data.period==='day'?3600:86400),rx:Math.floor(3e9*(1+Math.sin(i*3.1+.4))),tx:Math.floor(1e9*(1+Math.cos(i*2.4)))}))};
 if(op==='verify')return {forwarded:true,ip:'203.0.113.42',expected:'203.0.113.42',resolver:'192.0.3.23',reference:'192.0.3.23',dns:'127.0.0.11',upstream:state.profile.dns,time:now};
 if(op==='remove'||op==='profile'){
  for(const p of points)delete p.rates[data.slot];
  if(op==='remove')state.tunnels=state.tunnels.filter(t=>t.id!==data.slot);
 }
 if(op==='profile'){
  if(!data.config.includes('[Interface]')||!data.config.includes('[Peer]'))throw Error('Include [Interface] and [Peer] in the sample profile.');
  const profile={...state.profile,name:data.name};
  if(data.slot==='new')state.tunnels.push({id:String(1+Math.max(...state.tunnels.map(t=>+t.id))),profile,on:true,status:'Connected'});
  else Object.assign(tunnel(data.slot),{profile,on:true,since:now});
  if(data.slot==='0'){state.profile=profile;state.since=now;state.on=true}
 }
 if(op==='startup'){
  const a=state.apps.find(v=>v.name===data.name);
  a.strict=a.managed=a.lan=data.enabled
 }
 if(op==='routes')for(let a of state.apps.filter(a=>data.names.includes(a.name))){a.twoWay=data.enabled&&data.guard&&!!data.twoWay;a.accepting=a.twoWay;if(data.slot){a.slot=a.active=data.slot;a.backup=data.backup}a.selected=data.enabled;a.guard=a.selected&&data.guard}
 if(op==='power'){const t=tunnel(data.slot);t.on=data.on;t.since=t.on?now:0;if(t.id==='0'){state.on=data.on;state.since=data.on?now:0}}
 if(op!=='state')state.events.unshift({time:now,message:op==='routes'?data.names.join(', ')+' · '+(data.enabled?data.guard?'VPN + Guard':'VPN, fallback allowed':'Direct'):op==='power'?data.on?'Tunnel connected':'Tunnel paused':'Profile imported'});
 state.time=now;
 for(const t of state.tunnels){
  t.since=t.on?t.since||now:0;
  t.handshake=t.on?now-((now-t.since)%93):0;
  t.status=t.on?'Connected':'Paused';
  const se=t.id==='1';
  t.exit=t.on?{status:'ready',ip:'203.0.113.'+(42+Number(t.id)),city:se?'Stockholm':'Amsterdam',country:se?'Sweden':'Netherlands',checked:now}:null;
 }
 Object.assign(state,tunnel('0'));
 state.apps.forEach((a,i)=>{
  a.route=a.selected?tunnel(a.slot)?.on?'VPN':a.guard?'Blocked':'Fallback':'Direct';
  let f=a.route==='Blocked'?0:1+.15*Math.sin(now/6+i);
  a.stats.down=Math.round(f*[8240000,765000,1620000,912000,235000,104000,78300,2600,39100,22000,1200][i]);
  a.stats.up=Math.round(f*[2850000,186000,295000,125000,6210000,250000,34500,4500,30000,12300,900][i]);
 });return state
}
refresh();setInterval(()=>{if(!$('login')&&!document.hidden)refresh()},3000);

