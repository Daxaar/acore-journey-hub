'use strict';
(() => {
  const $=id=>document.getElementById(id);
  const types={
    fish:['Fish caught',[[0,'Anywhere'],[38,'Loch Modan']]],
    fish_total:['Lifetime fish',[[0,'Anywhere']]],
    fish_zones:['Different fishing zones',[[0,'Anywhere']]],
    fish_species:['Different fish items',[[0,'Anywhere']]],
    fish_window:['Fish caught in a time window',[]],
    fish_twilight:['Fish caught at twilight',[[0,'05:00–06:00 or 18:00–19:00']]],
    fish_junk:['Fishing junk',[[0,'Anywhere']]],
    fish_filtered:['Fish caught with zone or item filters',[]],
    hunt_count:['Defeat outdoor creatures',[]],
    hunt_distinct:['Defeat different outdoor creatures',[]],
    character_state:['Saved character progress',[[1,'Level'],[2,'Gold held'],[3,'Played days'],[4,'Distinct quests'],[5,'Lowest base Fishing, Cooking and First Aid skill']]]
  };
  const categories={fish:'Fishing',visit:'Exploration',boss:'Dungeons',hunt:'Combat & Hunting',quest:'Progression',
    economy:'Commerce',professions:'Professions',archived:'Archived',withheld:'Withheld'};
  const drafts=new Map();
  let pendingOrders=new Map();
  let submittingOrder=false;
  let dragged=null;
  let token='', definitions=[], canPublish=false;
  const correctionTypes = new Set([...Object.keys(types),'fish_filtered']);
  const filteredEvents=new Set(['fish_filtered','hunt_count','hunt_distinct']);
  function filterFields(kind){
    $('event-filters').hidden=!filteredEvents.has(kind);
    $('event-filters').disabled=$('event-filters').hidden;
    $('hunt-filters').hidden=kind==='fish_filtered';
    $('fish-item-label').hidden=kind!=='fish_filtered';
    $('custom-zone-label').hidden=$('event-zone').value!=='custom';
    $('custom-zone').disabled=$('custom-zone-label').hidden;
  }
  function fillFilter(encoded){
    const [filters,levels='']=(encoded||'').split(';');
    const [zone=0,type=0,rare=0,item=0,...entries]=filters.split(',').filter(Boolean).map(Number);
    const [minimum=0,maximum=0,above=0,playerMaximum=0]=levels.split(',').map(Number);
    $('creature-min-level').value=minimum||'';
    $('creature-max-level').value=maximum||'';
    $('creature-levels-above').value=above||'';
    $('player-max-level').value=playerMaximum||'';
    const picker=$('event-zone');
    picker.value=[...picker.options].some(option=>Number(option.value)===zone)?String(zone):'custom';
    $('custom-zone').value=zone||'';
    $('creature-type').value=String(type);
    $('rare-creatures').checked=!!rare;
    $('fish-item').value=item||'';
    $('creature-entries').value=entries.join(',');
  }
  function selector(kind){
    const zone=Number($('event-zone').value==='custom'?$('custom-zone').value:$('event-zone').value);
    if($('event-zone').value==='custom'&&!zone)throw Error('Enter a zone ID.');
    if(kind==='fish_filtered')return [zone,0,0,Number($('fish-item').value)].join(',');
    const entries=$('creature-entries').value.trim();
    if(entries&&!/^\d+(?:\s*,\s*\d+)*$/.test(entries))throw Error('Enter comma-separated creature IDs.');
    const filters=[zone,Number($('creature-type').value),Number($('rare-creatures').checked),0,
      ...(entries?entries.split(',').map(Number).sort((a,b)=>a-b):[])].join(',');
    const levels=['creature-min-level','creature-max-level','creature-levels-above'].map(id=>Number($(id).value));
    const playerMaximum=Number($('player-max-level').value);
    if(playerMaximum)levels.push(playerMaximum);
    return filters+(levels.some(Boolean)?';'+levels.join(','):'');
  }
  $('event-zone').onchange=()=>fields();
  function chosen(){return definitions.find(item=>String(item.id)===$('definition').value);}
  function correction(){
    const row=chosen(),action=$('action').value, changing=action==='requirement', copying=action==='duplicate';
    const supported=row&&correctionTypes.has(row.kind);
    const goal=Number($('correction-goal').value);
    $('correction-goal').disabled=copying&&!supported;
    $('queue').disabled=!canPublish||((changing||copying)&&(!row||!Number.isInteger(goal)||goal<1||
      (changing&&(!supported||goal===row.goal))));
    if(changing){
      const unit=row?.kind==='character_state'&&row.target===1?'Level ':'';
      $('correction-note').textContent=!supported?'This achievement has a fixed set of criteria.':
        unit+row.goal+' → '+(goal>0?unit+goal:'enter a new threshold')+
        ' · Existing awards are preserved. Update the description if it mentions the old threshold.';
    }
    if(copying)$('correction-note').textContent=row?
      'Unsaved copy of '+row.title+'. '+(row.kind==='fish_window'?
        'You can set a different daily window. Update the description to match.':
        row.event_filter?'Changing filters creates a fresh achievement. Update its description to match.':
        'The new achievement uses the same criterion'+(supported?'.':' and fixed steps.'))+
      ' Existing awards are never copied.':'Choose an achievement to copy.';
  }
  function report(value){$('manage-status').textContent=value||'';}
  async function request(path,body){
    const options=body?{method:'POST',headers:{'Content-Type':'application/json','X-Dashboard-Token':token},body:JSON.stringify(body)}:{cache:'no-store'};
    const response=await fetch(path,options);
    const data=await response.json();
    if(!response.ok)throw Error(data.error||'Chronicles management unavailable.');
    return data;
  }
  function showSync(){
    if ($('chronicles-sync')) return;
    const section=document.createElement('section');
    section.id='chronicles-sync';
    const heading=document.createElement('h2');
    heading.textContent='Sync to A3';
    const review=document.createElement('button');
    review.type='button';
    review.textContent='Review changes';
    const list=document.createElement('div');
    const message=document.createElement('p');
    message.setAttribute('role','status');
    const send=document.createElement('button');
    send.type='button';
    send.textContent='Sync selected to A3';
    send.hidden=true;
    section.append(heading,review,message,list,send);
    $('manage-content').prepend(section);
    let snapshot;
    const selected=()=>Array.from(list.querySelectorAll('input:checked'),box=>Number(box.value));
    list.addEventListener('change',()=>{send.disabled=!selected().length;});
    async function refresh(){
      review.disabled=true;
      send.hidden=true;
      list.replaceChildren();
      try {
        snapshot=await request('/api/chronicles/sync');
        message.textContent=snapshot.pending?'A3 has changes queued for its next worldserver startup.':
          snapshot.changes.length?'Choose the catalogue changes to queue on A3.':'The catalogues match.';
        for(const change of snapshot.changes){
          const label=document.createElement('label');
          const checkbox=document.createElement('input');
          checkbox.type='checkbox';
          checkbox.value=change.id;
          checkbox.disabled=snapshot.pending||!!change.error;
          label.append(checkbox,document.createTextNode(' '+change.title));
          const detail=document.createElement('p');
          detail.textContent=[...change.details,change.error].filter(Boolean).join(' · ');
          const row=document.createElement('div');
          row.append(label,detail);
          list.append(row);
        }
        send.hidden=snapshot.pending||!snapshot.changes.some(change=>!change.error);
        send.disabled=true;
      } catch(error){message.textContent=error.message;}
      finally {review.disabled=false;}
    }
    review.addEventListener('click',refresh);
    send.addEventListener('click',async()=>{
      send.disabled=review.disabled=true;
      try {
        await request('/api/chronicles/sync',{ids:selected(),review:snapshot.review,target:snapshot.target});
        await refresh();
      } catch(error){
        message.textContent=error.message;
        review.disabled=false;
      }
    });
  }
  function fields(){
    const action=$('action').value;
    $('pick-label').hidden=action==='create';
    const showDisplay=['create','edit','duplicate'].includes(action);
    $('display-fields').hidden=$('display-order-label').hidden=$('display-order-note').hidden=!showDisplay;
    $('correction-label').hidden=$('correction-note').hidden=!['requirement','duplicate'].includes(action);
    $('correction-description-label').hidden=action!=='requirement';
    $('points-label').hidden=action!=='create'&&action!=='duplicate';
    $('rule-fields').hidden=action!=='create';
    const createWindow=action==='create'&&$('kind').value==='fish_window';
    const copyWindow=action==='duplicate'&&chosen()?.kind==='fish_window';
    const filterKind=action==='create'?$('kind').value:action==='duplicate'&&chosen()?.event_filter?chosen().kind:'';
    $('target-label').hidden=createWindow||filteredEvents.has(filterKind);
    filterFields(filterKind);
    $('time-window').hidden=!(createWindow||copyWindow);
  }
  function options(){
    const kind=$('kind').value;
    $('target').replaceChildren(...types[kind][1].map(([id,label])=>new Option(label,id)));
    fields();
  }
  function fill(){
    const row=chosen(),action=$('action').value;
    const effectiveOrder=row&&(row.display_order||row.id*100);
    $('display-order').value=action==='edit'&&row?.display_order?row.display_order:'';
    $('display-order').placeholder=action==='edit'&&row?String(effectiveOrder):'Automatic';
    const orderHint='Lower numbers appear first in the addon. Leave blank for automatic order.';
    $('display-order-note').textContent=action==='duplicate'&&row?
      'Source achievement order '+effectiveOrder+'. '+orderHint:orderHint;
    if((action==='edit'||action==='duplicate')&&row){
      for(const key of ['title','objective','icon','minutes'])$(key).value=row[key];
      if(action==='duplicate'){
        $('title').value=row.title.length<=53?row.title+' (copy)':row.title;
        $('points').value=row.points;
        $('correction-goal').value=row.goal;
        if(row.event_filter)fillFilter(row.event_filter);
        if(row.kind==='fish_window'){
          $('start').value=clockTime(Math.floor(row.target/1440));
          $('end').value=clockTime(row.target%1440);
        }
      }
    }
    if(action==='requirement'){
      $('correction-goal').value=row?.goal||'';
      $('correction-description').value=row?.objective||'';
    }
    fields();
    correction();
  }
  function categoryOf(achievement){
    if(achievement.retired)return achievement.archived?'archived':'withheld';
    if(achievement.kind.startsWith('hunt_'))return 'hunt';
    if(achievement.kind==='visit'||achievement.kind==='boss')return achievement.kind;
    if(achievement.kind==='character_state'){
      if(achievement.target===2)return 'economy';
      if(achievement.target===5)return 'professions';
      return 'quest';
    }
    return 'fish';
  }
  function catalogueOrder(category){
    const order=row=>row.display_order||row.id*100;
    return definitions.filter(row=>categoryOf(row)===category)
      .sort((a,b)=>order(a)-order(b)||a.id-b.id).map(row=>row.id);
  }
  function sameOrder(a,b){
    return a.length===b.length&&a.every((id,index)=>id===b[index]);
  }
  function addNode(parent,tag,text,className){
    const node=document.createElement(tag);
    if(text!=null)node.textContent=text;
    if(className)node.className=className;
    parent.append(node);
    return node;
  }
  function actionButton(parent,text,label,callback,disabled=false){
    const button=addNode(parent,'button',text);
    button.type='button';
    button.setAttribute('aria-label',label);
    button.title=label;
    button.onclick=callback;
    button.disabled=disabled;
    return button;
  }
  function openEditor(id,action){
    $('action').value=action;
    $('definition').value=String(id);
    fields();fill();
    $('title').focus();
  }
  function move(category,base,id,index,offset){
    const order=[...(drafts.get(category)?.order||base)];
    const destination=index+offset;
    [order[index],order[destination]]=[order[destination],order[index]];
    saveDraftOrder(category,base,order);
    const arrow=$('order-'+id+(offset<0?'-up':'-down'));
    const opposite=$('order-'+id+(offset<0?'-down':'-up'));
    (arrow.disabled?opposite:arrow).focus();
  }
  function saveDraftOrder(category,base,order){
    if(sameOrder(order,base))drafts.delete(category);
    else drafts.set(category,{base,order});
    renderCatalogue();
  }
  function addDragHandle(actions,entry,category,id,title,rows,base){
    const handle=addNode(actions,'span','↕','order-drag-handle');
    handle.title='Drag '+title+' to reorder within '+categories[category];
    handle.setAttribute('aria-hidden','true');
    handle.draggable=true;
    handle.ondragstart=event=>{
      dragged={category,id};
      event.dataTransfer.effectAllowed='move';
      event.dataTransfer.setData('text/plain',String(id));
      entry.classList.add('order-dragging');
    };
    handle.ondragend=()=>{
      dragged=null;
      document.querySelectorAll('.order-drop-before,.order-drop-after,.order-dragging')
        .forEach(node=>node.classList.remove('order-drop-before','order-drop-after','order-dragging'));
    };
    function after(event){
      const rect=entry.getBoundingClientRect();
      return event.clientY>=rect.top+rect.height/2;
    }
    function canDrop(){
      return dragged?.category===category&&dragged.id!==id;
    }
    entry.ondragover=event=>{
      if(!canDrop())return;
      event.preventDefault();
      event.dataTransfer.dropEffect='move';
      entry.classList.toggle('order-drop-before',!after(event));
      entry.classList.toggle('order-drop-after',after(event));
    };
    entry.ondragleave=event=>{
      if(!entry.contains(event.relatedTarget))entry.classList.remove('order-drop-before','order-drop-after');
    };
    entry.ondrop=event=>{
      if(!canDrop())return;
      event.preventDefault();
      const moved=dragged.id;
      dragged=null;
      const order=rows.filter(candidate=>candidate!==moved);
      order.splice(order.indexOf(id)+(after(event)?1:0),0,moved);
      saveDraftOrder(category,base,order);
      $('order-'+moved+'-up')?.focus();
    };
  }
  async function queueOrder(category,draft){
    submittingOrder=true;
    renderCatalogue();
    try{
      await request('/api/chronicles/manage',{action:'reorder',category,before:draft.base,after:draft.order});
      drafts.delete(category);
      pendingOrders.set(category,draft.order);
      await load();
      report(categories[category]+' order queued for the next worldserver startup.');
    }catch(error){report(error.message);}
    finally{submittingOrder=false;renderCatalogue();}
  }
  function renderCatalogue(){
    const list=$('management-catalogue');
    list.replaceChildren();
    const selected=$('catalogue-filter').value;
    const lookup=new Map(definitions.map(row=>[row.id,row]));
    for(const [category,label] of Object.entries(categories)){
      if(selected&&selected!==category)continue;
      const base=catalogueOrder(category);
      if(!base.length)continue;
      const candidate=drafts.get(category);
      if(candidate&&!sameOrder(base,candidate.base))drafts.delete(category);
      const draft=drafts.get(category);
      const pending=pendingOrders.has(category);
      const queued=pendingOrders.get(category);
      const rows=queued&&queued.length===base.length&&queued.every(id=>base.includes(id))?queued:(draft?.order||base);
      const reorderable=canPublish&&!pending&&!submittingOrder&&category!=='withheld';
      const group=addNode(list,'section',null,'chronicle-book-catalogue');
      const heading=addNode(group,'div',null,'order-heading');
      addNode(heading,'h3',label);
      if(pending)addNode(heading,'small','Order queued');
      if(draft){
        actionButton(heading,'Reset','Reset '+label+' order',()=>{drafts.delete(category);renderCatalogue();},!reorderable);
        actionButton(heading,'Queue order','Queue '+label+' order',()=>queueOrder(category,draft),!reorderable);
      }
      const entries=addNode(group,'ol',null,'order-list');
      for(const [index,id] of rows.entries()){
        const row=lookup.get(id);
        const entry=addNode(entries,'li',null,'achievement-row');
        const main=addNode(entry,'div',null,'achievement-main');
        const tile=addNode(main,'span','✦','achievement-icon');
        tile.setAttribute('aria-hidden','true');
        if(/^[\w_]+$/.test(row.icon||'')){
          const icon=document.createElement('img');
          icon.alt='';
          icon.addEventListener('load',()=>tile.replaceChildren(icon),{once:true});
          icon.src='/icons/'+encodeURIComponent(row.icon.toLowerCase())+'.jpg';
        }
        const name=addNode(main,'div',null,'achievement-name');
        addNode(name,'h3',row.title);
        addNode(name,'p',row.objective);
        if(category==='withheld')addNode(name,'small','Unavailable in the addon','achievement-tags');
        const points=addNode(main,'div',null,'achievement-points');
        addNode(points,'strong',row.points);
        addNode(points,'span','points');
        const actions=addNode(main,'div',null,'order-actions');
        actionButton(actions,'Edit','Edit '+row.title,()=>openEditor(id,'edit'));
        actionButton(actions,'Duplicate','Duplicate '+row.title,()=>openEditor(id,'duplicate'));
        if(reorderable&&rows.length>1)addDragHandle(actions,entry,category,id,row.title,rows,base);
        if(category!=='withheld'&&rows.length>1){
          actionButton(actions,'↑','Move '+row.title+' up',()=>move(category,base,id,index,-1),
            !reorderable||index===0).id='order-'+id+'-up';
          actionButton(actions,'↓','Move '+row.title+' down',()=>move(category,base,id,index,1),
            !reorderable||index===rows.length-1).id='order-'+id+'-down';
        }
      }
    }
  }
  async function load(){
    try{
      const data=await request('/api/chronicles/manage');
      definitions=data.definitions;
      pendingOrders=new Map(data.requests.filter(item=>item.action==='reorder'&&item.status==='pending')
        .map(item=>[item.category,(item.ordering.split(':')[1]||'').split(',').map(Number)]));
      const filter=$('catalogue-filter'),selectedCategory=filter.value;
      filter.replaceChildren(new Option('All categories',''),...Object.entries(categories)
        .filter(([category])=>definitions.some(row=>categoryOf(row)===category))
        .map(([category,label])=>new Option(label,category)));
      if([...filter.options].some(option=>option.value===selectedCategory))filter.value=selectedCategory;

      const selected=$('definition').value;
      $('definition').replaceChildren(...definitions.map(d=>new Option(d.title+(d.archived?' (archived)':d.retired?' (withheld)':''),d.id)));
      if(definitions.some(d=>String(d.id)===selected))$('definition').value=selected;
      const list=$('history');list.replaceChildren();
      const newest=data.requests.find(item=>item.status==='pending');
      for(const item of data.requests){
        const entry=document.createElement('li');
        for(const [tag,value] of [['time',String(item.when).slice(0,19)+' UTC'],['strong',item.title||'Achievement '+item.definition_id],['span',(item.action==='retire'?'archive':item.action)+' · '+(item.result==='Cancelled in Journey Hub'?'cancelled':item.status)],['span',item.result]]){
          const cell=document.createElement(tag);cell.textContent=value;entry.append(cell);
        }
        if(data.canPublish&&item===newest){
          const cancel=actionButton(entry,'Cancel pending change','Cancel most recent pending change',async()=>{
            cancel.disabled=true;
            try{
              await request('/api/chronicles/manage',{action:'cancel',request_id:item.id});
              await load();
              report('Pending change cancelled.');
            }catch(error){cancel.disabled=false;report(error.message);}
          });
        }
        list.append(entry);
      }
      if(!data.requests.length){const entry=document.createElement('li');entry.textContent='No catalogue changes recorded.';list.append(entry);}
      $('manage-content').hidden=false;canPublish=data.canPublish;
      if(data.canSync)showSync();
      renderCatalogue();
      report(data.canPublish?'':'The catalogue writer is unavailable on this Hub.');
      fill();
    }catch(error){
      $('manage-content').hidden=true;
      report(error.message);
    }
  }
  function clockTime(minutes){
    return [Math.floor(minutes/60),minutes%60].map(part=>String(part).padStart(2,'0')).join(':');
  }
  function windowTarget(){
    const start=minutes($('start').value),end=minutes($('end').value);
    if(start===end)throw Error('Choose different start and end times.');
    return start*1440+end;
  }
  function minutes(value){
    if(!/^\d\d:\d\d$/.test(value))throw Error('Enter both times.');
    const [hours,min]=value.split(':').map(Number);
    return hours*60+min;
  }
  $('definition-form').onsubmit=async event=>{
    event.preventDefault();
    const button=$('queue');
    button.disabled=true;
    try{
      const action=$('action').value,payload={action};
      if(action!=='create')payload.definition_id=Number($('definition').value);
      if(['create','edit','duplicate'].includes(action)){
        for(const key of ['title','objective','icon'])payload[key]=$(key).value;
        payload.minutes=Number($('minutes').value);
        payload.display_order=Number($('display-order').value);
      }
      if(action==='requirement'){
        const row=chosen();
        if(!row||!correctionTypes.has(row.kind))throw Error('Choose an achievement with an editable threshold.');
        payload.goal=Number($('correction-goal').value);
        payload.expected_revision=row.revision;
        payload.objective=$('correction-description').value.trim();
        if(payload.goal===row.goal)throw Error('Enter a different threshold.');
      }
      if(action==='duplicate'){
        const row=chosen();
        if(!row)throw Error('Choose an achievement to copy.');
        payload.goal=Number($('correction-goal').value);
        payload.points=Number($('points').value);
        payload.expected_revision=row.revision;
        if(row.event_filter){
          const eventFilter=selector(row.kind);
          if(eventFilter!==row.event_filter){
            Object.assign(payload,{action:'create',kind:row.kind,target:0,event_filter:eventFilter});
            delete payload.definition_id;
            delete payload.expected_revision;
          }
        }
        if(row.kind==='fish_window'){
          const target=windowTarget();
          if(target!==row.target){
            // A different window is a fresh fishing rule with no source progress.
            payload.action='create';
            payload.kind=row.kind;
            payload.target=target;
            delete payload.definition_id;
            delete payload.expected_revision;
          }
        }
      }
      if(action==='create'){
        payload.kind=$('kind').value;
        payload.goal=Number($('goal').value);
        payload.points=Number($('points').value);
        payload.target=payload.kind==='fish_window'?windowTarget():Number($('target').value);
        if(filteredEvents.has(payload.kind))payload.event_filter=selector(payload.kind);
      }
      await request('/api/chronicles/manage',payload);
      await load();
      report('Change queued for the next worldserver startup.');
    }catch(error){correction();report(error.message);}
  };
  for(const [kind,[label]] of Object.entries(types))$('kind').add(new Option(label,kind));
  $('kind').onchange=options;
  $('action').onchange=()=>{fields();fill();};
  $('definition').onchange=fill;
  $('correction-goal').oninput=correction;
  $('manage-refresh').onclick=load;
  $('catalogue-filter').onchange=renderCatalogue;
  $('catalogue-create').onclick=()=>{
    $('action').value='create';
    for(const key of ['title','objective','display-order'])$(key).value='';
    fields();fill();
    $('title').focus();
  };
  options();
  request('/api/session').then(session=>{token=session.token;return load();}).catch(error=>report(error.message));
})();
