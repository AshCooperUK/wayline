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
 const reset=()=>{route=selected=place=proto=scope=needle='';limit=50;cx=720;cy=324;zoom=1};
 function clear(){
  history.clear();recent=false;generation++;requesting=false;data=frozen=pan=null;fault=drag='';paused=false;view=[];points=[];services=[];shown=[];reset()
 }
 function render(title){
  if(!$('atlas')){
   main.innerHTML=title('Follow live connections by app, route and location.',`<button id="freeze"></button>`)+`
   <div id="atlas">
    <section class="card at-card">
     <div class="at-map">
      <div class="at-summary"><span class="at-live" id="live"></span><span id="atTotals"></span></div>
      <div id="plane" aria-label="Approximate peer locations. Drag to pan, use zoom controls or double click to zoom.">
       <svg id="earth" viewBox="0 0 1440 648" role="group" aria-label="World connection map">
        <image href="world.svg" width="1440" height="648"/>
        <g id="ocean"></g><g id="paths"></g><g id="pins"></g>
       </svg>
       <div id="atTip" hidden></div>
      </div>
      <div class="at-controls"><button data-map="in" aria-label="Zoom in">+</button><button data-map="out" aria-label="Zoom out">−</button><button data-map="fit" title="Fit locations" aria-label="Fit locations">${ico('Search')}</button><button data-map="home" aria-label="World view" title="World view">${ico('Globe')}</button></div>
      <div class="at-foot"><span id="atHint"></span><a href="https://db-ip.com/" rel="noopener noreferrer" target="_blank">IP Geolocation by DB-IP</a></div>
     </div>
     <aside class="at-side"><div class="between"><h2>Routes</h2><button class="ghost" data-map="reset">Show all</button></div><div id="atRoutes"></div></aside>
    </section>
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
    <p class="at-note">Locations are approximate. Lines link VPN exits to public peers, not individual network hops. Direct peers appear as blue dots. Private peers stay in the list. Only established TCP and connected UDP sockets are sampled. Brief connections can be missed. TCP rates need two samples. Last 5 min keeps up to 5,000 observed sockets in this tab while Network is open. Map data · Natural Earth.</p>
   </div>`;
   bind();poll()
  }
  update()
 }
 async function poll(){
  if(requesting||paused||page!=='Network'||stale||!state?.docker||document.hidden)return;
  requesting=true;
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
   const a=ids.get(r.app),p=r.p||data.places[r.peer];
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
  $('atRoutes').innerHTML=routes.map(id=>{
   const members=apps.filter(a=>routeOf(a)===id),t=tunnel(id),count=all.filter(r=>r.via===id).length;
   const rate=k=>speed(members.reduce((v,a)=>v+(a.stats?.[k]||0),0));
   return `<div style="--r:${hue(id)}" class="at-route ${route===id?'picked':''}" data-drop="${id}">
    <button data-via="${id}" aria-pressed="${route===id}"><span class="at-route-name"><i class="dot"></i><strong>${esc(label(id))}</strong><b>${count}</b></span>
    <small>${esc(t?.exit?.ip||t?.status||(id==='direct'?'Host network route':'No active route'))} · ${members.length} services</small>
    <span class="at-rates">${ico('ArrowDown')}${rate('down')} ${ico('ArrowUp')}${rate('up')}</span></button>
    ${t?`<button class="ghost at-gear" aria-label="Manage ${attr(label(id))}" data-act="manage:${id}">${ico('Settings')}</button>`:''}</div>`
  }).join('');
  const counts=new Map();for(const r of all)counts.set(r.app,(counts.get(r.app)||0)+1);
  $('atApps').innerHTML=services.map((a,i)=>`<button data-service="${i}" draggable="${!!a.id&&!a.recoveryConflict}" style="--r:${hue(routeOf(a))}" aria-pressed="${selected===a.id}" title="${attr(a.name+' · '+label(routeOf(a)))}">${appIcon(a,ico('Box'))}<span>${esc(baseName(a))}</span><b>${counts.get(a.id)||0}</b></button>`).join('')||'<small>No supported running apps</small>';
  $('atChips').innerHTML=[['route',route&&label(route)],['app',selected&&(ids.get(selected)?.name||'App no longer running')],['place',place&&(city(all.find(r=>key(r.p)===place)?.p))]].filter(([,v])=>v).map(([f,v])=>`<button data-remove="${f}">${esc(v)} ${ico('X')}</button>`).join('')+
   (selected&&ids.has(selected)?`<button data-open="${services.indexOf(ids.get(selected))}">App settings ${ico('ChevronRight')}</button>`:'');
  $('atWarning').textContent=[offline?(fault||'Docker offline. Showing the last available sample.'):null,data?.limited?'Sample capped. Some connections are omitted.':null,data?.missing?.length?data.missing.length+' services could not be sampled.':null].filter(Boolean).join(' ');
  draw(src);tableRows(filtered)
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
 function draw(src){
  const buckets=new Map(),links=new Map();
  function put(p,id,exit=false){
   const k=key(p);
   if(!buckets.has(k))buckets.set(k,{p,id,n:0,exits:[],xy:project(p)});
   const b=buckets.get(k);
   if(exit){if(!b.exits.includes(id))b.exits.push(id)}else b.n++;
   if(!exit)b.id=id;
   return b
  }
  const origins={};
  for(const t of src.tunnels||[]){
   const p=data?.places[t.exit?.ip];
   if(t.status==='Connected'&&p&&(!route||route===t.id))origins[t.id]=put(p,t.id,true)
  }
  for(const r of view){
   if(!r.p)continue;
   const end=put(r.p,r.via),start=recent?(r.origin?put(r.origin,r.via,true):null):origins[r.via];
   if(start)links.set(r.via+':'+key(start.p)+':'+key(r.p),{start,end,id:r.via})
  }
  points=Array.from(buckets.values()).sort((a,b)=>a.n-b.n);
  const w=1440/zoom,h=648/zoom;
  cx=Math.max(w/2,Math.min(1440-w/2,cx));cy=Math.max(h/2,Math.min(648-h/2,cy));
  $('earth').setAttribute('viewBox', [cx-w/2,cy-h/2,w,h].join(' '));
  const scale=w/Math.max(300,$('earth').clientWidth);
  $('paths').innerHTML=Array.from(links.values()).map(({start,end,id})=>{
   const [x,y]=start.xy,[u,v]=end.xy;
   const mid=(x+u)/2,by=Math.min(v,y)-Math.min(155,Math.hypot(u-x,v-y)*.23+7/zoom);
   const arc=Math.hypot(x-u,y-v)/scale<5?`M${x},${y} c${-42*scale},${-25*scale} ${-8*scale},${-53*scale} ${u-x},${v-y}`:`M${x},${y} Q${mid},${Math.max(-20,by)} ${u},${v}`;
   return `<path d="${arc}" stroke="${hue(id)}" stroke-width="${1.6*scale}" opacity="${place&&key(end.p)!==place?.12:.82}"/>`
  }).join('');
  $('pins').innerHTML=points.map(({p,id,xy:[x,y],n,exits},i)=>{
   const title=city(p)+(exits.length?' · '+exits.map(label).join(', '):'')+' · '+n+' peers';
   const r=Math.min(7,3.8+Math.log2(n+1)*.65);
   return `<g role="button" tabindex="0" aria-label="${attr(title)}" data-point="${i}" transform="translate(${x} ${y}) scale(${scale})" fill="${hue(id)}" opacity="${place&&key(p)!==place?.29:1}"><circle r="${r+7}" opacity=".15"/><circle r="${r}" stroke="#081522" stroke-width="1.5"/>${exits.length?`<circle r="${r+2}" stroke="${hue(exits[0])}" stroke-width="1.6" fill="none"/><circle fill="#fff" r="2"/>`:''}</g>`
  }).join('');
  const occupied=[];
  $('ocean').innerHTML=points.slice().reverse().sort((a,b)=>b.exits.length-a.exits.length).slice(0,70).map(({p,xy:[x,y]})=>{
   if(Math.abs(cx-x)>w/2||Math.abs(cy-y)>h/2)return '';
   const name=p.city||p.country||'',len=name.length*6+12;
   const X=(x-cx+w/2)/scale,Y=(y-cy+h/2)/scale;
   const left=X+len+15>w/scale, start=left?X-len-12:X+12;
   if(occupied.some(([a,b,v])=>Math.abs(v-Y)<18&&a<start+len&&b>start))return '';
   occupied.push([start,start+len,Y]);
   return `<text transform="translate(${x} ${y}) scale(${scale})" text-anchor="${left?'end':'start'}" x="${left?-13:13}" y="-6">${esc(name)}</text>`
  }).join('')
 }
 function focusPoint(p){
  place=key(p);[cx,cy]=project(p); zoom=Math.max(zoom,5);update();$('plane').scrollIntoView({block:'center',behavior:'smooth'})
 }
 function adjust(z,x=cx,y=cy){
  const nz=Math.min(100,Math.max(1,z));
  cx=x+(cx-x)*zoom/nz;cy=y+(cy-y)*zoom/nz;zoom=nz;draw(frozen||state)
 }
 function fit(){
  if(!points.length)return adjust(1);
  const xs=points.map(b=>b.xy[0]),ys=points.map(b=>b.xy[1]),l=Math.min(...xs),r=Math.max(...xs),t=Math.min(...ys),b=Math.max(...ys);
  cx=(l+r)/2;cy=(t+b)/2;zoom=Math.max(1,Math.min(36,1150/(r-l),490/(b-t)));draw(frozen||state)
 }
 function bind(){
  const root=$('atlas'),plane=$('plane');
  $('freeze').onclick=()=>{paused=!paused;frozen=paused?state:null;update();if(!paused)poll()};
  $('atPeriod').onchange=e=>{recent=!!e.target.value;place='';limit=50;update()};
  $('atSearch').oninput=e=>{needle=e.target.value.toLowerCase().trim();limit=50;update()};
  $('atScope').onchange=e=>{scope=e.target.value;place='';limit=50;update()};
  $('atProto').onchange=e=>{proto=e.target.value;limit=50;update()};
  root.onclick=e=>{
   const el=e.target.closest('button,[data-point]'); if(!el||el.disabled)return;
   const d=el.dataset;
   if(d.map==='in'||d.map==='out')return adjust(zoom*(d.map==='in'?1.85:1/1.85));
   if(d.map==='home')return adjust(1);
   if(d.map==='fit')return fit();
   if(d.map==='reset'){reset();recent=false;$('atPeriod').value='';$('atSearch').value=$('atScope').value=$('atProto').value=''}
   if(d.map==='more')limit+=50;else limit=50;
   if(d.via){route=route===d.via?'':d.via;place='';selected=''}
   if(d.service!=null){const id=services[d.service].id;selected=selected===id?'':id;route=place=''}
   if(d.remove==='route')route='';
   if(d.remove==='place')place='';
   if(d.remove==='app')selected='';
   if(d.open!=null){
    const a=state.apps.find(a=>a.id===services[d.open].id);
    return a?details(a):toast('App changed. Resume the live view.')
   }
   if(d.point!=null){
    const b=points[d.point];$('atTip').hidden=true;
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
  plane.ondblclick=e=>adjust(zoom*2,...at(e));
  plane.onwheel=e=>{if(e.ctrlKey||e.metaKey||zoom>1){e.preventDefault();adjust(zoom*(e.deltaY<0?1.22:.82),...at(e))}};
  plane.onpointerdown=e=>{
   if(e.button||e.target.closest('[data-point]'))return;
   plane.setPointerCapture(e.pointerId);pan={x:e.clientX,y:e.clientY,cx,cy};$('atTip').hidden=true
  };
  plane.onpointermove=e=>{
   const rect=$('earth').getBoundingClientRect();
   if(pan){cx=pan.cx-(e.clientX-pan.x)*1440/rect.width/zoom;cy=pan.cy-(e.clientY-pan.y)*648/rect.height/zoom;draw(frozen||state);return}
   const b=e.target.closest('[data-point]'),tip=$('atTip');
   tip.hidden=!b;
   if(b){tip.textContent=b.getAttribute('aria-label');tip.style.left=Math.max(5,Math.min(rect.width-206,e.clientX-rect.left+14))+'px';tip.style.top=Math.max(5,e.clientY-plane.getBoundingClientRect().top-54)+'px'}
  };
  plane.onpointerleave=()=>{$('atTip').hidden=true};
  plane.onlostpointercapture=plane.onpointercancel=()=>{pan=null};
  plane.onkeydown=e=>{if(['Enter',' '].includes(e.key)&&e.target.dataset.point!=null){e.preventDefault();e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}))}};
  root.ondragstart=e=>{const b=e.target.closest('[data-service]');if(!b||paused||stale){e.preventDefault();return}drag=services[b.dataset.service].id;e.dataTransfer.setData('text/plain',drag)};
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
