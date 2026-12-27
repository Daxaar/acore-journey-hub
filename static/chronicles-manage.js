'use strict';
(() => {
  const $=id=>document.getElementById(id);
  const types={
    fish:['Fish caught',[[0,'Anywhere'],[38,'Loch Modan']]],
    fish_total:['Lifetime fish',[[0,'Anywhere']]],
    fish_zones:['Different fishing zones',[[0,'Anywhere']]],
    fish_species:['Different fish items',[[0,'Anywhere']]],
    fish_window:['Fish caught in a time window',[]],
    fish_junk:['Fishing junk',[[0,'Anywhere']]],
    fish_filtered:['Fish caught with zone or item filters',[]],
    hunt_count:['Defeat outdoor creatures',[]],
    hunt_distinct:['Defeat different outdoor creatures',[]],
    pvp_kill:['PvP kills, streaks & honorable kills',[]],
    pvp_duel:['PvP duel victories',[]],
    pvp_match:['Battlegrounds, arenas & Wintergrasp',[]],
    pvp_milestone:['PvP milestone (HKs + BG wins)',[]],
    pvp_objective:['World PvP objectives, loot & raids',[]],
    recipe_collection:['Crafting Recipe Collection',[]],
    crafted_item:['Crafted Items by Profession',[]],
    instance_clear:['Dungeon or raid clear challenge',[]],
    meta:['Meta-Achievement (earn listed achievements)',[[3,'Dungeons & Raids'],[1,'Fishing'],[2,'Exploration'],[4,'Combat & Hunting'],[5,'PvP'],[6,'Progression'],[7,'Commerce'],[8,'Professions']]],
    character_state:['Saved character progress',[[1,'Level'],[2,'Gold held'],[3,'Played days'],[4,'Distinct quests'],[5,'Lowest base Fishing, Cooking and First Aid skill'],[6,'Lifetime honorable kills']]]
  };
  const metaCategories={1:'fish',2:'visit',3:'boss',4:'hunt',5:'pvp',6:'quest',7:'economy',8:'professions'};
  const categories={fish:'Fishing',visit:'Exploration',boss:'Dungeons & Raids',hunt:'Combat & Hunting',pvp:'PvP',quest:'Progression',
    economy:'Commerce',professions:'Professions',archived:'Archived',withheld:'Withheld'};
  const drafts=new Map();
  let pendingOrders=new Map();
  let submittingOrder=false;
  let dragged=null;
  let selectedCategory='';
  let progressCheckSeq=0, progressLoading=false, progressError="";
  let token='', definitions=[], groups=[], canPublish=false;
  const correctionTypes = new Set([...Object.keys(types).filter(k=>k!=='pvp_milestone'),'fish_filtered']);
  const {filteredEvents,fillFilter,filterFields,selector,resetEventFilters,syncMilestoneGoal,setKillClassMask,setRecipeCatalogue,updateRecipeHint,
    setCraftedCatalogue,isCraftedBySkill,
    setInstanceCatalogue,populateInstanceSelect,populateInstanceDifficulties,setInstanceClassMask,selectFinalBossOnly,clearBossSelection,syncInstanceLevelControls,updateInstanceHint,
    setMetaDefinitions,renderMetaChildren,clearMetaSelection,matchMetaGoalToCount,updateMetaHint} =
    chroniclesCriteria($,isFullEdit);
  const recipePicker=typeof window!=='undefined'&&window.chroniclesRecipePicker?
    window.chroniclesRecipePicker($,{request,onApply:()=>updateRecipeHint(true)}):{clearCache(){},close(){}};
  let craftedPreviewSeq=0;
  let craftedPreviewTimer=null;
  const craftedItemPicker=typeof window!=='undefined'&&window.chroniclesCraftedItemPicker?
    window.chroniclesCraftedItemPicker($,{request,onSelect:item=>refreshCraftedPreview(item)}):{clearCache(){},close(){},getCachedItem(){return null;}};
  function renderCraftedPreviewState(kind,text,item){
    const box=$('crafted-item-preview');
    if(!box)return;
    box.replaceChildren();
    box.className='crafted-item-preview'+(kind==='error'?' is-error':kind==='ok'?' is-ok':'');
    if(item&&item.icon){
      const img=document.createElement('img');
      img.src='/icons/'+encodeURIComponent(item.icon)+'.jpg';
      img.alt='';
      img.width=20;
      img.height=20;
      img.className='crafted-picker-icon';
      box.append(img);
    }
    if(item&&item.name){
      const strong=document.createElement('strong');
      strong.textContent=item.name;
      if(item.quality!=null)strong.className='q-'+item.quality;
      box.append(strong,document.createTextNode(' '));
    }
    const span=document.createElement('span');
    span.textContent=text;
    box.append(span);
  }
  async function refreshCraftedPreview(knownItem=null){
    const box=$('crafted-item-preview');
    if(!box)return;
    const seq=++craftedPreviewSeq;
    const skill=Number($('crafted-profession')?.value)||202;
    const profSelect=$('crafted-profession');
    const profName=profSelect?.options?.[profSelect.selectedIndex]?.text||('Skill #'+skill);
    const raw=String($('crafted-item-id')?.value||'').trim();
    if(!raw||raw==='0'){
      const extra=skill===333?' Enchanting vellum scrolls count; direct gear enchants do not.':'';
      renderCraftedPreviewState('info','Counts any item crafted under '+profName+' (multi-yield & specialization procs count per item produced).'+extra);
      return;
    }
    if(!/^\d{1,10}$/.test(raw)||Number(raw)>4294967295){
      renderCraftedPreviewState('error','Enter a valid numeric item ID (or leave blank for any item).');
      return;
    }
    const itemId=Number(raw);
    const allowed=isCraftedBySkill(skill,itemId);
    const cached=knownItem&&Number(knownItem.item_id||knownItem.id)===itemId?knownItem:craftedItemPicker.getCachedItem(skill,itemId);
    if(cached&&allowed){
      const min=Number(cached.min_yield)||1,max=Number(cached.max_yield)||min;
      const y=min===max?('×'+min):('×'+min+'–'+max);
      renderCraftedPreviewState('ok','(#'+itemId+' · '+y+'/cast'+(cached.is_vellum?' · Vellum scroll':'')+')',cached);
      return;
    }
    renderCraftedPreviewState(allowed?'info':'error',allowed?('Looking up item #'+itemId+'…'):('Item #'+itemId+' is not crafted by '+profName+' — looking up item…'));
    try{
      const resp=await request('/api/item-tooltip?id='+encodeURIComponent(itemId));
      if(seq!==craftedPreviewSeq)return;
      const item=resp&&resp.item?resp.item:null;
      if(!allowed){
        const label=item&&item.name?(item.name+' (#'+itemId+')'):('Item #'+itemId);
        renderCraftedPreviewState('error',label+' is not crafted by '+profName+' and will be rejected. Pick an item produced by '+profName+'.',item);
      }else if(item){
        renderCraftedPreviewState('ok','(#'+itemId+' · '+profName+')',item);
      }else{
        renderCraftedPreviewState('error','Item #'+itemId+' was not found on this realm.');
      }
    }catch(_){
      if(seq!==craftedPreviewSeq)return;
      if(!allowed){
        renderCraftedPreviewState('error','Item #'+itemId+' is not crafted by '+profName+' and will be rejected.');
      }else{
        renderCraftedPreviewState('error','Item #'+itemId+' was not found on this realm.');
      }
    }
  }
  function scheduleCraftedPreview(){
    if(craftedPreviewTimer)clearTimeout(craftedPreviewTimer);
    craftedPreviewTimer=setTimeout(()=>refreshCraftedPreview(),180);
  }
  $('event-zone').onchange=()=>fields();
  function chosen(){return definitions.find(item=>String(item.id)===$('definition').value);}
  function isLegacyRow(row){
    return Boolean(row&&(!types[row.kind]||(row.kind==='fish_filtered'&&!row.event_filter&&row.has_catch_filter)));
  }
  function isFullEdit(){
    const row=chosen();
    return $('action').value==='edit'&&!!row&&!row.has_progress&&!progressLoading&&!progressError;
  }
  function populateTargets(kind){
    $('target').replaceChildren(...(types[kind]?.[1]||[]).map(([id,label])=>new Option(label,id)));
  }
  function syncKindDropdown(row,fullEdit){
    const picker=$('kind');
    const existing=picker.querySelector('option[value="__legacy__"]');
    if(existing)existing.remove();
    if(fullEdit&&isLegacyRow(row)){
      const label=row.kind==='fish_filtered'?'Current multi-filter fishing rule':'Current fixed criterion ('+row.kind+')';
      picker.insertBefore(new Option(label,'__legacy__'),picker.firstChild);
    }
  }
  function populateRuleFromRow(row){
    syncKindDropdown(row,true);
    if(isLegacyRow(row)){
      $('kind').value='__legacy__';
      $('goal').value=row.goal;
      $('points').value=row.points;
      return;
    }
    $('kind').value=row.kind;
    populateTargets(row.kind);
    if(types[row.kind]?.[1]?.length)$('target').value=String(row.target);
    $('goal').value=row.goal;
    $('points').value=row.points;
    if(row.kind==='fish_window'){
      $('start').value=clockTime(Math.floor(row.target/1440));
      $('end').value=clockTime(row.target%1440);
    }
    if(filteredEvents.has(row.kind))fillFilter(row.event_filter,row.kind);
  }
  function updateProgressNote(row){
    const note=$('edit-progress-note');
    if($('action').value!=='edit'||!row){
      note.hidden=true;
      note.className='';
      note.textContent='';
      return;
    }
    note.hidden=false;
    if(progressLoading){
      note.className='';
      note.textContent='Checking character progress…';
    }else if(progressError){
      note.className="progress-locked";
      note.textContent=progressError;
    }else if(row.has_progress){
      note.className='progress-locked';
      note.textContent='Character progress exists for this achievement, so its requirements and criteria cannot be edited directly. You can still update its display details here, or use Duplicate as draft to create an updated copy and optionally archive this one.';
    }else{
      note.className='progress-open';
      note.textContent='No character progress exists — all fields, criteria and points can be edited directly.';
    }
  }
  async function refreshEditProgress(id,populatedFull){
    const seq=++progressCheckSeq;
    progressError='';
    progressLoading=true;
    fields();
    correction();
    try{
      const live=await request('/api/chronicles/manage/progress?id='+encodeURIComponent(id));
      if(seq!==progressCheckSeq||$('action').value!=='edit'||String(id)!==$('definition').value)return;
      const row=definitions.find(item=>item.id===Number(id));
      if(!row||live.definition_id!==row.id||live.revision!==row.revision)
        throw Error('This achievement changed. Refresh the catalogue before editing it.');
      row.has_progress=!!live.has_progress;
      row.has_catch_filter=!!live.has_catch_filter;
      progressLoading=false;
      if(row&&!row.has_progress&&!populatedFull)populateRuleFromRow(row);
      else if(row&&row.has_progress)syncKindDropdown(row,false);
      fields();
      correction();
    }catch(error){
      if(seq!==progressCheckSeq)return;
      progressError=error.message||"Refresh the catalogue to retry.";
      progressLoading=false;
      fields();
      correction();
      report(error.message);
    }
  }
  function correction(){
    const row=chosen(),action=$('action').value, changing=action==='requirement', copying=action==='duplicate';
    const supported=row&&correctionTypes.has(row.kind);
    const goal=Number($('correction-goal').value);
    $('correction-goal').disabled=copying&&!supported;
    $('queue').disabled=!canPublish||progressLoading||!!progressError||((changing||copying)&&(!row||!Number.isInteger(goal)||goal<1||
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
    const allLabel=document.createElement('label');
    const selectAll=document.createElement('input');
    selectAll.type='checkbox';
    allLabel.append(selectAll,document.createTextNode(' Select all'));
    allLabel.hidden=true;
    const list=document.createElement('div');
    const message=document.createElement('p');
    message.setAttribute('role','status');
    const send=document.createElement('button');
    send.type='button';
    send.textContent='Sync to A3';
    const orderNote=document.createElement('p');
    send.hidden=true;
    section.append(heading,review,orderNote,message,allLabel,list,send);
    $('manage-content').prepend(section);
    let snapshot;
    const selectable=()=>list.querySelectorAll('input:enabled');
    const selected=()=>Array.from(list.querySelectorAll('input:checked'),box=>Number(box.value));
    function checkSelection(){
      const ids=new Set(selected());
      const available=selectable().length;
      allLabel.hidden=!available;
      selectAll.checked=available>0&&ids.size===available;
      selectAll.indeterminate=ids.size>0&&ids.size<available;
      const rows=snapshot.changes.filter(change=>ids.has(change.id));
      const baseActions=(snapshot.orders?.length||0)+(snapshot.groupPreActions?.length||0)+(snapshot.groupPostActions?.length||0);
      const count=rows.reduce((n,row)=>n+row.actions.length,baseActions);
      // The A2 encoder separates adjacent actions with a comma and space.
      const bytes=rows.reduce((n,row)=>n+row.actionBytes,snapshot.emptyBytes)+2*Math.max(0,rows.length+(baseActions?1:0)-1);
      const over=bytes>snapshot.maxBytes||count>128;
      message.textContent=(over?'Select fewer changes. ':'')+
        bytes+' / '+snapshot.maxBytes+' bytes, '+count+' / 128 requests.';
      send.disabled=review.disabled||snapshot.pending||!count||over;
      return !send.disabled;
    }
    selectAll.addEventListener('change',()=>{
      for(const box of selectable())box.checked=selectAll.checked;
      checkSelection();
    });
    list.addEventListener('change',checkSelection);
    async function refresh(){
      review.disabled=true;
      send.hidden=true;
      allLabel.hidden=true;
      list.replaceChildren();
      orderNote.textContent='';
      try {
        snapshot=await request('/api/chronicles/sync');
        const groupChanges=(snapshot.groupPreActions?.length||0)+(snapshot.groupPostActions?.length||0);
        if(snapshot.orderCount)orderNote.textContent='Sync will automatically apply A2 ordering to '+
          snapshot.orderCount+' existing achievement'+(snapshot.orderCount===1?'':'s')+
          ' on A3 at its next worldserver startup. No selection is needed for ordering.';
        if(snapshot.groupDetails?.length)orderNote.textContent+=(orderNote.textContent?' ':'')+
          'Series updates included: '+snapshot.groupDetails.join('; ')+'.';
        if(snapshot.queuedOrders)orderNote.textContent+=' The review includes the order queued on A2, which still needs applying on A2.';
        if(snapshot.waitingForA2)orderNote.textContent+=' Other pending A2 changes can sync after A2 applies them.';
        message.textContent=snapshot.pending?'A3 has changes queued for its next worldserver startup.':
          snapshot.changes.length?'Choose the catalogue changes to queue on A3.':
          groupChanges?'Series changes are ready to sync to A3.':'No further changes to sync.';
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
        send.hidden=snapshot.pending||(!snapshot.orderCount&&!groupChanges&&!snapshot.changes.some(change=>!change.error));
        review.disabled=false;
        if(!send.hidden)checkSelection();
      } catch(error){message.textContent=error.message;}
      finally {review.disabled=false;}
    }
    review.addEventListener('click',refresh);
    send.addEventListener('click',async()=>{
      if(!checkSelection())return;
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
    const row=chosen();
    const fullEdit=isFullEdit();
    const selectedKind=$('kind').value;
    const legacySelected=fullEdit&&selectedKind==='__legacy__';
    $('pick-label').hidden=action==='create';
    const showDisplay=['create','edit','duplicate'].includes(action);
    $('display-fields').hidden=$('display-order-label').hidden=$('display-order-note').hidden=!showDisplay;
    $('correction-label').hidden=$('correction-note').hidden=!['requirement','duplicate'].includes(action);
    $('correction-description-label').hidden=action!=='requirement';
    $('points-label').hidden=!(action==='create'||action==='duplicate'||fullEdit);
    $('rule-fields').hidden=!(action==='create'||fullEdit);
    $('goal').parentElement.hidden=legacySelected;
    const editOrCreate=action==='create'||(fullEdit&&!legacySelected);
    const createWindow=editOrCreate&&selectedKind==='fish_window';
    const copyWindow=action==='duplicate'&&row?.kind==='fish_window';
    const filterKind=editOrCreate?selectedKind:action==='duplicate'&&row?.event_filter?row.kind:'';
    $('target-label').hidden=legacySelected||createWindow||(filteredEvents.has(filterKind)&&selectedKind!=='meta')||!(types[selectedKind]?.[1]?.length);
    filterFields(filterKind);
    if(filterKind==='crafted_item')refreshCraftedPreview();
    $('time-window').hidden=!(createWindow||copyWindow);
    updateProgressNote(row);
  }
  function options(){
    const kind=$('kind').value;
    if(kind!=='__legacy__'){
      populateTargets(kind);
      const row=chosen();
      if(isFullEdit()&&row&&kind===row.kind){
        if(types[kind]?.[1]?.length)$('target').value=String(row.target);
        $('goal').value=row.goal;
        if(kind==='fish_window'){
          $('start').value=clockTime(Math.floor(row.target/1440));
          $('end').value=clockTime(row.target%1440);
        }
        if(filteredEvents.has(kind))fillFilter(row.event_filter,kind);
      }else{
        resetEventFilters(kind);
        syncMilestoneGoal();
      }
    }
    refreshPlacement();
    fields();
    correction();
  }
  function fill(checkLive=false){
    const row=chosen(),action=$('action').value;
    if(action!=='edit'){progressCheckSeq++;progressLoading=false;progressError='';}
    const effectiveOrder=row&&(row.display_order||row.id*100);
    $('display-order').value=action==='edit'&&row?.display_order?row.display_order:'';
    $('display-order').placeholder=action==='edit'&&row?String(effectiveOrder):'Automatic';
    refreshPlacement();
    const orderHint=(action==='edit'?'':'Choose a position or enter a number. ')+
      'Lower numbers appear first. Leave blank for automatic order.';
    $('display-order-note').textContent=action==='duplicate'&&row?
      'Source achievement order '+effectiveOrder+'. '+orderHint:orderHint;
    let populatedFull=false;
    if(action!=='edit')syncKindDropdown(row,false);
    if((action==='edit'||action==='duplicate')&&row){
      for(const key of ['title','objective','icon','minutes'])$(key).value=row[key];
      if($('group-id'))$('group-id').value=String(row.group_id||0);
      if(action==='edit'){
        if(!row.has_progress){
          populateRuleFromRow(row);
          populatedFull=true;
        }else{
          syncKindDropdown(row,false);
        }
      }
      if(action==='duplicate'){
        $('title').value=row.title.length<=53?row.title+' (copy)':row.title;
        $('points').value=row.points;
        $('correction-goal').value=row.goal;
        if(row.event_filter)fillFilter(row.event_filter,row.kind);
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
    if(checkLive&&action==='edit'&&row)refreshEditProgress(row.id,populatedFull);
  }
  function categoryOf(achievement){
    if(achievement.retired)return achievement.archived?'archived':'withheld';
    if(achievement.kind.startsWith('hunt_'))return 'hunt';
    if(achievement.kind.startsWith('pvp_'))return 'pvp';
    if(achievement.kind==='recipe_collection'||achievement.kind==='crafted_item')return 'professions';
    if(achievement.kind==='instance_clear')return 'boss';
    if(achievement.kind==='meta')return metaCategories[achievement.target]||'boss';
    if(achievement.kind==='visit'||achievement.kind==='boss')return achievement.kind;
    if(achievement.kind==='character_state'){
      if(achievement.target===2)return 'economy';
      if(achievement.target===5)return 'professions';
      if(achievement.target===6)return 'pvp';
      return 'quest';
    }
    return 'fish';
  }
  function catalogueOrder(category){
    const order=row=>row.display_order||row.id*100;
    return definitions.filter(row=>categoryOf(row)===category)
      .sort((a,b)=>order(a)-order(b)||a.id-b.id).map(row=>row.id);
  }
  function refreshPlacement(){
    const action=$('action').value;
    const picker=$('place-before');
    const active=action==='create'||action==='duplicate';
    $('place-label').hidden=!active;
    if(picker.value&&active)$('display-order').value='';
    picker.replaceChildren(new Option('Automatic or custom number',''));
    if(!active)return;
    const source=action==='duplicate'?chosen():{kind:$('kind').value,target:Number($('target').value)};
    if(!source?.kind)return;
    const group=categoryOf({...source,retired:false});
    const rows=new Map(definitions.map(r=>[r.id,r]));
    const base=catalogueOrder(group);
    const queued=pendingOrders.get(group);
    const ids=queued||base;
    if(queued&&(ids.length!==base.length||!ids.every(id=>base.includes(id))))return;
    let slots=base.map(id=>rows.get(id).display_order||id*100);
    if(queued&&new Set(slots).size!==slots.length)slots=base.map((_,i)=>(i+1)*100);
    ids.forEach((id,i)=>{
      const low=i?slots[i-1]:0, high=slots[i];
      // A new ID sorts after existing IDs at an equal position.
      const position=Math.floor((low+high)/2);
      const option=new Option(rows.get(id).title,String(position));
      option.disabled=!position||position>=high;
      picker.add(option);
    });
    if(slots.length){
      const last=slots[slots.length-1];
      picker.add(new Option('End of '+categories[group],String(Math.min(last+100,10000000))));
    }
  }
  $('place-before').onchange=()=>{$('display-order').value=$('place-before').value;};
  $('display-order').oninput=()=>{$('place-before').value='';};
  $('target').addEventListener('change',refreshPlacement);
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
    fill(action==='edit');
    $('definition-form').scrollIntoView({behavior:'smooth',block:'nearest'});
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
      report(categories[category]+' order queued. Select Apply changes now to publish on A2.');
    }catch(error){report(error.message);}
    finally{submittingOrder=false;renderCatalogue();}
  }
  function renderCatalogue(){
    const nav=$('catalogue-categories');
    const available=Object.entries(categories).filter(([category])=>definitions.some(row=>categoryOf(row)===category));
    if(selectedCategory&&!available.some(([category])=>category===selectedCategory))selectedCategory='';
    nav.replaceChildren();
    for(const [key,label] of [['','All'],...available]){
      const count=key?definitions.filter(row=>categoryOf(row)===key).length:definitions.length;
      const b=addNode(nav,'button',label);
      b.type='button';
      b.setAttribute('aria-pressed',String(key===selectedCategory));
      addNode(b,'small',String(count));
      b.onclick=()=>{selectedCategory=key;renderCatalogue();nav.querySelector('[aria-pressed="true"]')?.focus();};
    }
    $('catalogue-pane-title').textContent=selectedCategory?categories[selectedCategory]:'All categories';
    const list=$('management-catalogue');
    list.replaceChildren();
    const lookup=new Map(definitions.map(row=>[row.id,row]));
    for(const [category,label] of available){
      if(selectedCategory&&selectedCategory!==category)continue;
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
      if(!selectedCategory||pending||draft){
        const heading=addNode(group,'div',null,'order-heading');
        if(!selectedCategory)addNode(heading,'h3',label);
        if(pending)addNode(heading,'small','Order queued');
        if(draft){
          actionButton(heading,'Reset','Reset '+label+' order',()=>{drafts.delete(category);renderCatalogue();},!reorderable);
          actionButton(heading,'Queue order','Queue '+label+' order',()=>queueOrder(category,draft),!reorderable);
        }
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
        const grp=row.group_id?groups.find(g=>g.id===row.group_id):null;
        if(grp)addNode(name,'small',(grp.series_mode==='chain'?'Chain: ':'Series: ')+grp.title,'achievement-tags');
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
  let applying=false;
  function showPublication(data){
    const button=$('apply-live'),status=$('apply-state');
    const pending=data.requests.filter(row=>row.status==='pending').map(row=>row.id);
    button.disabled=applying||!data.canPublish||!data.live||data.live.state==='running'||!pending.length;
    status.textContent=!data.live?'Live apply unavailable. Queued changes will apply at startup.':
      data.live.state==='running'?'Applying changes on A2...':
      pending.length?pending.length+' queued on A2. Review Recent changes before applying.':'No queued changes on A2.';
    button.onclick=async()=>{
      if(button.disabled||applying)return;
      applying=true;
      button.disabled=true;
      status.textContent='Applying changes on A2...';
      let message;
      try{
        const result=await request('/api/chronicles/manage',{action:'apply',pending});
        message=result.applied+' applied on A2.'+(result.rejected?' '+result.rejected+' rejected. See Recent changes.':'');
      }catch(error){message=error.message;}
      finally{applying=false;}
      await load();
      status.textContent=message;
    };
  }
  function renderSeries(){
    const list=$('series-list');
    if(!list)return;
    list.replaceChildren();
    const grpSelect=$('group-id');
    if(grpSelect){
      const cur=grpSelect.value;
      grpSelect.replaceChildren(new Option('None (ungrouped)','0'));
      for(const g of groups)grpSelect.add(new Option(g.title+' ('+(categories[g.category]||g.category)+(g.series_mode==='chain'?' · chain':'')+')',String(g.id)));
      if([...grpSelect.options].some(o=>o.value===cur))grpSelect.value=cur;
    }
    const metaSelect=$('series-meta');
    if(metaSelect){
      const cur=metaSelect.value;
      metaSelect.replaceChildren(new Option('None','0'));
      for(const d of definitions.filter(x=>x.kind==='meta'&&!x.retired))metaSelect.add(new Option('#'+d.id+' '+d.title,String(d.id)));
      if([...metaSelect.options].some(o=>o.value===cur))metaSelect.value=cur;
    }
    const pick=$('series-pick');
    if(pick){
      const cur=pick.value;
      pick.replaceChildren(...groups.map(g=>new Option('#'+g.id+' '+g.title,String(g.id))));
      if(groups.some(g=>String(g.id)===cur))pick.value=cur;
    }
    if(!groups.length){
      const li=document.createElement('li');
      li.textContent='No series or chains configured yet.';
      list.append(li);
      return;
    }
    for(const g of groups){
      const li=addNode(list,'li',null,'series-manage-row');
      const info=addNode(li,'div');
      addNode(info,'strong',g.title+' ('+(g.series_mode==='chain'?'Chain':'Series')+')');
      const metaDef=g.meta_definition_id?definitions.find(d=>d.id===g.meta_definition_id):null;
      const count=definitions.filter(d=>d.group_id===g.id&&!d.retired).length;
      const metaLabel=metaDef?' · Meta: '+metaDef.title:'';
      addNode(info,'small',(categories[g.category]||g.category)+' · '+count+' achievements'+metaLabel+(g.subtitle?' · '+g.subtitle:''));
      const actions=addNode(li,'div',null,'order-actions');
      actionButton(actions,'Edit','Edit '+g.title,()=>{
        $('series-action').value='group_edit';
        $('series-pick').value=String(g.id);
        fillSeriesForm();
        $('series-form').scrollIntoView({behavior:'smooth',block:'nearest'});
      },!canPublish);
      actionButton(actions,'Delete','Delete '+g.title,async()=>{
        if(!canPublish)return;
        try{
          await request('/api/chronicles/manage',{action:'group_delete',group_id:g.id});
          await load();
          report('Series delete queued. Select Apply changes now to publish on A2.');
        }catch(error){report(error.message);}
      },!canPublish);
    }
  }
  function fillSeriesForm(){
    if(!$('series-action'))return;
    const editing=$('series-action').value==='group_edit';
    $('series-pick-label').hidden=!editing;
    if(editing){
      const g=groups.find(x=>String(x.id)===$('series-pick').value);
      if(g){
        $('series-category').value=g.category;
        $('series-title').value=g.title;
        $('series-subtitle').value=g.subtitle||'';
        $('series-mode').value=g.series_mode||'set';
        $('series-meta').value=String(g.meta_definition_id||0);
        $('series-icon').value=g.icon||'';
        $('series-order').value=g.display_order||'';
      }
    }
  }
  async function load(){
    try{
      const data=await request('/api/chronicles/manage');
      definitions=data.definitions;
      groups=data.groups||[];
      setRecipeCatalogue(data.recipeCatalogue);
      setCraftedCatalogue(data.craftedCatalogue);
      setInstanceCatalogue(data.instanceCatalogue);
      setMetaDefinitions(definitions);
      showPublication(data);
      pendingOrders=new Map(data.requests.filter(item=>item.action==='reorder'&&item.status==='pending')
        .map(item=>[item.category,(item.ordering.split(':')[1]||'').split(',').map(Number)]));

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
      renderSeries();
      fillSeriesForm();
      renderCatalogue();
      report(data.canPublish?'':'The catalogue writer is unavailable on this Hub.');
      fill(true);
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
    if(!canPublish||progressLoading||progressError)return;
    const button=$('queue');
    button.disabled=true;
    try{
      const action=$('action').value,payload={action};
      if(action!=='create')payload.definition_id=Number($('definition').value);
      if(['create','edit','duplicate'].includes(action)){
        for(const key of ['title','objective','icon'])payload[key]=$(key).value;
        payload.minutes=Number($('minutes').value);
        payload.display_order=Number($('display-order').value);
        if($('group-id'))payload.group_id=Number($('group-id').value)||0;
      }
      if(action==='edit'&&isFullEdit()){
        const row=chosen();
        payload.expected_revision=row.revision;
        payload.points=Number($('points').value);
        const selectedKind=$('kind').value;
        if(selectedKind==='__legacy__'){
          payload.kind=row.kind;
          payload.target=row.target;
          payload.goal=row.goal;
        }else{
          payload.kind=selectedKind;
          payload.goal=Number($('goal').value);
          payload.target=selectedKind==='fish_window'?windowTarget():Number($('target').value);
          if(filteredEvents.has(selectedKind))payload.event_filter=selector(selectedKind,payload.goal);
        }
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
          const eventFilter=selector(row.kind,payload.goal);
          if(eventFilter!==row.event_filter){
            Object.assign(payload,{action:'create',kind:row.kind,target:row.kind==='meta'?Number($('target').value)||row.target:0,event_filter:eventFilter});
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
        if(filteredEvents.has(payload.kind))payload.event_filter=selector(payload.kind,payload.goal);
      }
      await request('/api/chronicles/manage',payload);
      await load();
      report('Change queued. Select Apply changes now to publish on A2.');
    }catch(error){correction();report(error.message);}
  };
  for(const [kind,[label]] of Object.entries(types))$('kind').add(new Option(label,kind));
  $('kind').onchange=options;
  $('action').onchange=()=>fill($('action').value==='edit');
  $('definition').onchange=()=>fill($('action').value==='edit');
  $('correction-goal').oninput=correction;
  $('manage-refresh').onclick=()=>{recipePicker.clearCache();craftedItemPicker.clearCache();load();};
  for(const id of ['pvp-ms-hk','pvp-ms-wins','pvp-ms-mask','pvp-ms-perbg'])$(id).addEventListener('input',syncMilestoneGoal);
  $('pvp-ms-perbg').addEventListener('change',syncMilestoneGoal);
  $('pvp-class-any').onclick=()=>{setKillClassMask(0);$('pvp-flag-distinct-class').checked=false;};
  $('pvp-class-classic').onclick=()=>setKillClassMask(1503);
  $('pvp-class-all').onclick=()=>setKillClassMask(1535);
  $('recipe-profession').addEventListener('change',()=>updateRecipeHint(false));
  $('recipe-source').addEventListener('change',()=>updateRecipeHint(false));
  $('recipe-spells').addEventListener('input',()=>updateRecipeHint(true));
  if($('crafted-profession'))$('crafted-profession').addEventListener('change',()=>refreshCraftedPreview());
  if($('crafted-item-id'))$('crafted-item-id').addEventListener('input',scheduleCraftedPreview);
  if($('crafted-item-clear'))$('crafted-item-clear').addEventListener('click',()=>{
    if($('crafted-item-id'))$('crafted-item-id').value='';
    refreshCraftedPreview();
  });
  $('goal').addEventListener('input',()=>updateRecipeHint(false));
  if($('ic-expansion'))$('ic-expansion').addEventListener('change',()=>populateInstanceSelect());
  if($('ic-type'))$('ic-type').addEventListener('change',()=>populateInstanceSelect());
  if($('ic-instance'))$('ic-instance').addEventListener('change',()=>{clearBossSelection();populateInstanceDifficulties();});
  if($('ic-difficulty'))$('ic-difficulty').addEventListener('change',()=>{clearBossSelection();});
  if($('ic-size-mode'))$('ic-size-mode').addEventListener('change',updateInstanceHint);
  if($('ic-group-size'))$('ic-group-size').addEventListener('input',updateInstanceHint);
  if($('ic-level-mode'))$('ic-level-mode').addEventListener('change',syncInstanceLevelControls);
  if($('ic-level-offset'))$('ic-level-offset').addEventListener('input',updateInstanceHint);
  if($('ic-min-level'))$('ic-min-level').addEventListener('input',updateInstanceHint);
  if($('ic-max-level'))$('ic-max-level').addEventListener('input',updateInstanceHint);
  if($('ic-classes'))$('ic-classes').addEventListener('change',updateInstanceHint);
  if($('ic-class-any'))$('ic-class-any').onclick=()=>{setInstanceClassMask(0);updateInstanceHint();};
  if($('ic-class-classic'))$('ic-class-classic').onclick=()=>{setInstanceClassMask(1503);updateInstanceHint();};
  if($('ic-class-all'))$('ic-class-all').onclick=()=>{setInstanceClassMask(1535);updateInstanceHint();};
  if($('ic-boss-all'))$('ic-boss-all').onclick=clearBossSelection;
  if($('ic-boss-final'))$('ic-boss-final').onclick=selectFinalBossOnly;
  if($('meta-search'))$('meta-search').addEventListener('input',renderMetaChildren);
  if($('meta-category-filter'))$('meta-category-filter').addEventListener('change',renderMetaChildren);
  if($('meta-clear'))$('meta-clear').onclick=clearMetaSelection;
  if($('meta-match-goal'))$('meta-match-goal').onclick=matchMetaGoalToCount;
  $('goal').addEventListener('input',()=>updateMetaHint(false));
  if($('series-action'))$('series-action').addEventListener('change',fillSeriesForm);
  if($('series-pick'))$('series-pick').addEventListener('change',fillSeriesForm);
  if($('series-form'))$('series-form').onsubmit=async event=>{
    event.preventDefault();
    if(!canPublish)return;
    try{
      const act=$('series-action').value;
      const payload={
        action:act,
        category:$('series-category').value,
        title:$('series-title').value,
        subtitle:$('series-subtitle').value,
        series_mode:$('series-mode').value,
        meta_definition_id:Number($('series-meta').value)||0,
        icon:$('series-icon').value,
        display_order:Number($('series-order').value)||0,
      };
      if(act==='group_edit')payload.group_id=Number($('series-pick').value);
      await request('/api/chronicles/manage',payload);
      await load();
      report('Series change queued. Select Apply changes now to publish on A2.');
    }catch(error){report(error.message);}
  };
  $('catalogue-create').onclick=()=>{
    $('action').value='create';
    for(const key of ['title','objective','display-order'])$(key).value='';
    if($('group-id'))$('group-id').value='0';
    resetEventFilters($('kind').value);
    fill(false);
    $('definition-form').scrollIntoView({behavior:'smooth',block:'nearest'});
    $('title').focus();
  };
  options();
  request('/api/session').then(session=>{token=session.token;return load();}).catch(error=>report(error.message));
})();
