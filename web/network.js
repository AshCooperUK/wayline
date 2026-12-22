'use strict';
function groupsPanel(){
 const apps=state.apps.filter(a=>a.id),revision=state.revision;
 const options=[...new Set(apps.flatMap(a=>[a.autoGroup??a.project,projectOf(a)]).filter(Boolean))].sort();
 const choices=options.map((name,i)=>`<option value="${i}">${esc(name)}</option>`).join('');
 const changes=new Map();
 show('Application groups',`<section class="group-manager">
  <p>Wayline groups related services automatically. Use the menus to fix a grouping or create your own. These changes only affect how apps appear. VPN routes and ports stay the same.</p>
  <div class="group-tools"><input type="search" id="groupFilter" placeholder="Find a service or group…" aria-label="Find service or group">
  <button id="groupNew">+ New group</button><button id="groupReset">Reset to automatic</button></div>
  <div id="newGroupRow" hidden><input id="newGroupName" maxlength="80" placeholder="Group name" aria-label="New group name"><button id="groupCreate">Add to menus</button></div>
  <div class="group-list">${apps.map((a,i)=>`<div class="group-item">
   <div><b>${esc(a.name)}</b><small>${esc(a.groupReason||'Automatic')} · ${esc(a.autoGroup??a.project??'')||'No stack detected'}</small></div>
   <select aria-label="Group for ${esc(a.name)}"><option value="auto">Automatic · ${esc(a.autoGroup??a.project)||'Individual'}</option><option value="solo">Show separately</option><optgroup label="Join group">${choices}</optgroup></select>
  </div>`).join('')}</div>
  <small id="groupChanges">Overrides follow the container name across updates.</small>
  <div class="actions">${btn('close','Cancel')}<button data-act="confirm" class="primary" id="groupSubmit" disabled>Save groups</button></div>
 </section>`,async()=>change('groups',{revision,changes:Array.from(changes,([id,group])=>({id,group}))}));
 const rows=[...modal.querySelectorAll('.group-item')];
 rows.forEach((row,i)=>{
  const a=apps[i],sel=row.querySelector('select'),original=a.groupOverride??null;
  sel.value=original===null?'auto':original===''?'solo':String(options.indexOf(original));
  sel.onchange=()=>{
   const val=sel.value==='auto'?null:sel.value==='solo'?'':options[Number(sel.value)];
   if(val===original)changes.delete(a.id);else changes.set(a.id,val);
   $('groupSubmit').disabled=!changes.size;
   $('groupChanges').textContent=changes.size?`${changes.size} pending · Saved by container name across updates`:'No pending changes';
   row.classList.toggle('modified',changes.has(a.id))
  }
 });
 $('groupFilter').oninput=e=>rows.forEach((r,i)=>{
  const a=apps[i];r.hidden=![a.name,a.service,a.project,projectOf(a),a.displayService].some(x=>x?.toLowerCase().includes(e.target.value.toLowerCase().trim()))
 });
 $('groupReset').onclick=()=>{for(const row of rows){const s=row.querySelector('select');s.value='auto';s.onchange()}};
 $('groupNew').onclick=()=>{$('newGroupRow').hidden=false;$('newGroupName').focus()};
 $('groupCreate').onclick=()=>{
  const name=$('newGroupName').value.trim();
  if(!/^[a-zA-Z0-9][a-zA-Z0-9_. -]{0,79}$/.test(name)||options.includes(name)){
   $('error').textContent='Choose a unique name starting with a letter or number.';return
  }
  $('error').textContent='';
  for(const row of rows)row.querySelector('optgroup').append(new Option(name,String(options.length)));
  options.push(name);$('newGroupName').value='';$('newGroupRow').hidden=true;
  $('groupChanges').textContent=`Choose ${name} in the menus for the services that belong together.`
 }
}

