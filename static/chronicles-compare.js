'use strict';
(() => {
  const $=id=>document.getElementById(id);
  const inputs=[];
  const requested=new URLSearchParams(location.search).getAll('name').slice(0,5);
  for(let i=0;i<5;i++){
    const label=document.createElement('label');label.textContent='Character '+(i+1);
    const input=document.createElement('input');
    input.setAttribute('list','compare-roster');input.maxLength=12;input.autocomplete='off';
    input.value=requested[i]||'';inputs.push(input);label.append(input);$('compare-inputs').append(label);
  }
  async function request(path){
    const response=await fetch(path,{cache:'no-store'});const data=await response.json();
    if(!response.ok)throw Error(data.error||'Comparison unavailable.');
    return data;
  }
  function render(table,headers,rows){
    const head=table.createTHead(),body=table.createTBody();
    function cells(row,values,tag){
      for(const value of values){const cell=document.createElement(tag);cell.textContent=value;row.append(cell);}
    }
    cells(head.insertRow(),headers,'th');
    for(const row of rows)cells(body.insertRow(),row,'td');
    table.replaceChildren(head,body);
  }
  function progress(card){
    if(!card)return '—';
    if(card.player)return '✓ Earned';
    if(card.assisted)return 'Assisted · '+card.amount+'/'+card.goal;
    return card.available?card.amount+' / '+card.goal:'Unavailable';
  }
  async function compare(){
    const params=new URLSearchParams();
    for(const input of inputs){const value=input.value.trim();if(value)params.append('name',value);}
    $('compare-status').textContent='Reading achievement records…';
    try{
      const data=await request('/api/chronicles/compare?'+params);
      const p=data.players;
      render($('standings'),['Rank','Character','Player points','Player awards'],
        p.map(c=>[c.rank,c.name,c.points,c.completed]));
      render($('matrix'),['Achievement',...p.map(c=>c.name)],
        data.definitions.map(d=>[d.title,...p.map(c=>progress(c.cards[d.id]))]));
      const leaders=p.filter(c=>c.rank===1).map(c=>c.name);
      $('compare-results').hidden=p.length===0;
      $('compare-status').textContent='Azeroth-'+data.realm+' · '+(leaders.length===1?leaders[0]+' leads.':
        leaders.length?leaders.join(', ')+' share first place.':'No matching characters.')+
        (data.missing.length?' Unavailable: '+data.missing.join(', ')+'.':'')+' Ranked by Player points, then Player awards.';
      history.replaceState(null,'','/chronicles/compare?'+params);
    }catch(error){$('compare-results').hidden=true;$('compare-status').textContent=error.message;}
  }
  $('compare').onsubmit=event=>{event.preventDefault();compare();};
  request('/api/session').then(session=>{
    const names=new Set([...(session.bots||[]),...(session.groups?.groups||[]).flatMap(g=>g.members)]);
    for(const name of [...names].sort())$('compare-roster').append(new Option(name,name));
  }).catch(()=>{});
  if(requested.length>=2)compare();
})();
