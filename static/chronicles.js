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
  let generation=0;
  async function pin(character,id,button,token){
    button.disabled=true;
    try{
      const session=await api('/api/session');
      if(token!==generation)return;
      await api('/api/chronicles/pin',{method:'POST',headers:{'Content-Type':'application/json',
        'X-Dashboard-Token':session.token},body:JSON.stringify({name:character.name,id,rev:character.rev})});
      if(token===generation)await load(character.name);
    }catch(error){
      if(token===generation)el('notice').textContent=error.message;
      button.disabled=false;
    }
  }
  async function load(name){
    const token=++generation;
    el('content').hidden=true;
    el('notice').textContent='Reading the latest records…';
    try{
      const data=await api('/api/chronicles?name='+encodeURIComponent(name));
      if(token!==generation)return;
      const c=data.character;
      el('notice').textContent=c.running?'Last server check-in '+String(c.last).slice(0,19)+' UTC. Progress is recorded while tracking is active.':
        'Tracking unconfirmed. Showing saved records only.';
      el('summary').textContent=[c.name+' · Level '+c.level,'Azeroth-'+c.realm,
        data.points+' Player points',data.completed+' / '+data.cards.length+' Player awards'].join('     •     ');
      el('cards').replaceChildren();el('history').replaceChildren();
      const priority=a=>a.id===c.pin?0:!a.available?4:a.player?3:a.amount?1:2;
      data.cards.sort((a,b)=>priority(a)-priority(b));
      for(const a of data.cards){
        const card=node(el('cards'),'article',null,a.id===c.pin?'pinned':'');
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
        if(a.player)node(flags,'span','Player');
        if(a.assisted)node(flags,'span','Assisted','assist');
        const progress=node(card,'progress');
        progress.max=a.goal; progress.value=a.amount;
        progress.setAttribute('aria-label',a.title+' Player progress');
        const foot=node(card,'footer');
        node(foot,'strong',a.amount+' / '+a.goal);
        if(!c.running)node(foot,'span',c.pin===a.id?'Pinned':'');
        else if(!a.available)node(foot,'span','Tracking unavailable');
        else if(data.canPin){
          const chosen=c.pin===a.id;
          const button=node(foot,'button',chosen?'Unpin':'Pin in game');
          button.onclick=()=>pin(c,chosen?0:a.id,button,token);
        }else node(foot,'code',c.pin===a.id?'Pinned · /chron clear':'/chron pin '+a.id);
      }
      if(!data.history.length)node(el('history'),'li','Your first adventure awaits.');
      for(const h of data.history){
        const li=node(el('history'),'li');
        node(li,'time',String(h.when).slice(0,19)+' UTC');
        node(li,'strong',h.title);
        node(li,'span',h.tier+(h.points?'  +'+h.points:''),h.tier==='Assisted'?'assist':'');
      }
      el('content').hidden=false;
    }catch(error){if(token===generation)el('notice').textContent=error.message;}
  }
  el('choose').onsubmit=e=>{e.preventDefault();load(el('hero').value.trim());};
  api('/api/session').then(s=>{for(const name of s.bots||[])node(el('roster'),'option').value=name;}).catch(()=>{});
  const name=new URLSearchParams(location.search).get('name');
  if(name){el('hero').value=name;load(name);}
})();
