const sessionToken=fetch('/api/session').then(response=>response.json()).then(data=>data.token);
let lanAuthorized=false, unlockPending=null;
const keyInput=document.getElementById('combat-admin-key');
const keyNote=document.getElementById('combat-key-note');
function showLanAuthorization(authorized,message){
  lanAuthorized=authorized;
  document.getElementById('combat-key-entry').hidden=authorized;
  document.getElementById('combat-key-unlocked').hidden=!authorized;
  keyNote.textContent=message||(authorized?'Access is remembered for 7 days from unlock.':'Enter the key to remember access for 7 days.');
  if(authorized)keyInput.value='';
}
async function postDashboard(path,data){
  return fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Dashboard-Token':await sessionToken},body:JSON.stringify(data)});
}
async function unlockAccess(){
  if(unlockPending)return unlockPending;
  if(!keyInput.value)throw Error('Enter the Guild Tax management key to unlock LAN administration.');
  unlockPending=(async()=>{
    const response=await postDashboard('/api/combat-dashboard/unlock',{key:keyInput.value});
    const result=await response.json();
    if(!response.ok)throw Error(result.error);
    showLanAuthorization(true);
  })();
  try{await unlockPending;}finally{unlockPending=null;}
}
async function writeDashboard(path,data){
  if((await dashboardStatus).requires_key&&!lanAuthorized)await unlockAccess();
  const response=await postDashboard(path,data);
  if(response.status===403&&(await dashboardStatus).requires_key){
    const current=await fetch('/api/combat-dashboard/status',{cache:'no-store'}).then(r=>r.json()).catch(()=>null);
    if(current&&!current.authorized)showLanAuthorization(false,'Access expired or was revoked. Enter the management key again.');
  }
  return response;
}
const dashboardStatus=fetch('/api/combat-dashboard/status')
  .then(response=>response.json())
  .catch(()=>({enabled:false,error:'Combat Dashboard status is unavailable.'}));
document.getElementById('combat-unlock').onclick=async()=>{
  try{await unlockAccess();}catch(error){keyNote.textContent=error.message;}
};
keyInput.onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();document.getElementById('combat-unlock').click();}};
document.getElementById('combat-lock').onclick=async()=>{
  try{
    const response=await postDashboard('/api/combat-dashboard/lock',{});
    const result=await response.json();
    if(!response.ok)throw Error(result.error);
    keyInput.value='';showLanAuthorization(false,'Access revoked. Enter the key to unlock again.');
    if(active)status('LAN access revoked. Unlock to manage the recording.');
  }catch(error){keyNote.textContent=error.message;}
};
dashboardStatus.then(data=>{
  document.getElementById('combat-key-label').hidden=!data.requires_key||!data.enabled;
  if(data.requires_key)showLanAuthorization(Boolean(data.authorized));
  if(!data.enabled){
    document.getElementById('setup-status').textContent=data.error||'Combat Dashboard capture is disabled.';
    document.getElementById('setup-note').hidden=false;
    document.getElementById('status').hidden=true;
  }
});