function communicationPanel(members){
 const apps=members.filter(a=>a.communication?.available&&!a.reason);
 const ready=apps.filter(a=>a.communication.options.length||a.communication.enabled);
 const canUse=a=>a.communication.options.some(o=>a.communication.saved?o.selected:o.suggested);
 const on=ready.filter(a=>a.communication.enabled);
 const possible=ready.filter(a=>canUse(a)||a.communication.enabled);
 const all=on.length>0&&on.length===possible.length;
 const options=ready.map((a,i)=>{
  const c=a.communication;
  const fields=c.options.map((o,j)=>`<label><input type="checkbox" data-target="${j}" ${(c.saved?o.selected:o.suggested)?'checked':''}><span>${esc(o.name)}<small>${esc(o.label)}</small></span></label>`).join('');
  return `<div class="link-source" data-source="${i}">${members.length>1?`<b>${esc(a.displayService||a.service||a.name)}</b>`:''}${fields}${c.pending?`<small>${c.pending} saved connections are unavailable. Wayline will check again when Docker refreshes.</small>`:''}</div>`
 }).join('');
 const peers=new Set(on.flatMap(a=>a.communication.options.filter(o=>o.selected).map(o=>o.name)));
 const suggested=new Set(ready.flatMap(a=>a.communication.options.filter(o=>a.communication.saved?o.selected:o.suggested).map(o=>o.name)));
 const countText=(names,prefix)=>prefix+[...names].slice(0,2).join(', ')+(names.size>2?' +'+(names.size-2):'');
 const note=!ready.length?(!apps.length?'Choose a VPN for this app first.':'No matching local services detected.'):
  on.length?(members.length>1?on.length+' of '+apps.length+' VPN services on':peers.size?countText(peers,'On · '):'On · waiting for saved apps'):
  suggested.size?countText(suggested,'Off · '):'Off · choose which apps to reach';
 return `<section class="app-links"><div class="quick-row"><span class="quick-icon">${ico('Network')}</span>
  <div><b>Allow local app communication</b><small id="linkStatus">${esc(note)}</small>${apps.some(a=>a.strict)?`<small>Strict startup stays on for isolated apps. Private relays reach only selected services. Choose trusted apps that require a login.</small>`:""}${apps.some(a=>a.communication.relayPending)?`<small>Waiting for a local service or a free relay. Wayline will retry.</small>`:""}</div>
  <button id="linkSwitch" role="switch" aria-label="Allow local app communication" aria-checked="${all}" class="switch" ${!ready.length||stale||!state.docker?'disabled':''}></button></div>
  ${ready.length?`<details id="linkDetails"><summary>Choose local apps</summary>
  <p>Only selected destinations stay local. A Docker link allows TCP and UDP to that service. With Strict startup, Wayline relays detected listening ports and keeps the app isolated. A numbered port allows just that server address and port. Internet traffic keeps its VPN policy.</p>
  <div class="link-options">${options}</div>
  <div class="actions"><small>Saving enables checked links.</small><button id="linkApply" disabled>Save connections</button></div></details>`:''}</section>`
}

function bindCommunication(box,members,reopen,revision){
 const ready=members.filter(a=>a.communication?.available&&!a.reason&&(a.communication.options.length||a.communication.enabled));
 const master=$('linkSwitch'),panel=$('linkDetails'),apply=$('linkApply');
 if(!panel)return;
 const changes=()=>Array.from(box.querySelectorAll('[data-source]'),el=>{
  const a=ready[+el.dataset.source],c=a.communication;
  const targets=Array.from(el.querySelectorAll('[data-target]:checked'),b=>c.options[+b.dataset.target].key);
  return {id:a.id,enabled:!!targets.length,targets}
 });
 const save=async rows=>{
  if(!rows.length)return;
  const msg=$('linkStatus'),old=msg.textContent;
  const buttons=[...box.querySelectorAll('button,input')].filter(b=>!b.disabled);
  buttons.forEach(b=>b.disabled=true);msg.textContent='Saving connections…';
  try{
   if(!await api('communication',{revision,changes:rows}))return;
   for(let i=0;i<18;i++){
    await new Promise(resolve=>setTimeout(resolve,350));await refresh();
    if(!box.isConnected||!modal.open)return;
    if(demo||state.revision&&state.revision!==revision){reopen();return}
   }
   throw Error('Reopen Network access to check the saved connections.')
  }catch(e){
   if(!box.isConnected)return;
   buttons.forEach(b=>b.disabled=false);msg.textContent=old;$('error').textContent=e.message
  }
 };
 panel.onchange=()=>{apply.disabled=false;master.disabled=true};
 apply.onclick=()=>save(changes().filter((r,i)=>r.enabled||ready[i].communication.enabled));
 master.onclick=()=>{
  const on=master.getAttribute('aria-checked')==='true';
  if(on)return save(ready.filter(a=>a.communication.enabled).map(a=>({id:a.id,enabled:false})));
  const rows=changes().filter(r=>r.enabled);
  if(!rows.length){panel.open=true;panel.querySelector('input')?.focus();return}
  save(rows)
 }
}

