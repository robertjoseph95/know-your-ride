
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const root = path.resolve(__dirname,'..');

function boot(text, search) {
  const tabs = [], calls = [];
  const els = Object.fromEntries(['cl-input','cl-ready-controls','cl-results','cl-load-error','cl-retry'].map(id => [
    id,{hidden:id==='cl-load-error',value:'',maxLength:6,props:{},listeners:{},
      setAttribute(key,value){this.props[key]=value;},
      addEventListener(type,fn){this.listeners[type]=fn;}}
  ]));
  const location = {pathname:'/',search,hash:'',
    reload(){calls.push(['reload',this.search]);},replace(url){calls.push(['replace',url]);}};
  const context = {
    URLSearchParams, window:{location},switchTab(tab){tabs.push(tab);},
    document:{getElementById:id=>els[id]}
  };
  const start = text.indexOf('/*WRENCH_DTC_CATALOG_RETRY*/');
  assert(start>=0);
  vm.runInNewContext(text.slice(start,text.indexOf('function lookupCode()',start)),context);
  context.kyrDtcCatalogUnavailable();
  return {tabs,calls,els,retry:()=>els['cl-retry'].listeners.click()};
}

for(const file of ['wrench_demo.html','wrench_deploy/index.html']){
  const text=fs.readFileSync(path.join(root,file),'utf8');
  test(file+': an unavailable catalog leaves the driver on the requested code',()=>{
    assert.match(text,/if\(!KYR_CATALOG_AVAILABLE\)\{kyrVehicleSearch\.finish\(false\);kyrDtcCatalogUnavailable\(\);return;\}/);
    assert.match(text,/id="cl-load-error" hidden/);
    const a=boot(text,'?code=p0300');
    assert.deepEqual(a.tabs,['codes']);
    assert.equal(a.els['cl-input'].value,'P0300');
    assert.equal(a.els['cl-input'].readOnly,true);
    assert.equal(a.els['cl-input'].props['aria-describedby'],'cl-load-status');
    assert.equal(a.els['cl-ready-controls'].hidden,true);
    assert.equal(a.els['cl-results'].hidden,true);
    assert.equal(a.els['cl-load-error'].hidden,false);
    a.retry();
    assert.deepEqual(a.calls,[['reload','?code=p0300']]);
  });

  test(file+': the Code Lookup tab can retry with or without an incoming link',()=>{
    const direct=boot(text,'?tab=codes');
    assert.deepEqual(direct.tabs,['codes']);
    direct.retry();
    assert.deepEqual(direct.calls,[['reload','?tab=codes']]);
    const generic=boot(text,'?v=676');
    assert.deepEqual(generic.tabs,[]);
    generic.retry();
    assert.deepEqual(generic.calls,[['replace','/?tab=codes']]);
  });
}