const byId=id=>document.getElementById(id);
const character=byId('character'), scope=byId('scope'), start=byId('start'), stop=byId('stop');
let active=null, timer=null, tick=0, busy=false, reading=false, displayPaused=false;
let totals, lastSequence=0, pendingGap=false, baselineBoot, recorded=[], truncated=false, droppedBaseline=0;
const sampleRows=new Map();
const meterTotals={damage:new Map(),heal:new Map(),taken:new Map()};
let lastCombatMs=0;
const classColors={1:'#c79c6e',2:'#f58cba',3:'#abd473',4:'#fff569',5:'#ffffff',6:'#c41f3b',7:'#0070de',8:'#69ccf0',9:'#9482c9',11:'#ff7d0a'};
let classes={};
const threats=new Map();
let replay=null, replayTarget=null, replayEvents=[], replayEncounters=[];
const abilities={damage:new Map(),heal:new Map(),taken:new Map()};
let drill=null;
const drillRows=new WeakMap();
let spellIcons={};
fetch('/api/combat-dashboard/spell-icons').then(r=>r.ok?r.json():{}).then(icons=>{spellIcons=icons;renderAbilities();renderParty();}).catch(()=>{});
function recordAbility(metric,unit,spell,amount,store=abilities){
  const key=String(unit??'0');
  if(key==='0')return;
  unit=key;
  const records=store[metric];
  if(!records.has(unit))records.set(unit,new Map());
  const spells=records.get(unit);
  spells.set(spell,(spells.get(spell)||0)+amount);
}
function renderAbilities(){
  if(!drill)return;
  const {actor,metric}=drill;
  const rows=[...((replay?.abilities||abilities)[metric].get(String(actor.unit??'0'))||[])].sort((a,b)=>b[1]-a[1]);
  const total=rows.reduce((sum,row)=>sum+row[1],0);
  byId('ability-title').textContent=actor.name+' · '+metrics[metric];
  byId('ability-note').textContent=rows.length?
    'Share of attributed combat-log '+(metric==='heal'?'healing':'damage')+' · '+total.toLocaleString()+' recorded':
    replay&&!replay.hasAbilityData ? 'This saved capture contains no ability events.' :
    replay ? 'No ability events for this character up to this replay point.' :
    'No ability events captured for this row.';
  const list=byId('ability-list');list.replaceChildren();
  for(const [id,amount] of rows.slice(0,8)){
    const item=document.createElement('li');
    const name=document.createElement('span');name.className='ability-label';
    const icon=spellIcons[id];
    if(icon){
      const image=document.createElement('img');image.alt='';image.src='/icons/'+icon+'.jpg';
      image.onerror=()=>image.remove();name.append(image);
    }
    name.append(id?spellName(id):'Melee');
    const value=document.createElement('strong');value.textContent=amount.toLocaleString()+' ('+(100*amount/total).toFixed(1)+'%)';
    item.append(name,value);list.append(item);
  }
  if(rows.length>8){
    const item=document.createElement('li');item.textContent=(rows.length-8)+' more abilities';list.append(item);
  }
}
function openAbilities(button){
  const next=drillRows.get(button);
  if(!next)return;
  const tip=byId('ability-hover');
  if(!drill||drill.actor!==next.actor||drill.metric!==next.metric){
    drill=next;renderAbilities();tip.hidden=false;
  }
  const rect=button.getBoundingClientRect();
  tip.style.left=Math.max(8,Math.min(rect.left,innerWidth-tip.offsetWidth-8))+'px';
  tip.style.top=Math.max(8,rect.top>=tip.offsetHeight+8?rect.top-tip.offsetHeight-5:Math.min(rect.bottom+5,innerHeight-tip.offsetHeight-8))+'px';
}
function closeAbilities(){
  drill=null;byId('ability-hover').hidden=true;
}
const meterArea=byId('meter-panels');
meterArea.addEventListener('pointermove',event=>{
  if(event.pointerType==='touch')return;
  const button=event.target.closest('.meter-drill');
  if(button)openAbilities(button);else closeAbilities();
});
meterArea.addEventListener('pointerleave',closeAbilities);
meterArea.addEventListener('focusin',event=>{if(drillRows.has(event.target))openAbilities(event.target);});
meterArea.addEventListener('focusout',closeAbilities);
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeAbilities();});
document.addEventListener('scroll',closeAbilities,{capture:true,passive:true});
function addToMeter(metric,guid,name,amount,unit,store=meterTotals){
  if(!guid||!amount)return;
  const key=guid+':'+(name||'');
  const rows=store[metric];
  if(!rows.has(key))rows.set(key,{guid,name:name||'Character '+guid,total:0,unit});
  const row=rows.get(key);
  if((!row.unit||row.unit==='0')&&unit&&unit!=='0')row.unit=unit;
  row.total+=amount;
}
function renderRows(list,rows,empty,metric){
  rows.sort((a,b)=>b.total-a.total||a.name.localeCompare(b.name));
  list.replaceChildren();
  if(!rows.length){
    const item=document.createElement('li');item.className='muted';item.textContent=empty;
    list.append(item);return;
  }
  rows.forEach((actor,index)=>{
    const item=document.createElement('li');
    const row=document.createElement('div');row.className='meter-row';
    row.style.setProperty('--bar',classColors[classes[actor.guid]]||'#9b9f8e');
    row.style.setProperty('--width',(rows[0].total?100*actor.total/rows[0].total:0)+'%');
    const fill=document.createElement('span');fill.className='meter-fill';fill.setAttribute('aria-hidden','true');
    const rank=document.createElement('span');rank.className='rank';rank.textContent=index+1;
    const name=document.createElement('span');name.className='actor';name.textContent=actor.name+(actor.victim?' · Targeted':'');
    const value=document.createElement('span');value.className='value';value.textContent=actor.total.toLocaleString();
    row.append(fill,rank,name,value);
    if(metric){
      const button=document.createElement('button');button.type='button';button.className='meter-drill';
      button.setAttribute('aria-label','Show '+actor.name+' ability breakdown');
      button.setAttribute('aria-describedby','ability-hover');
      drillRows.set(button,{actor,metric});
      button.onclick=()=>openAbilities(button);
      button.append(row);item.append(button);
    }else item.append(row);
    list.append(item);
  });
}
const metrics={damage:'Damage done',taken:'Damage taken',heal:'Effective healing',threat:'Threat'};
const meterLayoutKey='combat-monitor-panel-layout-v1';
let panelLayout=['damage','threat','taken','heal'];
try{
  const stored=JSON.parse(localStorage.getItem(meterLayoutKey)||'null');
  if(Array.isArray(stored)&&stored.length<=8&&stored.every(key=>Object.hasOwn(metrics,key)))panelLayout=stored;
}catch{}
const panelNodes=[];
function renderMeter(){
  panelNodes.forEach(({metric,body})=>{
    if(metric==='threat'){renderThreat(body);return;}
    renderRows(body,[...(replay?.meters||meterTotals)[metric].values()],'No recorded activity.',metric);
  });
}
function renderThreat(panel){
  const displayed=replay?.threats||threats;
  if(!displayed.size){panel.textContent='No threat samples yet.';return;}
  panel.replaceChildren();
  for(const [key,actors] of displayed){
    const group=document.createElement('div');group.className='threat-target';
    const heading=document.createElement('h3');
    const target=actors.values().next().value.target;
    if(replay){
      const filter=document.createElement('button');filter.type='button';filter.className='threat-filter';
      filter.textContent=target.name;filter.dataset.targetKey=key;
      filter.setAttribute('aria-pressed',String(replayTarget?.key===key));
      filter.onclick=()=>{
        replayTarget=replayTarget?.key===key?null:target;
        byId('replay-position').oninput();
        [...panel.querySelectorAll('.threat-filter')].find(button=>button.dataset.targetKey===key)?.focus();
      };
      heading.append(filter);
    }else heading.textContent=target.name;
    const list=document.createElement('ol');list.className='meter';
    const latest=Math.max(...[...actors.values()].map(actor=>actor.time));
    renderRows(list,[...actors.values()].filter(actor=>latest-actor.time<2500),'No comparable samples.');
    group.append(heading,list);panel.append(group);
  }
}
const addMeter=document.createElement('button');
addMeter.type='button';addMeter.id='add-meter';addMeter.className='meter-add-slot';addMeter.textContent='+ Add meter';
function buildPanels(){
  const container=byId('meter-panels');container.replaceChildren();panelNodes.length=0;
  addMeter.disabled=panelLayout.length>=8;
  panelLayout.forEach((metric,index)=>{
    const card=document.createElement('article');
    const header=document.createElement('div');header.className='panel-header';
    const select=document.createElement('select');select.setAttribute('aria-label','Meter '+(index+1)+' metric');
    for(const [value,label] of Object.entries(metrics))select.add(new Option(label,value));
    select.value=metric;
    const remove=document.createElement('button');remove.type='button';remove.textContent='×';
    remove.setAttribute('aria-label','Remove '+metrics[metric]+' meter');
    const body=document.createElement(metric==='threat'?'div':'ol');
    if(metric!=='threat')body.className='meter';
    const note=document.createElement('small');note.textContent='Last sampled';note.hidden=metric!=='threat';
    select.onchange=()=>{panelLayout[index]=select.value;updatePanels();byId('meter-panels').querySelectorAll('select')[index]?.focus();};
    remove.onclick=()=>{panelLayout.splice(index,1);updatePanels();byId('add-meter').focus();};
    header.append(select,remove);card.append(header,note,body);container.append(card);
    panelNodes.push({metric,body});
  });
  container.append(addMeter);
  renderMeter();
}
function updatePanels(){
  try{localStorage.setItem(meterLayoutKey,JSON.stringify(panelLayout));}catch{}
  buildPanels();
}
addMeter.onclick=()=>{if(panelLayout.length<8){panelLayout.push('heal');updatePanels();byId('meter-panels').querySelector('article:last-child select')?.focus();}};
const observedParty=new Map();
const castWindows=new Map();
const liveHealth=new Map();
let spellNames={};
const spellName=id=>spellNames[id]||'Spell #'+id;
fetch('/api/combat-dashboard/spells').then(response=>response.ok?response.json():{}).then(names=>{spellNames=names;renderParty();}).catch(()=>{});
function updateCast(event, windows=castWindows){
  const guid=event.source_owner_guid;
  const finish=event.utc_ms+event.amount;
  const previous=windows.get(guid);
  const continuing=previous&&previous.spell===event.spell_id&&Math.abs(previous.finish-finish)<400;
  windows.set(guid,{spell:event.spell_id,finish,duration:continuing?Math.max(previous.duration,event.amount):event.amount});
}
const classInitials={1:'W',2:'P',3:'H',4:'R',5:'Pr',6:'DK',7:'Sh',8:'M',9:'Wl',11:'D'};
function observeParty(guid,name){
  if(guid&&name&&!observedParty.has(guid))observedParty.set(guid,name);
}
function renderParty(){
  const list=byId('party-roster');list.replaceChildren();
  const roster=replay?.party||observedParty;
  for(const [guid,name] of roster){
    const row=document.createElement('li');row.style.setProperty('--class',classColors[classes[guid]]||'#9b9f8e');
    const badge=document.createElement('span');badge.className='roster-badge';badge.setAttribute('aria-hidden','true');badge.textContent=classInitials[classes[guid]]||name.slice(0,1);
    const info=document.createElement('div');
    const label=document.createElement('strong');label.className='roster-name';label.textContent=name;
    const cast=document.createElement('small');cast.className='roster-cast';
    const window=(replay?.casts||castWindows).get(guid);
    const remaining=window?Math.max(0,window.finish-(replay?.at??Date.now())):0;
    if((active||replay)&&remaining){
      cast.classList.add('cast-track');
      if(replay)cast.dataset.replay='';
      const fill=document.createElement('span');fill.className='cast-fill';fill.setAttribute('aria-hidden','true');
      fill.style.setProperty('--remaining',remaining+'ms');
      fill.style.setProperty('--fraction',Math.max(0,1-remaining/window.duration));
      cast.append(fill,spellName(window.spell)+' · '+(remaining/1000).toFixed(1)+'s');
    }else cast.textContent=active||replay?'No cast sampled':'Capture stopped';
    const health=document.createElement('div');health.className='roster-health';
    const amount=(replay?.health||liveHealth).get(guid);
    health.append(label);
    if(amount!==undefined){
      const percent=Math.max(0,Math.min(100,amount/100));
      health.setAttribute('role','meter');health.setAttribute('aria-label',name+' health');
      health.setAttribute('aria-valuemin','0');health.setAttribute('aria-valuemax','100');health.setAttribute('aria-valuenow',percent);
      const fill=document.createElement('span');fill.className='roster-health-fill';fill.style.width=percent+'%';
      fill.setAttribute('aria-hidden','true');
      const text=document.createElement('span');text.className='roster-health-percent';
      text.textContent=Math.round(percent)+'%';text.setAttribute('aria-hidden','true');
      health.append(fill,text);
    }
    info.append(health);
    const icon=(active||replay)&&remaining?spellIcons[window.spell]:null;
    if(icon){
      const line=document.createElement('span');line.className='cast-line';
      const image=document.createElement('img');image.className='cast-icon';image.alt='';
      image.src='/icons/'+icon+'.jpg';image.onerror=()=>image.remove();
      line.append(image,cast);info.append(line);
    }else info.append(cast);
    row.append(badge,info);list.append(row);
  }
  if(!roster.size){const row=document.createElement('li');row.className='roster-empty';row.textContent=replay?'No party activity recorded yet.':'Start monitoring to see activity.';list.append(row);}
}
buildPanels();renderParty();
async function refreshClasses(){
  try{
    const response=await fetch('/api/combat-dashboard/classes',{cache:'no-store'});
    if(!response.ok)return;
    const next=await response.json();
    if(JSON.stringify(classes)===JSON.stringify(next))return;
    classes=next;renderMeter();renderParty();
    document.querySelectorAll('[data-combat-class-guid]').forEach(node=>{
      node.style.color=classColors[classes[node.dataset.combatClassGuid]]||'';
    });
  }catch{}
}
refreshClasses();
setInterval(refreshClasses,5000);

