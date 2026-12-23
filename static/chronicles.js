'use strict';
(() => {
  const el=id=>document.getElementById(id);
  const categories={fish:'Fishing',visit:'Exploration',boss:'Dungeons & Raids',hunt:'Combat & Hunting',pvp:'PvP',quest:'Progression',economy:'Commerce',professions:'Professions',archived:'Archived'};
  const expanded=new Set();
  let groups=[], fallback=[], selected='', category='', board=null;
  let rosterVersion=0,boardVersion=0,busy=0,signature='';
  function node(parent,tag,text,cls){
    const n=document.createElement(tag);
    if(text!=null)n.textContent=text;
    if(cls)n.className=cls;
    parent.append(n);
    return n;
  }
  async function api(path){
    const response=await fetch(path,{cache:'no-store'});
    const body=await response.json();
    if(!response.ok)throw Error(body.error||'Board unavailable.');
    return body;
  }
  function chooserStatus(message){
    el('chooser-status').hidden=!message;
    el('chooser-status').textContent=message||'';
  }
  function showNotice(data){
    const c=data.character;
    const utc=value=>String(value).slice(0,19);
    let note=c.running?'Last server check-in '+utc(c.last)+' UTC.':'Chronicles status unconfirmed. Showing saved records.';
    const gap=data.coverage?.[0];
    if(gap){
      const start=utc(gap.first),end=utc(gap.last);
      note+=' Latest realm coverage gap: '+(start===end?start:start+' to '+end)+' UTC ('+gap.dropped+' events missed).';
    }
    el('notice').textContent=note;
  }
  function renderRow(parent,a){
    const row=node(parent,'article',null,'achievement-row'+(a.player?' earned':''));
    const main=node(row,'div',null,'achievement-main');
    const tile=node(main,'span','✦','achievement-icon');
    tile.setAttribute('aria-hidden','true');
    if(/^[\w_]+$/.test(a.icon||'')){
      const icon=document.createElement('img');
      icon.alt='';
      icon.addEventListener('load',()=>{tile.replaceChildren(icon);},{once:true});
      icon.addEventListener('error',()=>icon.remove(),{once:true});
      icon.src='/icons/'+encodeURIComponent(a.icon.toLowerCase())+'.jpg';
    }
    const name=node(main,'div',null,'achievement-name');
    node(name,'h3',a.title);
    const description=node(name,'p',a.text);
    if(a.type==='boss'&&a.target){
      const ref=wowheadLink('↗','npc',a.target);
      ref.setAttribute('aria-label','Look up this boss on Wowhead');
      description.append(' ',ref);
    }
    const tags=[];
    tags.push(categories[a.type]||'Other');
    if(a.minutes)tags.push('~'+a.minutes+' min');
    if(a.player)tags.push(a.player==='unknown'?'Earned (date unknown)':'Earned '+String(a.player).slice(0,10));
    if(a.assisted)tags.push(a.assisted==='unknown'?'Assisted (date unknown)':'Assisted '+String(a.assisted).slice(0,10));
    if(a.retired)tags.push('Archived');
    else if(!a.available&&!a.player&&!a.assisted)tags.push('Unavailable');
    node(name,'small',tags.join(' · '),'achievement-tags');
    const progress=node(main,'div',null,'achievement-progress');
    node(progress,'span',a.amount+' / '+a.goal);
    const bar=node(progress,'progress');
    bar.max=a.goal;bar.value=a.amount;
    bar.setAttribute('aria-label',a.title+' Player progress');
    const points=node(main,'div',null,'achievement-points');
    node(points,'strong',a.points);node(points,'span','points');
    const criteria=a.criteria?.length?a.criteria:(a.locations||[]).map(z=>({label:z.label,amount:z.visited?1:0,goal:1,done:!!z.visited}));
    if(criteria.length){
      const details=node(row,'details',null,'achievement-criteria');
      details.open=expanded.has(a.id);
      node(details,'summary','Criteria · '+criteria.filter(c=>c.done).length+' / '+criteria.length);
      const items=node(details,'ul');
      for(const c of criteria){
        if(c.goal>1){
          const li=node(items,'li',null,'criterion-bar'+(c.done?' done':''));
          node(li,'span',(c.done?'✓ ':'○ ')+c.label+' · '+c.amount.toLocaleString()+' / '+c.goal.toLocaleString());
          const pbar=node(li,'progress');
          pbar.max=c.goal;pbar.value=c.amount;
        }else{
          node(items,'li',(c.done?'✓ ':'○ ')+c.label,c.done?'done':'');
        }
      }
      details.addEventListener('toggle',()=>{if(details.open)expanded.add(a.id);else expanded.delete(a.id);});
    }
  }
  function renderList(){
    // The API already orders each category by catalogue position, then ID.
    const group=a=>a.retired?'archived':a.type;
    const keys=Object.keys(categories).filter(key=>board.cards.some(a=>group(a)===key));
    const cards=keys.flatMap(key=>board.cards.filter(a=>group(a)===key));
    if(category&&!keys.includes(category))category='';
    const nav=el('categories');nav.replaceChildren();
    for(const key of ['',...keys]){
      const rows=key?cards.filter(a=>group(a)===key):cards;
      const b=node(nav,'button',key?(categories[key]||'Other'):'All');
      b.type='button';
      b.setAttribute('aria-pressed',String(key===category));
      node(b,'small',rows.filter(a=>a.player).length+'/'+rows.length);
      b.onclick=()=>{category=key;renderList();nav.querySelector('[aria-pressed="true"]')?.focus();};
    }
    el('list-title').textContent=category?(categories[category]||'Other'):'Adventure Board';
    const list=el('cards');list.replaceChildren();
    const visible=cards.filter(a=>!category||group(a)===category);
    for(const a of visible.sort((a,b)=>Number(!!b.player)-Number(!!a.player)))renderRow(list,a);
    if(!list.childElementCount)node(list,'p','No achievements available.');
  }
  async function load(name,background=false){
    const version=background?boardVersion:++boardVersion;
    if(!background){
      if(name!==selected){expanded.clear();category='';}
      selected=name;signature='';board=null;el('content').hidden=true;
      el('notice').textContent=name?'Reading the latest records…':'Choose a character to see their adventures.';
    }
    if(!name)return;
    busy++;
    try{
      const data=await api('/api/chronicles?name='+encodeURIComponent(name));
      if(version!==boardVersion)return;
      showNotice(data);
      const nextSignature=JSON.stringify([data.character.name,data.character.running,data.cards,data.history]);
      if(background&&signature===nextSignature)return;
      signature=nextSignature;board=data;
      const c=data.character;
      el('summary').textContent=[c.name+' · Level '+c.level,'Azeroth-'+c.realm,
        data.points+' Player points',data.completed+' / '+data.cards.length+' Player awards'].join('     •     ');
      renderList();
      const history=el('history');history.replaceChildren();
      if(!data.history.length)node(history,'li','No awards recorded yet.');
      for(const h of data.history){
        const li=node(history,'li');
        node(li,'time',h.when==='unknown'?'Date unknown':String(h.when).slice(0,19)+' UTC');
        node(li,'strong',h.title);
        node(li,'span',h.tier+(h.points?'  +'+h.points:''),h.tier==='Assisted'?'assist':'');
      }
      el('content').hidden=false;
    }catch(error){
      if(version===boardVersion&&!background)el('notice').textContent=error.message;
    }finally{busy--;}
  }
  function choose(name){
    const url=new URL(location.href);
    if(name)url.searchParams.set('name',name);else url.searchParams.delete('name');
    history.replaceState(null,'',url);
    el('compare-link').href='/chronicles/compare'+(name?'?name='+encodeURIComponent(name):'');
    load(name);
  }
  async function characters({requested='',auto=false,reload=false}={}){
    const version=++rosterVersion;
    const group=groups.find(g=>g.id===el('group').value);
    const query=el('query').value.trim();
    if(!/^[A-Za-z]{0,12}$/.test(query)){chooserStatus('Search with up to 12 letters.');return;}
    chooserStatus('');
    try{
      let names;
      if(group)names=group.members.filter(name=>name.toLowerCase().startsWith(query.toLowerCase()));
      else{
        const result=await api('/api/characters?'+new URLSearchParams({q:query}));
        const matches=result.characters.map(character=>character[0]);
        names=query?matches:[...new Set([...fallback,...matches])];
      }
      if(version!==rosterVersion)return;
      if(requested&&!names.some(n=>n.toLowerCase()===requested.toLowerCase()))names.unshift(requested);
      const picker=el('hero');
      picker.replaceChildren(new Option('Choose a character',''));
      for(const name of [...new Set(names)])picker.add(new Option(name,name));
      const desired=requested||selected;
      picker.value=names.find(n=>n.toLowerCase()===desired.toLowerCase())||(auto?names[0]||'':'');
      if(!names.length)chooserStatus('No matching characters.');
      if(picker.value!==selected)choose(picker.value);
      else if(reload&&picker.value)load(picker.value);
    }catch(error){
      if(version!==rosterVersion)return;
      chooserStatus(error.message);
      if(requested&&!selected){
        el('hero').add(new Option(requested,requested));
        el('hero').value=requested;
        choose(requested);
      }
    }
  }
  el('group').addEventListener('change',()=>{el('query').value='';characters({auto:true});});
  el('hero').addEventListener('change',()=>choose(el('hero').value));
  el('choose').addEventListener('submit',event=>{event.preventDefault();characters({auto:true});});
  el('refresh').addEventListener('click',()=>characters({auto:true,reload:true}));
  window.setInterval(()=>{
    if(selected&&!busy&&document.visibilityState==='visible')load(selected,true);
  },12000);
  const requested=new URLSearchParams(location.search).get('name')||'';
  api('/api/session').then(session=>{
    groups=session.groups?.groups||[];
    fallback=[...new Set([...groups.flatMap(g=>g.members),...(session.bots||[])])].sort((a,b)=>a.localeCompare(b));
    for(const group of groups)el('group').add(new Option(group.name,group.id));
    const current=groups.find(g=>g.id===session.groups?.selected);
    if(current&&(!requested||current.members.some(n=>n.toLowerCase()===requested.toLowerCase())))el('group').value=current.id;
    return characters({requested,auto:!!current});
  }).catch(()=>characters({requested}));
})();
