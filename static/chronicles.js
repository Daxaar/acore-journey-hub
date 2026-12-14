'use strict';
(() => {
  const el=id=>document.getElementById(id);
  function node(parent,tag,text,cls){
    const n=document.createElement(tag);
    if (text!=null) n.textContent=text;
    if (cls) n.className=cls;
    parent.append(n);
    return n;
  }
  async function api(path,options={}){
    const response=await fetch(path,{cache:'no-store',...options});
    const body=await response.json();
    if (!response.ok) throw Error(body.error || 'Board unavailable.');
    return body;
  }
  let generation=0, version=0, busy=0;
  let selected='', signature='';
  function boardSignature(data){
    return JSON.stringify([data.character.name,data.character.running,data.character.rev,
      data.character.tracked,data.canPin,data.cards]);
  }
  async function track(character,id,tracking,button,token){
    button.disabled=true;
    busy++; version++;
    try{
      const session=await api('/api/session');
      if(token!==generation)return;
      await api('/api/chronicles/track',{method:'POST',headers:{'Content-Type':'application/json',
        'X-Dashboard-Token':session.token},body:JSON.stringify({name:character.name,id,track:tracking,rev:character.rev})});
      if(token===generation)await load(character.name,false);
    }catch(error){
      if(token===generation)el('notice').textContent=error.message;
      button.disabled=false;
    }finally{busy--;}
  }
  async function load(name,background=false){
    const token=background?generation:++generation;
    const readVersion=version;
    if(!background){
      selected=name;
      signature='';
      el('content').hidden=true;
      el('notice').textContent='Reading the latest records…';
    }
    busy++;
    try{
      const data=await api('/api/chronicles?name='+encodeURIComponent(name));
      if(token!==generation || readVersion!==version)return;
      const c=data.character;
      const nextSignature=boardSignature(data);
      el('notice').textContent=c.running?'Last server check-in '+String(c.last).slice(0,19)+' UTC. Achievements earn progress automatically.':
        'Tracking unconfirmed. Showing saved records only.';
      const gap=data.coverage?.[0];
      if(gap){
        const first=String(gap.first).slice(0,19);
        const last=String(gap.last).slice(0,19);
        const period=first===last?first:first+' to '+last;
        el('notice').textContent+=' Latest realm coverage gap: '+period+' UTC ('+gap.dropped+' events missed).';
      }
      if(background && signature===nextSignature)return;
      signature=nextSignature;
      el('summary').textContent=[c.name+' · Level '+c.level,'Azeroth-'+c.realm,
        data.points+' Player points',data.completed+' / '+data.cards.length+' Player awards'].join('     •     ');
      el('cards').replaceChildren();el('history').replaceChildren();
      const tracked=new Set(c.tracked || []);
      const priority=a=>tracked.has(a.id)?0:!a.available?4:a.player?3:a.amount?1:2;
      data.cards.sort((a,b)=>priority(a)-priority(b));
      for(const a of data.cards){
        const chosen=tracked.has(a.id);
        const card=node(el('cards'),'article',null,tracked.has(a.id)?'pinned':'');
        const tag={fish:'Fishing',visit:'Exploration',boss:'The Deadmines'}[a.type];
        node(card,'small',tag+'   ·   ~'+a.minutes+' min   ·   '+a.points+' pts');
        node(card,'h3',a.title);
        const description=node(card,'p',a.text);
        if(a.type==='boss'){
          const ref=wowheadLink('↗','npc',a.target);
          ref.setAttribute('aria-label','Look up this boss on Wowhead');
          description.append(' ',ref);
        }
        for(const z of a.locations)node(card,'div',(z.visited?'✓ ':'○ ')+z.label,'location');
        const flags=node(card,'div',null,'flags');
        if(a.player)node(flags,'span','Player · '+String(a.player).slice(0,19)+' UTC');
        if(a.assisted)node(flags,'span','Assisted · '+String(a.assisted).slice(0,19)+' UTC','assist');
        const progress=node(card,'progress');
        progress.max=a.goal; progress.value=a.amount;
        progress.setAttribute('aria-label',a.title+' Player progress');
        const foot=node(card,'footer');
        node(foot,'strong',a.amount+' / '+a.goal);
        if(!c.running)node(foot,'span',chosen?'Tracked':'');
        else if(!a.available&&!chosen)node(foot,'span','Tracking unavailable');
        else if(data.canPin){
          const button=node(foot,'button',chosen?'Stop Tracking':'Track');
          button.onclick=()=>track(c,a.id,!chosen,button,token);
        }else node(foot,'code',chosen?'/chron untrack '+a.id:'/chron track '+a.id);
      }
      if(!data.history.length)node(el('history'),'li','Your first adventure awaits.');
      for(const h of data.history){
        const li=node(el('history'),'li');
        node(li,'time',String(h.when).slice(0,19)+' UTC');
        node(li,'strong',h.title);
        node(li,'span',h.tier+(h.points?'  +'+h.points:''),h.tier==='Assisted'?'assist':'');
      }
      el('content').hidden=false;
    }catch(error){
      if(token===generation && !background)el('notice').textContent=error.message;
    }finally{busy--;}

  }
  el('choose').onsubmit=e=>{e.preventDefault();load(el('hero').value.trim());};
  api('/api/session').then(s=>{for(const name of s.bots||[])node(el('roster'),'option').value=name;}).catch(()=>{});
  window.setInterval(()=>{
    if(selected && !busy && document.visibilityState==='visible')load(selected,true);
  },12000);
  const name=new URLSearchParams(location.search).get('name');
  if(name){el('hero').value=name;load(name);}
})();
