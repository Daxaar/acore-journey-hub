'use strict';
window.QuestDiscovery = (() => {
  const view = $('discovery-view'), character = $('discovery-character'), faction = $('discovery-faction');
  const progress = $('discovery-progress'), sort = $('discovery-sort'), showSeasonal = $('discovery-show-seasonal');
  const panel = $('discovery'), content = $('discovery-content'), status = $('discovery-status');
  const bounds = [...$('level-ranges').querySelectorAll('input')];
  const labels = {completed:'✓ Completed', in_progress:'◐ In progress', not_started:'○ Not started',
    unknown:'? Unknown', alternative:'⊘ Untaken alternative'};
  const kinds = {required:'Required hand-in',active:'Active prerequisite',suggested:'Suggested follow-up',
    breadcrumb:'Breadcrumb',condition:'Condition',exclusive:'Exclusive choice',group:'Required group'};
  let page = 0, detail = null, controller, previousSearch;
  function button(text, action) {
    const b = node('button', text, 'subtle-button');
    b.type = 'button'; b.onclick = action;
    return b;
  }
  function badge(value) {
    return node('span', labels[value], 'story-mark story-'+value);
  }
  function levels(start) {
    return 'Minimum level '+(start.minimum ?? 'unavailable')+' · Recommended '+(start.recommended ?? 'unavailable');
  }
  function summary(item) {
    const line = node('div', null, 'story-summary');
    if(item.starts || item.chain_id) line.append(node('strong', item.length+' quests in chain'));
    if(item.progress) {
      line.append(badge(item.progress));
      if(item.completed != null) line.append(node('span', item.completed+' handed in'));
    }
    if(!item.starts) line.append(node('span',levels(item)));
    if(item.starts?.length===1) line.append(node('span',levels(item.starts[0])));
    if(item.starts?.length>1) {
      for(const start of item.starts) line.append(node('span','#'+start.id+' · '+levels(start)));
    }
    if(item.starts?.length===0) line.append(node('span','Starting levels unavailable'));
    if(item.seasonal) line.append(node('span','Seasonal'));
    return line;
  }
  let resultsTop=0;
  function open(id, chains=true) {
    if(!detail) resultsTop=content.scrollTop;
    detail = {id,chains};
    load(true);
  }
  function actions(id, chainId, listButton) {
    const group=node('div',null,'story-actions');
    if(listButton) group.append(listButton);
    const graph=button('',()=>QuestChain.showGraph(id,character.value,graph,chainId,faction.value));
    graph.title='Visualise chain';
    graph.innerHTML='<svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 8v4H5v4m7-4h7v4"/><circle cx="12" cy="5" r="3"/><circle cx="5" cy="19" r="3"/><circle cx="19" cy="19" r="3"/></svg>';
    graph.setAttribute('aria-haspopup','dialog');
    graph.setAttribute('aria-label','Visualise chain for quest #'+id);
    group.append(graph);
    return group;
  }
  function entry(item) {
    const row = node('div',null,'story-row');
    const title = button(item.title,()=>open(item.id, Boolean(item.starts)));
    title.classList.add('story-title');
    appendQuestFaction(title,item.quest_side);
    row.append(title,summary(item));
    if(item.chain_id) row.append(actions(item.id,item.chain_id,button('Open chain',()=>open(item.chain_id))));
    else if(item.starts) row.append(actions(item.match?.id ?? item.starts[0]?.id ?? item.id,item.id));
    if(item.match && item.match.title!==item.title)
      row.append(node('small','Matching step · '+item.match.title+' #'+item.match.id));
    return row;
  }
  function step(q, chain) {
    const row = node('li',null,'story-step');
    const link = questLinks(q.title,q.id);
    const local=link.querySelector('a');
    local.target='_blank'; local.rel='noopener';
    appendQuestFaction(local,q.quest_side);
    row.append(link,node('small','#'+q.id));
    if(q.progress) row.append(badge(chain.untaken?.includes(q.id)?'alternative':q.progress));
    const start = chain.starts?.find(s=>s.id===q.id);
    if(start) row.append(node('small',levels(start)));
    if(q.seasonal) row.append(node('small','Seasonal'));
    return row;
  }
  function renderDetail({item,links}) {
    const heading=node('h3',item.title);
    appendQuestFaction(heading,item.quest_side);
    content.append(heading,summary(item));
    if(item.chain_id) content.append(actions(item.id,item.chain_id,button('Open full chain',()=>open(item.chain_id))));
    else if(item.layers) content.append(actions(item.starts[0]?.id ?? item.id,item.id));
    if(item.uncertain) content.append(node('p','Some prerequisites or their order could not be established.'));
    const list=node('ol',null,'story-steps');
    const layers=item.layers || [[item]];
    const hasBranching=Boolean(item.starts?.length>1 || layers.some(l=>l.length>1));
    for(const layer of layers) {
      const wholeChoice=layer.length>1 && (item.alternatives||[]).some(group=>layer.every(q=>group.includes(q.id)));
      if(layer.length>1) {
        list.append(node('li',wholeChoice?'Choose one':'Parallel steps','story-group'));
      }
      for(const q of layer) {
        const row=step(q,item);
        const choiceGroup=!wholeChoice && (item.alternatives||[]).find(group=>group.includes(q.id));
        if(choiceGroup) {
          const peers=choiceGroup.filter(id=>id!==q.id).map(id=>'#'+id).join(', ');
          row.append(node('small',peers?'Exclusive choice (or '+peers+')':'Exclusive choice'));
        }
        if(hasBranching) {
          const parentIds=[...new Set(links.filter(e=>e.kind==='required' && e.target===q.id && e.source_chain===item.id).map(e=>e.source))];
          if(parentIds.length) row.append(node('small','After '+parentIds.map(id=>'#'+id).join(', ')));
        }
        list.append(row);
      }
    }
    if(item.unresolved?.length) {
      list.append(node('li','Order unknown','story-group'));
      for(const q of item.unresolved) list.append(step(q,item));
    }
    content.append(list);
    const related=node('div',null,'story-links');
    for(const e of links) {
      const outgoing=item.layers ? e.source_chain===item.id : e.source===item.id;
      const other=outgoing?e.target_chain:e.source_chain;
      const id=outgoing?e.target:e.source;
      const text=kinds[e.kind]+' · '+e.source_title+' #'+e.source+' → '+e.target_title+' #'+e.target;
      if(item.layers && e.source_chain===e.target_chain) {
        if(!['suggested','breadcrumb','condition','active'].includes(e.kind)) continue;
        related.append(node('p',text));
      } else {
        const direction=['group','exclusive','condition'].includes(e.kind)?'Related':outgoing?'Following':'Preceding';
        const sameChain=!item.layers && other!=null && other===item.chain_id;
        const label=direction+(sameChain?' step in this chain':other?' chain':' quest');
        const link=button(label+' · '+text,()=>open(sameChain?id:(other||id),!sameChain && Boolean(other)));
        related.append(other && !sameChain?actions(id,other,link):link);
      }
    }
    if(related.childElementCount) content.append(node('h4','Connections'),related);
  }
  function back() {detail=null;load(true,resultsTop);}
  async function load(focus=false,top=0) {
    window.QuestChain?.dismissGraph();
    controller?.abort();
    const current=controller=new AbortController();
    const chains=detail?detail.chains:view.value==='chains';
    const params=new URLSearchParams({hide_seasonal:showSeasonal.checked?'0':'1'});
    $('quest-context').textContent=character.value
      ? 'Filtered by faction, race and class. Changing faction clears the character. Level and other requirements may still apply.'
      : 'Search any step to find its chain. Open quest titles in a new tab to read the journal.';
    if(character.value) params.set('name',character.value);
    else params.set('faction',faction.value);
    if(detail) params.set('id',detail.id);
    else {
      for(const input of bounds) if(input.value) params.set(input.name,input.value);
      params.set('page',page);params.set('q',state.search);params.set('class',state.classId);
      params.set('sort',sort.value);params.set('progress',progress.value);
    }
    content.replaceChildren();
    if(detail) content.append(button('← Back to results',back));
    $('discovery-pages').hidden=true;
    status.textContent='Reading saved quests…';
    $('quest-count').textContent='—';
    $('quest-owner').textContent=character.value||'World catalogue';
    $('quest-view-label').textContent=chains?'Quest chains':'Quest progress';
    $('quest-refresh').disabled=true;
    const timeout=setTimeout(()=>current.abort(),20000);
    try {
      const response=await fetch((chains?'/api/quest-chains?':'/api/quest-catalogue?')+params,
        {cache:'no-store',signal:current.signal});
      const data=await response.json();
      if(controller!==current)return;
      if(!response.ok) throw new Error(data.error||'Quest data unavailable.');
      faction.value=data.faction;
      status.textContent=data.history_available===false?'Character unavailable. Eligibility is unfiltered and progress is unknown.':'';
      if(detail) {
        $('quest-count').textContent=(chains?'Chain #':'Quest #')+data.item.id;
        renderDetail(data);
      } else {
        $('quest-count').textContent=data.total.toLocaleString()+(chains?' chains':' quests');
        if(!data.total) content.append(node('p','No matches. Try another title or clear a filter.'));
        for(const item of data.items) content.append(entry(item));
        $('discovery-pages').hidden=data.total<=data.page_size;
        $('discovery-prev').disabled=page===0;
        $('discovery-next').disabled=(page+1)*data.page_size>=data.total;
        $('discovery-page').textContent='Page '+(page+1)+' of '+Math.max(1,Math.ceil(data.total/data.page_size));
      }
      $('quest-refreshed').textContent='Last successful refresh · '+new Date().toLocaleTimeString();
      content.scrollTop=top;
      if(focus) content.focus({preventScroll:true});
    } catch(e) {
      if(controller===current) status.textContent=e.name==='AbortError'?'Request timed out. Try Refresh Now.':e.message;
    } finally {
      clearTimeout(timeout);
      if(controller===current) $('quest-refresh').disabled=groupBusy;
    }
  }
  function sync(reset) {
    window.QuestChain?.dismissGraph();
    controller?.abort();controller=null;
    const all=state.mode==='all', active=all && Boolean(view.value);
    $('discovery-controls').hidden=!all;
    $('discovery-filters').hidden=panel.hidden=!active;
    $('level-note').hidden=view.value!=='chains';
    $('quest-browser').classList.toggle('discovering',active);
    $('quest-search').placeholder=active?'Title or exact quest ID…':'Title, text or exact quest ID…';
    if(!active) {
      content.replaceChildren();
      return false;
    }
    ++state.listRequest;++state.detailRequest;
    state.listController?.abort();state.detailController?.abort();
    state.selected=null;state.list=null;clearDetail();error('');updateControls();saveURL();
    const names=new Set(selectedRoster()?.members||[]);
    const chosen=character.value;
    character.replaceChildren(new Option('Browse without a character',''));
    for(const name of [...names].sort()) character.add(new Option(name,name));
    character.value=names.has(chosen)?chosen:'';
    if(chosen && !character.value) faction.value='both';
    progress.disabled=!character.value;
    if(progress.disabled)progress.value='all';
    const key=JSON.stringify([state.search,state.classId,view.value]);
    if(reset || chosen!==character.value || key!==previousSearch){page=0;resultsTop=0;detail=null;}
    previousSearch=key;
    return load();
  }
  view.onchange=()=>{
    loadList(true);
    if(view.value) $('quest-browser').scrollIntoView({block:'nearest'});
  };
  faction.onchange=()=>{
    character.value='';
    progress.disabled=true;
    progress.value='all';
    page=0;resultsTop=0;detail=null;load();
  };
  character.onchange=()=>{
    faction.value='both';
    progress.disabled=!character.value;
    if(progress.disabled)progress.value='all';
    page=0;resultsTop=0;detail=null;load();
  };
  $('clear-levels').onclick=()=>{
    for(const input of bounds) input.value='';
    page=0;resultsTop=0;detail=null;load();
  };
  for(const input of bounds) input.onkeydown=e=>{if(e.key==='Enter') input.blur();};
  for(const control of [progress,sort,showSeasonal,...bounds]) control.onchange=()=>{page=0;resultsTop=0;detail=null;load();};
  $('discovery-prev').onclick=()=>{page--;load(true);};
  $('discovery-next').onclick=()=>{page++;load(true);};
  return {sync};
})();
