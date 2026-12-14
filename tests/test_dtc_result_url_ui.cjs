const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const root = path.resolve(__dirname,'..');
function loadLookup(text, search) {
  const el = {'cl-input':{value:''},'cl-results':{innerHTML:''}};
  const location = {pathname:'/',search};
  const replaces = [];
  let tab = 'garage';
  const context = {
    URLSearchParams, location, VEH:{},
    DB:{dtc:{P0300:'Random/multiple misfire',P0301:'Cylinder 1 misfire',P0420:'Catalyst efficiency'}},
    document:{
      getElementById:id=>el[id],
      querySelector:()=>({getAttribute:()=>tab})
    },
    history:{replaceState(_state,_title,url){replaces.push(url);location.search=new URL(url,'https://example.test').search;}},
    clIsPinned:()=>false, dtcFixes:()=>'', htmlEsc:str=>str.replace(/&/g,'&amp;').replace(/</g,'&lt;'),
    switchTab(name){tab=name;context.kyrSyncURL();}
  };
  const from = text.indexOf('/*WRENCH_DEEPLINK_v27*/');
  const lookup = text.indexOf('function lookupCode(){');
  assert(from>=0 && lookup>=0);
  vm.runInNewContext(text.slice(from,text.indexOf('function openModal(',from))
    +text.slice(lookup,text.indexOf('/* DTC code pinning',lookup)),context);
  context.__kyrBooting=false;
  context.__kyrReplaying=true;
  context.kyrApplyURL();
  context.__kyrReplaying=false;
  return {location,replaces,el,context,edit(value){el['cl-input'].value=value;context.lookupCode();}};
}

for (const file of ['wrench_demo.html','wrench_deploy/index.html']) {
  const text = fs.readFileSync(path.join(root,file),'utf8');
  test(file+': a cleared lookup drops the previous code without creating a history entry',()=>{
    const run = loadLookup(text,'?code=P0420');
    assert.match(run.el['cl-results'].innerHTML,/P0420/);
    assert.deepEqual(run.replaces,[]);
    run.edit('');
    assert.match(run.el['cl-results'].innerHTML,/ENTER A DTC CODE/);
    assert.equal(run.location.search,'?tab=codes');
    run.edit('   ');
    assert.deepEqual(run.replaces,['/?tab=codes']);
    assert.doesNotMatch(loadLookup(text,run.location.search).el['cl-results'].innerHTML,/dtc-card/);
  });

  test(file+': unmatched text is not shared; matching prefix and exact edits are restorable',()=>{
    const run = loadLookup(text,'?code=P0420');
    run.edit('zz999');
    assert.match(run.el['cl-results'].innerHTML,/NO MATCH FOR ZZ999/);
    assert.equal(run.location.search,'?tab=codes');
    run.context.switchTab('garage');
    run.context.switchTab('codes');
    assert.equal(run.location.search,'?tab=codes');
    run.edit(' p03 ');
    assert.equal(run.location.search,'?tab=codes&code=P03');
    assert.match(loadLookup(text,run.location.search).el['cl-results'].innerHTML,/Cylinder 1 misfire/);
    run.edit('p0300');
    assert.equal(run.location.search,'?tab=codes&code=P0300');
    assert.match(loadLookup(text,run.location.search).el['cl-results'].innerHTML,/Random\/multiple misfire/);
  });
}
