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
    character_state:['Saved character progress',[[1,'Level'],[2,'Gold held'],[3,'Played days'],[4,'Distinct quests'],[5,'Lowest base Fishing, Cooking and First Aid skill']]]
  };
  let token='', definitions=[], canPublish=false;
  const correctionTypes = new Set([...Object.keys(types),'fish_filtered']);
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
      'Unsaved copy of '+row.title+'. The new achievement uses the same criterion'+
      (supported?'.': ' and fixed steps.')+' Existing awards are never copied.':'Choose an achievement to copy.';
  }
  function report(value){$('manage-status').textContent=value||'';}
  async function request(path,body){
    const options=body?{method:'POST',headers:{'Content-Type':'application/json','X-Dashboard-Token':token},body:JSON.stringify(body)}:{cache:'no-store'};
    const response=await fetch(path,options);
    const data=await response.json();
    if(!response.ok)throw Error(data.error||'Chronicles management unavailable.');
    return data;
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
    const timed=$('kind').value==='fish_window';
    $('target-label').hidden=timed;
    $('start-label').hidden=$('end-label').hidden=!timed;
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
      }
    }
    if(action==='requirement'){
      $('correction-goal').value=row?.goal||'';
      $('correction-description').value=row?.objective||'';
    }
    correction();
  }
  async function load(){
    try{
      const data=await request('/api/chronicles/manage');
      definitions=data.definitions;
      const selected=$('definition').value;
      $('definition').replaceChildren(...definitions.map(d=>new Option(d.title+(d.archived?' (archived)':d.retired?' (withheld)':''),d.id)));
      if(definitions.some(d=>String(d.id)===selected))$('definition').value=selected;
      const list=$('history');list.replaceChildren();
      for(const item of data.requests){
        const entry=document.createElement('li');
        for(const [tag,value] of [['time',String(item.when).slice(0,19)+' UTC'],['strong',item.title||'Achievement '+item.definition_id],['span',(item.action==='retire'?'archive':item.action)+' · '+item.status],['span',item.result]]){
          const cell=document.createElement(tag);cell.textContent=value;entry.append(cell);
        }
        list.append(entry);
      }
      if(!data.requests.length){const entry=document.createElement('li');entry.textContent='No catalogue changes recorded.';list.append(entry);}
      $('manage-content').hidden=false;canPublish=data.canPublish;
      report(data.canPublish?'':'The catalogue writer is unavailable on this Hub.');
      fill();
    }catch(error){
      $('manage-content').hidden=true;
      report(error.message);
    }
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
      }
      if(action==='create'){
        payload.kind=$('kind').value;
        payload.goal=Number($('goal').value);
        payload.points=Number($('points').value);
        payload.target=payload.kind==='fish_window'?minutes($('start').value)*1440+minutes($('end').value):Number($('target').value);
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
  options();
  request('/api/session').then(session=>{token=session.token;return load();}).catch(error=>report(error.message));
})();
