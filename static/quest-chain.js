'use strict';
(() => {
  const panel=$('quest-chain-panel'), board=$('chain-board'), graph=$('chain-graph'), summary=$('chain-summary'), warning=$('chain-warning');
  const colors={1:'#c79c6e',2:'#f58cba',3:'#abd473',4:'#fff569',5:'#ffffff',6:'#c41f3b',7:'#0070de',8:'#69ccf0',9:'#9482c9',11:'#ff7d0a'};
  const marks={ready:'◆',active:'◐',completed:'✓',failed:'!',unknown:'?',missing:'○'}, labels={ready:'Ready to hand in',active:'In progress',completed:'Handed in',failed:'Failed',unknown:'Unknown',missing:'Not started'};
  let data=null, selectedId=null, open=false, serial=0, controller=null, scale=1, x=0,y=0, width=1,height=1, drag=null, contextKey='', known=false;
  const roster=$('chain-roster'), name=$('chain-character'), apply=$('chain-character-apply');
  const dockHome=panel.parentNode,dockBefore=panel.nextElementSibling,toolbar=panel.querySelector('.chain-toolbar');
  const layoutButton=$('chain-layout'), layoutKey='journey-hub-quest-chain-layout';
  let floating=true,windowDrag=null,windowPosition=null;
  try{floating=localStorage.getItem(layoutKey)!=='docked';}catch{}
  const preferred=new Map(),reqKindsForGate=new Set(['required','active']);
  const svgNS='http://www.w3.org/2000/svg';
  function svg(tag,attrs){const e=document.createElementNS(svgNS,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);return e;}
  function transform(){graph.style.transform='translate('+x+'px,'+y+'px) scale('+scale+')';}
  function fit(){if(!data||panel.hidden)return;scale=Math.max(.1,Math.min(1,(board.clientWidth-24)/width,(board.clientHeight-24)/height));x=(board.clientWidth-width*scale)/2;y=(board.clientHeight-height*scale)/2;transform();}
  function zoom(factor,px=board.clientWidth/2,py=board.clientHeight/2){const next=Math.max(.1,Math.min(2.5,scale*factor));x=px-(px-x)*next/scale;y=py-(py-y)*next/scale;scale=next;transform();}
  function stateSymbol(p){return p.state==='missing'?(p.availability==='blocked'?'🔒':p.availability==='unknown'?'?':p.availability==='candidate'?'✦':'○'):marks[p.state]||'?';}
  function statusText(p){return labels[p.state]||'Unknown';}
  function rowLabel(p){return p.name+': '+statusText(p)+(p.availability==='candidate'?' · possible next':p.availability==='blocked'?' · blocked: '+p.reasons.join('; '):p.availability==='unknown'?' · availability unknown: '+p.reasons.join('; '):'');}
  function describeSelection(){
    const selected=data?.nodes.find(n=>n.id===selectedId),pane=$('quest-detail');
    pane.querySelector('#chain-detail-requirements')?.remove();
    if(!selected||!pane.querySelector('h2'))return;
    const detail=node('details');detail.id='chain-detail-requirements';detail.append(node('summary','Quest chain prerequisites & restrictions'));
    const lookup=id=>data.nodes.find(n=>n.id===id)?.title||'Quest #'+id;
    if(selected.previous.length){
      const list=node('ul');for(const a of selected.previous){
        const li=node('li',(a.all?'All of: ':'')+(a.kind==='active'?'Effective quest status required — ':'Hand-in required — '));
        a.ids.forEach((id,i)=>{if(i)li.append(document.createTextNode(' + '));const b=node('button',lookup(id));b.type='button';b.className='quest-party-button';b.onclick=()=>{const n=data.nodes.find(n=>n.id===id);if(n)choose(n);else selectQuest(id,true);};li.append(b);});list.append(li);
      }detail.append(node('p',selected.gate==='OR'?'Alternative prerequisite paths: any applicable path.':selected.gate==='AND'?'All listed prerequisites must be satisfied.':'Mandatory previous quest:'),list);
    }else detail.append(node('p','No mandatory previous quest recorded.'));
    const allowedRace=Object.entries(races).filter(([k])=>selected.race_mask>0&&(selected.race_mask&(1<<(Number(k)-1)))).map(([,v])=>v);
    const allowedClass=Object.entries(classes).filter(([k])=>selected.class_mask>0&&(selected.class_mask&(1<<(Number(k)-1)))).map(([,v])=>v);
    detail.append(node('p','Race restrictions: '+(allowedRace.length?allowedRace.join(', '):'None recorded')));
    detail.append(node('p','Class restrictions: '+(allowedClass.length?allowedClass.join(', '):'None recorded')));
    if(selected.conditions)detail.append(node('p','Additional server-side conditions may apply.'));
    if(selected.item_start)detail.append(node('p','Item-started quest; possession not verified.'));
    if(selected.repeatable)detail.append(node('p','Repeatable quest. Prior hand-in does not guarantee current availability.'));
    if(selected.progress?.length){const list=node('ul');selected.progress.forEach(row=>list.append(node('li',rowLabel(row))));detail.append(list);}
    pane.append(detail);
  }
  function highlight(){graph.querySelectorAll('[data-quest-id]').forEach(n=>n.setAttribute('aria-pressed',String(Number(n.dataset.questId)===selectedId)));$('chain-accessible').querySelectorAll('button').forEach(n=>n.setAttribute('aria-pressed',String(Number(n.dataset.questId)===selectedId)));}
  // Collapse strongly connected components before ranking, preventing cycles from expanding layout forever.
  function layout(nodes,edges){
    const ids=nodes.map(n=>n.id), adjacency=new Map(ids.map(id=>[id,[]]));
    const nodeW=224,nodeH=122,gapX=100,gapY=38;
    for(const e of edges)if(!['exclusive','group','condition'].includes(e.kind)&&adjacency.has(e.source)&&adjacency.has(e.target))adjacency.get(e.source).push(e.target);
    const incoming=new Map(ids.map(id=>[id,0]));
    for(const targets of adjacency.values())for(const t of targets)incoming.set(t,incoming.get(t)+1);
    if(ids.length>1&&[...adjacency.values()].every(a=>a.length<=1)&&[...incoming.values()].every(n=>n<=1)){
      const heads=ids.filter(id=>incoming.get(id)===0),order=[],visited=new Set();
      if(heads.length===1){let next=heads[0];while(next!==undefined&&!visited.has(next)){order.push(next);visited.add(next);next=adjacency.get(next)[0];}}
      if(order.length===ids.length){
        const positions=new Map(),cols=Math.min(3,ids.length);
        order.forEach((id,i)=>{const row=Math.floor(i/cols),col=row%2?cols-1-i%cols:i%cols;positions.set(id,{x:20+col*(nodeW+gapX),y:20+row*(nodeH+gapY),w:nodeW,h:nodeH});});
        return {positions,width:40+cols*nodeW+(cols-1)*gapX,height:40+Math.ceil(ids.length/cols)*(nodeH+gapY)-gapY,cycles:0};
      }
    }
    let seq=0;const stack=[],on=new Set(),idx=new Map(),low=new Map(),groups=[],membership=new Map();
    function visit(id){idx.set(id,seq);low.set(id,seq++);stack.push(id);on.add(id);for(const v of adjacency.get(id)){
      if(!idx.has(v)){visit(v);low.set(id,Math.min(low.get(id),low.get(v)));}else if(on.has(v))low.set(id,Math.min(low.get(id),idx.get(v)));
    }if(low.get(id)===idx.get(id)){let v,group=[];do{v=stack.pop();on.delete(v);membership.set(v,groups.length);group.push(v);}while(v!==id);groups.push(group);}}
    ids.forEach(id=>{if(!idx.has(id))visit(id)});
    const indeg=groups.map(()=>0), next=groups.map(()=>new Set()), ranks=groups.map(()=>0);
    for(const [a,bs] of adjacency) for(const b of bs){const ga=membership.get(a),gb=membership.get(b);if(ga!==gb&&!next[ga].has(gb)){next[ga].add(gb);indeg[gb]++;}}
    const queue=indeg.map((n,i)=>n===0?i:null).filter(n=>n!==null);
    while(queue.length){const g=queue.shift();for(const b of next[g]){ranks[b]=Math.max(ranks[b],ranks[g]+1);if(--indeg[b]===0)queue.push(b);}}
    const lanes=new Map(),positions=new Map();
    for(const id of ids){const rank=ranks[membership.get(id)],lane=lanes.get(rank)||0;positions.set(id,{x:20+rank*(nodeW+gapX),y:20+lane*(nodeH+gapY),w:nodeW,h:nodeH});lanes.set(rank,lane+1);}
    const maxRank=Math.max(0,...ranks),maxLane=Math.max(1,...lanes.values());
    return {positions,width:40+maxRank*(nodeW+gapX)+nodeW,height:40+maxLane*(nodeH+gapY)-gapY,cycles:groups.filter(g=>g.length>1).length};
  }
  function choose(n){
    selectedId=n.id;
    highlight();
    if(!discovery)selectQuest(n.id,true);
    if(data.truncated)request(n.id,true);
  }
  const scope=node('select');
  scope.id='chain-scope';
  scope.setAttribute('aria-label','Quest chain view');
  scope.append(new Option('Chain only','chain'),new Option('All connections','all'));
  scope.hidden=true;
  summary.after(scope);
  scope.onchange=()=>{
    if(!discovery?.members)return;
    if(scope.value==='chain'&&!discovery.members.has(selectedId))selectedId=discovery.anchor;
    hideParty();
    render();
  };
  async function chainMembers(id,signal){
    const params=new URLSearchParams({id});
    if(discovery.character)params.set('name',discovery.character);
    else if(discovery.faction)params.set('faction',discovery.faction);
    const response=await fetch('/api/quest-chains?'+params,{cache:'no-store',signal});
    if(!response.ok)throw Error('Chain membership unavailable.');
    const {item}=await response.json();
    return new Set([...item.layers.flat(),...item.unresolved].map(q=>q.id));
  }
  function render(resetView=true){
    graph.replaceChildren();$('chain-accessible').replaceChildren();
    if(!data)return;
    const members=discovery?.members;
    const only=members&&scope.value==='chain';
    const nodes=only?data.nodes.filter(n=>members.has(n.id)):data.nodes;
    const edges=only?data.edges.filter(e=>members.has(e.source)&&members.has(e.target)):data.edges;
    const total=only?members.size:data.total;
    const {positions,width:w,height:h,cycles}=layout(nodes,edges);width=w;height=h;
    graph.style.width=w+'px';graph.style.height=h+'px';
    const canvas=svg('svg',{width:w,height:h,'aria-hidden':'true',class:'chain-edges'});
    const defs=svg('defs',{});for(const kind of ['required','active','suggested','breadcrumb','condition']){const marker=svg('marker',{id:'chain-arrow-'+kind,markerWidth:9,markerHeight:9,refX:7,refY:4,orient:'auto'});marker.append(svg('path',{d:'M0 0L7 4L0 8',fill:'none',stroke:kind==='required'?'#d7bd75':'#9ea79d','stroke-width':1.4}));defs.append(marker);}canvas.append(defs);
    for(const e of edges){
      const a=positions.get(e.source),b=positions.get(e.target);if(!a||!b)continue;
      let d;
      if(a.x===b.x&&a.y<b.y)d='M'+(a.x+a.w/2)+' '+(a.y+a.h)+' V'+b.y;
      else if(a.x===b.x)d='M'+(a.x+a.w)+' '+(a.y+a.h/2)+' h24 V'+(b.y+b.h/2)+' H'+(b.x+b.w);
      else if(a.x<b.x)d='M'+(a.x+a.w)+' '+(a.y+a.h/2)+' H'+((a.x+a.w+b.x)/2)+' V'+(b.y+b.h/2)+' H'+b.x;
      else d='M'+a.x+' '+(a.y+a.h/2)+' H'+((a.x+b.x+b.w)/2)+' V'+(b.y+b.h/2)+' H'+(b.x+b.w);
      const path=svg('path',{class:'chain-edge '+e.kind,d});
      if(!['exclusive','group'].includes(e.kind))path.setAttribute('marker-end','url(#chain-arrow-'+e.kind+')');
      const title=svg('title',{});title.textContent=e.kind+' · '+e.provenance.join(', ');path.append(title);canvas.append(path);
    }
    for(const n of nodes){
      if(!n.gate)continue;
      const p=positions.get(n.id);if(!p)continue;
      const incoming=edges.filter(e=>e.target===n.id&&reqKindsForGate.has(e.kind)).map(e=>positions.get(e.source)).filter(Boolean);
      if(incoming.length<2)continue;
      const gx=p.x-34,gy=p.y+p.h/2;
      const marker=svg('g',{});marker.append(svg('rect',{x:gx-16,y:gy-10,width:32,height:20,rx:4,fill:'#2b2c20',stroke:'#d7bd75'}));const text=svg('text',{x:gx,y:gy+4,'text-anchor':'middle',fill:'#f1dfac','font-size':10});text.textContent=n.gate;marker.append(text);canvas.append(marker);
    }
    graph.append(canvas);
    for(const n of nodes){
      const p=positions.get(n.id),button=node('button',null,'chain-node');button.type='button';button.dataset.questId=n.id;button.dataset.chainNode='true';button.style.left=p.x+'px';button.style.top=p.y+'px';button.style.width=p.w+'px';button.style.height=p.h+'px';
      if(!only&&members?.has(n.id))button.classList.add('chain-member');
      const meta=node('span','#'+n.id+' · Lv '+(n.min_level??'?')+(n.gate?' · '+n.gate:'')+(n.exclusive>0?' · ⊘':'')+(n.repeatable?' · repeat':'')+(n.item_start?' · item':''),'chain-meta');
      button.append(meta,node('strong',n.title,'chain-title'));
      if(n.previous?.length){const gate=n.previous.map(a=>(a.all?'ALL ':'')+a.ids.map(id=>'#'+id).join(' + ') +(a.kind==='active'?' active':' rewarded')).join(' OR ');button.title=gate;}
      const badges=node('span',null,'chain-badges');
      for(const row of (n.progress||[]).slice(0,6)){const badge=node('span',row.name+' '+stateSymbol(row),'chain-badge '+(row.availability==='candidate'&&row.state==='missing'?'possible':''));badge.style.color=colors[row.class]||'var(--text)';badge.title=rowLabel(row);badges.append(badge);}
      if((n.progress||[]).length>6)badges.append(node('span','+'+(n.progress.length-6),'chain-badge'));
      button.append(badges);button.addEventListener('click',()=>choose(n));attachParty(button,false);graph.append(button);
      const accessible=node('button',n.title+' (#'+n.id+') · '+(n.progress||[]).map(rowLabel).join(' | '));accessible.type='button';accessible.dataset.questId=n.id;accessible.dataset.chainNode='true';accessible.onclick=()=>choose(n);attachParty(accessible);$('chain-accessible').append(accessible);
    }
    summary.textContent=nodes.length+(nodes.length<total?' of '+total:'')+' quests'+(members&&!only?' · '+members.size+' in chain (gold)':'');
    warning.textContent=[data.truncated?'Large chain: showing up to 200 nearby quests. Select another node to explore its neighbourhood.':null,cycles?'Cyclic relationships grouped in the same layer.':null,data.progression_realm?'Individual Progression restrictions are not fully evaluated.':null,'Saved progress only. Possible next is not guaranteed availability.'].filter(Boolean).join(' ');
    highlight();describeSelection();if(resetView)fit();
  }
  function clampWindow(){
    if(!floating||panel.hidden)return;
    const box=panel.getBoundingClientRect(), maxX=Math.max(8,innerWidth-box.width-8),maxY=Math.max(8,innerHeight-box.height-8);
    const pos=windowPosition||{x:Math.max(8,(innerWidth-box.width)/2),y:Math.max(8,(innerHeight-box.height)/2)};
    windowPosition={x:Math.max(8,Math.min(maxX,pos.x)),y:Math.max(8,Math.min(maxY,pos.y))};
    panel.style.left=windowPosition.x+'px';panel.style.top=windowPosition.y+'px';
  }
  function setLayout(popup,remember=false,preserve=true){
    const oldWidth=board.clientWidth,oldHeight=board.clientHeight;
    floating=popup;
    if(floating){
      document.body.append(panel);panel.classList.add('chain-floating');panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','false');
      clampWindow();
    }else{
      dockHome.insertBefore(panel,dockBefore);panel.classList.remove('chain-floating');panel.removeAttribute('role');panel.removeAttribute('aria-modal');
      for(const prop of ['left','top','width','height'])panel.style.removeProperty(prop);
    }
    layoutButton.textContent=floating?'Dock below':'Open in window';
    if(remember){try{localStorage.setItem(layoutKey,floating?'popup':'docked');}catch{}}
    if(preserve&&open&&oldWidth&&oldHeight){x+=(board.clientWidth-oldWidth)/2;y+=(board.clientHeight-oldHeight)/2;transform();}
  }
  let discovery=null;
  function dismissGraph(){
    if(!discovery)return;
    const previous=discovery;
    discovery=null;
    scope.hidden=true;
    resetGraph();
    hideParty();
    roster.value=previous.roster;
    name.value=previous.name;
    name.hidden=apply.hidden=roster.value!=='character';
    layoutButton.hidden=false;
    setLayout(previous.floating,false,false);
  }
  function showGraph(id,character,trigger,chainId,faction){
    dismissGraph();
    scope.value="chain";
    scope.hidden=false;
    discovery={chainId,character,faction,anchor:id,trigger,floating,roster:roster.value,name:name.value};
    roster.value=character?'character':watchView?'watch':'group';
    name.value=character;
    name.hidden=apply.hidden=!character;
    selectedId=id;
    data=null;
    open=true;
    panel.hidden=false;
    layoutButton.hidden=true;
    warning.textContent='';
    render();
    setLayout(true,false,false);
    $('chain-close').focus({preventScroll:true});
    request(id);
  }
  function closePanel(){
    if(discovery){
      const {trigger}=discovery;
      dismissGraph();
      trigger.focus({preventScroll:true});
      return;
    }
    open=false;panel.hidden=true;hideParty();const button=$('quest-chain-button');button?.setAttribute('aria-expanded','false');button?.focus({preventScroll:true});
  }
  toolbar.addEventListener('pointerdown',e=>{
    if(!floating||e.button!==0||e.target.closest('button,input,select,label'))return;
    const box=panel.getBoundingClientRect();windowDrag={x:e.clientX-box.left,y:e.clientY-box.top};toolbar.setPointerCapture(e.pointerId);hideParty();
  });
  toolbar.addEventListener('pointermove',e=>{if(windowDrag){windowPosition={x:e.clientX-windowDrag.x,y:e.clientY-windowDrag.y};clampWindow();}});
  toolbar.addEventListener('pointerup',()=>windowDrag=null);toolbar.addEventListener('pointercancel',()=>windowDrag=null);
  addEventListener('resize',clampWindow);
  layoutButton.onclick=()=>{hideParty();setLayout(!floating,true);if(!floating)panel.scrollIntoView({block:'nearest'});};
  function toggleButton(){
    let b=$('quest-chain-button');if(!b){b=node('button','Quest Chain','quest-party-button');b.id='quest-chain-button';b.type='button';const anchor=$('quest-detail').querySelector('.quest-party-button');if(anchor)anchor.after(b);else $('quest-detail').append(b);}
    b.onclick=()=>{open=!open;panel.hidden=!open;b.setAttribute('aria-expanded',String(open));if(open){setLayout(floating,false,false);render();if(!floating)panel.scrollIntoView({block:'nearest'});}else hideParty();};
    b.textContent='Quest Chain';b.hidden=!known;b.setAttribute('aria-expanded',String(open));if(!known){panel.hidden=true;open=false;}
  }
  function rosterKey(){return roster.value+'|'+(roster.value==='character'?name.value.trim().toLowerCase():selectedGroup()?.id||'');}
  async function request(id,resetView=true,force=false){
    const current=++serial;controller?.abort();controller=new AbortController();
    const key=rosterKey();contextKey=key;const params=new URLSearchParams({id,roster:roster.value});
    if(roster.value==='character'){const char=name.value.trim();if(!/^[A-Za-z]{2,12}$/.test(char)){warning.textContent='Enter a valid character name.';return;}params.set('name',char);}
    if(force)params.set('refresh','1');
    summary.textContent='Loading quest relationships…';
    try{
      const signal=controller.signal;
      const [response,members]=await Promise.all([
        fetch('/api/quest-chain?'+params,{cache:'no-store',signal}),
        discovery?(discovery.members && !force ? discovery.members : chainMembers(discovery.chainId,signal)):null
      ]);
      const result=await response.json();if(current!==serial||(!discovery&&state.selected!==id))return;if(!response.ok||!result.ok)throw Error(result.error||'Quest chain unavailable.');
      data=result.result;known=data.has_chain;selectedId=id;
      if(discovery){discovery.members=members;render(resetView);return;}
      toggleButton();if(open){panel.hidden=false;setLayout(floating,false,false);render(resetView);}else describeSelection();
    }catch(e){if(current!==serial||e.name==='AbortError')return;known=false;summary.textContent='Quest chain unavailable';warning.textContent=e.message;if(discovery){data=null;render();return;}toggleButton();let b=$('quest-chain-button');if(b){b.hidden=false;b.textContent='Quest Chain unavailable';b.onclick=()=>{b.textContent='Quest Chain';request(id,true,true);};}}
  }
  function selected(id){
    selectedId=id;if(data?.nodes.some(n=>n.id===id)&&contextKey===rosterKey()&&!data.truncated){known=data.has_chain;toggleButton();highlight();describeSelection();return;}
    if(!preferred.has('roster')){roster.value=watchView?'watch':state.mode!=='all'&&state.name?'character':'group';name.value=state.name||'';name.hidden=apply.hidden=roster.value!=='character';}
    request(id);
  }
  function clear(){if(discovery)dismissGraph();else resetGraph();}
  function resetGraph(){++serial;controller?.abort();data=null;known=false;panel.hidden=true;open=false;}
  function refresh(){if(state.selected&&open)request(state.selected,false,true);}
  roster.onchange=()=>{if(!discovery)preferred.set('roster',roster.value);name.hidden=apply.hidden=roster.value!=='character';if(roster.value==='character'){name.value=name.value||state.name;apply.focus();}else if(selectedId)request(selectedId,false)};
  apply.onclick=()=>{if(selectedId)request(selectedId,false)};
  name.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();apply.click();}};
  $('chain-minus').onclick=()=>zoom(1/1.2);$('chain-plus').onclick=()=>zoom(1.2);$('chain-fit').onclick=fit;$('chain-close').onclick=closePanel;
  board.addEventListener('pointerdown',e=>{if(e.target.closest('button'))return;drag=[e.clientX-x,e.clientY-y];board.setPointerCapture(e.pointerId);});
  board.addEventListener('pointermove',e=>{if(drag){x=e.clientX-drag[0];y=e.clientY-drag[1];transform();}});
  board.addEventListener('pointerup',()=>drag=null);board.addEventListener('pointercancel',()=>drag=null);
  board.addEventListener('wheel',e=>{if(!e.ctrlKey)return;e.preventDefault();const bounds=board.getBoundingClientRect();zoom(Math.exp(-e.deltaY*.002),e.clientX-bounds.left,e.clientY-bounds.top);},{passive:false});
  board.tabIndex=0;board.addEventListener('keydown',e=>{const offsets={ArrowLeft:[30,0],ArrowRight:[-30,0],ArrowUp:[0,30],ArrowDown:[0,-30]};if(offsets[e.key]&&e.target===board){e.preventDefault();x+=offsets[e.key][0];y+=offsets[e.key][1];transform();}});
  window.QuestChain={showGraph,dismissGraph,selected,clear,refresh,party(id){const n=data?.nodes.find(n=>n.id===id);if(!n)return null;return {chain:true,title:n.title,group:{name:roster.value==='character'?name.value:roster.value==='watch'?'Playerbot Watch':selectedGroup()?.name||'Selected group'},characters:n.progress||[],allowed_classes:Object.entries(classes).filter(([k])=>n.class_mask>0&&(n.class_mask&(1<<(Number(k)-1)))).map(([,v])=>v)};}};
})();