const workspace=byId('combat-layout');
const widgets=new Map([...workspace.children].map(panel=>[panel.dataset.panel,panel]));
const defaultOrder=[...widgets.keys()];
const layoutKey='combat-monitor-workspace-v1';
const defaultWorkspace=()=>({order:[...defaultOrder],mode:'row',widths:{party:210},top:null,bottom:null,side:null});
let workspaceState=defaultWorkspace();
try{
  const stored=JSON.parse(localStorage.getItem(layoutKey)||'null');
  if(stored&&Array.isArray(stored.order)&&stored.order.length===defaultOrder.length&&
      new Set(stored.order).size===defaultOrder.length&&stored.order.every(key=>widgets.has(key))){
    const widths={party:210};
    if(Number.isFinite(stored.width))widths.party=Math.max(150,stored.width);
    for(const key of defaultOrder){
      const width=stored.widths?.[key];
      if(Number.isFinite(width))widths[key]=Math.max(150,width);
    }
    workspaceState={order:stored.order,mode:stored.mode==='stack'?'stack':'row',widths,top:stored.order.includes(stored.top)?stored.top:null,
      bottom:stored.order.includes(stored.bottom)&&stored.bottom!==stored.top?stored.bottom:null,
      side:widgets.has(stored.side?.key)&&!['top','bottom'].some(edge=>stored[edge]===stored.side.key)&&
        ['left','right'].includes(stored.side.edge)?stored.side:null};
  }
}catch{}
function storeWorkspace(){try{localStorage.setItem(layoutKey,JSON.stringify(workspaceState));}catch{}}
const minimumWidth=150;
const maximumWidth=()=>Math.max(1,Math.floor(workspace.clientWidth));
function showWidths(){
  const side=workspaceState.side;
  if(side){
    const width=workspaceState.widths[side.key]??(side.key==='meters'?360:240);
    workspace.style.setProperty('--dock-width','min('+width+'px, 65%)');
  }
  for(const [key,panel] of widgets){
    const width=workspaceState.widths[key];
    panel.classList.toggle('sized',Number.isFinite(width));
    if(Number.isFinite(width))panel.style.setProperty('--widget-width',width+'px');
    const handle=panel.querySelector('.widget-resize');
    const max=maximumWidth();
    handle.setAttribute('aria-valuemin',Math.min(minimumWidth,max));
    handle.setAttribute('aria-valuemax',max);
    handle.setAttribute('aria-valuenow',Math.min(max,Math.round(panel.getBoundingClientRect().width)));
  }
}
function addResizeHandle(panel,key,title){
  const handle=document.createElement('div');
  handle.className='widget-resize';handle.tabIndex=0;
  handle.setAttribute('role','separator');
  handle.setAttribute('aria-orientation','vertical');
  handle.setAttribute('aria-label','Resize '+title);
  panel.append(handle);
  const changeWidth=value=>{
    workspaceState.widths[key]=Math.round(Math.min(maximumWidth(),Math.max(minimumWidth,value)));
    showWidths();
  };
  let drag=null;
  handle.onpointerdown=event=>{
    if(event.button!==0)return;
    drag={x:event.clientX,width:panel.getBoundingClientRect().width};
    handle.setPointerCapture(event.pointerId);event.preventDefault();
  };
  handle.onpointermove=event=>{if(drag)changeWidth(drag.width+(event.clientX-drag.x)*(workspace.classList.contains("right-dock")&&panel.classList.contains("side-docked")&&innerWidth>620?-1:1));};
  handle.onlostpointercapture=()=>{if(drag){drag=null;storeWorkspace();}};
  handle.onkeydown=event=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    event.preventDefault();
    changeWidth(event.key==='Home'?minimumWidth:event.key==='End'?maximumWidth():
      panel.getBoundingClientRect().width+(event.key==='ArrowLeft'?-10:10));
    storeWorkspace();
  };
}
function showWorkspace(){
  const {top,bottom,side,mode,order}=workspaceState;
  const middle=order.filter(key=>key!==top&&key!==bottom);
  const docked=mode==='row'&&side&&middle.length>1;
  workspace.classList.toggle('stacked',mode==='stack');
  workspace.classList.toggle('docked',Boolean(docked));
  workspace.classList.toggle('right-dock',Boolean(docked&&side.edge==='right'));
  byId('layout-mode').value=mode;
  const visualOrder=[top,...middle,bottom].filter(Boolean);
  const firstMiddle=top?2:1;
  let next=firstMiddle;
  visualOrder.forEach(key=>{
    const panel=widgets.get(key);
    const full=key===top||key===bottom;
    const flank=docked&&key===side.key;
    panel.classList.toggle('full-row',full);
    panel.classList.toggle('side-docked',Boolean(flank));
    if(docked){
      panel.style.setProperty('--dock-column',full?'1/-1':String(side.edge==='left'?(flank?1:2):(flank?2:1)));
      const row=key===top?'1':key===bottom?String(firstMiddle+middle.length-1):
        flank?firstMiddle+' / span '+(middle.length-1):String(next++);
      panel.style.setProperty('--dock-row',row);
    }
    workspace.append(panel);
  });
  showWidths();
}
function undock(key){
  for(const edge of ['top','bottom'])if(workspaceState[edge]===key)workspaceState[edge]=null;
  if(workspaceState.side?.key===key)workspaceState.side=null;
}
function moveWidget(key,index){
  const visual=[...workspace.children].map(panel=>panel.dataset.panel);
  if(index<0||index>=visual.length)return;
  undock(key);
  visual.splice(visual.indexOf(key),1);visual.splice(index,0,key);
  workspaceState.order=visual;
  showWorkspace();storeWorkspace();
}
function dockWidget(key,edge){
  undock(key);
  if(edge==='top'||edge==='bottom')workspaceState[edge]=key;
  else if(edge==='centre'){
    workspaceState.side=null;
    workspaceState.mode='row';
    const order=workspaceState.order.filter(value=>value!==key);
    const middle=order.filter(value=>value!==workspaceState.top&&value!==workspaceState.bottom);
    const before=middle[Math.ceil(middle.length/2)]??workspaceState.bottom;
    order.splice(before?order.indexOf(before):order.length,0,key);
    workspaceState.order=order;
  }else{
    workspaceState.side={key,edge};workspaceState.mode='row';
    workspaceState.order=workspaceState.order.filter(value=>value!==key);
    if(edge==='left')workspaceState.order.unshift(key);else workspaceState.order.push(key);
  }
  showWorkspace();storeWorkspace();
}
let dragging=null;
const dropGrid=byId('panel-drop-grid');
function finishDrag(){
  if(dragging)widgets.get(dragging).classList.remove('widget-dragging');
  dragging=null;dropGrid.hidden=true;
  dropGrid.querySelectorAll('.over').forEach(zone=>zone.classList.remove('over'));
}
for(const zone of dropGrid.children){
  zone.ondragover=event=>{
    if(!dragging)return;
    event.preventDefault();event.dataTransfer.dropEffect='move';zone.classList.add('over');
  };
  zone.ondragleave=()=>zone.classList.remove('over');
  zone.ondrop=event=>{
    if(!dragging)return;
    event.preventDefault();
    const key=dragging;finishDrag();dockWidget(key,zone.dataset.dock);
  };
}
for(const [key,panel] of widgets){
  const head=panel.querySelector('.widget-header');
  addResizeHandle(panel,key,head.querySelector('h2').textContent);
  const actions=document.createElement('div');actions.className='widget-move';
  for(const [direction,text] of [[-1,'Earlier'],[1,'Later']]){
    const button=document.createElement('button');button.type='button';button.textContent=direction<0?'←':'→';
    button.setAttribute('aria-label',text+' in layout: '+head.querySelector('h2').textContent);
    button.onclick=()=>{moveWidget(key,[...workspace.children].indexOf(panel)+direction);button.focus();};
    actions.append(button);
  }
  head.append(actions);
  head.ondragstart=event=>{
    if(event.target.closest('button')){event.preventDefault();return;}
    dragging=key;event.dataTransfer.setData('text/plain',key);event.dataTransfer.effectAllowed='move';
    panel.classList.add('widget-dragging');dropGrid.hidden=false;
  };
  head.ondragend=finishDrag;
  panel.ondragover=event=>{if(dragging&&dragging!==key){event.preventDefault();event.dataTransfer.dropEffect='move';}};
  panel.ondrop=event=>{
    if(!dragging||dragging===key)return;
    event.preventDefault();const source=dragging;finishDrag();
    moveWidget(source,[...workspace.children].indexOf(panel));
  };
}
byId('layout-mode').onchange=event=>{workspaceState.mode=event.target.value;showWorkspace();storeWorkspace();};
byId('reset-layout').onclick=()=>{workspaceState=defaultWorkspace();showWorkspace();storeWorkspace();};
addEventListener('resize',showWidths);
showWorkspace();
const historyKey='combat-monitor-a2-previews-v1';
let saved=[], archived=[], recordings=[], archiveSelected=null, archiveToken=0;
try{saved=JSON.parse(localStorage.getItem(historyKey)||'[]');}catch{}
function matchingRecording(entry){
  return recordings.filter(row=>row.label===entry.label&&Math.abs(row.time-entry.time)<=2000)
    .sort((a,b)=>Math.abs(a.time-entry.time)-Math.abs(b.time-entry.time))[0];
}
function isArchivedCopy(entry){
  return archived.some(row=>row.time===entry.time&&row.label===entry.label)||
    Boolean(matchingRecording(entry)?.permanent);
}
const captureSelection=new Set();
function syncCapturePicker(){
  const choices=[...byId('capture-options').querySelectorAll('input')];
  const selected=choices.filter(choice=>captureSelection.has(choice.value));
  choices.forEach(choice=>{choice.checked=captureSelection.has(choice.value);});
  byId('capture-picker-label').textContent=selected.length===1?selected[0].dataset.label:
    selected.length?selected.length+' captures selected':'Choose a capture to view details or multiple to merge';
  byId('merge-captures').hidden=selected.length<2;
  const hasBrowser=selected.some(choice=>choice.value.startsWith('browser:'));
  byId('merge-save').disabled=hasBrowser;
  return hasBrowser;
}
function renderCapturePicker(){
  const menu=byId('capture-options');
  menu.replaceChildren();
  for(const option of byId('saved-capture').options){
    if(!option.value)continue;
    const label=document.createElement('div');label.className='capture-choice';
    const box=document.createElement('input');box.type='checkbox';
    box.value=option.value;box.dataset.label=option.textContent;
    box.setAttribute('aria-label','Select for merge: '+option.textContent);
    const text=document.createElement('button');text.type='button';text.className='capture-open';text.textContent=option.textContent;
    text.onclick=()=>{
      byId('saved-capture').value=option.value;
      byId('saved-capture').onchange();
      byId('capture-picker').open=false;
      byId('capture-picker-label').focus();
    };
    box.onchange=()=>{
      if(box.checked)captureSelection.add(box.value);else captureSelection.delete(box.value);
      const multiple=captureSelection.size>1;
      byId('saved-capture').value=captureSelection.size===1?[...captureSelection][0]:'';
      byId('saved-capture').onchange(multiple);
      byId('archive-status').textContent=multiple&&[...captureSelection].some(value=>value.startsWith('browser:'))?
        'Save browser-only captures permanently before merging.':'';
    };
    label.append(box,text);menu.append(label);
  }
  if(!menu.children.length){const empty=document.createElement('small');empty.textContent='No captures yet.';menu.append(empty);}
  syncCapturePicker();
}
function renderHistory(){
  const select=byId('saved-capture');
  select.replaceChildren(new Option('Choose a capture',''));
  const label=entry=>{
    const date=new Date(entry.time).toLocaleString();
    return entry.label+(entry.label.endsWith(' / '+date)?'':' / '+date)+(entry.partial?' / Partial':'')+(entry.stop_reason?' / '+entry.stop_reason:'');
  };
  saved.forEach((entry,index)=>{if(!isArchivedCopy(entry)&&!matchingRecording(entry))select.add(new Option(label(entry),'browser:'+index));});
  recordings.forEach(entry=>{
    const alreadyArchived=!entry.permanent&&archived.some(row=>matchingRecording(row)?.id===entry.id);
    if(!alreadyArchived)select.add(new Option(label(entry)+(entry.permanent?' / Archived':' / Recorded on Hub'),'recording:'+entry.id));
  });
  archived.forEach(entry=>select.add(new Option(label(entry)+' / Archived','archive:'+entry.id)));
  captureSelection.clear();
  renderCapturePicker();
  byId('exit-replay').onclick();
}
function selectedCapture(){
  const value=byId('saved-capture').value;
  if(value.startsWith('browser:'))return saved[Number(value.slice(8))];
  if(archiveSelected?.value===value)return archiveSelected.entry;
  return null;
}
async function loadArchive(){
  const [result,streamed]=await Promise.all(['/api/combat-dashboard/captures','/api/combat-dashboard/recordings'].map(path=>fetch(path,{cache:'no-store'})));
  if(!result.ok||!streamed.ok)throw Error('Capture archive unavailable.');
  archived=(await result.json()).captures;
  recordings=(await streamed.json()).recordings;
}
byId('download-capture').onclick=()=>{
  const entry=selectedCapture();
  if(!entry)return;
  const label=entry.label.replace(/[^a-zA-Z0-9_-]+/g,'-').replace(/^-+|-+$/g,'').slice(0,80)||'combat-capture';
  const date=new Date(entry.time).toISOString().slice(0,10);
  const url=URL.createObjectURL(new Blob([JSON.stringify(entry)],{type:'application/json'}));
  const link=document.createElement('a');
  link.href=url;
  link.download=label+'-'+date+'.json';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
};
byId('save-capture').onclick=async()=>{
  const entry=selectedCapture();
  const value=byId('saved-capture').value;
  const browser=value.startsWith('browser:');
  const fromRecording=value.startsWith('recording:');
  if(!entry||(!fromRecording&&!browser))return;
  const matching=browser?matchingRecording(entry):null;
  const recordingId=fromRecording?value.slice(10):matching?.id;
  const button=byId('save-capture');button.disabled=true;
  try{
    const response=await writeDashboard(recordingId?'/api/combat-dashboard/recordings':'/api/combat-dashboard/captures',recordingId?{id:recordingId}:entry);
    const data=await response.json();
    if(!response.ok)throw Error(data.error);
    const updated=saved.filter(row=>!(browser&&row===entry)&&!(recordingId&&matchingRecording(row)?.id===recordingId));
    if(updated.length!==saved.length){
      try{localStorage.setItem(historyKey,JSON.stringify(updated));saved=updated;}catch{}
    }
    await loadArchive();renderHistory();
    byId('saved-capture').value=(recordingId?'recording:':'archive:')+data.id;
    await byId('saved-capture').onchange();
    byId('archive-status').textContent='Saved to the capture archive.';
  }catch(error){byId('archive-status').textContent=error.message;button.disabled=false;}
};
async function manageCapture(action){
  const select=byId('saved-capture');
  const value=select.value,entry=selectedCapture();
  if(!entry)return;
  let label;
  if(action==='rename'){
    label=prompt('Rename capture',entry.label)?.trim();
    if(!label||label===entry.label)return;
    if(label.length>160){byId('archive-status').textContent='Enter a name of up to 160 characters.';return;}
  }else if(!confirm('Delete "'+entry.label+'"?'))return;
  try{
    if(value.startsWith('browser:')){
      const index=Number(value.slice(8));
      const updated=[...saved];
      if(action==='rename')updated[index]={...entry,label};else updated.splice(index,1);
      localStorage.setItem(historyKey,JSON.stringify(updated));
      saved=updated;
    }else{
      const response=await writeDashboard('/api/combat-dashboard/capture-management',{id:value.split(':')[1],action,label});
      if(!response.ok)throw Error((await response.json()).error);
      await loadArchive();
    }
    renderHistory();
    if(action==='rename'){select.value=value;await select.onchange();}
    byId('archive-status').textContent=action==='rename'?'Capture renamed.':'Capture deleted.';
  }catch(error){byId('archive-status').textContent=error.message;}
}
byId('merge-save').onclick=async()=>{
  const ids=[...captureSelection].filter(value=>!value.startsWith('browser:')).map(value=>value.split(':')[1]);
  const label=byId('merge-name').value.trim();
  const feedback=byId('archive-status'),button=byId('merge-save');
  if(ids.length<2||ids.length>8||!label){feedback.textContent='Choose two to eight segments and enter a name.';return;}
  button.disabled=true;
  try{
    const response=await writeDashboard('/api/combat-dashboard/merge-captures',{ids,label});
    const result=await response.json();
    if(!response.ok)throw Error(result.error);
    await loadArchive();renderHistory();
    byId('saved-capture').value='recording:'+result.id;
    await byId('saved-capture').onchange();
    feedback.textContent='Merged capture saved. Original segments are still available.';
  }catch(error){feedback.textContent=error.message;}
  finally{syncCapturePicker();}
};
byId('rename-capture').onclick=()=>manageCapture('rename');
byId('delete-capture').onclick=()=>manageCapture('delete');
function describe(event) {
  const source=event.source_name||'Unknown source', target=event.target_name||'Unknown target';
  if(event.type==='death')return (event.target_player?'Character death · ':'Kill · ')+target+' · '+source;
  if(event.type==='cast_sample')return source+' · '+spellName(event.spell_id)+' · '+event.amount+' ms remaining';
  if(event.type==='threat_sample')return source+' → '+target+' · '+event.amount.toLocaleString()+' threat'+(event.current_victim?' · Current victim':'');
  return source+' → '+target+' · '+event.amount.toLocaleString()+(event.type==='effective_heal'?' effective healing':' observed damage');
}
function eventActor(event,side){
  const node=document.createElement('span');
  const owner=event[side+'_owner_guid'];
  const other=event[side==='source'?'target_owner_guid':'source_owner_guid'];
  const name=event[side+'_name'];
  node.textContent=name||'Unknown '+side;
  node.className='combat-event-actor';
  if(owner){
    node.dataset.combatClassGuid=owner;
    node.style.color=classColors[classes[owner]]||'';
  }else if(name&&other&&['damage_observed','death','threat_sample'].includes(event.type)){
    node.classList.add('combat-event-hostile');
  }
  return node;
}
function appendEvent(list,event){
  const item=document.createElement('li');
  const time=document.createElement('span');time.className='combat-event-time';
  time.textContent=new Date(event.utc_ms).toLocaleTimeString();
  const separator=' \u00b7 ';
  item.append(time,separator);
  const source=eventActor(event,'source'),target=eventActor(event,'target');
  if(event.type==='death'){
    item.append(event.target_player?'Character death: ':'Kill: ',target,separator,source);
  }else if(event.type==='cast_sample'){
    item.append(source,separator,spellName(event.spell_id),separator,event.amount+' ms remaining');
  }else{
    const detail=event.type==='effective_heal'?' effective healing':
      event.type==='threat_sample'?' threat'+(event.current_victim?' (current victim)':''):' observed damage';
    item.append(source,' \u2192 ',target,separator,event.amount.toLocaleString()+detail);
  }
  list.append(item);
}
function drawTimeline(events=recorded,at=lastCombatMs){
  const chart=byId('chart'), end=Math.floor(at/1000);
  const buckets=Array.from({length:15},()=>[0,0]);
  for(const event of events){
    const index=Math.floor(event.utc_ms/1000)-end+14;
    if(index<0||index>=15)continue;
    if(event.type==='damage_observed')buckets[index][0]+=event.amount;
    if(event.type==='effective_heal')buckets[index][1]+=event.amount;
  }
  const max=Math.max(1,...buckets.flat());
  chart.replaceChildren(...buckets.flatMap((pair,index)=>pair.map((amount,series)=>{
    const mark=document.createElement('span');
    mark.style.height=100*amount/max+'%';
    mark.title=(index-14)+'s · '+amount+' '+(series?'healing':'damage');
    return mark;
  })));
}
let bossCatalogue=[];
let bossesByEntry=new Map(),bossesByName=new Map();
const bossMetadata=dashboardStatus.then(async data=>{
  if(!data.enabled)return;
  const response=await fetch('/api/combat-dashboard/encounters',{cache:'no-store'});
  if(!response.ok)return;
  bossCatalogue=await response.json();
  for(const boss of bossCatalogue){
    for(const entry of boss.entries)bossesByEntry.set(entry,boss);
    const name=boss.name.toLowerCase();
    if(!bossesByName.has(name))bossesByName.set(name,boss);
    else bossesByName.set(name,null);
  }
}).catch(()=>{});
function bossFor(event,side){
  const unit=String(event[side+'_unit']||'0');
  const name=event[side+'_name'];
  if(unit!=='0'&&/^\d{1,20}$/.test(unit)){
    const raw=BigInt(unit);
    if(raw>>48n!==0xf130n&&raw>>48n!==0xf150n)return null;
    const boss=bossesByEntry.get(Number((raw>>24n)&0xffffffn));
    if(boss)return {boss,unit};
  }
  const boss=name&&bossesByName.get(name.toLowerCase());
  return boss?{boss,unit}:null;
}
function detectEncounters(events){
  const encounters=[],open=new Map();
  for(const event of events){
    if(!['damage_observed','ability_damage','death'].includes(event.type))continue;
    const sides=event.type==='death'?['target']:['source','target'];
    for(const side of sides){
      const match=bossFor(event,side);
      if(!match)continue;
      const key=match.unit==='0'?match.boss.dungeon+'/'+match.boss.name:match.unit;
      let encounter=open.get(key);
      if(!encounter||encounter.finished||event.utc_ms-encounter.last>25000){
        if(event.type==='death'&&encounter?.finished)continue;
        encounter={...match.boss,first:event.utc_ms,last:event.utc_ms,finished:false};
        open.set(key,encounter);encounters.push(encounter);
      }
      encounter.last=event.utc_ms;
      if(event.type==='death')encounter.finished=true;
    }
  }
  return encounters;
}
function encounterWindow(){
  const choice=byId('replay-encounter').value;
  const encounter=choice===''?null:replayEncounters[Number(choice)];
  if(!encounter)return {events:replayEvents,encounter};
  return {events:replayEvents.filter(event=>event.utc_ms>=encounter.first-2000&&event.utc_ms<=encounter.last+(encounter.finished?2000:3000)),encounter};
}
function syncReplayRange(goToEnd=false){
  const position=byId('replay-position'),{events}=encounterWindow();
  position.disabled=!events.length;
  position.step=1;position.max=events.length?events.at(-1).utc_ms-events[0].utc_ms:0;
  position.value=goToEnd?position.max:0;
  position.oninput();
}
byId('replay-encounter').onchange=()=>{
  replayTarget=null;
  syncReplayRange(Boolean(byId('replay-encounter').value));
};
function renderReplayTotals(events){
  const values={damage:0,heal:0,kills:0,deaths:0};
  for(const event of events){
    if(event.type==='damage_observed')values.damage+=event.amount;
    else if(event.type==='effective_heal')values.heal+=event.amount;
    else if(event.type==='death')values[event.target_player?'deaths':'kills']++;
  }
  for(const [field,value] of Object.entries(values))byId(field).textContent=value.toLocaleString();
}
function targetIdentity(event){
  const unit=String(event.target_unit||'0');
  const name=event.target_name||'Unknown target';
  return {key:unit==='0'?'name:'+name:'unit:'+unit,unit,name};
}
function recordThreat(event,threats){
  const target=targetIdentity(event);
  if(!threats.has(target.key)){
    if(threats.size>=3)threats.delete(threats.keys().next().value);
    threats.set(target.key,new Map());
  }
  const actors=threats.get(target.key);
  actors.set(event.source_owner_guid,{guid:event.source_owner_guid,name:event.source_name||'Unknown character',
    total:event.amount,victim:event.current_victim,time:event.utc_ms,target});
  if(event.current_victim)for(const actor of actors.values())if(actor.guid!==event.source_owner_guid)actor.victim=false;
}
function matchesReplayTarget(event,filter){
  if(!filter||!['damage_observed','ability_damage','death'].includes(event.type))return true;
  return ['source','target'].some(side=>{
    const unit=String(event[side+'_unit']||'0');
    if(filter.unit!=='0'&&unit!=='0')return unit===filter.unit;
    return event[side+'_name']===filter.name;
  });
}
function replayMeters(events,filter){
  const meters={damage:new Map(),heal:new Map(),taken:new Map()};
  const abilities={damage:new Map(),heal:new Map(),taken:new Map()};
  const threats=new Map(),party=new Map(),casts=new Map(),health=new Map();
  for(const event of events){
    if(!event.type.startsWith('ability_')){
      for(const side of ['source','target']){
        const guid=event[side+'_owner_guid'],name=event[side+'_name'];
        const unit=String(event[side+'_unit']||'0');
        if(guid&&name&&(unit==='0'||unit===String(guid)))party.set(guid,name);
      }
    }
    if(event.type==='cast_sample')updateCast(event,casts);
    if(event.type==='health_sample')health.set(event.source_owner_guid,event.amount);
    if(!matchesReplayTarget(event,filter))continue;
    if(event.type==='damage_observed'){
      addToMeter('damage',event.source_owner_guid,event.source_name,event.amount,event.source_unit,meters);
      addToMeter('taken',event.target_owner_guid,event.target_name,event.amount,event.target_unit,meters);
    }else if(event.type==='effective_heal'){
      addToMeter('heal',event.source_owner_guid,event.source_name,event.amount,event.source_unit,meters);
    }else if(event.type==='threat_sample'){
      recordThreat(event,threats);
    }else if(event.type==='ability_damage'){
      recordAbility('damage',event.source_unit,event.spell_id,event.amount,abilities);
      recordAbility('taken',event.target_unit,event.spell_id,event.amount,abilities);
    }else if(event.type==='ability_heal'){
      recordAbility('heal',event.source_unit,event.spell_id,event.amount,abilities);
    }
  }
  return {meters,abilities,threats,party,casts,health,at:events.at(-1)?.utc_ms};
}
byId('clear-replay-target').onclick=()=>{replayTarget=null;byId('replay-position').oninput();};
byId('exit-replay').onclick=()=>{
  byId('saved-capture').value='';
  byId('saved-capture').onchange();
};
byId('saved-capture').onchange=async(preserveSelection=false)=>{
  const position=byId('replay-position');
  const value=byId('saved-capture').value;
  if(preserveSelection!==true){captureSelection.clear();if(value)captureSelection.add(value);}
  syncCapturePicker();
  const token=++archiveToken;
  replayTarget=null;
  archiveSelected=null;
  byId('download-capture').disabled=true;
  byId('rename-capture').disabled=byId('delete-capture').disabled=true;
  const streamed=value.startsWith('recording:');
  const key=streamed?value.slice(10):value.slice(8);
  byId('save-capture').disabled=!value.startsWith('browser:')&&!(streamed&&recordings.some(row=>row.id===key&&!row.permanent));
  if(streamed||value.startsWith('archive:')){
    position.disabled=true;
    try{
      const result=await fetch((streamed?'/api/combat-dashboard/recordings/':'/api/combat-dashboard/captures/')+key,{cache:'no-store'});
      if(!result.ok)throw Error('Could not load archived capture.');
      const entry=await result.json();
      if(token!==archiveToken)return;
      archiveSelected={value,entry};
    }catch(error){if(token===archiveToken)byId('archive-status').textContent=error.message;}
  }
  const entry=selectedCapture();
  replayEvents=entry?[...entry.events].sort((a,b)=>a.utc_ms-b.utc_ms):[];
  await bossMetadata;
  if(token!==archiveToken)return;
  replayEncounters=detectEncounters(replayEvents);
  const bossSelect=byId('replay-encounter');
  bossSelect.replaceChildren(new Option('Whole capture',''));
  replayEncounters.forEach((boss,index)=>{
    const time=((boss.first-replayEvents[0].utc_ms)/1000).toFixed(0);
    bossSelect.add(new Option(boss.name+' / '+boss.dungeon+' / '+time+' s',index));
  });
  byId('replay-encounter-control').hidden=!replayEncounters.length;
  byId('download-capture').disabled=!entry;
  byId('rename-capture').disabled=byId('delete-capture').disabled=!entry;
  syncReplayRange();
};
byId('replay-position').oninput=()=>{
  const list=byId('replay-events');list.replaceChildren();
  const entry=selectedCapture();
  closeAbilities();
  const {events:windowEvents,encounter}=encounterWindow();
  if(!entry||!windowEvents.length){
    byId('replay-activity').textContent='';
    replay=null;replayTarget=null;byId('replay-time').textContent='';byId('replay-banner').hidden=true;renderMeter();renderParty();drawTimeline();if(totals)for(const [key,value] of Object.entries(totals))byId(key).textContent=value.toLocaleString();return;
  }
  const offset=Number(byId('replay-position').value);
  const at=windowEvents[0].utc_ms+offset;
  let left=0,right=windowEvents.length;
  while(left<right){
    const mid=(left+right)>>>1;
    if(windowEvents[mid].utc_ms<=at)left=mid+1;else right=mid;
  }
  const events=windowEvents.slice(0,left);
  byId('replay-time').textContent=(offset/1000).toFixed(1)+' s';
  const lastCombat=events.findLast(event=>event.type==='damage_observed'||event.type==='effective_heal');
  const elapsed=lastCombat?(at-lastCombat.utc_ms)/1000:null;
  byId('replay-activity').textContent=elapsed===null?'No damage or healing recorded yet.':
    elapsed>=5?'Last recorded damage or healing '+elapsed.toFixed(1)+' s ago.':'';
  replay=replayMeters(events,replayTarget);
  replay.at=at;
  replay.hasAbilityData=entry.events.some(event=>event.type==='ability_damage'||event.type==='ability_heal');
  byId('replay-caption').textContent='Replay / '+(encounter?encounter.name:entry.label)+' / '+byId('replay-time').textContent+(replayTarget?' / Target: '+replayTarget.name:'');
  byId('replay-banner').hidden=false;
  byId('clear-replay-target').hidden=!replayTarget;
  const shown=events.filter(event=>matchesReplayTarget(event,replayTarget));
  renderMeter();renderParty();drawTimeline(shown,at);renderReplayTotals(shown);
  const casts=[...replay.casts.values()].filter(cast=>cast.finish>at);
  byId('samples').textContent=casts.length?casts.map(cast=>spellName(cast.spell)).join(' | '):'No active casts sampled.';
  const recent=shown.filter(event=>!event.type.startsWith('ability_')&&event.type!=='health_sample').slice(-8);
  recent.forEach(event=>appendEvent(list,event));
};
renderHistory();
dashboardStatus.then(data=>{
  if(data.enabled)loadArchive().then(()=>{if(!byId('saved-capture').value)renderHistory();}).catch(error=>{byId('archive-status').textContent=error.message;});
});
const status=message=>{byId('status').textContent=message;};
function controls(){
  byId('capture-name').disabled=character.disabled=scope.disabled=busy||Boolean(active);
  start.disabled=busy||Boolean(active)||!character.value;
  byId('idle-timeout').disabled=busy||Boolean(active);
  stop.disabled=busy||!active;
  byId('pause-display').disabled=busy||!active;
  const group=character.selectedOptions[0]?.dataset.group;
  scope.options[1].disabled=!group||group==='solo';
  scope.options[1].textContent=group==='raid'?'Raid':group==='party'?'Party':'Party or raid (unavailable)';
  if(scope.options[1].disabled)scope.value='character';
}
async function watch(action,selection){
  const response=await writeDashboard('/api/combat-dashboard/watch',{action,...selection});
  const result=await response.json();
  if(!response.ok)throw Error(result.error);
  return result;
}
async function readLatest() {
  const response=await fetch('/api/combat-dashboard/latest',{cache:'no-store'});
  if(!response.ok)throw Error('Combat telemetry is unavailable.');
  return response.json();
}
async function capture(selection){
  const batch=await readLatest();
  if(active!==selection||!batch.boot_ms)return;
  if(batch.watch_guid!==selection.guid)return;
  if(baselineBoot&&batch.boot_ms!==baselineBoot){
    if(selection.hasSample)return; // The Hub confirms and reports a restart.
    lastSequence=batch.sequence_before||0;
    droppedBaseline=batch.dropped||0;
  }
  baselineBoot=batch.boot_ms;
  if(!selection.hasSample && !batch.events.some(event=>event.utc_ms>=selection.started))return;
  selection.hasSample=true;
  if(batch.dropped>droppedBaseline)pendingGap=true;
  let meterChanged=false, threatChanged=false;
  for(const event of batch.events){
    if(event.seq<=lastSequence||event.watch_guid!==selection.guid||event.utc_ms<selection.started)continue;
    if(lastSequence&&event.seq>lastSequence+1)pendingGap=true;
    lastSequence=event.seq;
    if(event.type==='effective_heal'&&!event.amount)continue;
    if(recorded.length===1200){recorded.shift();truncated=true;}
    recorded.push(event);
    if(event.type==='ability_damage'||event.type==='ability_heal'){
      recordAbility(event.type==='ability_heal'?'heal':'damage',event.source_unit,event.spell_id,event.amount);
      if(event.type==='ability_damage')recordAbility('taken',event.target_unit,event.spell_id,event.amount);
      if(drill&&!replay)renderAbilities();
      continue;
    }
    if(selection.scope==='group'){
      if(event.source_owner_guid&&event.source_name)observeParty(event.source_owner_guid,event.source_name);
    }
    if(event.type==='health_sample'){
      liveHealth.set(event.source_owner_guid,event.amount);continue;
    }
    if(event.type==='threat_sample'){
      recordThreat(event,threats);
      threatChanged=true;continue;
    }
    if(event.type==='cast_sample'){
      updateCast(event);
      sampleRows.set(event.type+':'+event.source_owner_guid,event);
      continue;
    }
    const field={damage_observed:'damage',effective_heal:'heal',death:event.target_player?'deaths':'kills'}[event.type];
    if(!field)continue;
    if(event.type==='damage_observed'||event.type==='effective_heal'){
      lastCombatMs=event.utc_ms;
      meterChanged=true;
      if(event.type==='damage_observed'){
        addToMeter('damage',event.source_owner_guid,event.source_name,event.amount,event.source_unit);
        addToMeter('taken',event.target_owner_guid,event.target_name,event.amount,event.target_unit);
      }else addToMeter('heal',event.source_owner_guid,event.source_name,event.amount,event.source_unit);
    }
    totals[field]+=event.type==='death'?1:event.amount;
    if(!replay)byId(field).textContent=totals[field].toLocaleString();
    const list=byId('events');
    appendEvent(list,event);list.prepend(list.lastElementChild);
    if(list.children.length>8)list.lastElementChild.remove();
  }
  const samples=[...sampleRows.values()].filter(event=>Date.now()-event.utc_ms<2500);
  for(const [key,event] of sampleRows)if(Date.now()-event.utc_ms>=2500)sampleRows.delete(key);
  byId('samples').textContent=samples.length?samples.map(describe).join(' | '):'No recent threat or cast samples.';
  if(meterChanged&&!replay)drawTimeline();
  if(meterChanged||threatChanged)renderMeter();
  renderParty();
  if(pendingGap)status('Monitoring · Some combat events were missed.');
}
function pauseDisplay(paused,message=''){
  displayPaused=paused;
  const button=byId('pause-display');
  button.textContent=paused?'Resume display':'Pause display';
  button.setAttribute('aria-pressed',String(paused));
  byId('pause-note').textContent=message||(paused?'Display paused. Hub recording continues.':'');
}
byId('pause-display').onclick=()=>pauseDisplay(!displayPaused);
function end(message){
  clearInterval(timer);
  if(active&&!active.id&&recorded.length){
    const entry={time:active.started,label:active.captureName,partial:pendingGap||truncated,events:recorded};
    try{
      saved=[entry,...saved].slice(0,5);
      localStorage.setItem(historyKey,JSON.stringify(saved));renderHistory();
    }catch{message+=' Browser storage could not save this capture.';}
  }
  active=null;window.JourneyHubCombatTab?.clear();pauseDisplay(false);status(message);controls();renderParty();
  loadArchive().then(renderHistory).catch(error=>{byId('archive-status').textContent=error.message;});
}
const idleInput=byId('idle-timeout');
try{
  const savedIdle=localStorage.getItem('combat-dashboard-idle-minutes');
  if(savedIdle!==null&&/^\d+$/.test(savedIdle)&&Number(savedIdle)<=1440)idleInput.value=savedIdle;
}catch{}
function attachCapture(info, baseline, label, resumed=false){
    const selection={guid:info.guid,scope:info.scope};
    baselineBoot=baseline.boot_ms;droppedBaseline=baseline.dropped||0;
    lastSequence=(baseline.events||[]).at(-1)?.seq||baseline.sequence_before||0;
    byId('exit-replay').onclick();
    active={...selection,label,started:info.started,captureName:info.label,id:info.id};tick=0;
    pendingGap=false;recorded=[];truncated=false;sampleRows.clear();castWindows.clear();liveHealth.clear();
    const current=active;
    totals={damage:0,heal:0,kills:0,deaths:0};
    lastCombatMs=0;closeAbilities();Object.values(abilities).forEach(rows=>rows.clear());threats.clear();observedParty.clear();observeParty(selection.guid,label.split(" · ")[0]);renderParty();Object.values(meterTotals).forEach(rows=>rows.clear());
    renderMeter();drawTimeline();
    for(const field of Object.keys(totals))byId(field).textContent='0';
    byId('events').replaceChildren();
    status(resumed?'Recording reconnected · live meters from now; full recording on Hub.':'Monitoring '+info.label);
    clearInterval(timer);
    timer=setInterval(async()=>{
      if(busy||reading||active!==current)return;
      reading=true;
      try{
        if(++tick%10===0){
          const response=await fetch('/api/combat-dashboard/status',{cache:'no-store'});
          if(!response.ok)throw Error('Hub temporarily unavailable.');
          const state=await response.json();
          if(state.active?.id!==current.id){
            const result=await fetch('/api/combat-dashboard/recordings',{cache:'no-store'}).then(r=>r.json()).catch(()=>null);
            const reason=result?.recordings?.find(row=>row.id===current.id)?.stop_reason;
            end(reason?'Monitoring ended: '+reason:'Monitoring ended on the Hub.');
            return;
          }
        }
        if(!displayPaused){
          const before=performance.now();
          await capture(current);
          if(active===current&&performance.now()-before>500)
            pauseDisplay(true,'Display paused after a slow update. Hub recording continues.');
        }
      }catch(error){if(active===current)status('Display temporarily disconnected; Hub recording may continue. Retrying…');}
      finally{reading=false;}
    },200);
    controls();
}
start.onclick=async()=>{
  busy=true;controls();
  try{
    const selection={guid:Number(character.value),scope:scope.value};
    const baseline=await readLatest();
    const label=character.selectedOptions[0].textContent;
    const captureName=byId('capture-name').value.trim();
    const idle=Number(idleInput.value);
    if(idleInput.value===''||!Number.isInteger(idle)||idle<0||idle>1440)throw Error('Enter 0–1440 minutes; 0 disables the inactivity timeout.');
    const tab=window.JourneyHubCombatTab?.prepare();
    if(!tab)throw Error('Browser tab storage is required for monitoring.');
    const result=await watch('start',{...selection,name:captureName,tab,idle_minutes:idle});
    try{localStorage.setItem('combat-dashboard-idle-minutes',String(idle));}catch{}
    await window.JourneyHubCombatTab.started();
    attachCapture(result.active,baseline,label);
  }catch(error){status(error.message);}
  finally{busy=false;controls();}
};
stop.onclick=async()=>{
  busy=true;controls();
  try{await watch('stop');end('Monitoring stopped. Last capture is shown.');}
  catch(error){status(error.message);}
  finally{busy=false;controls();}
};
let preferredScope=null;
function defaultScope(){
  const group=character.selectedOptions[0]?.dataset.group;
  scope.value=group==='party'||group==='raid'?(preferredScope||'group'):'character';
  controls();
}
character.onchange=()=>{preferredScope=null;defaultScope();};
scope.onchange=()=>{preferredScope=scope.value;};
async function refreshRoster(){
  if(busy)return;
  try{
    const response=await fetch('/api/combat-dashboard/online',{cache:'no-store'});
    const data=await response.json();
    if(busy)return;
    if(!response.ok)throw Error(data.error);
    if(active){
      const row=data.characters.find(row=>row.guid===active.guid);
      if(row&&!pendingGap){
        status('Monitoring '+row.name+' · '+(active.scope==='character'?'Character (currently '+row.group+')':row.group));
      }
      return;
    }
    const previous=character.value;
    character.replaceChildren();
    for(const row of data.characters){
      const option=new Option(row.name+' · '+row.group,row.guid);
      option.dataset.group=row.group;character.add(option);
    }
    if([...character.options].some(option=>option.value===previous))character.value=previous;
    if(!statusInitialized||!data.ready)status(!data.ready?'Waiting for Azeroth-2 telemetry.':data.characters.length?'Monitoring is off.':'No player characters online.');
    statusInitialized=data.ready;
    defaultScope();
  }catch(error){status(error.message);}
}
let statusInitialized=false;
dashboardStatus.then(async data=>{
  if(!data.enabled)return;
  await refreshRoster();
  if(data.active){
    const info=data.active;
    const row=[...character.options].find(option=>Number(option.value)===info.guid);
    if(row){character.value=row.value;scope.value=info.scope;}
    idleInput.value=info.idle_minutes;
    try{attachCapture(info,await readLatest(),row?.textContent||info.label,true);}
    catch{status('A capture is active on the Hub. Reload to reconnect.');}
  }
  setInterval(refreshRoster,2000);
});