function networkAccess(app,stack=false){
 const members=stack?state.apps.filter(a=>projectOf(a)===projectOf(app)):[app];
 const title=stack?(members.map(casaMain).find(Boolean)?.title||projectOf(app)):app.name;
 const local=state.local||{rules:[],published:[],hosts:[]};
 const host=local.hosts.find(h=>h.host===location.hostname)||local.hosts.find(h=>h.host===state.nearby)||(local.hosts.length===1?local.hosts[0]:null);
 const saved=local.rules.filter(r=>members.some(a=>r.id===a.id));
 const scope=state.apps.filter(a=>a===app||projectOf(app)&&projectOf(a)===projectOf(app));
 const docker=local.published.filter(r=>scope.some(a=>a.name===r.name));
 const listeners=(a,p)=>a.stats?.listening?.tcp?.includes(p)&&a.mode!=='none'&&!a.reason;
 const mail=scope.some(a=>listeners(a,993))&&scope.some(a=>listeners(a,587)||listeners(a,465));
 const labels={25:'Mail transfer · SMTP',110:'Receive mail · POP3',143:'Receive mail · IMAP',993:'Receive mail · IMAP TLS',995:'Receive mail · POP3 TLS',465:'Send mail · SMTP TLS',587:'Send mail · Submission',443:'Secure web access',8443:'Secure web access',80:'Web access',8080:'Web access'};
 const choices=[];
 const add=(a,target,existing)=>{
  if(!existing&&saved.some(r=>r.id===a.id&&r.target===target&&r.proto==='tcp'))return;
  const own=docker.find(r=>r.name===a.name&&r.target===target&&r.proto==='tcp');
  const occupied=local.published.find(r=>r.proto==='tcp'&&r.port===target&&[host?.host,'0.0.0.0'].includes(r.host));
  const published=own||(docker.includes(occupied)?occupied:null);
  if(!existing&&published&&choices.some(c=>c.published===published))return;
  const conflict=occupied||local.rules.find(r=>r.proto==='tcp'&&r.host===host?.host&&r.port===target&&r.enabled);
  let port=target;
  const used=p=>[...local.published,...local.rules].some(r=>r.proto==='tcp'&&r.port===p&&r.enabled!==false&&[host?.host,'0.0.0.0'].includes(r.host));
  if(!existing&&!published&&conflict){
   port=target<10000?target+10000:20000;
   while(used(port)&&port<65535)port++;
  }
  const rule=existing||{host:host?.host,port,proto:'tcp',target,sources:[host?.network],enabled:false};
  choices.push({a,rule,existing,published:existing?null:published})
 };
 for(const r of saved)add(members.find(a=>a.id===r.id),r.target,r);
 const recommended=mail?[993,465,587,443,80]:[993,465,587,443,8443,80,8080,8096,8920,32400,8989,7878,9696,8686,8123,8384];
 for(const target of recommended){
  const available=members.filter(a=>listeners(a,target));
  if(!available.length)continue;
  const backend=available.filter(a=>!docker.some(r=>r.name===a.name&&r.target===target));
  const a=backend.length===1?backend[0]:available.length===1?available[0]:null;
  if(!a)continue;
  if(!mail&&![993,465,587].includes(target)){
   if(/(?:admin|database|postgres|redis|mariadb|mysql|mongo|auth|proxy|acme|metrics|docker.sock)/i.test(a.name))continue;
   if(choices.some(c=>c.a===a&&[443,8443,80,8080].includes(c.rule.target)))continue;
  }
  add(a,target)
 }
 // Keep switches in place after saving, even when a service moves to the end of the API response.
 const home=c=>c.existing&&c.rule.sources?.length===1&&c.rule.sources[0]===host?.network;
 const order=[993,465,587,443,25,143,110,995];
 const rank=c=>order.includes(c.rule.port)?order.indexOf(c.rule.port):c.rule.port+10;
 choices.sort((a,b)=>Number(home(b))-Number(home(a))||rank(a)-rank(b)||a.a.name.localeCompare(b.a.name));
 const secondary=[];
 const rows=choices.map(({a,rule:r,existing,published},i)=>{
  const label=r.proto==='tcp'&&labels[r.target]||a.service||a.name;
  const status=published?'Docker':existing?.enabled?existing.status==='Listening'?'On':existing.status:'Off';
  const address=published?`${published.host}:${published.port}`:`${r.host||'Choose a network'}${r.host?':'+r.port:''}`;
  const sources=r.sources?.filter(Boolean).map(x=>x.replace(/\/32$/,'')).join(', ');
  const hint=published?'Existing port · access rules unchanged':existing?(home(choices[i])?'Home network':r.sources.length===1&&r.sources[0].endsWith('/32')?`Only ${sources}`:`Trusted devices · ${sources}`):r.port!==r.target?'Suggested port · default port in use':a.name;
  const html=`<div class="quick-row"><span class="quick-icon">${ico([993,465,587,110,143,25,995].includes(r.target)?'ShieldCheck':'Globe')}</span><div><b>${esc(label)}${mail&&[80,443].includes(r.target)&&!published&&!existing?' · '+esc(a.service||a.name):''}</b><small>${esc(address)} · ${esc(hint)}</small></div><span class="quick-status ${existing?.enabled&&status==='On'?'mint':''}">${esc(status)}</span>
  ${published?'<span class="external-icon" title="Existing Docker binding">'+ico('Layers')+'</span>':`<button role="switch" class="switch" data-quick="${i}" aria-label="${esc(label)} · ${r.proto.toUpperCase()} ${r.port}" aria-checked="${!!existing?.enabled}" ${(!existing?.enabled&&(!host||local.issue||a.reason))||stale||!state.docker?'disabled':''}></button>`}</div>`
  if(mail&&!existing&&[80,443].includes(r.target)){secondary.push(html);return ''}
  return html
 }).join('');
 show('Network access · '+title,`<section class="quick-lan ${saved.length>=5?'many-ports':''}" data-id="${esc(app.id)}">
 <div class="quick-home">${ico('Globe')}<div><b>${host?'Home network detected':'Local network'}</b><small>${host?esc(host.host)+' · '+esc(host.network):'Use Advanced to choose a private network.'}</small></div></div>
 ${communicationPanel(members)}
 <p>Access from devices on your LAN · VPN ports stay unchanged.</p>
 <div class="quick-list" ${!rows&&secondary.length?'hidden':''}>${rows||(secondary.length?'':'<p>No clear match for a local service. Use Advanced to review the available ports.</p>')}</div>
 ${secondary.length?`<details class="other-web"><summary>Additional web ports</summary><small>Web ports may include admin tools. Only enable them if you want devices on this network to reach those tools.</small><div class="quick-list">${secondary.join('')}</div></details>`:''}
 ${choices.some(c=>c.published)?'<small>Docker already publishes these ports. Wayline leaves their access rules in place.</small>':''}
 ${choices.some(c=>!c.published)?'<small>Only enable services that require local sign-in. Use Advanced to change who can connect.</small>':''}
 <div class="actions"><button id="netAdvanced">${ico('SlidersHorizontal')} Advanced</button>${btn('close','Done','','primary')}</div></section>`);
 const revision=state.revision,box=modal.querySelector('.quick-lan');
 bindCommunication(box,members,()=>{
  const fresh=state.apps.find(v=>v.id===app.id);
  if(fresh)networkAccess(fresh,stack);else modal.close()
 },revision);
 $('netAdvanced').onclick=()=>networkAdvanced(app,stack);
 for(const button of box.querySelectorAll('[data-quick]'))button.onclick=async()=>{
  const {a,rule,existing}=choices[+button.dataset.quick];
  const rules=local.rules.filter(r=>r.id===a.id).map(r=>r===existing?{...r,enabled:!r.enabled}:r);
  if(!existing)rules.push({...rule,enabled:true});
  const line=button.closest('.quick-row').querySelector('.quick-status');
  const old=line.textContent;
  line.textContent='Saving…';
  box.querySelectorAll('button').forEach(b=>{b.dataset.locked=b.disabled?'1':'';b.disabled=true});
  try{
   const result=await api('lan',{id:a.id,name:a.name,rules,revision});
   if(!result)return;
   for(let i=0;i<12;i++){
    await new Promise(resolve=>setTimeout(resolve,350));
    await refresh();
    if(!modal.open||!box.isConnected)return;
    if(demo||state.revision&&state.revision!==revision){
     const fresh=state.apps.find(v=>v.id===app.id);
     if(fresh)networkAccess(fresh,stack);else modal.close();
     return
    }
   }
   throw Error('Saved. Reopen Network access to check the current status.')
  }catch(e){
   if(!box.isConnected)return;
   line.textContent=old;$('error').textContent=e.message;
   box.querySelectorAll('button').forEach(b=>b.disabled=!!b.dataset.locked)
  }
 }
}

