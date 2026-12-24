// Network page. Keep the view and filters stable across Docker polls.
const atlas=(()=>{
 let data=null,paused=false,requesting=false,generation=0,fault='',route='',selected='',place='',proto='',scope='',needle='',limit=50,sorted='rate',desc=true;
 let zoom=1,cx=720,cy=324,pan=null,drag='',points=[],view=[],services=[],shown=[],frozen=null;
 const history=new Map();
 let recent=false;
 function remember(snapshot){
  const apps=new Map(state.apps.map(a=>[a.id,a]));
  for(const [k,r] of history)if(snapshot.time-r.seen>300||!apps.has(r.app))history.delete(k);
  for(const r of snapshot.rows){
   const a=apps.get(r.app);if(!a)continue;
   const via=routeOf(a),exit=tunnel(via)?.exit?.ip||'';
   const k=JSON.stringify([r.app,r.proto,r.local,r.port,r.peer,r.remotePort,via,exit]);
   history.delete(k);
   history.set(k,{...r,via,seen:snapshot.time,p:snapshot.places[r.peer],origin:snapshot.places[exit]});
  }
  while(history.size>5000)history.delete(history.keys().next().value)
 }
 const routeOf=a=>a.route==='VPN'?a.active:a.route==='Direct'||a.route==='Fallback'?'direct':'other';
 const hue=id=>id==='direct'?'#63b8fc':id==='other'?'#9aaac3':colour(id);
 const label=id=>id==='direct'?'Direct':id==='other'?'Other':tunnel(id)?.profile.name||'Unknown';
 const baseName=a=>casaMain(a)?.title||a.displayService||a.name;
 const city=p=>[p?.city,p?.country].filter(Boolean).join(', ')||'Unknown location';
 const key=p=>p?[p.lat,p.lon].join(','):'';
 const project=p=>[(180+p.lon)*4,(84-p.lat)*4.6];
 const attr=s=>esc(s);
 const ipPort=(ip,n)=>esc(ip.includes(':')?'['+ip+']':ip)+':'+n;
 // Index tooltip records by location or route so live polls cannot change a hovered target by index.
 const inspectData=new Map();
 let inspect=null,hideTimer=0,restoreId='',refocusing=false;
 function register(id,heading,caption,rows){
  inspectData.set(id,{heading,caption,rows});
  return ' data-inspect="'+attr(id)+'" aria-controls="atTip"'
 }
 function describe(id){
  const info=inspectData.get(id);
  if(!info)return '';
  return [...new Set(info.rows.map(r=>r.a.name))].join(', ')||'No matching apps'
 }
 // Resolve only visible public line peers. Results belong to one route and one open card.
 let lookupTimer=0,lookupCard=null;
 function closePeers(){
  clearTimeout(lookupTimer);lookupTimer=0;lookupCard=null
 }
 function planPeers(id,rows){
  if(!id.startsWith('map:edge:')&&!id.startsWith('flow:'))return null;
  const live=rows.filter(r=>r.public&&!r.past&&r.via!=='other');
  if(!live.length)return null;
  const via=live[0].via;
  if(lookupCard?.id!==id||lookupCard.via!==via){
   closePeers();
   lookupCard={id,via,values:new Map(),busy:false}
  }
  const card=lookupCard;
  card.peers=new Set(live.map(r=>r.peer));
  for(const [ip,entry] of card.values)if(!card.peers.has(ip)||Date.now()>entry.expires)card.values.delete(ip);
  if(!card.busy&&!lookupTimer&&[...card.peers].some(ip=>!card.values.has(ip))){
   lookupTimer=setTimeout(()=>resolvePeers(card),180)
  }
  return card
 }
 async function resolvePeers(card){
  lookupTimer=0;
  if(card!==lookupCard||inspect?.id!==card.id)return;
  const peers=[...card.peers].filter(ip=>!card.values.has(ip)).slice(0,12);
  if(!peers.length)return;
  card.busy=true;
  let names={};
  try{
   names=demo?Object.fromEntries(peers.map((ip,i)=>[ip,'peer-'+(i+1)+'.example.org'])):
    (await api('peer-names',{via:card.via,peers}))?.names||{}
  }catch{}
  if(card!==lookupCard||inspect?.id!==card.id)return;
  card.busy=false;
  let waiting=false;
  for(const ip of peers){
   const value=names[ip];
   if(value===null){waiting=true;continue}
   card.values.set(ip,{name:typeof value==='string'?value:value?.ptr||'',matches:value?.matches,expires:Date.now()+15000})
  }
  if(waiting)lookupTimer=setTimeout(()=>resolvePeers(card),550);
  paintTip()
 }
 function endpoints(rows,card){
  const peers=new Map();
  for(const r of rows){
   const k=[r.peer,r.remotePort,r.proto].join('|');
   if(!peers.has(k))peers.set(k,{r,count:0});
   peers.get(k).count++
  }
  return [...peers.values()].map(({r,count})=>{
   const entry=card?.values.get(r.peer);
   const match=!r.listening&&entry?.matches?.[r.app+':'+r.remotePort];
   const label=match?.length?'DNS match · '+match.slice().sort().join(', '):entry?.name?'PTR · '+entry.name:
    !r.public?'Private address':!card?.peers.has(r.peer)?'IP only':entry?'No reverse DNS name':'Looking up hostname…';
   return '<span class="at-endpoint"><span>'+esc(label)+'</span><span>'+
     ipPort(r.peer,r.remotePort)+' · '+esc(r.proto.toUpperCase())+(count>1?' × '+count:'')+'</span></span>'
  }).join('')
 }
 function dismiss(){
  closePeers();
  clearTimeout(hideTimer);inspect=null;
  const tip=$('atTip');if(tip)tip.hidden=true;
  $('atlas')?.querySelectorAll('.at-inspecting').forEach(n=>n.classList.remove('at-inspecting'))
 }
 function saveFocus(){
  const f=document.activeElement;
  if(f?.dataset?.inspect)restoreId=f.dataset.inspect
 }
 const targetFor=id=>$('atlas')?.querySelector('[data-inspect="'+CSS.escape(id)+'"]');
 function tipPosition(){
  const t=$('atTip');if(!inspect||!t||t.hidden)return;
  const {x,y}=inspect,w=t.offsetWidth,h=t.offsetHeight;
  const left=x+15+w<=innerWidth-10?x+15:x-15-w;
  const top=left<8?(y>h+20?y-h-12:y+16):y-28;
  t.style.left=Math.max(8,Math.min(innerWidth-w-8,left))+'px';
  t.style.top=Math.max(8,Math.min(innerHeight-h-8,top))+'px'
 }
 function paintTip(){
  if(!inspect)return;
  const {id}=inspect,info=inspectData.get(id),el=targetFor(id),tip=$('atTip');
  if(!info||!el||!tip)return dismiss();
  if(!inspect.fixed&&!inspect.keyboard&&!el.matches(':hover')&&!tip.matches(':hover')&&!hideTimer)return dismiss();
  el.classList.add('at-inspecting');
  const showPeers=id.startsWith('map:edge:')||id.startsWith('flow:');
  tip.classList.toggle('at-has-peers',showPeers);
  const card=showPeers?planPeers(id,info.rows):null;
  const contributions=new Map();
  for(const row of new Set(info.rows)){
   if(!contributions.has(row.app))contributions.set(row.app,{app:row.a,rows:[],bytes:0});
   const item=contributions.get(row.app);item.rows.push(row);item.bytes+=row.rate
  }
  const list=[...contributions.values()].sort((a,b)=>b.bytes-a.bytes||b.rows.length-a.rows.length||a.app.name.localeCompare(b.app.name));
  const n=list.length,total=list.reduce((sum,item)=>sum+item.rows.length,0);
  const summary=n+' Docker app'+(n===1?'':'s')+' · '+total+' connection'+(total===1?'':'s');
  const hold=tip.dataset.current===id,oldTop=hold?tip.scrollTop:0;
  const focused=tip.contains(document.activeElement)?document.activeElement.dataset.tipApp:null;
  tip.dataset.current=id;
  tip.innerHTML='<div class="at-tiphead"><b>'+esc(info.heading)+'</b><small>'+esc(info.caption)+'</small>'+
    '<div>'+summary+(recent?' · 5 min':'')+'</div></div>'+
    (n?list.map(({app,rows})=>{
     const name=baseName(app);
     return '<button type="button" data-tip-app="'+attr(app.id)+'" aria-label="Filter by '+attr(app.name)+'">'+
       '<span class="at-tipname">'+appIcon(app,ico('Box'))+'<strong>'+esc(name)+'</strong><b>'+rows.length+'</b></span>'+
       (name!==app.name?'<small>'+esc(app.name)+'</small>':'')+
       '<span class="af-rates">'+ratePair(rows)+'</span>'+
       (showPeers?endpoints(rows,card):'')+'</button>'
    }).join(''):'<small class="at-tipempty">No matching connections</small>');
  tip.hidden=false;tip.scrollTop=oldTop;
  if(focused)tip.querySelector('[data-tip-app="'+CSS.escape(focused)+'"]')?.focus({preventScroll:true});
  tipPosition()
 }
 function afterDraw(){
  if(restoreId){
   const el=targetFor(restoreId);restoreId='';
   if(el&&document.activeElement!==el){refocusing=true;el.focus({preventScroll:true});refocusing=false}
  }
  paintTip()
 }
 function bindInspector(root){
  const tip=$('atTip');
  let touch=false;
  function open(el,e,fixed=false,keyboard=false){
   clearTimeout(hideTimer);hideTimer=0;
   const id=el.dataset.inspect;
   if(!inspectData.has(id))return;
   if(inspect?.id!==id)dismiss();
   const b=el.getBoundingClientRect();
   inspect={id,fixed,keyboard,x:keyboard?b.left+b.width/2:e.clientX,y:keyboard?b.top+b.height/2:e.clientY};
   paintTip()
  }
  function later(){
   if(inspect?.fixed)return;
   clearTimeout(hideTimer);hideTimer=setTimeout(()=>{
    hideTimer=0;
    if(!tip.matches(':hover')&&!tip.contains(document.activeElement)&&!inspect?.fixed)dismiss()
   },220)
  }
  root.addEventListener('pointerover',e=>{
   if(e.pointerType==='touch'||drag||pan||inspect?.fixed)return;
   if(tip.contains(e.target)){clearTimeout(hideTimer);hideTimer=0;return}
   const el=e.target.closest('[data-inspect]');
   if(!el||el.contains(e.relatedTarget))return;
   open(el,e)
  });
  root.addEventListener('pointerout',e=>{
   if(e.pointerType==='touch'||!inspect||inspect.fixed)return;
   const el=e.target.closest('[data-inspect],#atTip');
   if(el&&!el.contains(e.relatedTarget))later()
  });
  root.addEventListener('focusin',e=>{
   if(refocusing||tip.contains(e.target)||touch)return;
   const el=e.target.closest('[data-inspect]');
   if(el&&el.matches(':focus-visible'))open(el,e,false,true)
  });
  root.addEventListener('focusout',e=>{
   if(e.relatedTarget&&!e.relatedTarget.closest('[data-inspect],#atTip'))dismiss()
  });
  const cleanup=new AbortController();root._inspectAbort=cleanup;
  document.addEventListener('pointerdown',e=>{
   touch=e.pointerType==='touch';
   if(!root.isConnected)return;
   if(!tip.contains(e.target)&&!e.target.closest('[data-inspect]'))dismiss()
  },{capture:true,signal:cleanup.signal});
  document.addEventListener('keydown',e=>{
   touch=false;
   if(e.key==='Escape'&&inspect){
    const back=targetFor(inspect.id);
    if(tip.contains(document.activeElement)&&back){refocusing=true;back.focus({preventScroll:true});refocusing=false}
    dismiss()
   }
  },{signal:cleanup.signal});
  window.addEventListener('scroll',e=>{if(e.target!==tip&&inspect)dismiss()},{capture:true,signal:cleanup.signal});
  window.addEventListener('resize',dismiss,{signal:cleanup.signal});
  root.addEventListener('click',e=>{
   const app=e.target.closest('[data-tip-app]');
   if(app){
    e.stopPropagation();dismiss();
    if(!services.some(a=>a.id===app.dataset.tipApp))return;
    selected=app.dataset.tipApp;route=place='';limit=50;framing=true;frameKey='';update();
    $('atlas').scrollIntoView({block:'start',behavior:'smooth'});return
   }
   const el=e.target.closest('[data-inspect]');
   if(!el)return;
   if(el.hasAttribute('data-line')||(touch&&el.hasAttribute('data-point')&&!(inspect?.id===el.dataset.inspect&&inspect.fixed))){
    e.stopPropagation();e.preventDefault();
    if(inspect?.id===el.dataset.inspect&&inspect.fixed){dismiss();return}
    open(el,e,true,e.detail===0);
    if(e.detail===0)tip.querySelector('button')?.focus({preventScroll:true});
    return
   }
   dismiss()
  },true)
 }
 const reset=()=>{route=selected=place=proto=scope=needle='';limit=50;cx=720;cy=324;zoom=1;framing=true;frameKey='';pathRows=[]};
 function clear(){
  if(!demo){host=null;geoAttempted=false;geoNext=0}
  dismiss();restoreId='';inspectData.clear();$('atlas')?._inspectAbort?.abort();$('atlas')?._observer?.disconnect();history.clear();recent=false;generation++;requesting=false;data=frozen=pan=null;fault=drag='';paused=false;view=[];points=[];services=[];shown=[];reset()
 }
 function render(title){
  if(!$('atlas')){
   main.innerHTML=title('Hover over a line for Docker apps, hostnames and IPs. Select an app to filter the map.',`<button id="freeze"></button>`)+`
   <div id="atlas"><div id="atTip" role="region" aria-label="Docker apps using this connection" hidden></div>
    <section class="card at-card">
     <div class="at-map">
      <div class="af-host"><button data-map="server" title="Centre on Server’s IP location" class="af-server"><span class="af-led"></span>Server <small id="afGeo">Locating…</small></button><span id="afTotal" class="af-rates" title="Traffic for the visible TCP connections"></span></div><div class="at-summary"><span class="at-live" id="live"></span><span id="atTotals"></span></div>
      <div id="plane" aria-label="Approximate peer locations. Drag to pan, use zoom controls or double click to zoom.">
       <svg id="earth" viewBox="0 0 1440 648" role="group" aria-label="Server, VPN exits and public peers">
        <image href="world.svg" width="1440" height="648"/>
        <g id="paths"></g><g id="ocean"></g><g id="pins"></g>
       </svg>

      </div>
      <div class="at-controls"><button data-map="server" title="Centre on Server" aria-label="Centre on Server">${ico('Server')}</button><button data-map="in" aria-label="Zoom in">+</button><button data-map="out" aria-label="Zoom out">−</button><button data-map="fit" title="Fit locations" aria-label="Fit locations">${ico('Search')}</button><button data-map="home" aria-label="World view" title="World view">${ico('Globe')}</button></div>
      <div class="af-key"><span class="af-in">↓ To Server</span><span class="af-out">↑ From Server</span><span><i></i>VPN tunnel</span><span><i class="af-dashes"></i>Peer link</span><span><i class="af-blue"></i>Direct</span></div>
      <div class="at-foot"><span id="atHint"></span><a href="https://db-ip.com/" rel="noopener noreferrer" target="_blank">IP Geolocation by DB-IP</a></div>
     </div>
     <aside class="at-side"><div class="between"><h2>Routes</h2><button class="ghost" data-map="reset">Show all</button></div><div id="atRoutes"></div></aside>
    </section>
    <section class="card af-flows"><div class="between"><h2>Traffic paths <small id="afCount"></small></h2><small>App · Route · Remote location</small></div><div id="afRows"></div></section>
    <div class="at-apps card"><div class="between"><h2>Applications</h2><small>Choose an app to filter · Drag to a VPN to review a change</small></div><div id="atApps"></div></div>
    <section class="card at-con">
     <div class="between at-head"><h2>Connections <small id="atCount"></small></h2>
      <div class="at-filters"><select aria-label="Time window" id="atPeriod"><option value="">Live</option><option value="recent">Last 5 min</option></select><select aria-label="Connection visibility" id="atScope"><option value="">All peers</option><option value="public">Public</option><option value="local">Private</option></select>
      <select aria-label="Protocol" id="atProto"><option value="">TCP + UDP</option><option value="tcp">TCP</option><option value="udp">UDP</option></select>
      <label class="search">${ico('Search')}<input type="search" id="atSearch" aria-label="Search connections" placeholder="App, IP, port or city…"></label></div>
     </div>
     <div id="atChips"></div><div id="atWarning"></div>
     <div class="at-scroll"><table><thead id="atHead"></thead><tbody id="atRows"></tbody></table></div>
     <div id="atMore"></div>
    </section>
    <p class="at-note">The optional server marker uses a public IP from /data/map-ip and an offline city database. This can place the server near its ISP. All locations are approximate. Nearby pins may be offset for clarity. Lines show app routing and peer locations. Hovering a line requests reverse DNS for its public peers. A PTR hostname may differ from the domain an app requested. Arrows indicate measured data flow, which can go both ways. Private peers and unknown locations stay in the list. Rates above the map cover the filtered TCP sockets. The Routes panel shows whole-app traffic. Only established TCP and connected UDP sockets are sampled. Brief connections can be missed. TCP rates need two samples. Last 5 min keeps up to 5,000 observed sockets in this tab while Network is open. Map data · Natural Earth.</p>
   </div>`;
   bind();poll()
  }
  update()
 }
 async function poll(){
  if(requesting||paused||page!=='Network'||stale||!state?.docker||document.hidden)return;
  requesting=true; refreshGeo();
  const g=generation;
  try{
   const snapshot=demo?demoSnapshot():await api('connections',{});
   if(g!==generation||paused||!snapshot)return;
   if(!Array.isArray(snapshot.rows))throw Error();
   remember(snapshot);data=snapshot;fault=''
  }catch{if(g===generation)fault='Could not load connections. Retrying…'}
  finally{if(g===generation){requesting=false;update()}}
 }
 function update(){
  if(!$('atlas')||!state||drag||pan)return;
  const src=frozen||state, offline=stale||!state.docker||!!fault;
  const apps=src.apps.filter(a=>a.state==='running'&&!a.reason);
  services=apps.slice().sort((a,b)=>baseName(a).localeCompare(baseName(b)));
  const ids=new Map(apps.map(a=>[a.id,a]));
  const all=(recent?Array.from(history.values()):data?.rows||[]).filter(r=>ids.has(r.app)).map(r=>{
   const a=ids.get(r.app),p=r.public?(r.p||data.places[r.peer]):null;
   const past=r.seen&&r.seen!==data.time;
   return {...r,a,p,via:r.via||routeOf(a),past,down:past?null:r.down,up:past?null:r.up,where:r.public?city(p):'Private network',rate:past?0:(r.down||0)+(r.up||0)}
  });
  const matching=all.filter(r=>(!selected||selected===r.app)&&(!proto||proto===r.proto)&&(!scope||(scope==='public')===r.public)&&
    (!needle||[r.local,r.peer,r.remotePort,r.port,r.a.name,r.a.service,baseName(r.a),label(r.via),r.where,r.proto].join(' ').toLowerCase().includes(needle)));
  view=matching.filter(r=>!route||route===r.via);
  const filtered=view.filter(r=>!place||key(r.p)===place);
  const locations=new Set(filtered.filter(r=>r.p).map(r=>key(r.p)));
  $('atTotals').textContent=filtered.length+' connection'+(filtered.length===1?'':'s')+' · '+locations.size+' location'+(locations.size===1?'':'s');
  $('freeze').innerHTML=ico(paused?'Play':'CirclePause')+(paused?'Resume':'Pause live view');
  $('freeze').disabled=!data;
  $('live').className='at-live '+(offline||paused?'hold':'');
  $('live').textContent=offline?'Offline':paused?'Paused':recent?'5 min':data?'Live':'Sampling';
  $('atHint').textContent=(!data?'Reading sockets…':!data.geo?'Offline location database unavailable':!locations.size?'No matching public locations':recent?'Since opening · up to 5 min':'Approximate locations')+(data?' · '+new Date(data.time*1000).toLocaleTimeString('en-GB'):'');
  const routes=[...orderedTunnels().map(t=>t.id),'direct'];
  if(apps.some(a=>routeOf(a)==='other'))routes.push('other');
  saveFocus();inspectData.clear();
  $('atRoutes').innerHTML=routes.map(id=>{
   const members=apps.filter(a=>routeOf(a)===id),t=tunnel(id),count=all.filter(r=>r.via===id).length;
   const rate=k=>speed(members.reduce((v,a)=>v+(a.stats?.[k]||0),0));
   return `<div style="--r:${hue(id)}" class="at-route ${route===id?'picked':''}" data-drop="${id}">
    <button data-via="${id}"${register("route:"+id,label(id), "All connections by app route", all.filter(r=>r.via===id))} aria-pressed="${route===id}"><span class="at-route-name"><i class="dot"></i><strong>${esc(label(id))}</strong><b>${count}</b></span>
    <small>${esc(t?.exit?.ip||t?.status||(id==='direct'?'Host network route':'No active route'))} · ${members.length} service${members.length===1?'':'s'}</small>
    <span class="at-rates">${ico('ArrowDown')}${rate('down')} ${ico('ArrowUp')}${rate('up')}</span></button>
    ${t?`<button class="ghost at-gear" aria-label="Manage ${attr(label(id))}" data-act="manage:${id}">${ico('Settings')}</button>`:''}</div>`
  }).join('');
  const counts=new Map();for(const r of all)counts.set(r.app,(counts.get(r.app)||0)+1);
  $('atApps').innerHTML=services.map((a,i)=>`<button data-service="${i}" draggable="${!!a.id&&!a.recoveryConflict}" style="--r:${hue(routeOf(a))}" aria-pressed="${selected===a.id}" title="${attr(a.name+' · '+label(routeOf(a)))}">${appIcon(a,ico('Box'))}<span>${esc(baseName(a))}</span><b>${counts.get(a.id)||0}</b></button>`).join('')||'<small>No supported running apps</small>';
  $('atChips').innerHTML=[['scope',scope&&(scope==='local'?'Private':'Public')],['route',route&&label(route)],['app',selected&&(ids.get(selected)?.name||'App no longer running')],['place',place&&(city(all.find(r=>key(r.p)===place)?.p))]].filter(([,v])=>v).map(([f,v])=>`<button data-remove="${f}">${esc(v)} ${ico('X')}</button>`).join('')+
   (selected&&ids.has(selected)?`<button data-open="${services.indexOf(ids.get(selected))}">App settings ${ico('ChevronRight')}</button>`:'');
  $('atWarning').textContent=[offline?(fault||'Docker offline. Showing the last available sample.'):null,data?.limited?'Sample capped. Some connections are omitted.':null,data?.missing?.length?data.missing.length+' services could not be sampled.':null].filter(Boolean).join(' ');
  flowSummary(filtered,src);draw(src);tableRows(filtered)
 }
 function tableRows(rows){
  const value=r=>({app:r.a.name,peer:r.peer,where:r.where,via:label(r.via),rate:r.rate,total:(r.rx||0)+(r.tx||0),latency:r.latency??-1})[sorted];
  rows.sort((a,b)=>(desc?-1:1)*(typeof value(a)==='number'?value(a)-value(b):value(a).localeCompare(value(b)))||a.peer.localeCompare(b.peer));
  shown=rows.slice(0,limit);
  $('atCount').textContent=rows.length;
  $('atHead').innerHTML='<tr>'+[['app','Application'],['peer','Remote peer'],['where','Location'],['via','App route'],['rate','↓ Down / ↑ Up'],['total','Transferred'],['latency','RTT']].map(([id,text])=>`<th><button data-sortby="${id}">${text} ${id===sorted?ico(desc?'ArrowDown':'ArrowUp'):''}</button></th>`).join('')+'</tr>';
  $('atRows').innerHTML=shown.map((r,i)=>`<tr>
   <td><button data-open="${services.indexOf(r.a)}" class="at-name" title="${attr(r.a.name)}">${appIcon(r.a,ico('Box'))}<span>${esc(baseName(r.a))}</span></button></td>
   <td><button data-peer="${i}">${ipPort(r.peer,r.remotePort)}<small>${r.proto.toUpperCase()} · Local ${r.port}${r.past?' · Seen '+new Date(r.seen*1000).toLocaleTimeString('en-GB'):r.listening?' · Listening port':''}</small></button></td>
   <td><button data-locate="${i}" ${r.p?'':'disabled'}>${r.p?ico('Globe'):''}${esc(r.where)}</button></td>
   <td><button data-via="${r.via}" style="--r:${hue(r.via)}"><i class="dot"></i>${esc(label(r.via))}</button></td>
   <td>${r.down==null?'—':`<span class="mint">${speed(r.down)}</span><small class="purple">${speed(r.up)}</small>`}</td>
   <td>${r.rx==null?'—':byte(r.rx+r.tx)}</td><td>${r.latency==null?'—':Math.max(.1,Math.round(r.latency*10)/10)+' ms'}</td></tr>`).join('')||
   `<tr><td colspan="7" class="empty">${data?'No connections match this view.':'Reading live connections…'}</td></tr>`;
  $('atMore').innerHTML=rows.length>limit?`<button data-map="more">Show more · ${limit} of ${rows.length}</button>`:''
 }
 // Server is located from the server network, independent of the browser and VPN exits.
 let host=location.protocol==='file:'?{city:'Frankfurt',country:'Germany',code:'DE',lat:50.1,lon:8.6,checked:Math.floor(Date.now()/1000)}:null,geoAttempted=false,geoFailed=false,geoNext=0,gettingGeo=false;
 const geoLabel=p=>p?[p.city,p.code==='GB'?'UK':p.code||p.country].filter(Boolean).join(', '):'';
 const rootButtons=()=>$('atlas').querySelectorAll('[data-map="server"]');
 async function refreshGeo(){
  if(gettingGeo||Date.now()<geoNext||demo)return;
  gettingGeo=true;
  try{
   const pin=await api('map-host',{});
   if(!located(pin)||Math.abs(pin.lat)>90||Math.abs(pin.lon)>180||!Number.isFinite(pin.checked)||
      !['city','code','country'].every(k=>typeof pin[k]==='string'))throw Error('invalid location');
   host=pin;geoFailed=false;geoNext=Date.now()+300000
  }catch{
   host=null;
   geoFailed=true;geoNext=Date.now()+300000
  }finally{
   gettingGeo=false;geoAttempted=true;
   if(page==='Network'&&!paused&&$('atlas'))update()
  }
 }
 let framing=true,frameKey='',pathRows=[];
 const located=p=>p&&Number.isFinite(p.lat)&&Number.isFinite(p.lon);
 const amount=(rows,k)=>rows.some(r=>Number.isFinite(r[k]))?rows.reduce((a,r)=>a+(r[k]||0),0):null;
 const ratePair=rows=>'<span class="af-in" title="Received by Server">↓ '+speed(amount(rows,'down'))+'</span><span class="af-out" title="Sent by Server">↑ '+speed(amount(rows,'up'))+'</span>';
 function flowSummary(rows,src){
  const groups=new Map(),exitOf=id=>src.tunnels?.find(t=>t.id===id);
  for(const r of rows){
   const via=r.public?r.via:'lan',origin=r.public?(recent?r.origin:data?.places?.[exitOf(via)?.exit?.ip]):null;
   const k=JSON.stringify([via,key(origin),key(r.p),r.public]);
   if(!groups.has(k))groups.set(k,{via,p:r.p,origin,rows:[],rate:0,k});
   const group=groups.get(k);group.rows.push(r);group.rate+=r.rate
  }
  pathRows=[...groups.values()].sort((a,b)=>b.rate-a.rate||b.rows.length-a.rows.length);
  $('afTotal').innerHTML=ratePair(rows);
  $('afCount').textContent=pathRows.length;
  $('afRows').innerHTML=pathRows.map(({via,p,origin,rows,k},i)=>{
   const lan=via==='lan',direct=via==='direct';
   const through=lan?'Local network':direct?'Direct':via==='other'?'Route unknown':label(via);
   const exits=located(origin)?city(origin):'Exit location unknown';
   const where=lan?'Private peers':city(p);
   const names=[...new Set(rows.map(r=>baseName(r.a)))];
   const top=names.length===1?names[0]:names.length+' apps';
   const peers=new Set(rows.map(r=>r.peer)).size;
   const hint=lan?'Private addresses':direct?'Host network':via==='other'?'No active route':exits;
   const detail=peers+' peer'+(peers===1?'':'s')+' · '+rows.length+' connection'+(rows.length===1?'':'s');
   return '<button data-flow="'+i+'" style="--r:'+(lan?'#90a6bd':hue(via))+'"'+register('flow:'+k,where,through+' · '+detail,rows)+'>'+
    '<span class="af-name"><strong>'+esc(top)+'</strong><small>Server</small></span>'+
    '<span class="af-join" aria-hidden="true">↔</span><span class="af-name"><strong><i class="dot"></i>'+esc(through)+'</strong><small>'+esc(hint)+'</small></span>'+
    '<span class="af-join" aria-hidden="true">↔</span><span class="af-name"><strong>'+esc(where)+'</strong><small>'+detail+'</small></span>'+
    '<span class="af-rates">'+ratePair(rows)+'</span></button>'
  }).join('')||'<small class="af-empty">'+(data?'No matching connections':'Waiting for the first sample…')+'</small>';
 }
 function draw(src){
  saveFocus();
  for(const id of inspectData.keys())if(id.startsWith('map:'))inspectData.delete(id);
  const rows=view.filter(r=>!place||key(r.p)===place);
  const nodes=new Map(),links=new Map(),origins=new Map();
  const server=host?{xy:project(host),p:host}:null;
  $('afGeo').textContent=host?geoLabel(host):geoAttempted?'Location unavailable':'Locating…';
  const note=host?'Approximate public IP location · '+new Date(host.checked*1000).toLocaleString('en-GB')+(geoFailed?' · Last known':''):'Waiting for a public IP location';
  rootButtons().forEach(el=>{el.disabled=!host;el.title=note});

  function put(p,id,exit){
   const k=key(p);
   if(!nodes.has(k))nodes.set(k,{p,id,n:0,exits:[],xy:project(p),rows:[]});
   const b=nodes.get(k);
   if(exit&&!b.exits.includes(id))b.exits.push(id);
   if(!exit)b.n++;
   return b
  }
  function join(a,b,id,kind,r){
   if(!a||!b)return;
   const k=[kind,id,key(a.p),key(b.p)].join('|');
   if(!links.has(k))links.set(k,{a,b,id,kind,down:0,up:0,k,rows:[]});
   const line=links.get(k);
   if(r){line.rows.push(r);line.down+=r.down||0;line.up+=r.up||0}
  }
  const filtered=!!(route||place||selected||proto||needle||scope);
  const visibleRoutes=new Set(rows.filter(r=>r.public).map(r=>r.via));
  for(const t of src.tunnels||[]){
   const p=data?.places?.[t.exit?.ip];
   if(t.status!=='Connected'||!located(p)||recent||scope==='local')continue;
   if(filtered&&!visibleRoutes.has(t.id)&&!(route===t.id&&!selected&&!place&&!scope&&!proto&&!needle))continue;
   const exit=put(p,t.id,true);
   origins.set(t.id,exit);
   join(server,exit,t.id,'tunnel')
  }
  for(const r of rows){
   if(!r.public)continue;
   const start=recent?(located(r.origin)?put(r.origin,r.via,true):null):origins.get(r.via);
   if(start){start.rows.push(r);join(server,start,r.via,'tunnel',r)}
   if(!located(r.p))continue;
   const end=put(r.p,r.via,false);end.rows.push(r);
   if(start)join(start,end,r.via,'peer',r);
   else if(r.via==='direct')join(server,end,'direct','direct',r)
  }
  points=[...nodes.values()].sort((a,b)=>a.n-b.n);
  const signature=JSON.stringify([key(host),selected,route,place,scope,proto,needle,recent,points.map(b=>key(b.p)).sort()]);
  if(framing&&frameKey!==signature){
   frameKey=signature;
   const coords=[server,...points].filter(Boolean).map(b=>b.xy),xs=coords.map(c=>c[0]),ys=coords.map(c=>c[1]);
   if(!coords.length){xs.push(0,1440);ys.push(0,648)}
   const l=Math.min(...xs),r=Math.max(...xs),t=Math.min(...ys),b=Math.max(...ys);
   cx=(l+r)/2;cy=(t+b)/2;
   zoom=Math.max(1,Math.min(20,1010/Math.max(1,r-l),384/Math.max(1,b-t)))
  }
  const w=1440/zoom,h=648/zoom;
  cx=Math.max(w/2,Math.min(1440-w/2,cx));cy=Math.max(h/2,Math.min(648-h/2,cy));
  const earth=$('earth'),width=Math.max(260,earth.clientWidth),scale=w/width,height=h/scale;
  earth.setAttribute('viewBox',[cx-w/2,cy-h/2,w,h].join(' '));
  const screen=b=>[(b.xy[0]-cx+w/2)/scale,(b.xy[1]-cy+h/2)/scale];
  const group=body=>'<g transform="translate('+(cx-w/2)+' '+(cy-h/2)+') scale('+scale+')">'+body+'</g>';
  // Separate closely spaced markers in screen pixels, with leaders to their actual map coordinates.
  const [sx,sy]=server?screen(server):[-50,-50];
  if(server)server.pos=[sx,sy];
  const positions=[[sx,sy,29]],leaders=[];
  for(const b of [...points].sort((a,b)=>b.exits.length-a.exits.length||b.n-a.n)){
   const [x,y]=screen(b);
   b.pos=[x,y];
   if(x<0||x>width||y<0||y>height)continue;
   if(positions.some(([a,c,r])=>Math.hypot(x-a,y-c)<r)){
    let best=Infinity;
    for(let i=0;i<24;i++){
     const theta=i*Math.PI/12,dist=b.exits.length?43:24;
     const nx=x+dist*Math.cos(theta),ny=y+dist*Math.sin(theta);
     if(nx<8||nx>width-8||ny<8||ny>height-8)continue;
     const score=(server&&Math.hypot(x-sx,y-sy)<4?5*(1-Math.sin(theta)):0)+positions.reduce((s,[a,c,r])=>s+Math.max(0,r+9-Math.hypot(nx-a,ny-c)),0)-.04*Math.hypot(nx-sx,ny-sy);
     if(score<best){best=score;b.pos=[nx,ny]}
    }
    leaders.push('<line x1="'+x+'" y1="'+y+'" x2="'+b.pos[0]+'" y2="'+b.pos[1]+'" stroke="#b0c8e4" opacity=".5" stroke-dasharray="2 3"/>')
   }
   positions.push([...b.pos,17])
  }
  const moving=!paused&&!stale&&state.docker&&!fault;
  function arc({a,b,id,kind,down,up,k,rows}){
   const [x,y]=a.pos,[u,v]=b.pos, length=Math.hypot(u-x,v-y),colour=hue(id);
   const bend=Math.min(98,length*.19+5);
   const mx=(x+u)/2,my=Math.max(3,Math.min(y,v)-bend);
   const tiny=length<6;
   const d=tiny?'M'+x+' '+y+' c-42 -25 -8 -53 '+(u-x)+' '+(v-y):'M'+x+' '+y+' Q'+mx+' '+my+' '+u+' '+v;
   const busy=down+up>0;
   function arrow(t,flip,tone){
    const px=(1-t)**2*x+2*(1-t)*t*mx+t*t*u,py=(1-t)**2*y+2*(1-t)*t*my+t*t*v;
    const heading=Math.atan2(2*((1-t)*(my-y)+t*(v-my)),u-x)*180/Math.PI;
    return '<path class="af-arrow" d="M-4 -3.5 L3 0 -4 3.5" transform="translate('+px+' '+py+') rotate('+(heading+(flip?180:0))+')" stroke="'+tone+'"/>'
   }
   const two=down&&up&&length>=64;
   const arrows=length<34?'':(down>0&&(two||down>=up)?arrow(two?.35:.5,true,'#50e3c2'):'')+(up>0&&(two||up>down)?arrow(two?.65:.5,false,'#c8b3ff'):'');
   const name=(a===server?'Server':city(a.p))+' ↔ '+city(b.p);
   const detail=kind==='direct'?'Direct connection':(kind==='tunnel'?'VPN tunnel · ':'Via ')+label(id);
   const tipKey='map:edge:'+k;
   const inspectAttr=register(tipKey,name,detail,rows);
   return '<g data-line="'+kind+'" role="button" tabindex="0" aria-label="'+attr(name+' · '+detail+' · '+describe(tipKey))+'"'+inspectAttr+'><path class="at-hit" d="'+d+'"/><path class="af-edge af-'+kind+'" d="'+d+'" stroke="'+colour+'" opacity="'+(busy?.94:.6)+'"/>'+
    (busy?'<path class="af-run '+(down>=up?'af-receive':'')+(moving?'':' af-still')+'" d="'+d+'" stroke="'+colour+'"/>':'')+arrows+'</g>'
  }
  $('paths').innerHTML=group(leaders.join('')+[...links.values()].map(arc).join(''));
  const pins=points.map(({p,id,pos:[x,y],n,exits,rows},i)=>{
   const title=city(p)+(exits.length?' · VPN exit · '+exits.map(label).join(', '):'')+(n?' · '+n+' connection'+(n===1?'':'s'):'')+
    ' · ↓ '+speed(amount([...new Set(rows)],'down'))+' ↑ '+speed(amount([...new Set(rows)],'up'));
   const radius=Math.min(7,3.8+Math.log2(n+1)*.65);
   const posId='map:point:'+key(p);
   const info=register(posId,city(p),exits.length?'VPN exit · '+exits.map(label).join(', '):'Remote location',rows);
   return '<g role="button" tabindex="0"'+info+' aria-label="'+attr(title+' · '+describe(posId))+'" data-point="'+i+'" transform="translate('+x+' '+y+')" fill="'+hue(id)+'"><circle r="'+(radius+7)+'" opacity=".17"/><circle r="'+radius+'" stroke="#081522" stroke-width="1.5"/>'+
    (exits.length?'<circle r="'+(radius+3)+'" stroke="'+hue(exits[0])+'" stroke-width="2" fill="none"/><circle fill="#fff" r="2.4"/>':'')+'</g>'
  });
  const title='Server · '+geoLabel(host)+' (approximate IP location) · ↓ '+speed(amount(rows,'down'))+' ↑ '+speed(amount(rows,'up'));
  const hostAttr=register('map:server','Server · '+geoLabel(host),'Visible connections on this server',rows);
  const hub='<g data-point="server"'+hostAttr+' role="button" tabindex="0" transform="translate('+sx+' '+sy+')" aria-label="'+attr(title+' · '+describe('map:server'))+'"><circle r="21" fill="#50e3c2" opacity=".16"/><circle r="14" fill="#0a2428" stroke="#50e3c2" stroke-width="2"/><path d="M-7 -6h14v5h-14z M-7 1h14v5h-14z" stroke="#99ffe3" fill="none" stroke-width="1.5" stroke-linejoin="round"/><path d="M-4 -3.5h2 M-4 3.5h2" stroke="#99ffe3" stroke-width="1.7"/></g>';
  $('pins').innerHTML=group(pins.join('')+(server?hub:''));
  const boxes=positions.map(([x,y],i)=>[x-(i?10:15),y-(i?10:15),x+(i?10:15),y+(i?10:15)]);
  const labels=[];
  for(const b of [server,...points.slice().sort((a,b)=>b.exits.length-a.exits.length||b.n-a.n).slice(0,70)]){
   if(!b)continue;
   const [x,y]=b.pos;
   if(x<0||y<0||x>width||y>height)continue;
   const isHost=b===server;
   const text=isHost?'Server':(b.p.city||b.p.country||'')+(b.exits.length&&(width>=570||b.p.city===host?.city)?' · VPN':'');
   if(!text)continue;
   const len=isHost?54:text.length*6.7+8, gap=isHost?19:13;
   const offsets=[[-len-gap,-13],[gap,-13],[-len/2,-gap-23],[-len/2,gap+1],[-len-gap,4],[gap,4],[gap,-gap-16],[-len-gap,-gap-16]];
   if(!isHost)[offsets[0],offsets[1]]=[offsets[1],offsets[0]];
   let pos=offsets.find(([dx,dy])=>{
    const a=x+dx,c=y+dy;
    return a>1&&c>0&&a+len<width-1&&c+21<height&&!boxes.some(([left,top,right,bottom])=>a<right&&a+len>left&&c<bottom&&c+21>top)
   });
   if(!pos&&isHost)pos=offsets[x>width/2?0:1];
   if(!pos)continue;
   const a=x+pos[0],c=y+pos[1];boxes.push([a,c,a+len,c+21]);
   labels.push((isHost?'<rect x="'+a+'" y="'+c+'" width="'+len+'" height="22" rx="6" fill="#063532" stroke="#50e3c2" stroke-width="1"/>':'')+'<text x="'+(a+len/2)+'" y="'+(c+15)+'" text-anchor="middle"'+(isHost?' class="af-label"':'')+'>'+esc(text)+'</text>')
  }
  $('ocean').innerHTML=group(labels.join(''));afterDraw()
 }
 function focusPoint(p){
  place=key(p);framing=true;frameKey='';update();$('plane').scrollIntoView({block:'center',behavior:'smooth'})
 }
 function adjust(z,x=cx,y=cy){
  framing=false;const nz=Math.min(100,Math.max(1,z));
  cx=x+(cx-x)*zoom/nz;cy=y+(cy-y)*zoom/nz;zoom=nz;draw(frozen||state)
 }
 function fit(){framing=true;frameKey='';draw(frozen||state)}
 function bind(){
  const root=$('atlas'),plane=$('plane');bindInspector(root);
  $('freeze').onclick=()=>{paused=!paused;frozen=paused?state:null;update();if(!paused)poll()};
  $('atPeriod').onchange=e=>{recent=!!e.target.value;place='';limit=50;update()};
  $('atSearch').oninput=e=>{needle=e.target.value.toLowerCase().trim();limit=50;update()};
  $('atScope').onchange=e=>{scope=e.target.value;place='';limit=50;update()};
  $('atProto').onchange=e=>{proto=e.target.value;limit=50;update()};
  root.onclick=e=>{
   const el=e.target.closest('button,[data-point]'); if(!el||el.disabled)return;
   const d=el.dataset;
   if(d.map==='server'||d.point==='server'){
    if(!host)return;
    framing=false;[cx,cy]=project(host);zoom=17;dismiss();draw(frozen||state);return
   }
   if(d.flow!=null){
    const row=pathRows[Number(d.flow)];if(!row)return;
    route=row.via==='lan'?'':row.via;place=key(row.p);
    scope=row.via==='lan'?'local':'public';$('atScope').value=scope;limit=50;framing=true;frameKey='';
    update();$('atlas').scrollIntoView({block:'start',behavior:'smooth'});return
   }
   if(d.map==='in'||d.map==='out')return adjust(zoom*(d.map==='in'?1.85:1/1.85));
   if(d.map==='home')return adjust(1);
   if(d.map==='fit')return fit();
   if(d.map==='reset'){reset();recent=false;$('atPeriod').value='';$('atSearch').value=$('atScope').value=$('atProto').value=''}
   if(d.via||d.service!=null||d.point!=null||d.remove){framing=true;frameKey=''}
   if(d.map==='more')limit+=50;else limit=50;
   if(d.via){if(scope==='local'){scope='';$('atScope').value=''}route=route===d.via?'':d.via;place='';selected=''}
   if(d.service!=null){const id=services[d.service].id;selected=selected===id?'':id;route=place=''}
   if(d.remove==='scope'){scope='';$('atScope').value=''}
   if(d.remove==='route')route='';
   if(d.remove==='place')place='';
   if(d.remove==='app')selected='';
   if(d.open!=null){
    const a=state.apps.find(a=>a.id===services[d.open].id);
    return a?details(a):toast('App changed. Resume the live view.')
   }
   if(d.point!=null){
    const b=points[d.point];if(!b)return;dismiss();
    if(b.n)place=place===key(b.p)?'':key(b.p);
    else if(b.exits.length){route=route===b.exits[0]?'':b.exits[0];place=''}
   }
   if(d.locate!=null)return focusPoint(shown[d.locate].p);
   if(d.peer!=null){
    const r=shown[d.peer];
    return show('Connection details',`<p>${esc(r.a.name)}</p>${grid([['App route',label(r.via)],['Protocol',r.proto.toUpperCase()],['Local socket',r.local+' · '+r.port],['Remote socket',r.peer+' · '+r.remotePort],['Peer location',r.where],['TCP round trip',r.latency==null?'—':r.latency+' ms'],['Downloaded',byte(r.rx)],['Uploaded',byte(r.tx)]])}<p>Snapshot at ${new Date((r.seen||data.time)*1000).toLocaleTimeString()}. Route shows the app policy at the time of sampling. A remote peer may be an incoming client or an outgoing destination.</p><div class="actions">${btn('close','Done','','primary')}</div>`)
   }
   if(d.sortby){desc=d.sortby===sorted?!desc:['rate','total','latency'].includes(d.sortby);sorted=d.sortby}
   if(!d.act)update()
  };
  const at=e=>{
   const b=$('earth').getBoundingClientRect();
   return [cx+((e.clientX-b.left)/b.width-.5)*1440/zoom,cy+((e.clientY-b.top)/b.height-.5)*648/zoom]
  };
  plane.ondblclick=e=>{if(!e.target.closest('[data-point],[data-line]'))adjust(zoom*2,...at(e))};
  if(window.ResizeObserver){root._observer=new ResizeObserver(()=>{if(root.isConnected&&state&&!pan)draw(frozen||state)});root._observer.observe(plane)}
  plane.onwheel=e=>{if(e.ctrlKey||e.metaKey||zoom>1){e.preventDefault();adjust(zoom*(e.deltaY<0?1.22:.82),...at(e))}};
  plane.onpointerdown=e=>{
   if(e.button||e.target.closest('[data-point],[data-line]'))return;
   plane.setPointerCapture(e.pointerId);pan={x:e.clientX,y:e.clientY,cx,cy};dismiss()
  };
  plane.onpointermove=e=>{
   const rect=$('earth').getBoundingClientRect();
   if(pan){framing=false;cx=pan.cx-(e.clientX-pan.x)*1440/rect.width/zoom;cy=pan.cy-(e.clientY-pan.y)*648/rect.height/zoom;draw(frozen||state);return}
  };
  plane.onlostpointercapture=plane.onpointercancel=()=>{pan=null};
  plane.onkeydown=e=>{if(['Enter',' '].includes(e.key)&&e.target.hasAttribute('data-inspect')){e.preventDefault();e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}))}};
  root.ondragstart=e=>{dismiss();const b=e.target.closest('[data-service]');if(!b||paused||stale){e.preventDefault();return}drag=services[b.dataset.service].id;e.dataTransfer.setData('text/plain',drag)};
  root.ondragover=e=>{if(!drag)return;e.preventDefault();const row=e.target.closest('[data-drop]');root.querySelectorAll('[data-drop]').forEach(b=>b.classList.toggle('over',b===row&&!!tunnel(b.dataset.drop)))};
  root.ondragend=()=>{drag='';update()};
  root.ondrop=e=>{
   if(!drag)return;
   e.preventDefault();e.stopPropagation();
   const target=e.target.closest('[data-drop]')?.dataset.drop,a=state.apps.find(a=>a.id===drag);drag='';update();
   if(!a||!tunnel(target)||stale||paused)return;
   if(a.slot===target&&a.selected)return toast('Already assigned to this VPN.');
   routing([a.name],target)
  }
 }
 function demoSnapshot(){
  const places={},rows=[];
  const locations=[['Amsterdam','Netherlands',52,5],['Stockholm','Sweden',59,18],['Toronto','Canada',44,-79],['New York','USA',41,-74],['Tokyo','Japan',36,140],['Sydney','Australia',-34,151],['Singapore','Singapore',1,104],['São Paulo','Brazil',-23,-46],['Cape Town','South Africa',-34,18],['Frankfurt','Germany',50,9],['Seattle','USA',48,-122]];
  locations.forEach(([city,country,lat,lon],i)=>{
   const peer='203.0.113.'+(i+1);places[peer]={city,country,lat,lon};
   if(i<2&&state.tunnels[i]?.exit?.ip)places[state.tunnels[i].exit.ip]=places[peer];
   rows.push({app:state.apps[i%5].id,peer,public:true,proto:'tcp',local:'172.17.0.2',port:50830+i,remotePort:443,down:8493+i*401,up:300,tx:12389,rx:2348237,latency:23+i})
  });
  return {rows,places,geo:true,time:clock()}
 }
 return {render,poll,clear}
})();