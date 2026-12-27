const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const tick = () => new Promise(resolve => setImmediate(resolve));
const nodes = new Map();
const element = () => ({
  value:'', parentElement:{}, options:[], append(){}, add(){}, addEventListener(){},
  setAttribute(){}, replaceChildren(){}, querySelector(){}, querySelectorAll(){return [];}
});
function field(id){
  if(!nodes.has(id)) nodes.set(id,element());
  return nodes.get(id);
}
const row={id:1,title:'Fishing',kind:'fish',goal:5,revision:1,points:10,target:0};
let revision=2;
const writes=[];
let requests=[];
async function fetch(path,options){
  if(options.method==='POST') writes.push(JSON.parse(options.body));
  if(options.method==='POST'&&writes.at(-1).action==='apply'){
    requests=[];
    return {ok:true,json:async()=>({applied:1,rejected:0})};
  }
  const data=path.endsWith('session')?{token:'test'}:path.includes('progress')?
    {definition_id:1,revision,has_progress:false}:{definitions:[row],requests,canPublish:true,live:{state:"ready"}};
  return {ok:true,json:async()=>data};
}
const context=vm.createContext({document:{getElementById:field,createElement:element,createTextNode:t=>({textContent:t})},
  Option:class {constructor(title,value){this.title=title;this.value=value;}},fetch,setTimeout,clearTimeout});
const run=file=>vm.runInContext(fs.readFileSync('static/'+file+'.js','utf8'),context);
async function test(){
  field('action').value='create';
  run('chronicles-criteria');
  const controls=context.chroniclesCriteria(field,()=>true);
  const html=fs.readFileSync('static/chronicles-manage.html','utf8');
  const boxes=Array.from(html.matchAll(/data-class-bit="(\d+)"/g),m=>({dataset:{classBit:m[1]}}));
  field('pvp-kill-classes').querySelectorAll=()=>boxes;
  const icBoxes=Array.from(html.matchAll(/data-ic-class-bit="(\d+)"/g),m=>({dataset:{icClassBit:m[1]}}));
  field('ic-classes').querySelectorAll=()=>icBoxes;
  field('event-zone').options=[{value:'0'}];
  for(const [kind,goal,encoded,valid] of require('./chronicles-selectors.json').concat([
    ['hunt_count',3,'33,1,1,0,10,20;1,20,3,18',true],['fish_filtered',1,'38,0,0,123',true],
    ['recipe_collection',2,'164,2;7001,7002',true],['recipe_collection',1,'165,0',true],
    ['recipe_collection',3,'164,2;7001,7002',false],['recipe_collection',1,'186,0',false],
    ['crafted_item',10,'202,4384',true],['crafted_item',50,'202,0',true],['crafted_item',5,'333,38912',true],
    ['crafted_item',1,'186,0',false],['crafted_item',1,'202,4384;1',false],
    ['instance_clear',1,'36,0,0,1,1,1,0,0,0,0',true],['instance_clear',1,'36,0,0,1,1,1,18,22,0,0',true],
    ['instance_clear',1,'36,0,0,0,2,17,0,0,1,2;161,167',true],['instance_clear',1,'36,0,0,0,2,0,0,0,1,0',true],
    ['instance_clear',1,'189,0,165,0,2,0,0,0,2,2;447',true],['instance_clear',1,'189,0,165,0,2,0,0,0,3,2;447',true],
    ['instance_clear',1,'36,0,0,2,1,0,0,0,0,0',false],['instance_clear',1,'36,0,0,0,1,512,0,0,0,0',false],
    ['instance_clear',1,'36,0,0,0,1,0,0,81,0,0',false],['instance_clear',1,'36,0,0,0,1,0,25,20,0,0',false],
    ['instance_clear',1,'36,0,0,0,1,0,0,0,3,0',false]
  ])){
    controls.resetEventFilters(kind);
    const roundTrip=()=>{
      controls.fillFilter(encoded,kind);
      return controls.selector(kind,goal);
    };
    if(valid)assert.equal(roundTrip(),encoded);
    else assert.throws(roundTrip,/./,encoded);
  }
  // Strict crafted-item catalogue rejection in editor
  controls.setCraftedCatalogue({202:[4384]});
  controls.fillFilter('202,4384','crafted_item');
  assert.equal(controls.selector('crafted_item',10),'202,4384');
  controls.fillFilter('202,6948','crafted_item');
  assert.throws(()=>controls.selector('crafted_item',1),/not crafted by Engineering/);
  controls.fillFilter('202,0','crafted_item');
  assert.equal(controls.selector('crafted_item',25),'202,0');
  controls.setCraftedCatalogue(null);
  run('chronicles-manage');
  await tick();
  field('definition').value='1';
  field('action').value='edit';
  field('action').onchange();
  await tick();
  const submit=()=>field('definition-form').onsubmit({preventDefault(){}});
  await submit();
  assert.deepEqual(writes,[],'stale form must not submit old fields under the new revision');
  assert.equal(row.revision,1);
  assert.equal(field('queue').disabled,true);
  assert.match(field('edit-progress-note').textContent,/refresh/i);
  Object.assign(row,{revision:2,goal:12});
  await field('manage-refresh').onclick();
  await tick();
  await submit();
  assert.equal(writes.length,1);
  assert.equal(writes[0].expected_revision,2);
  assert.equal(writes[0].goal,12);
  const positions=[];
  field('place-before').add=option=>positions.push(option);
  context.Option=class {constructor(title,value){this.title=title;this.value=value;}};
  field('kind').value='fish';
  field('action').value='create';
  field('action').onchange();
  assert.equal(positions[0].title,'Fishing');
  assert.equal(positions[0].value,'50');
  field('place-before').value=positions[0].value;
  field('place-before').onchange();
  await submit();
  assert.equal(writes[1].action,'create');
  assert.equal(writes[1].display_order,50);
  assert.equal(field('apply-live').disabled,true);
  requests=[{id:17,status:'pending',action:'create',title:'New fish'}];
  await field('manage-refresh').onclick();
  await tick();
  assert.equal(field('apply-live').disabled,false);
  await field('apply-live').onclick();
  assert.deepEqual(writes[2],{action:'apply',pending:[17]});
  assert.equal(field('apply-live').disabled,true);
  assert.match(field('apply-state').textContent,/1 applied on A2/);
}
test().catch(error=>{console.error(error);process.exitCode=1;});
