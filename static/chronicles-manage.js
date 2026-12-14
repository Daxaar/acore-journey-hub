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
  let token='', definitions=[];
  function report(value){$('manage-status').textContent=value||'';}
  async function request(path,body){
    const options=body?{method:'POST',headers:{'Content-Type':'application/json','X-Dashboard-Token':token},body:JSON.stringify(body)}:{cache:'no-store'};
    const response=await fetch(path,options);
    const data=await response.json();
    if(!response.ok){const error=Error(data.error||'Chronicles management unavailable.');error.status=response.status;throw error;}
    return data;
  }
  function fields(){
    const action=$('action').value;
    $('pick-label').hidden=action==='create';
    $('display-fields').hidden=action==='retire'||action==='restore';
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
    const row=definitions.find(item=>String(item.id)===$('definition').value);
    if($('action').value!=='edit'||!row)return;
    for(const key of ['title','objective','icon','minutes'])$(key).value=row[key];
  }
  async function load(){
    try{
      const data=await request('/api/chronicles/manage');
      definitions=data.definitions;
      const selected=$('definition').value;
      $('definition').replaceChildren(...definitions.map(d=>new Option(d.title+(d.retired?' (retired)':''),d.id)));
      if(definitions.some(d=>String(d.id)===selected))$('definition').value=selected;
      const list=$('history');list.replaceChildren();
      for(const item of data.requests){
        const entry=document.createElement('li');
        for(const [tag,value] of [['time',String(item.when).slice(0,19)+' UTC'],['strong',item.title||'Achievement '+item.definition_id],['span',item.action+' · '+item.status],['span',item.result]]){
          const cell=document.createElement(tag);cell.textContent=value;entry.append(cell);
        }
        list.append(entry);
      }
      if(!data.requests.length){const entry=document.createElement('li');entry.textContent='No catalogue changes recorded.';list.append(entry);}
      $('unlock').hidden=true;$('manage-content').hidden=false;$('queue').disabled=!data.canPublish;
      report(data.canPublish?'':'The catalogue writer is unavailable on this Hub.');
      fill();
    }catch(error){
      $('manage-content').hidden=true;
      $('unlock').hidden=error.status!==403;
      report(error.message);
    }
  }
  function minutes(value){
    if(!/^\d\d:\d\d$/.test(value))throw Error('Enter both times.');
    const [hours,min]=value.split(':').map(Number);
    return hours*60+min;
  }
  $('unlock').onsubmit=async event=>{
    event.preventDefault();
    try{await request('/api/combat-dashboard/unlock',{key:$('manage-key').value});$('manage-key').value='';await load();}
    catch(error){report(error.message);}
  };
  $('definition-form').onsubmit=async event=>{
    event.preventDefault();
    const button=$('queue');
    button.disabled=true;
    try{
      const action=$('action').value,payload={action};
      if(action!=='create')payload.definition_id=Number($('definition').value);
      if(action==='create'||action==='edit'){
        for(const key of ['title','objective','icon'])payload[key]=$(key).value;
        payload.minutes=Number($('minutes').value);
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
    }catch(error){button.disabled=false;report(error.message);}
  };
  for(const [kind,[label]] of Object.entries(types))$('kind').add(new Option(label,kind));
  $('kind').onchange=options;
  $('action').onchange=()=>{fields();fill();};
  $('definition').onchange=fill;
  $('manage-refresh').onclick=load;
  options();
  request('/api/session').then(session=>{token=session.token;return load();}).catch(error=>report(error.message));
})();
