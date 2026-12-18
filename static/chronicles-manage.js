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
    character_state:['Saved character progress',[[1,'Level'],[2,'Gold held'],[3,'Played days'],[4,'Distinct quests'],[5,'Lowest base Fishing, Cooking and First Aid skill'],[6,'Lifetime honorable kills']]]
  };
  const categories={fish:'Fishing',visit:'Exploration',boss:'Dungeons',hunt:'Combat & Hunting',pvp:'PvP',quest:'Progression',
    economy:'Commerce',professions:'Professions',archived:'Archived',withheld:'Withheld'};
  const drafts=new Map();
  let pendingOrders=new Map();
  let submittingOrder=false;
  let dragged=null;
  let selectedCategory='';
  let progressCheckSeq=0, progressLoading=false, progressError="";
  let token='', definitions=[], canPublish=false;
  const pvpEvents=new Set(['pvp_kill','pvp_duel','pvp_match','pvp_milestone','pvp_objective']);
  const correctionTypes = new Set([...Object.keys(types).filter(k=>k!=='pvp_milestone'),'fish_filtered']);
  const filteredEvents=new Set(['fish_filtered','hunt_count','hunt_distinct',...pvpEvents]);
  const zoneKinds=new Set(['fish_filtered','hunt_count','hunt_distinct','pvp_kill','pvp_duel','pvp_objective']);
  function setKillClassMask(mask){
    for(const box of $('pvp-kill-classes').querySelectorAll('input[data-class-bit]'))
      box.checked=!!(mask&Number(box.dataset.classBit));
  }
  function readKillClassMask(){
    let mask=0;
    for(const box of $('pvp-kill-classes').querySelectorAll('input[data-class-bit]'))
      if(box.checked)mask|=Number(box.dataset.classBit);
    return mask;
  }
  function setZoneValue(zone){
    const picker=$('event-zone');
    picker.value=[...picker.options].some(option=>Number(option.value)===zone)?String(zone):'custom';
    $('custom-zone').value=zone||'';
  }
  function filterFields(kind){
    $('event-filters').hidden=!filteredEvents.has(kind);
    $('event-filters').disabled=$('event-filters').hidden;
    const showZone=zoneKinds.has(kind);
    $('event-zone').parentElement.hidden=!showZone;
    $('hunt-filters').hidden=kind!=='hunt_count'&&kind!=='hunt_distinct';
    $('fish-item-label').hidden=kind!=='fish_filtered';
    $('pvp-kill-filters').hidden=kind!=='pvp_kill';
    $('pvp-duel-filters').hidden=kind!=='pvp_duel';
    $('pvp-match-filters').hidden=kind!=='pvp_match';
    $('pvp-milestone-filters').hidden=kind!=='pvp_milestone';
    $('pvp-objective-filters').hidden=kind!=='pvp_objective';
    $('custom-zone-label').hidden=!showZone||$('event-zone').value!=='custom';
    $('custom-zone').disabled=$('custom-zone-label').hidden;
  }
  function fillFilter(encoded,kind){
    const [filters,tail='']=(encoded||'').split(';');
    const nums=filters.split(',').filter(Boolean).map(Number);
    if(kind==='pvp_kill'){
      const [mode=0,zone=0,area=0,flags=0,minLvl=0,winSec=0,streak=0,minHp=0,classMask=0]=nums;
      setZoneValue(zone);
      $('pvp-kill-mode').value=String(mode);
      $('pvp-area').value=area||'';
      $('pvp-min-levels').value=minLvl||'';
      $('pvp-window-sec').value=winSec||'';
      $('pvp-target-streak').value=streak||'';
      $('pvp-min-hp').value=minHp||'';
      $('pvp-flag-capital').checked=!!(flags&1);
      $('pvp-flag-openworld').checked=!!(flags&2);
      $('pvp-flag-ungrouped').checked=!!(flags&4);
      $('pvp-flag-unassisted').checked=!!(flags&8);
      $('pvp-flag-singlematch').checked=!!(flags&32);
      $('pvp-flag-distinct-class').checked=!!(flags&64);
      setKillClassMask(classMask);
      return;
    }
    if(kind==='pvp_duel'){
      const [oppClass=0,flags=0,zone=0,maxDmg=0]=nums;
      setZoneValue(zone);
      $('pvp-duel-class').value=String(oppClass);
      $('pvp-duel-maxdmg').value=maxDmg||'';
      $('pvp-duel-mirror').checked=!!(flags&1);
      $('pvp-duel-atlevel').checked=!!(flags&2);
      $('pvp-duel-approx').checked=!!(flags&4);
      $('pvp-duel-unarmed').checked=!!(flags&8);
      $('pvp-duel-streak').checked=!!(flags&16);
      $('pvp-duel-contested').checked=!!(flags&32);
      return;
    }
    if(kind==='pvp_match'){
      const [mtype=0,arenaSize=0,flags=0,minHk=0,minObj=0,minBots=0]=nums;
      $('pvp-match-type').value=String(mtype);
      $('pvp-arena-size').value=String(arenaSize);
      $('pvp-match-hk').value=minHk||'';
      $('pvp-match-obj').value=minObj||'';
      $('pvp-match-bots').value=minBots||'';
      $('pvp-match-win').checked=!!(flags&1);
      $('pvp-match-zero-deaths').checked=!!(flags&2);
      $('pvp-match-top-kb').checked=!!(flags&4);
      $('pvp-match-rivalry').checked=!!(flags&8);
      $('pvp-match-wsg').checked=!!(flags&16);
      $('pvp-match-ab').checked=!!(flags&32);
      $('pvp-match-av').checked=!!(flags&64);
      return;
    }
    if(kind==='pvp_milestone'){
      const [reqHk=0,reqWins=0,bgMask=63,perBg=0]=nums;
      $('pvp-ms-hk').value=reqHk||'';
      $('pvp-ms-wins').value=reqWins||'';
      $('pvp-ms-mask').value=String(bgMask);
      $('pvp-ms-perbg').checked=!!perBg;
      return;
    }
    if(kind==='pvp_objective'){
      const [objType=1,zone=0,item=0,source=0,flags=0]=nums;
      setZoneValue(zone);
      $('pvp-obj-type').value=String(objType);
      $('pvp-obj-item').value=item||'';
      $('pvp-obj-source').value=source||'';
      $('pvp-obj-flag1').checked=!!(flags&1);
      $('pvp-obj-entries').value=tail;
      return;
    }
    const [zone=0,type=0,rare=0,item=0,...entries]=nums;
    const [minimum=0,maximum=0,above=0,playerMaximum=0]=tail.split(',').map(Number);
    $('creature-min-level').value=minimum||'';
    $('creature-max-level').value=maximum||'';
    $('creature-levels-above').value=above||'';
    $('player-max-level').value=playerMaximum||'';
    setZoneValue(zone);
    $('creature-type').value=String(type);
    $('rare-creatures').checked=!!rare;
    $('fish-item').value=item||'';
    $('creature-entries').value=entries.join(',');
  }
  function selector(kind){
    const readZone=()=>{
      const zone=Number($('event-zone').value==='custom'?$('custom-zone').value:$('event-zone').value);
      if($('event-zone').value==='custom'&&!zone)throw Error('Enter a zone ID.');
      return zone;
    };
    if(kind==='pvp_kill'){
      const flags=($('pvp-flag-capital').checked?1:0)|($('pvp-flag-openworld').checked?2:0)|
        ($('pvp-flag-ungrouped').checked?4:0)|($('pvp-flag-unassisted').checked?8:0)|
        ($('pvp-flag-singlematch').checked?32:0)|($('pvp-flag-distinct-class').checked?64:0);
      const classMask=readKillClassMask();
      const base=[Number($('pvp-kill-mode').value),readZone(),Number($('pvp-area').value)||0,flags,
        Number($('pvp-min-levels').value)||0,Number($('pvp-window-sec').value)||0,
        Number($('pvp-target-streak').value)||0,Number($('pvp-min-hp').value)||0];
      if(classMask)base.push(classMask);
      return base.join(',');
    }
    if(kind==='pvp_duel'){
      const flags=($('pvp-duel-mirror').checked?1:0)|($('pvp-duel-atlevel').checked?2:0)|
        ($('pvp-duel-approx').checked?4:0)|($('pvp-duel-unarmed').checked?8:0)|
        ($('pvp-duel-streak').checked?16:0)|($('pvp-duel-contested').checked?32:0);
      return [Number($('pvp-duel-class').value),flags,readZone(),Number($('pvp-duel-maxdmg').value)||0].join(',');
    }
    if(kind==='pvp_match'){
      const flags=($('pvp-match-win').checked?1:0)|($('pvp-match-zero-deaths').checked?2:0)|
        ($('pvp-match-top-kb').checked?4:0)|($('pvp-match-rivalry').checked?8:0)|
        ($('pvp-match-wsg').checked?16:0)|($('pvp-match-ab').checked?32:0)|($('pvp-match-av').checked?64:0);
      return [Number($('pvp-match-type').value),Number($('pvp-arena-size').value),flags,
        Number($('pvp-match-hk').value)||0,Number($('pvp-match-obj').value)||0,
        Number($('pvp-match-bots').value)||0].join(',');
    }
    if(kind==='pvp_milestone'){
      return [Number($('pvp-ms-hk').value)||0,Number($('pvp-ms-wins').value)||0,
        Number($('pvp-ms-mask').value)||0,$('pvp-ms-perbg').checked?1:0].join(',');
    }
    if(kind==='pvp_objective'){
      const objType=Number($('pvp-obj-type').value);
      const base=[objType,readZone(),Number($('pvp-obj-item').value)||0,
        Number($('pvp-obj-source').value)||0,$('pvp-obj-flag1').checked?1:0].join(',');
      if(objType===2){
        const entries=$('pvp-obj-entries').value.trim();
        if(!entries||!/^\d+(?:\s*,\s*\d+)*$/.test(entries))throw Error('Enter comma-separated creature IDs.');
        return base+';'+entries.split(',').map(Number).sort((a,b)=>a-b).join(',');
      }
      return base;
    }
    const zone=readZone();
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
  function resetEventFilters(kind){
    setZoneValue(0);
    for(const id of ['creature-min-level','creature-max-level','creature-levels-above','player-max-level','creature-entries','fish-item',
      'pvp-area','pvp-min-levels','pvp-window-sec','pvp-target-streak','pvp-min-hp','pvp-duel-maxdmg',
      'pvp-match-hk','pvp-match-obj','pvp-match-bots','pvp-ms-hk','pvp-ms-wins','pvp-obj-item','pvp-obj-source','pvp-obj-entries'])
      $(id).value='';
    $('creature-type').value='0';
    $('pvp-kill-mode').value='0';
    $('pvp-duel-class').value='0';
    $('pvp-match-type').value='0';
    $('pvp-arena-size').value='0';
    $('pvp-ms-mask').value='63';
    $('pvp-obj-type').value='1';
    for(const id of ['rare-creatures','pvp-flag-capital','pvp-flag-openworld','pvp-flag-ungrouped','pvp-flag-unassisted','pvp-flag-singlematch',
      'pvp-flag-distinct-class','pvp-duel-mirror','pvp-duel-atlevel','pvp-duel-approx','pvp-duel-unarmed','pvp-duel-streak','pvp-duel-contested',
      'pvp-match-win','pvp-match-zero-deaths','pvp-match-top-kb','pvp-match-rivalry','pvp-match-wsg','pvp-match-ab','pvp-match-av',
      'pvp-ms-perbg','pvp-obj-flag1'])
      $(id).checked=false;
    setKillClassMask(0);
    if(kind==='fish_window'){$('start').value='05:00';$('end').value='08:00';}
  }
  function syncMilestoneGoal(){
    const action=$('action').value;
    if(!(action==='create'||isFullEdit())||$('kind').value!=='pvp_milestone')return;
    const hk=Number($('pvp-ms-hk').value)||0;
    const wins=Number($('pvp-ms-wins').value)||0;
    const mask=Number($('pvp-ms-mask').value)||0;
    const perBg=$('pvp-ms-perbg').checked?1:0;
    let bgCount=0;
    for(let b=0;b<6;b++)if(mask&(1<<b))bgCount++;
    const expected=(hk?1:0)+(perBg?bgCount*wins:(bgCount?wins:0));
    if(expected>0)$('goal').value=expected;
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
      if(row){
        row.has_progress=!!live.has_progress;
        row.has_catch_filter=!!live.has_catch_filter;
      }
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
    $('target-label').hidden=legacySelected||createWindow||filteredEvents.has(filterKind)||!(types[selectedKind]?.[1]?.length);
    filterFields(filterKind);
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
    fields();
    correction();
  }
  function fill(checkLive=false){
    const row=chosen(),action=$('action').value;
    if(action!=='edit'){progressCheckSeq++;progressLoading=false;progressError='';}
    const effectiveOrder=row&&(row.display_order||row.id*100);
    $('display-order').value=action==='edit'&&row?.display_order?row.display_order:'';
    $('display-order').placeholder=action==='edit'&&row?String(effectiveOrder):'Automatic';
    const orderHint='Lower numbers appear first in the addon. Leave blank for automatic order.';
    $('display-order-note').textContent=action==='duplicate'&&row?
      'Source achievement order '+effectiveOrder+'. '+orderHint:orderHint;
    let populatedFull=false;
    if(action!=='edit')syncKindDropdown(row,false);
    if((action==='edit'||action==='duplicate')&&row){
      for(const key of ['title','objective','icon','minutes'])$(key).value=row[key];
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
      report(categories[category]+' order queued for the next worldserver startup.');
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
          if(filteredEvents.has(selectedKind))payload.event_filter=selector(selectedKind);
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
  $('action').onchange=()=>fill($('action').value==='edit');
  $('definition').onchange=()=>fill($('action').value==='edit');
  $('correction-goal').oninput=correction;
  $('manage-refresh').onclick=load;
  for(const id of ['pvp-ms-hk','pvp-ms-wins','pvp-ms-mask','pvp-ms-perbg'])$(id).addEventListener('input',syncMilestoneGoal);
  $('pvp-ms-perbg').addEventListener('change',syncMilestoneGoal);
  $('pvp-class-any').onclick=()=>{setKillClassMask(0);$('pvp-flag-distinct-class').checked=false;};
  $('pvp-class-classic').onclick=()=>setKillClassMask(1503);
  $('pvp-class-all').onclick=()=>setKillClassMask(1535);
  $('catalogue-create').onclick=()=>{
    $('action').value='create';
    for(const key of ['title','objective','display-order'])$(key).value='';
    resetEventFilters($('kind').value);
    fill(false);
    $('definition-form').scrollIntoView({behavior:'smooth',block:'nearest'});
    $('title').focus();
  };
  options();
  request('/api/session').then(session=>{token=session.token;return load();}).catch(error=>report(error.message));
})();
