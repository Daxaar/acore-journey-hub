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
async function fetch(path,options){
  if(options.method==='POST') writes.push(JSON.parse(options.body));
  const data=path.endsWith('session')?{token:'test'}:path.includes('progress')?
    {definition_id:1,revision,has_progress:false}:{definitions:[row],requests:[],canPublish:true};
  return {ok:true,json:async()=>data};
}
const context=vm.createContext({document:{getElementById:field,createElement:element},
  Option:class {},fetch});
const run=file=>vm.runInContext(fs.readFileSync('static/'+file+'.js','utf8'),context);
async function test(){
  field('action').value='create';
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
}
test().catch(error=>{console.error(error);process.exitCode=1;});