function networkAdvanced(app,stack=false){
 const local=state.local||{hosts:[],rules:[],published:[]}, revision=state.revision;
 const members=stack?state.apps.filter(a=>projectOf(a)===projectOf(app)):[app];
 const entries=local.rules.filter(r=>r.id===app.id);
 const names=new Set(members.map(a=>a.name));
 const published=local.published.filter(r=>names.has(r.name));
 const label=a=>a.project&&a.service?.endsWith('-'+a.project)?a.service.slice(0,-a.project.length-1):a.service||a.name;
 const primary=app.selected&&!app.held?tunnel(app.slot):null;
 const incoming=(primary?.mappings||[]).filter(r=>r.id===app.id);
 const displaying=app.stats?.listening||{};
 const detected=['tcp','udp'].flatMap(proto=>(displaying[proto]||[]).map(target=>({proto,target})));
 const canAdd=app.id&&!app.reason&&app.mode!=='none'&&local.hosts.length&&!local.issue;
 const select=members.map((a,i)=>`<option value="${i}" ${a===app?'selected':''}>${esc(a.displayService||label(a))} · ${local.rules.filter(r=>r.id===a.id&&r.enabled).length} LAN · ${a.twoWay?'All':a.mapped||0} VPN ports</option>`).join('');
 const portName=r=>r.proto==='all'?'All TCP & UDP':`${r.proto.toUpperCase()} ${r.port} → ${r.target}`;
 show('Network access · '+(stack?(members.map(casaMain).find(Boolean)?.title||app.project):app.name),`<section class="ports net-access" data-container="${esc(app.name)}">
 ${stack?`<label class="field">Service<select id="netService">${select}</select></label>`:''}
 <div class="net-overview">
 <div><small>Outbound</small><b>${esc(app.route==='VPN'?profileName(app.active):app.route)}</b><small>Guard ${app.guard?(['Blocked','VPN'].includes(app.route)?'on':'requested'):'off'} · ${app.strict?'Strict':'Standard'} startup</small></div>
 <div><small>Inbound VPN · ${esc(primary?.profile.name||'No primary')}</small><b>${esc(incoming.length?incoming.map(portName).join(', '):'No inbound ports')}</b>
 <small>${esc(incoming.length?(app.accepting?'Active':'Paused'):'Outbound routing is independent')}</small></div>
 <div>${btn('netDetails','App settings','SlidersHorizontal')}${primary?btn('netVpn','VPN ports','Cable'):''}${stack?btn('netStack','Two-way VPN','Layers'):''}</div>
 </div>
 <div id="netVpnStats"></div>
 ${published.length?`<details class="net-published"><summary>Docker ports · ${published.length} managed outside Wayline</summary><div>${published.map(r=>`<small title="${esc(r.name)}">${esc(r.name)} &nbsp; ${esc(r.host)} · ${esc(portName(r))}</small>`).join('')}</div><small>Existing bindings are read-only here. Their access restrictions are managed separately.</small></details>`:''}
 <div class="between"><h3>Local network</h3><button id="netAdd" ${canAdd?'':'disabled'}>+ Add LAN port</button></div>
 ${local.issue||!canAdd?`<p class="notice">${esc(local.issue||app.reason||'Requires a detected private IPv4 network and a running bridge service.')}</p>`:''}
 ${canAdd&&detected.length?`<div id="netDetected"><small>Listening ports</small>${detected.map((r,i)=>`<button data-add="${i}">+ ${r.proto.toUpperCase()} ${r.target}</button>`).join('')}</div>`:''}
 <div id="netRows"></div>
 <small id="netEmpty">No Wayline LAN ports for this service. Add a listening port to allow selected local devices, even when the VPN is paused.</small>
 <details class="net-help"><summary>Trusted devices, DNS and security</summary>
 <p>Use a private IPv4 address for one device, or separate trusted networks with commas. A local DNS override can point your service hostname to ${esc(local.hosts[0]?.host||'the server’s LAN address')} on your Wi-Fi. This affects every port on that name. Check the TLS certificate and existing web ports first.</p>
 <p>Wayline proxies connections. Apps see their own bridge IP as the source. Only share services that require authentication even from local addresses. Avoid services that trust local callers, including unauthenticated mail relays. Avoid router port forwards to LAN listeners.</p>
 <p>LAN counters track payload bytes, TCP segments or UDP datagrams since the listener started. Restarting Wayline resets them. Recreating a container removes its local rules.</p></details>
 <div class="actions">${btn('close','Close')}<button class="primary" data-act="confirm" id="netSave" disabled>Save LAN access</button></div></section>`,async()=>{
  const rules=Array.from($('netRows').children,row=>({
   host:row.querySelector('.net-host').value, proto:row.querySelector('.net-proto').value,
   port:row.querySelector('.net-port').valueAsNumber,target:row.querySelector('.net-target').valueAsNumber,
   enabled:row.querySelector('.switch').getAttribute('aria-checked')==='true',
   sources:row.querySelector('.net-sources').value.split(',').map(x=>x.trim())
  }));
  const taken=[...local.published,...local.rules.filter(r=>r.id!==app.id&&r.enabled)];
  for(const r of rules){
   if(![r.port,r.target].every(p=>Number.isInteger(p)&&p>0&&p<=65535))throw Error('Enter ports from 1 to 65535.');
   if(r.sources.some(s=>!s))throw Error('Specify trusted devices or private networks.');
   if(!r.enabled)continue;
   const clash=taken.find(v=>v.proto===r.proto&&v.port===r.port&&[r.host,'0.0.0.0'].includes(v.host));
   if(clash)throw Error(`${r.proto.toUpperCase()} ${r.port} is already used by ${clash.name}. Choose a different LAN port.`);
   taken.push({...r,name:app.name});
  }
  await change('lan',{id:app.id,name:app.name,revision,rules})
 });
 const rows=$('netRows');
 function dirty(){
  $('netSave').disabled=false;
  $('error').textContent='';
  for(const el of modal.querySelectorAll('#netService,[data-act^="net"]'))el.disabled=true;
  $('netEmpty').hidden=!!rows.childElementCount
 }
 function add(r={},saved=false){
  const row=document.createElement('article'), host=local.hosts.find(h=>h.host===r.host)||local.hosts[0];
  const sources=r.sources?.map(x=>x.replace(/\/32$/,'')).join(', ')||host?.network||'';
  const hosts=[...local.hosts];
  if(r.host&&!hosts.some(h=>h.host===r.host))hosts.push({host:r.host,dev:'offline'});
  row.innerHTML=`<div class="net-editor">
   <button role="switch" aria-label="Allow LAN access" class="switch" aria-checked="${r.enabled!==false}"></button>
   <label>LAN address<select class="net-host">${hosts.map(h=>`<option value="${esc(h.host)}" ${r.host===h.host?'selected':''}>${esc(h.host)}</option>`).join('')}</select></label>
   <label>Protocol<select class="net-proto"><option value="tcp">TCP</option><option value="udp" ${r.proto==='udp'?'selected':''}>UDP</option></select></label>
   <label>LAN port<input type="number" min="1" max="65535" class="net-port" value="${r.port||r.target||''}"></label>
   <label>App port<input type="number" min="1" max="65535" class="net-target" value="${r.target||''}"></label>
   <label>Trusted IPv4 / networks<input class="net-sources" value="${esc(sources)}" placeholder="Device IP or network"></label>
   <button aria-label="Remove LAN port" class="ghost">${ico('X')}</button></div><small class="net-live">Unsaved · Only share services that require authentication from local callers.</small>`;
  if(saved)row.dataset.key=[r.host,r.proto,r.port,r.target].join('|');
  const sw=row.querySelector('.switch');
  const modified=()=>{delete row.dataset.key;row.querySelector('small').classList.remove('mint','warn');row.querySelector('small').textContent='Unsaved · Apply changes to update access.';dirty()};
  sw.onclick=()=>{sw.setAttribute('aria-checked',sw.getAttribute('aria-checked')!=='true');modified()};
  row.querySelector('.ghost').onclick=()=>{row.remove();dirty()};
  row.oninput=modified;
  row.querySelector('.net-host').onchange=e=>{row.querySelector('.net-sources').value=hosts.find(h=>h.host===e.target.value)?.network||'';modified()};
  rows.append(row);
  if(!saved){
   dirty();
   const clash=local.published.find(p=>[host?.host,'0.0.0.0'].includes(p.host)&&p.proto===r.proto&&p.port===r.target);
   if(clash){
    row.querySelector('small').textContent='Already published by '+clash.name+'. Choose another LAN port or remove this row.';
    row.querySelector('small').classList.add('warn');
   }
  }
 }
 entries.forEach(r=>add(r,true));
 $('netEmpty').hidden=!!entries.length;
 $('netAdd').onclick=()=>add();
 if($('netDetected'))$('netDetected').onclick=e=>{if(e.target.dataset.add)add(detected[+e.target.dataset.add])};
 if(stack)$('netService').onchange=e=>networkAdvanced(members[+e.target.value],true);
 syncNetwork()
}

