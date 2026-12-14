const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const root = path.resolve(__dirname,'..');

function boot(html, existing = new Map(), storageDenied = false) {
  const controls = [
    'g-search','kyr-search-startup','kyr-search-status','kyr-search-retry',
    'kyr-hs-make','sel-make','sel-year','sel-sort'
  ];
  const els = Object.fromEntries(controls.map(id => [id,{
    value:'',textContent:'',hidden:true,disabled:true,classList:{toggle(){}},events:{},
    addEventListener(type, fn) { this.events[type] = fn; }
  }]));
  const doc = {getElementById:id=>els[id],activeElement:els['g-search']};
  let reloads = 0, pending;
  const calls = [];
  function checkStorage(){if(storageDenied)throw Error('Storage denied');}
  const e = {
    document:doc,location:{reload(){++reloads;}},
    sessionStorage:{
      getItem(key){checkStorage();return existing.get(key)||null;},
      setItem(key,value){checkStorage();existing.set(key,value);},
      removeItem(key){checkStorage();existing.delete(key);}
    },
    setTimeout(fn) { pending=fn; return 1; },clearTimeout(){pending=null;}
  };
  e.window=e;
  const start=html.indexOf('/*WRENCH_SEARCH_STARTUP*/');
  assert.ok(start>0&&start<html.indexOf('const KYR_CATALOG_AVAILABLE='));
  vm.runInNewContext(html.slice(start,html.indexOf('</script>',start)),e);
  const searchStub=()=>e.gSearchInput=function(show){calls.push([els['g-search'].value,show]);};
  const ready=()=>{searchStub();return e.kyrVehicleSearch.finish(true);};
  return {e,els,doc,calls,ready,existing,tick:()=>pending?.(),reloads:()=>reloads,
    type(value){els['g-search'].value=value;els['g-search'].events.input();},
    status:()=>els['kyr-search-status'].textContent,
    retry:()=>els['kyr-search-retry'].events.click()
  };
}

for(const file of ['wrench_demo.html','wrench_deploy/index.html']){
  const html=fs.readFileSync(path.join(root,file),'utf8');
  test(file+': early typing replays only the latest query once',()=>{
    const a=boot(html);
    a.type('old search');a.type('2020 Hyundai Palisade');
    assert.equal(a.status(),'Loading vehicle catalog...');
    assert.deepEqual(a.calls,[]);
    assert.equal(a.ready(),true);
    assert.equal(a.status(),'');
    assert.deepEqual(a.calls,[['2020 Hyundai Palisade',true]]);
    assert.equal(a.els['sel-sort'].disabled,false);
    a.e.kyrVehicleSearch.finish(true);
    a.type('2020 Hyundai Elantra');
    assert.deepEqual(a.calls,[['2020 Hyundai Palisade',true],['2020 Hyundai Elantra',undefined]]);
  });
  test(file+': clearing is respected and a fast load never flashes a message',()=>{
    const a=boot(html);
    a.type('2020 Hyundai Palisade');a.type('');
    assert.equal(a.ready(),false);
    assert.deepEqual(a.calls,[]);
    assert.equal(a.status(),'');
    const b=boot(html);
    b.ready();b.tick();assert.equal(b.status(),'');assert.deepEqual(b.calls,[]);
  });
  test(file+': a completed background search does not reopen the dropdown after blur',()=>{
    const a=boot(html);
    a.type('2020 Hyundai Elantra');a.doc.activeElement=null;
    assert.equal(a.ready(),true);
    assert.deepEqual(a.calls,[['2020 Hyundai Elantra',false]]);
  });
  test(file+': an unavailable catalog stays distinct from no results and can be retried',()=>{
    const a=boot(html);
    a.tick();assert.match(a.status(),/Loading/);
    a.type('2020 Hyundai Palisade');a.e.kyrVehicleSearch.finish(false);
    assert.match(a.status(),/did not load/);
    assert.equal(a.els['kyr-search-retry'].hidden,false);
    assert.equal(a.els['sel-sort'].disabled,true);
    assert.deepEqual(a.calls,[]);
    a.type('2020 Hyundai Elantra');a.retry();
    assert.equal(a.reloads(),1);
    const b=boot(html,a.existing);
    assert.equal(b.els['g-search'].value,'2020 Hyundai Elantra');
    assert.equal(a.existing.size,0,'one-shot tab draft removed after read');
    assert.equal(b.ready(),true);
    assert.deepEqual(b.calls,[['2020 Hyundai Elantra',true]]);
    const blocked=boot(html,new Map(),true);
    blocked.e.kyrVehicleSearch.finish(false);
    blocked.retry();
    assert.equal(blocked.reloads(),1,'retry still possible when browser storage is blocked');
  });
  test(file+': missing or empty catalog uses the unavailable path',()=>{
    const start=html.indexOf('const KYR_CATALOG_AVAILABLE=');
    const end=html.indexOf('const VEH={};',start);
    const header=html.slice(start,end);
    for(const payload of [undefined,{}, {v:[],dtc:{}}]){
      const env=payload===undefined?{}:{__D__:payload};
      assert.equal(vm.runInNewContext(header+';Boolean(KYR_CATALOG_AVAILABLE)',env),false);
    }
    assert.equal(vm.runInNewContext(header+';Boolean(KYR_CATALOG_AVAILABLE)',{__D__:{v:[{id:1}],dtc:{}}}),true);
    assert.match(html,/if\(!KYR_CATALOG_AVAILABLE\)\{kyrVehicleSearch\.finish\(false\);[^}]*return;\}/);
    assert.doesNotMatch(html, /id="g-search"[^>]+oninput=/);
  });
}
