'use strict';
function chroniclesCriteria($,isFullEdit){
  const pvpEvents=new Set(['pvp_kill','pvp_duel','pvp_match','pvp_milestone','pvp_objective']);
  const filteredEvents=new Set(['fish_filtered','hunt_count','hunt_distinct','recipe_collection',...pvpEvents]);
  const zoneKinds=new Set(['fish_filtered','hunt_count','hunt_distinct','pvp_kill','pvp_duel','pvp_objective']);
  const recipeProfessions={171:'Alchemy',164:'Blacksmithing',185:'Cooking',333:'Enchanting',202:'Engineering',
    129:'First Aid',773:'Inscription',755:'Jewelcrafting',165:'Leatherworking',197:'Tailoring'};
  const recipeSources={0:'Any source',1:'Trainer',2:'Vendor',3:'Quest',4:'Discovery',5:'Automatically learned',
    6:'Crafted recipe',7:'Dungeon drop',8:'Raid drop',9:'World drop',10:'Chest or container',
    11:'Pickpocketing',12:'Skinning',13:'Scripted interaction'};
  const maxRecipeSpells=100, maxRecipeBytes=768;
  let recipeCatalogue=null;
  let lastAutoSpellCount=0;
  function setRecipeCatalogue(map){recipeCatalogue=map&&Object.keys(map).length?map:null;}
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
    $('custom-zone-label').hidden=!showZone||$('event-zone').value!=='custom';
    $('custom-zone').disabled=$('custom-zone-label').hidden;
    if(kind==='recipe_collection')updateRecipeHint(false);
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
      'pvp-match-hk','pvp-match-obj','pvp-match-bots','pvp-ms-hk','pvp-ms-wins','pvp-obj-item','pvp-obj-source','pvp-obj-entries','recipe-spells'])
      $(id).value='';
    $('creature-type').value='0';
    $('pvp-kill-mode').value='0';
    $('pvp-duel-class').value='0';
    $('pvp-match-type').value='0';
    $('pvp-arena-size').value='0';
    $('pvp-ms-mask').value='63';
    $('pvp-obj-type').value='1';
    $('recipe-profession').value='171';
    $('recipe-source').value='0';
    lastAutoSpellCount=0;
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
  return {filteredEvents,fillFilter,filterFields,selector,resetEventFilters,syncMilestoneGoal,setKillClassMask,setRecipeCatalogue,updateRecipeHint};
}