function syncNetwork(){
 const box=modal.querySelector('.net-access');
 if(!box)return;
 const a=state.apps.find(a=>a.name===box.dataset.container);
 const t=a&&a.selected?tunnel(a.slot):null;
 const offline=stale||!state.docker;
 $('netVpnStats').innerHTML=offline?'<small>Waiting for live data…</small>':(t?.meter?.rows||[]).filter(r=>r.name===a.name).map(r=>`<small>VPN ${esc(r.proto.toUpperCase())} ${r.port} · ${esc(r.status)} · ${r.rx+r.tx} packets · ${byte(r.rxBytes+r.txBytes)} · Last ${portTime(r.lastConnection||r.lastTraffic)}</small>`).join('');
 for(const row of box.querySelectorAll('article[data-key]')){
  const r=state.local?.rules.find(r=>r.id===a?.id&&[r.host,r.proto,r.port,r.target].join('|')===row.dataset.key);
  const el=row.querySelector('.net-live'),m=r?.metrics;
  el.textContent=offline?'Waiting for live data…':!r?'Rule changed. Reopen this panel.':r.status!=='Listening'?r.status:
   `Listening · Last ${r.proto==='tcp'?'connection':'datagram'} ${portTime(m.last)} · ${m.packets||0} ${r.proto==='tcp'?'segments':'datagrams'} · ↓ ${byte(m.rx||0)} ↑ ${byte(m.tx||0)} · ${m.denied||0} denied · ${m.failed||0} errors`;
  el.classList.toggle('mint',!offline&&r?.status==='Listening')
 }
}
