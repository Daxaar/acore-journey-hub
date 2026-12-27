'use strict';
function chroniclesCriteria($,isFullEdit){
  const pvpEvents=new Set(['pvp_kill','pvp_duel','pvp_match','pvp_milestone','pvp_objective']);
  const filteredEvents=new Set(['fish_filtered','hunt_count','hunt_distinct','recipe_collection','crafted_item','instance_clear','meta',...pvpEvents]);
  const zoneKinds=new Set(['fish_filtered','hunt_count','hunt_distinct','pvp_kill','pvp_duel','pvp_objective']);
  const maxMetaChildren=64, maxMetaBytes=768;
  let metaDefinitions=[];
  let selectedMetaIds=new Set();
  function setMetaDefinitions(list){
    metaDefinitions=(list||[]).filter(d=>d.kind!=='meta');
    if($('meta-children'))renderMetaChildren();
  }
  function updateMetaHint(syncGoal=false){
    const hint=$('meta-hint');
    if(!hint)return;
    const count=selectedMetaIds.size;
    if(syncGoal&&count>0){
      const g=Number($('goal').value)||0;
      if(g===0||g>count)$('goal').value=String(count);
    }
    const goal=Number($('goal').value)||0;
    if(!count){
      hint.textContent='Select 1 to '+maxMetaChildren+' non-meta achievements.';
      return;
    }
    if(goal>count){
      hint.textContent='Selected '+count+' achievements — Goal ('+goal+') cannot exceed '+count+'.';
      return;
    }
    hint.textContent=goal===count
      ?'All '+count+' selected achievements must be earned.'
      :'Any '+goal+' of the '+count+' selected achievements must be earned.';
  }
  function renderMetaChildren(){
    const box=$('meta-children');
    if(!box)return;
    box.replaceChildren();
    const search=($('meta-search')?.value||'').trim().toLowerCase();
    const catFilter=$('meta-category-filter')?.value||'';
    const currentId=$('action')?.value==='edit'?Number($('definition')?.value||0):0;
    const categoryFor=d=>{
      if(d.kind==='recipe_collection'||d.kind==='crafted_item')return 'professions';
      if(d.kind==='instance_clear'||d.kind==='boss')return 'boss';
      if(d.kind==='visit')return 'visit';
      if(d.kind.startsWith('hunt_'))return 'hunt';
      if(d.kind.startsWith('pvp_'))return 'pvp';
      if(d.kind==='character_state')return d.target===2?'economy':d.target===5?'professions':d.target===6?'pvp':'quest';
      return 'fish';
    };
    const rows=metaDefinitions.filter(d=>{
      if(d.id===currentId)return false;
      if(catFilter&&categoryFor(d)!==catFilter)return false;
      if(search&&!d.title.toLowerCase().includes(search)&&!String(d.id).includes(search))return false;
      return true;
    });
    if(!rows.length){
      const empty=document.createElement('small');
      empty.textContent='No matching non-meta achievements.';
      box.append(empty);
    }else{
      for(const d of rows){
        const label=document.createElement('label');
        label.className='event-filter-checkbox';
        const cb=document.createElement('input');
        cb.type='checkbox';
        cb.value=String(d.id);
        cb.checked=selectedMetaIds.has(d.id);
        cb.addEventListener('change',()=>{
          if(cb.checked){
            if(selectedMetaIds.size>=maxMetaChildren){cb.checked=false;return;}
            selectedMetaIds.add(d.id);
          }else{
            selectedMetaIds.delete(d.id);
          }
          updateMetaHint(true);
        });
        label.append(cb,document.createTextNode(' #'+d.id+' '+d.title+(d.retired?' (archived)':'')));
        box.append(label);
      }
    }
    updateMetaHint(false);
  }
  function clearMetaSelection(){
    selectedMetaIds=new Set();
    renderMetaChildren();
  }
  function matchMetaGoalToCount(){
    if(selectedMetaIds.size>0)$('goal').value=String(selectedMetaIds.size);
    updateMetaHint(false);
  }
  const classNames=[[1,'Warrior'],[2,'Paladin'],[4,'Hunter'],[8,'Rogue'],[16,'Priest'],[32,'Death Knight'],[64,'Shaman'],[128,'Mage'],[256,'Warlock'],[1024,'Druid']];
  const maxInstanceBytes=768;
  let instanceCatalogue=null;
  let selectedBossIds=new Set();
  let icFallbackTarget=null;
  const recipeProfessions={171:'Alchemy',164:'Blacksmithing',185:'Cooking',333:'Enchanting',202:'Engineering',
    129:'First Aid',773:'Inscription',755:'Jewelcrafting',165:'Leatherworking',197:'Tailoring'};
  const recipeSources={0:'Any source',1:'Trainer',2:'Vendor',3:'Quest',4:'Discovery',5:'Automatically learned',
    6:'Crafted recipe',7:'Dungeon drop',8:'Raid drop',9:'World drop',10:'Chest or container',
    11:'Pickpocketing',12:'Skinning',13:'Scripted interaction'};
  const maxRecipeSpells=100, maxRecipeBytes=768;
  let recipeCatalogue=null;
  let craftedCatalogue=null;
  let lastAutoSpellCount=0;
  function setRecipeCatalogue(map){recipeCatalogue=map&&Object.keys(map).length?map:null;}
  function setCraftedCatalogue(map){
    if(!map||!Object.keys(map).length){craftedCatalogue=null;return;}
    craftedCatalogue=new Map();
    for(const [skill,ids] of Object.entries(map)){
      craftedCatalogue.set(Number(skill),new Set((ids||[]).map(Number)));
    }
  }
  function isCraftedBySkill(skill,itemId){
    if(!craftedCatalogue)return true;
    const allowed=craftedCatalogue.get(Number(skill));
    return Boolean(allowed&&allowed.has(Number(itemId)));
  }
  function recipeSourceLabels(mask){
    const labels=[];
    for(let code=1;code<=13;code++)if(mask&(1<<(code-1)))labels.push(recipeSources[code]);
    return labels.length?labels.join(', '):'no verified source';
  }
  function parseRecipeSpells(raw){
    const trimmed=(raw||'').trim();
    if(!trimmed)return [];
    if(!/^\d+(?:\s*,\s*\d+)*$/.test(trimmed))throw Error('Enter comma-separated numeric recipe spell IDs.');
    const ids=trimmed.split(',').map(s=>Number(s.trim()));
    if(ids.some(id=>!Number.isInteger(id)||id<1||id>4294967295))
      throw Error('Recipe spell IDs must be valid positive integers.');
    const seen=new Set(), dupes=[];
    for(const id of ids){
      if(seen.has(id)&&!dupes.includes(id))dupes.push(id);
      seen.add(id);
    }
    if(dupes.length)throw Error('Duplicate recipe spell IDs are not allowed: '+dupes.join(', ')+'.');
    if(ids.length>maxRecipeSpells)throw Error('Enter at most '+maxRecipeSpells+' recipe spell IDs.');
    return ids.sort((a,b)=>a-b);
  }
  function validateRecipeCatalogue(skill,source,spells,goal){
    if(!recipeCatalogue)return null;
    const bit=source>0?(1<<(source-1)):0;
    if(spells.length){
      const mismatches=[];
      for(const sid of spells){
        const entry=recipeCatalogue[String(sid)];
        if(!entry){mismatches.push(sid+' (unknown or non-crafting spell)');continue;}
        const [entrySkill,entryMask]=entry;
        if(entrySkill!==skill){
          mismatches.push(sid+' (belongs to '+(recipeProfessions[entrySkill]||'skill #'+entrySkill)+', not '+recipeProfessions[skill]+')');
          continue;
        }
        if(bit&&!(entryMask&bit))
          mismatches.push(sid+' (not available from '+recipeSources[source]+'; available via '+recipeSourceLabels(entryMask)+')');
      }
      if(mismatches.length)throw Error('Mismatched recipe spell IDs: '+mismatches.join('; ')+'.');
      return spells.length;
    }
    let eligible=0;
    for(const entry of Object.values(recipeCatalogue)){
      if(entry[0]===skill&&(!bit||(entry[1]&bit)))eligible++;
    }
    if(goal&&goal>eligible)
      throw Error('Goal ('+goal+') exceeds the '+eligible+' eligible '+recipeProfessions[skill]+' recipes for '+recipeSources[source]+' on this realm.');
    return eligible;
  }
  function updateRecipeHint(autoGoal=false){
    const hint=$('recipe-hint');
    if(!hint)return;
    const action=$('action').value;
    const activeKind=(action==='create'||isFullEdit())?$('kind').value:'';
    if(activeKind!=='recipe_collection'){hint.textContent='';return;}
    const skill=Number($('recipe-profession').value)||171;
    const source=Number($('recipe-source').value)||0;
    try{
      const spells=parseRecipeSpells($('recipe-spells').value);
      const encoded=skill+','+source+(spells.length?';'+spells.join(','):'');
      if(encoded.length>maxRecipeBytes)throw Error('Recipe filter exceeds the '+maxRecipeBytes+'-byte server limit.');
      if(autoGoal){
        const goalInput=$('goal');
        const current=Number(goalInput.value)||0;
        if(spells.length){
          if(!current||current===1||current===lastAutoSpellCount||current>spells.length)
            goalInput.value=String(spells.length);
          lastAutoSpellCount=spells.length;
        }else{
          lastAutoSpellCount=0;
        }
      }
      const goal=Number($('goal').value)||0;
      const count=validateRecipeCatalogue(skill,source,spells,goal);
      if(spells.length){
        hint.textContent=spells.length+' distinct spell'+(spells.length===1?'':'s')+' selected ('+encoded.length+' / '+maxRecipeBytes+' bytes)'+
          (spells.length<=10?' · Expandable checklist enabled.':' · Displays X / N progress.');
      }else if(count!==null){
        hint.textContent=count+' eligible '+recipeProfessions[skill]+' recipe'+(count===1?'':'s')+' for '+recipeSources[source]+' on this realm.';
      }else{
        hint.textContent='Optional spell list (max '+maxRecipeSpells+' IDs, '+maxRecipeBytes+' bytes).';
      }
    }catch(error){
      hint.textContent=error.message;
    }
  }
  function setInstanceClassMask(mask){
    const root=$('ic-classes');
    if(!root)return;
    for(const box of root.querySelectorAll('input[data-ic-class-bit]'))
      box.checked=!!(mask&Number(box.dataset.icClassBit));
  }
  function readInstanceClassMask(){
    const root=$('ic-classes');
    if(!root)return 0;
    let mask=0;
    for(const box of root.querySelectorAll('input[data-ic-class-bit]'))
      if(box.checked)mask|=Number(box.dataset.icClassBit);
    return mask;
  }
  function instanceEntries(){
    return instanceCatalogue?Object.values(instanceCatalogue):[];
  }
  function instanceKey(mapId,diff,wingId){
    return mapId+':'+diff+':'+wingId;
  }
  function currentInstanceEntry(){
    const instVal=$('ic-instance')?.value||'';
    const diffVal=$('ic-difficulty')?.value;
    if(!instVal||diffVal===''||diffVal==null)return null;
    const [mapId,wingId]=instVal.split(':').map(Number);
    return instanceCatalogue?.[instanceKey(mapId,Number(diffVal),wingId)]||null;
  }
  function renderInstanceBosses(){
    const box=$('ic-bosses');
    if(!box)return;
    box.replaceChildren();
    const entry=currentInstanceEntry();
    if(!entry){
      const note=document.createElement('small');
      note.textContent=instanceCatalogue?'Choose a dungeon or raid to view its bosses.':'Instance catalogue unavailable on this Hub.';
      box.append(note);
      updateInstanceHint();
      return;
    }
    const maxInput=$('ic-group-size');
    if(maxInput){
      maxInput.max=String(entry.max_players||40);
      if(Number(maxInput.value)>entry.max_players)maxInput.value=String(entry.max_players);
    }
    for(const boss of entry.bosses||[]){
      const label=document.createElement('label');
      label.className='event-filter-checkbox instance-boss-item';
      const cb=document.createElement('input');
      cb.type='checkbox';
      cb.value=String(boss.encounter_id);
      cb.checked=selectedBossIds.has(boss.encounter_id);
      cb.addEventListener('change',()=>{
        if(cb.checked)selectedBossIds.add(boss.encounter_id);
        else selectedBossIds.delete(boss.encounter_id);
        updateInstanceHint();
      });
      label.append(cb,document.createTextNode(' '+boss.name+(boss.boss_level?' (Lvl '+boss.boss_level+')':'')));
      if(boss.is_final_boss){
        const badge=document.createElement('span');
        badge.className='boss-badge boss-badge-final';
        badge.textContent='Final boss';
        label.append(' ',badge);
      }else if(boss.is_bonus_boss){
        const badge=document.createElement('span');
        badge.className='boss-badge boss-badge-bonus';
        badge.textContent='Optional bonus';
        label.append(' ',badge);
      }
      box.append(label);
    }
    updateInstanceHint();
  }
  function populateInstanceDifficulties(preserveDiff){
    const diffSelect=$('ic-difficulty');
    const instVal=$('ic-instance')?.value||'';
    if(!diffSelect)return;
    diffSelect.replaceChildren();
    if(!instVal){renderInstanceBosses();return;}
    const [mapId,wingId]=instVal.split(':').map(Number);
    const matches=instanceEntries()
      .filter(e=>e.map_id===mapId&&e.wing_id===wingId)
      .sort((a,b)=>a.difficulty-b.difficulty);
    if(!matches.length&&icFallbackTarget&&icFallbackTarget.mapId===mapId&&icFallbackTarget.wingId===wingId){
      diffSelect.add(new Option('Difficulty '+icFallbackTarget.difficulty,String(icFallbackTarget.difficulty)));
      diffSelect.value=String(icFallbackTarget.difficulty);
      renderInstanceBosses();
      return;
    }
    for(const e of matches){
      diffSelect.add(new Option(e.difficulty_label+' ('+e.max_players+'-player)',String(e.difficulty)));
    }
    if(preserveDiff!=null&&matches.some(e=>e.difficulty===Number(preserveDiff))){
      diffSelect.value=String(preserveDiff);
    }else if(matches.length){
      diffSelect.value=String(matches[0].difficulty);
    }
    renderInstanceBosses();
  }
  function populateInstanceSelect(preserveTarget){
    const select=$('ic-instance');
    if(!select)return;
    const prev=preserveTarget||select.value||'';
    const expFilter=$('ic-expansion')?.value||'';
    const typeFilter=$('ic-type')?.value||'';
    const grouped=new Map();
    const seen=new Set();
    const sorted=instanceEntries().sort((a,b)=>
      a.expansion-b.expansion||a.instance_type-b.instance_type||
      a.name.localeCompare(b.name)||a.wing_id-b.wing_id||a.difficulty-b.difficulty
    );
    for(const e of sorted){
      if(expFilter!==''&&String(e.expansion)!==expFilter)continue;
      if(typeFilter!==''&&String(e.instance_type)!==typeFilter)continue;
      const val=e.map_id+':'+e.wing_id;
      if(seen.has(val))continue;
      seen.add(val);
      const groupLabel=e.expansion_label+' '+(e.instance_type===2?'Raids':'Dungeons');
      if(!grouped.has(groupLabel))grouped.set(groupLabel,[]);
      grouped.get(groupLabel).push({val,label:e.name});
    }
    select.replaceChildren();
    for(const [groupLabel,items] of grouped.entries()){
      const og=document.createElement('optgroup');
      og.label=groupLabel;
      for(const item of items)og.append(new Option(item.label,item.val));
      select.append(og);
    }
    if(!seen.size&&icFallbackTarget){
      const val=icFallbackTarget.mapId+':'+icFallbackTarget.wingId;
      select.add(new Option('Instance #'+icFallbackTarget.mapId,val));
      seen.add(val);
    }
    if(prev&&seen.has(prev))select.value=prev;
    else if(select.options?.length)select.value=select.options[0].value;
    populateInstanceDifficulties(icFallbackTarget?.difficulty);
  }
  function setInstanceCatalogue(map){
    instanceCatalogue=map&&Object.keys(map).length?map:null;
    if(instanceCatalogue)icFallbackTarget=null;
    populateInstanceSelect();
  }
  function selectFinalBossOnly(){
    const entry=currentInstanceEntry();
    if(!entry)return;
    const finals=(entry.bosses||[]).filter(b=>b.is_final_boss).map(b=>b.encounter_id);
    if(!finals.length)return;
    selectedBossIds=new Set(finals);
    renderInstanceBosses();
  }
  function clearBossSelection(){
    selectedBossIds=new Set();
    selectedMetaIds=new Set();
    if($('meta-search'))$('meta-search').value='';
    if($('meta-category-filter'))$('meta-category-filter').value='';
    if($('meta-children'))renderMetaChildren();
    renderInstanceBosses();
  }
  function referenceInstanceBoss(entry){
    if(!entry||!entry.bosses?.length)return null;
    const pool=selectedBossIds.size
      ? entry.bosses.filter(b=>selectedBossIds.has(b.encounter_id))
      : entry.bosses;
    if(!pool.length)return null;
    return pool.reduce((best,b)=>{
      const bl=Number(b.boss_level)||0, bestL=Number(best.boss_level)||0;
      if(bl!==bestL)return bl>bestL?b:best;
      if(!!b.is_final_boss!==!!best.is_final_boss)return b.is_final_boss?b:best;
      return b.order_index>=best.order_index?b:best;
    });
  }
  function syncInstanceLevelControls(){
    const mode=$('ic-level-mode')?.value||'0';
    const offsetWrap=$('ic-level-offset-wrap');
    const offsetInput=$('ic-level-offset');
    const offsetLabel=$('ic-level-offset-label');
    const minWrap=$('ic-min-level-wrap');
    const maxWrap=$('ic-max-level-wrap');
    if(offsetWrap)offsetWrap.hidden=mode!=='1'&&mode!=='2';
    if(minWrap)minWrap.hidden=mode!=='custom';
    if(maxWrap)maxWrap.hidden=mode!=='custom';
    if(offsetInput){
      offsetInput.min=mode==='2'?'-79':'0';
      offsetInput.max='79';
    }
    if(offsetLabel){
      offsetLabel.textContent=mode==='2'?'Offset from boss level (+ / −)':'Level range (±N)';
    }
    updateInstanceHint();
  }
  function resolveInstanceLevelSummary(entry){
    const uiMode=$('ic-level-mode')?.value||'0';
    const ref=referenceInstanceBoss(entry);
    const refLvl=Number(ref?.boss_level)||0;
    const refLabel=ref?(ref.name+(refLvl?' (Lvl '+refLvl+')':'')):'boss';
    if(uiMode==='0')return {short:'',detail:'Inclusive before kill XP. Checked across the whole party/raid.'};
    if(uiMode==='custom'){
      const minL=Number($('ic-min-level')?.value)||0;
      const maxL=Number($('ic-max-level')?.value)||0;
      if(minL&&maxL){
        if(minL>maxL)return {short:'Invalid custom level range',detail:'Minimum level ('+minL+') cannot exceed maximum level ('+maxL+').',error:true};
        const rng=minL===maxL?'Level '+minL:'Level '+minL+'–'+maxL;
        return {short:rng+' (before kill XP)',detail:'All party/raid members must be '+rng+' before kill XP.'};
      }
      if(minL)return {short:'Level ≥ '+minL+' (before kill XP)',detail:'All party/raid members must be at least Level '+minL+' before kill XP.'};
      if(maxL)return {short:'Level ≤ '+maxL+' (before kill XP)',detail:'All party/raid members must be at or below Level '+maxL+' before kill XP.'};
      return {short:'',detail:'Enter a minimum level, maximum level, or both (1–80).'};
    }
    const raw=$('ic-level-offset')?.value;
    const off=raw===''||raw==null?0:Number(raw);
    if(!Number.isInteger(off))return {short:'Invalid level offset',detail:'Enter a whole number for the boss level offset.',error:true};
    if(uiMode==='1'){
      if(off<0||off>79)return {short:'Invalid range (±N)',detail:'Within ±N must be between 0 and 79.',error:true};
      if(!refLvl)return {short:'Within ±'+off+' of boss',detail:'Reference boss: '+refLabel+'.'};
      if(refLvl-off>80){
        return {
          short:'Impossible (±'+off+' of Lvl '+refLvl+')',
          detail:'Reference boss: '+refLabel+' → Minimum level '+(refLvl-off)+' exceeds level 80 cap. Use ±'+(refLvl-80)+'+ or Custom level range.',
          error:true,
        };
      }
      const lo=Math.max(1,refLvl-off), hi=Math.min(80,refLvl+off);
      const rng=lo===hi?'Level '+lo:'Level '+lo+'–'+hi;
      const clampNote=refLvl+off>80?' (upper bound clamped to 80 cap)':'';
      return {
        short:rng+' (within ±'+off+' of Lvl '+refLvl+')',
        detail:'Reference boss: '+refLabel+' → All members must be '+rng+clampNote+' before kill XP.',
      };
    }
    if(off<-79||off>79)return {short:'Invalid offset',detail:'Offset must be between -79 and +79.',error:true};
    const signed=off>0?'+'+off:String(off);
    if(!refLvl)return {short:'≤ boss '+signed,detail:'Reference boss: '+refLabel+'.'};
    const rawCap=refLvl+off;
    if(rawCap<1){
      return {
        short:'Impossible ('+signed+' of Lvl '+refLvl+')',
        detail:'Reference boss: '+refLabel+' → Offset '+signed+' would require level '+rawCap+' (below level 1).',
        error:true,
      };
    }
    const hi=Math.min(80,rawCap);
    const clampNote=rawCap>80?' (clamped to level 80 cap)':'';
    const underNote=off<0?' (underleveled)':'';
    const labelOff=off===0?'at or below boss Lvl '+refLvl:(off>0?'≤ boss +'+off:'≤ boss '+off);
    return {
      short:'Level ≤ '+hi+' ('+labelOff+')',
      detail:'Reference boss: '+refLabel+' → All members must be Level ≤ '+hi+underNote+clampNote+' before kill XP.',
    };
  }
  function updateInstanceHint(){
    const hint=$('ic-hint');
    const lvlHint=$('ic-level-hint');
    if(!hint)return;
    const action=$('action').value;
    const activeKind=(action==='create'||isFullEdit())?$('kind').value:'';
    if(activeKind!=='instance_clear'){hint.textContent='';return;}
    const entry=currentInstanceEntry();
    if(!entry){
      hint.textContent=instanceCatalogue?'Select a dungeon or raid.':'Instance catalogue not loaded.';
      if(lvlHint)lvlHint.textContent='Inclusive before kill XP. Checked across the whole party/raid.';
      return;
    }
    const mode=Number($('ic-size-mode').value)===1?'Exactly':'At most';
    const size=Number($('ic-group-size').value)||1;
    const cmask=readInstanceClassMask();
    const parts=[entry.name+' ('+entry.difficulty_label+')'];
    if(selectedBossIds.size){
      const names=(entry.bosses||[]).filter(b=>selectedBossIds.has(b.encounter_id)).map(b=>b.name);
      parts.push(names.length<=3?names.join(', '):names.length+' selected bosses');
    }else{
      parts.push('All '+(entry.bosses?.length||0)+' bosses in one run');
    }
    parts.push(mode+' '+size+' '+(size===1?'player/bot':'players/bots'));
    if(cmask){
      const names=classNames.filter(([bit])=>cmask&bit).map(([,n])=>n);
      parts.push(names.length<=3?names.join(' / ')+' only':names.length+' allowed classes');
    }
    const lvlInfo=resolveInstanceLevelSummary(entry);
    if(lvlHint)lvlHint.textContent=lvlInfo.detail;
    if(lvlInfo.short)parts.push(lvlInfo.short);
    hint.textContent=parts.join(' · ');
  }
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
    $('recipe-filters').hidden=kind!=='recipe_collection';
    if($('crafted-item-filters'))$('crafted-item-filters').hidden=kind!=='crafted_item';
    if($('instance-clear-filters'))$('instance-clear-filters').hidden=kind!=='instance_clear';
    if($('meta-filters'))$('meta-filters').hidden=kind!=='meta';
    $('custom-zone-label').hidden=!showZone||$('event-zone').value!=='custom';
    $('custom-zone').disabled=$('custom-zone-label').hidden;
    if(kind==='recipe_collection')updateRecipeHint(false);
    if(kind==='instance_clear')updateInstanceHint();
    if(kind==='meta')renderMetaChildren();
  }
  // Some stored flags have no checkbox. Keep them when editing the same rule.
  let killExtra=0, objectiveExtra=0;
  function fillFilter(encoded,kind){
    const [filters,tail='']=(encoded||'').split(';');
    const nums=filters.split(',').filter(Boolean).map(Number);
    if(kind==='pvp_kill'){
      const [mode=0,zone=0,area=0,flags=0,minLvl=0,winSec=0,streak=0,minHp=0,classMask=0]=nums;
      setZoneValue(zone);
      if(classMask&~1535)throw Error('Unknown opponent class.');
      killExtra=flags&16;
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
      objectiveExtra=flags&14;
      $('pvp-obj-type').value=String(objType);
      $('pvp-obj-item').value=item||'';
      $('pvp-obj-source').value=source||'';
      $('pvp-obj-flag1').checked=!!(flags&1);
      $('pvp-obj-entries').value=tail;
      return;
    }
    if(kind==='recipe_collection'){
      const [skill=171,source=0]=nums;
      if(!recipeProfessions[skill])throw Error('Unsupported crafting profession.');
      if(!(source in recipeSources))throw Error('Unsupported recipe source.');
      $('recipe-profession').value=String(skill);
      $('recipe-source').value=String(source);
      $('recipe-spells').value=tail;
      lastAutoSpellCount=tail?tail.split(',').filter(Boolean).length:0;
      updateRecipeHint(false);
      return;
    }
    if(kind==='crafted_item'){
      if(tail||nums.length!==2)throw Error('Unsupported crafted item filter.');
      const [skill=202,itemId=0]=nums;
      if(!recipeProfessions[skill])throw Error('Unsupported crafting profession.');
      if(!Number.isInteger(itemId)||itemId<0||itemId>4294967295)throw Error('Invalid crafted item ID.');
      if($('crafted-profession'))$('crafted-profession').value=String(skill);
      if($('crafted-item-id'))$('crafted-item-id').value=itemId?String(itemId):'';
      return;
    }
    if(kind==='instance_clear'){
      const [mapId=0,diff=0,wingId=0,sizeMode=0,groupSize=1,classMask=0,minLevel=0,maxLevel=0,levelMode=0,levelArg=0]=nums;
      if(nums.length!==10||!mapId||mapId>65535||diff>3||wingId>65535||sizeMode>1||groupSize<1||groupSize>40||(classMask&~1535)||levelMode>3)
        throw Error('Unsupported instance clear filter.');
      if(levelMode===0){
        if(levelArg||minLevel>80||maxLevel>80||(minLevel&&maxLevel&&minLevel>maxLevel))
          throw Error('Unsupported instance clear level filter.');
      }else{
        if(minLevel||maxLevel||levelArg>79||(levelMode===3&&levelArg<1))
          throw Error('Unsupported boss-relative level filter.');
      }
      const bosses=tail?tail.split(',').filter(Boolean).map(Number):[];
      if(bosses.some(id=>!Number.isInteger(id)||id<1||id>65535)||new Set(bosses).size!==bosses.length)
        throw Error('Invalid boss encounter IDs.');
      if($('ic-expansion'))$('ic-expansion').value='';
      if($('ic-type'))$('ic-type').value='';
      icFallbackTarget={mapId,difficulty:diff,wingId};
      selectedBossIds=new Set(bosses);
      populateInstanceSelect(mapId+':'+wingId);
      if($('ic-instance'))$('ic-instance').value=mapId+':'+wingId;
      populateInstanceDifficulties(diff);
      if($('ic-difficulty'))$('ic-difficulty').value=String(diff);
      if($('ic-size-mode'))$('ic-size-mode').value=String(sizeMode);
      if($('ic-group-size'))$('ic-group-size').value=String(groupSize);
      if($('ic-level-mode')){
        if(levelMode===0)$('ic-level-mode').value=(minLevel||maxLevel)?'custom':'0';
        else if(levelMode===1)$('ic-level-mode').value='1';
        else $('ic-level-mode').value='2';
      }
      if($('ic-level-offset')){
        $('ic-level-offset').value=levelMode===3?String(-levelArg):(levelMode===1||levelMode===2?String(levelArg):'0');
      }
      if($('ic-min-level'))$('ic-min-level').value=minLevel||'';
      if($('ic-max-level'))$('ic-max-level').value=maxLevel||'';
      setInstanceClassMask(classMask);
      syncInstanceLevelControls();
      renderInstanceBosses();
      return;
    }
    if(kind==='meta'){
      const ids=(encoded||'').split(',').filter(Boolean).map(Number);
      if(!ids.length||ids.length>maxMetaChildren||ids.some(id=>!Number.isInteger(id)||id<1||id>65535)||new Set(ids).size!==ids.length)
        throw Error('Unsupported Meta-Achievement child list.');
      selectedMetaIds=new Set(ids);
      renderMetaChildren();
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
  function selector(kind,goal){
    const readZone=()=>{
      const zone=Number($('event-zone').value==='custom'?$('custom-zone').value:$('event-zone').value);
      if($('event-zone').value==='custom'&&!zone)throw Error('Enter a zone ID.');
      return zone;
    };
    if(kind==='pvp_kill'){
      const flags=killExtra|($('pvp-flag-capital').checked?1:0)|($('pvp-flag-openworld').checked?2:0)|
        ($('pvp-flag-ungrouped').checked?4:0)|($('pvp-flag-unassisted').checked?8:0)|
        ($('pvp-flag-singlematch').checked?32:0)|($('pvp-flag-distinct-class').checked?64:0);
      const classMask=readKillClassMask();
      const base=[Number($('pvp-kill-mode').value),readZone(),Number($('pvp-area').value)||0,flags,
        Number($('pvp-min-levels').value)||0,Number($('pvp-window-sec').value)||0,
        Number($('pvp-target-streak').value)||0,Number($('pvp-min-hp').value)||0];
      if(base[0]===11&&classMask)throw Error('Siege vehicle kills cannot filter opponent classes.');
      if((flags&64)&&(base[0]>1||!goal||goal>classMask.toString(2).split('1').length-1))
        throw Error('Use honorable kills or killing blows and select enough classes for the goal.');
      if(classMask)base.push(classMask);
      return base.join(',');
    }
    if(kind==='pvp_duel'){
      if(Number($('pvp-duel-class').value)===99&&goal>9)throw Error('Choose at most 9 classic classes.');
      const flags=($('pvp-duel-mirror').checked?1:0)|($('pvp-duel-atlevel').checked?2:0)|
        ($('pvp-duel-approx').checked?4:0)|($('pvp-duel-unarmed').checked?8:0)|
        ($('pvp-duel-streak').checked?16:0)|($('pvp-duel-contested').checked?32:0);
      return [Number($('pvp-duel-class').value),flags,readZone(),Number($('pvp-duel-maxdmg').value)||0].join(',');
    }
    if(kind==='pvp_match'){
      if(Number($('pvp-arena-size').value)&&Number($('pvp-match-type').value)!==10)
        throw Error('Choose an arena match to use an arena size.');
      const flags=($('pvp-match-win').checked?1:0)|($('pvp-match-zero-deaths').checked?2:0)|
        ($('pvp-match-top-kb').checked?4:0)|($('pvp-match-rivalry').checked?8:0)|
        ($('pvp-match-wsg').checked?16:0)|($('pvp-match-ab').checked?32:0)|($('pvp-match-av').checked?64:0);
      return [Number($('pvp-match-type').value),Number($('pvp-arena-size').value),flags,
        Number($('pvp-match-hk').value)||0,Number($('pvp-match-obj').value)||0,
        Number($('pvp-match-bots').value)||0].join(',');
    }
    if(kind==='pvp_milestone'){
      if(!goal||goal!==milestoneGoal())throw Error('Check the PvP milestone goal.');
      return [Number($('pvp-ms-hk').value)||0,Number($('pvp-ms-wins').value)||0,
        Number($('pvp-ms-mask').value)||0,$('pvp-ms-perbg').checked?1:0].join(',');
    }
    if(kind==='pvp_objective'){
      const objType=Number($('pvp-obj-type').value);
      const base=[objType,readZone(),Number($('pvp-obj-item').value)||0,
        Number($('pvp-obj-source').value)||0,objectiveExtra|($('pvp-obj-flag1').checked?1:0)].join(',');
      if(objType===2){
        const entries=$('pvp-obj-entries').value.trim();
        if(!entries||!/^\d+(?:\s*,\s*\d+)*$/.test(entries))throw Error('Enter comma-separated creature IDs.');
        const ids=entries.split(',').map(Number);
        if(new Set(ids).size!==ids.length)throw Error('Enter each creature ID once.');
        return base+';'+ids.sort((a,b)=>a-b).join(',');
      }
      return base;
    }
    if(kind==='recipe_collection'){
      const skill=Number($('recipe-profession').value);
      const source=Number($('recipe-source').value);
      if(!recipeProfessions[skill])throw Error('Choose a supported crafting profession.');
      if(!(source in recipeSources))throw Error('Choose an approved recipe source filter.');
      const spells=parseRecipeSpells($('recipe-spells').value);
      if(spells.length&&goal>spells.length)
        throw Error('Goal ('+goal+') exceeds the '+spells.length+' distinct recipe spell IDs supplied.');
      const encoded=skill+','+source+(spells.length?';'+spells.join(','):'');
      if(encoded.length>maxRecipeBytes)
        throw Error('Recipe filter exceeds the '+maxRecipeBytes+'-byte server limit.');
      validateRecipeCatalogue(skill,source,spells,goal);
      return encoded;
    }
    if(kind==='crafted_item'){
      const skill=Number($('crafted-profession')?.value);
      if(!recipeProfessions[skill])throw Error('Choose a supported crafting profession.');
      const raw=String($('crafted-item-id')?.value||'').trim();
      let itemId=0;
      if(raw){
        if(!/^\d{1,10}$/.test(raw))throw Error('Enter a valid numeric crafted item ID (or leave blank for any item).');
        itemId=Number(raw);
        if(!Number.isInteger(itemId)||itemId<0||itemId>4294967295)
          throw Error('Crafted item ID is out of range.');
      }
      if(itemId>0&&craftedCatalogue&&!isCraftedBySkill(skill,itemId))
        throw Error('Item #'+itemId+' is not crafted by '+recipeProfessions[skill]+'.');
      return skill+','+itemId;
    }
    if(kind==='instance_clear'){
      const instVal=$('ic-instance')?.value||'';
      if(!instVal||!instVal.includes(':'))throw Error('Choose a dungeon or raid.');
      const [mapId,wingId]=instVal.split(':').map(Number);
      const diff=Number($('ic-difficulty')?.value);
      const sizeMode=Number($('ic-size-mode')?.value);
      const groupSize=Number($('ic-group-size')?.value);
      const classMask=readInstanceClassMask();
      const uiLevelMode=$('ic-level-mode')?.value||'0';
      let minLevel=0, maxLevel=0, levelMode=0, levelArg=0;
      if(uiLevelMode==='custom'){
        minLevel=Number($('ic-min-level')?.value)||0;
        maxLevel=Number($('ic-max-level')?.value)||0;
        if(!Number.isInteger(minLevel)||minLevel<0||minLevel>80)throw Error('Minimum level must be between 1 and 80 (or blank).');
        if(!Number.isInteger(maxLevel)||maxLevel<0||maxLevel>80)throw Error('Maximum level must be between 1 and 80 (or blank).');
        if(minLevel&&maxLevel&&minLevel>maxLevel)throw Error('Minimum level cannot exceed maximum level.');
      }else if(uiLevelMode==='1'){
        const rawOff=$('ic-level-offset')?.value;
        const off=rawOff===''||rawOff==null?0:Number(rawOff);
        if(!Number.isInteger(off)||off<0||off>79)throw Error('Within ±N level range must be a whole number between 0 and 79.');
        levelMode=1;
        levelArg=off;
      }else if(uiLevelMode==='2'){
        const rawOff=$('ic-level-offset')?.value;
        const off=rawOff===''||rawOff==null?0:Number(rawOff);
        if(!Number.isInteger(off)||off<-79||off>79)throw Error('Boss level offset must be a whole number between -79 and +79.');
        if(off<0){levelMode=3;levelArg=-off;}
        else{levelMode=2;levelArg=off;}
      }else if(uiLevelMode!=='0'){
        throw Error('Choose a valid level rule.');
      }
      if(!Number.isInteger(mapId)||mapId<1||mapId>65535)throw Error('Choose a valid dungeon or raid.');
      if(!Number.isInteger(diff)||diff<0||diff>3)throw Error('Choose a valid instance difficulty.');
      if(!Number.isInteger(wingId)||wingId<0||wingId>65535)throw Error('Choose a valid instance wing.');
      if(sizeMode!==0&&sizeMode!==1)throw Error('Choose At most or Exact group size.');
      if(!Number.isInteger(groupSize)||groupSize<1||groupSize>40)throw Error('Group size must be between 1 and 40.');
      if(classMask&~1535)throw Error('Choose valid character classes.');
      const entry=currentInstanceEntry();
      if(instanceCatalogue&&!entry)throw Error('Selected dungeon or raid is not available on this realm.');
      if(entry&&groupSize>entry.max_players)
        throw Error('Group size ('+groupSize+') exceeds the '+entry.max_players+'-player limit for '+entry.name+'.');
      const bosses=[...selectedBossIds].sort((a,b)=>a-b);
      if(entry&&bosses.length){
        const valid=new Set((entry.bosses||[]).map(b=>b.encounter_id));
        const bad=bosses.filter(id=>!valid.has(id));
        if(bad.length)throw Error('Unknown boss encounter IDs for '+entry.name+': '+bad.join(', ')+'.');
      }
      if(entry&&levelMode>0){
        const ref=referenceInstanceBoss(entry);
        const refLvl=Number(ref?.boss_level)||0;
        if(!refLvl)throw Error('Boss level metadata is unavailable for '+entry.name+'.');
        if(levelMode===1&&refLvl-levelArg>80)
          throw Error('Reference boss is level '+refLvl+'; Within ±'+levelArg+' requires minimum level '+(refLvl-levelArg)+', above the level 80 cap.');
        if(levelMode===3&&levelArg>=refLvl)
          throw Error('Offset -'+levelArg+' would require level '+(refLvl-levelArg)+' for a level '+refLvl+' reference boss.');
      }
      const encoded=[mapId,diff,wingId,sizeMode,groupSize,classMask,minLevel,maxLevel,levelMode,levelArg].join(',')+
        (bosses.length?';'+bosses.join(','):'');
      if(encoded.length>maxInstanceBytes)
        throw Error('Instance clear filter exceeds the '+maxInstanceBytes+'-byte server limit.');
      return encoded;
    }
    if(kind==='meta'){
      const ids=[...selectedMetaIds].sort((a,b)=>a-b);
      if(!ids.length)throw Error('Select at least one child achievement for a Meta-Achievement.');
      if(ids.length>maxMetaChildren)throw Error('Select at most '+maxMetaChildren+' child achievements.');
      if(goal>ids.length)throw Error('Goal ('+goal+') exceeds the '+ids.length+' selected child achievements.');
      const encoded=ids.join(',');
      if(encoded.length>maxMetaBytes)throw Error('Meta-Achievement filter exceeds the '+maxMetaBytes+'-byte server limit.');
      return encoded;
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
  function resetEventFilters(kind){
    killExtra=objectiveExtra=0;
    setZoneValue(0);
    for(const id of ['creature-min-level','creature-max-level','creature-levels-above','player-max-level','creature-entries','fish-item',
      'pvp-area','pvp-min-levels','pvp-window-sec','pvp-target-streak','pvp-min-hp','pvp-duel-maxdmg',
      'pvp-match-hk','pvp-match-obj','pvp-match-bots','pvp-ms-hk','pvp-ms-wins','pvp-obj-item','pvp-obj-source','pvp-obj-entries','recipe-spells','crafted-item-id'])
      if($(id))$(id).value='';
    $('creature-type').value='0';
    $('pvp-kill-mode').value='0';
    $('pvp-duel-class').value='0';
    $('pvp-match-type').value='0';
    $('pvp-arena-size').value='0';
    $('pvp-ms-mask').value='63';
    $('pvp-obj-type').value='1';
    $('recipe-profession').value='171';
    $('recipe-source').value='0';
    if($('crafted-profession'))$('crafted-profession').value='202';
    lastAutoSpellCount=0;
    icFallbackTarget=null;
    selectedBossIds=new Set();
    selectedMetaIds=new Set();
    if($('meta-search'))$('meta-search').value='';
    if($('meta-category-filter'))$('meta-category-filter').value='';
    if($('meta-children'))renderMetaChildren();
    if($('ic-expansion'))$('ic-expansion').value='';
    if($('ic-type'))$('ic-type').value='';
    if($('ic-size-mode'))$('ic-size-mode').value='0';
    if($('ic-group-size'))$('ic-group-size').value='1';
    if($('ic-level-mode'))$('ic-level-mode').value='0';
    if($('ic-level-offset'))$('ic-level-offset').value='0';
    if($('ic-min-level'))$('ic-min-level').value='';
    if($('ic-max-level'))$('ic-max-level').value='';
    setInstanceClassMask(0);
    syncInstanceLevelControls();
    if(instanceCatalogue)populateInstanceSelect();
    else if($('ic-bosses'))$('ic-bosses').replaceChildren();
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
    const expected=milestoneGoal();
    if(expected>0)$('goal').value=expected;
  }
  function milestoneGoal(){
    const hk=Number($('pvp-ms-hk').value)||0;
    const wins=Number($('pvp-ms-wins').value)||0;
    const mask=Number($('pvp-ms-mask').value)||0;
    const perBg=$('pvp-ms-perbg').checked?1:0;
    let bgCount=0;
    for(let b=0;b<6;b++)if(mask&(1<<b))bgCount++;
    return (hk?1:0)+(perBg?bgCount*wins:(bgCount?wins:0));
  }
  return {filteredEvents,fillFilter,filterFields,selector,resetEventFilters,syncMilestoneGoal,setKillClassMask,setRecipeCatalogue,updateRecipeHint,
    setCraftedCatalogue,isCraftedBySkill,
    setInstanceCatalogue,populateInstanceSelect,populateInstanceDifficulties,setInstanceClassMask,selectFinalBossOnly,clearBossSelection,syncInstanceLevelControls,updateInstanceHint,
    setMetaDefinitions,renderMetaChildren,clearMetaSelection,matchMetaGoalToCount,updateMetaHint};
}
