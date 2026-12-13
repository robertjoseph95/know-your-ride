const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

// Read the actual admitted rows, not a second maintenance database.
const root = path.resolve(__dirname, '..');
const dep = path.join(root, 'wrench_deploy');
const ship = fs.readFileSync(path.join(dep, 'index.html'), 'utf8');
const data = fs.readFileSync(path.join(dep, ship.match(/src="\/(data\.[a-f0-9]+\.js)"/)[1]), 'utf8');
const {v: models} = JSON.parse(data.slice(data.indexOf('=') + 1).trim().replace(/;$/, ''));
const pilot = [38739, 676, 12981];
const oil = (mileage, date) => ({service_type:'Engine Oil & Filter Change', mileage, date});
const readModule = (html, marker) => {
  const i = html.indexOf(marker);
  assert.notEqual(i, -1);
  return html.slice(i, html.indexOf('</script>', i));
};
function boot(html, {token = '', fetch = () => assert.fail('unexpected fetch'), date = [2026, 11, 12]} = {}) {
  const local = new Map([['kyr_session', token]]);
  const localStorage = {getItem:key => local.get(key) ?? null, setItem:(key,v) => local.set(key,String(v))};
  const VEH = Object.fromEntries([...pilot,669].map(id => [id,structuredClone(models.find(v => v.id === id))]));
  const env = {VEH, localStorage, fetch, Date:class extends Date {constructor(...args){super(...(args.length?args:date));}}};
  env.window = env;
  vm.runInNewContext(readModule(html,'/*WRENCH_DUE_v1*/'),env);
  return env;
}
const reply = (status, payload) => ({status,json:async () => payload});

for(const file of ['wrench_demo.html','wrench_deploy/index.html']){
  const html=fs.readFileSync(path.join(root,file),'utf8');
  test(file+': guests get a useful free answer only for the pilot configurations',()=>{
    const e=boot(html);
    for (const id of pilot) {
      const plan=e.kyrDue.garageOil(id,null,false);
      assert.match(plan.title, id===12981?/8,000 mi or 12 months/:/7,500 mi or 12 months/);
      assert.match(plan.detail,/Normal schedule, whichever comes first/);
      assert.equal(plan.action,'maint');
      assert.equal(e.VEH[id].maint[0].ver,1,'oil interval is in the existing free preview');
      assert.equal(e.VEH[id].maint[0].desc,'Engine oil & filter change');
    }
    assert.equal(e.kyrDue.garageOil(669,70000,false),null,'mixed-engine Elantra is not in this pilot');
    const base=e.VEH[676].maint[0];
    base.ver=0;
    assert.equal(e.kyrDue.garageOil(676,70000,false),null);
    base.ver=1;
    e.VEH[676].maint.push({...base,id:999});
    assert.equal(e.kyrDue.garageOil(676,70000,false),null,'duplicate verified rules do not create a plan');
  });
  test(file+': a successful empty history prompts for the last service, not an overdue claim',()=>{
    const e=boot(html,{token:'fixture'});
    e.kyrDue.setLog(676,[]);
    assert.match(e.kyrDue.garageOil(676,90000,false).title,/No oil change logged/);
    assert.equal(e.kyrDue.garageOil(676,90000,false).action,'history');
  });
  test(file+': uses one whole service record and lets date or actual entered mileage trigger',()=>{
    const e=boot(html,{token:'fixture'});
    e.kyrDue.setLog(676,[oil(65000,'2026-11-03'),oil(57000,'2026-06-01')]);
    const plan=e.kyrDue.garageOil(676,69000,false);
    assert.match(plan.title,/Next oil/);
    assert.match(plan.detail,/By 72,500 mi or Nov 3, 2027, whichever comes first/);
    assert.match(e.kyrDue.garageOil(676,72500,false).title,/mileage reached/);
    assert.equal(e.kyrDue.garageOil(676,null,false).action,'mileage');
    e.kyrDue.setLog(676,[oil(65000,'2025-12-12')]);
    assert.match(e.kyrDue.garageOil(676,null,false).title,/date reached/);
    assert.match(e.kyrDue.garageOil(676,61000,false).title,/Check current mileage/);
  });
  test(file+': conflicting readings, invalid dates, and missing odometer are not fabricated',()=>{
    const e=boot(html,{token:'fixture'});
    for(const records of [
      [oil(70000,'2026-06-01'),oil(60000,'2026-11-01')],
      [oil(70000,'2026-11-01'),oil(60000,'2026-11-01')],
      [oil(64000,'2026-02-30')],[oil(64000,'2027-01-01')],[oil('', '2026-11-01')]
    ]) {
      e.kyrDue.setLog(676,records);
      assert.match(e.kyrDue.garageOil(676,99999,false).title,/Check the oil change entries/);
    }
    e.kyrDue.setLog(676,[oil(64000,'2026-11-01')]);
    assert.equal(e.kyrDue.garageOil(676,'',false).action,'mileage');
    assert.match(e.kyrDue.garageOil(676,'',false).title,/Next oil/);
  });
  test(file+': a leap-day service clamps the twelve-month deadline to February 28',()=>{
    const e=boot(html,{token:'fixture',date:[2025,1,28]});
    e.kyrDue.setLog(676,[oil(38000,'2024-02-29')]);
    assert.match(e.kyrDue.garageOil(676,null,false).title,/date reached/);
    assert.match(e.kyrDue.garageOil(676,null,false).detail,/Feb 28, 2025/);
    const row=e.VEH[676].maint[0], entry=oil(38000,'2024-02-29');
    assert.match(e.kyrDue.itemTagFor(676,row),/Due estimate: By 45,500 mi or Feb 28, 2025/);
    assert.match(e.kyrDue.nextDueLine(676,entry),/Estimate from this entry. By 45,500 mi or Feb 28, 2025/);
    assert.equal(e.kyrDue.compute(676).items.find(x=>x.key==='oil').dueDate.getDate(),28);
  });
  test(file+': Santa Fe guards observed and projected schedule boundaries in all three views',()=>{
    const id=12981;
    for(const [last,current,extra] of [
      [92000,91999],[98000,99999],[98000,null],[70000,100000],[70000,100001],
      [70000,null,{service_type:'Tire Rotation',date:'2026-12-01',mileage:101000}]
    ]) {
      const e=boot(html,{token:'fixture'});
      const saved=[{id,mileage:current}];
      e.localStorage.setItem('kyr_garage',JSON.stringify(saved));
      const entry=oil(last,'2026-11-15');
      e.kyrDue.setLog(id,extra?[extra,entry]:[entry]);
      const card=e.kyrDue.garageOil(id,current,false), row=e.VEH[id].maint[0];
      assert.match(card.title,/Check applicable oil schedule/);
      assert.match(card.detail,/No normal-use estimate/);
      assert.equal(card.action,'maint');
      assert.match(e.kyrDue.itemTagFor(id,row),/Normal-use reference only/);
      assert.match(e.kyrDue.nextDueLine(String(id),entry),/No normal-use estimate/);
      assert.equal((e.kyrDue.compute(id).items||[]).some(x=>x.key==='oil'),false);
    }
    const e=boot(html,{token:'fixture'});
    e.localStorage.setItem('kyr_garage',JSON.stringify([{id,mileage:74000}]));
    const entry=oil(70000,'2026-11-15'), row=e.VEH[id].maint[0];
    e.kyrDue.setLog(id,[entry]);
    assert.match(e.kyrDue.garageOil(id,74000,false).detail,/By 78,000 mi or Nov 15, 2027/);
    assert.match(e.kyrDue.itemTagFor(id,row),/By 78,000 mi or Nov 15, 2027/);
    assert.match(e.kyrDue.nextDueLine(id,entry),/By 78,000 mi or Nov 15, 2027/);
    assert.equal(e.kyrDue.compute(id).items.find(x=>x.key==='oil').dueMi,78000);
  });
  test(file+': high-mileage rule is not applied to the other pilot vehicles',()=>{
    const e=boot(html,{token:'fixture'});
    for(const id of [676,38739]){
      const entry=oil(104000,'2026-11-15');
      e.localStorage.setItem('kyr_garage',JSON.stringify([{id,mileage:105000}]));
      e.kyrDue.setLog(id,[entry]);
      assert.match(e.kyrDue.garageOil(id,105000,false).detail,/By 111,500 mi/);
      assert.match(e.kyrDue.itemTagFor(id,e.VEH[id].maint[0]),/By 111,500 mi/);
      assert.match(e.kyrDue.nextDueLine(id,entry),/By 111,500 mi/);
    }
  });
  test(file+': maintenance uses the latest oil entry; expanded history names its own entry',()=>{
    const e=boot(html,{token:'fixture'});
    const old=oil(38000,'2025-02-18'), recent=oil(46000,'2026-02-26');
    e.localStorage.setItem('kyr_garage',JSON.stringify([{id:676,mileage:50000}]));
    e.kyrDue.setLog(676,[old,recent]);
    const row=e.VEH[676].maint[0];
    assert.match(e.kyrDue.itemTagFor(676,row),/By 53,500 mi or Feb 26, 2027/);
    assert.match(e.kyrDue.nextDueLine(676,old),/Estimate from this entry. By 45,500 mi or Feb 18, 2026/);
    e.kyrDue.setLog(676,[old,recent,oil(45000,'2026-11-29')]);
    assert.match(e.kyrDue.itemTagFor(676,row),/Check your oil change entries/);
    assert.match(e.kyrDue.nextDueLine(676,recent),/Check your oil change entries/);
    assert.doesNotMatch(e.kyrDue.badgeHTML(676),/Oil due/);
  });
  test(file+': conflicting receipt mileage never combines with the other record date',()=>{
    const id=12981, current=47000, recent=oil(38000,'2026-11-15');
    const e=boot(html,{token:'fixture',date:[2026,11,13]});
    const row=e.VEH[id].maint[0];
    e.localStorage.setItem('kyr_garage',JSON.stringify([{id,mileage:current}]));
    e.kyrDue.setLog(id,[oil(43000,'2026-10-15'),recent]);
    const card=e.kyrDue.garageOil(id,current,false);
    assert.match(card.title,/Check the oil change entries/);
    assert.equal(card.action,'history');
    assert.match(e.kyrDue.itemTagFor(id,row),/Check your oil change entries/);
    assert.match(e.kyrDue.nextDueLine(id,recent),/Check your oil change entries/);
    assert.doesNotMatch(e.kyrDue.itemTagFor(id,row),/51,000/);
    e.kyrDue.setLog(id,[oil(35000,'2026-10-15'),recent]);
    assert.match(e.kyrDue.garageOil(id,current,false).title,/mileage reached/);
    assert.match(e.kyrDue.itemTagFor(id,row),/Due estimate: By 46,000 mi or Nov 15, 2027/);
  });
  test(file+': a delayed maintenance response does not redraw a different vehicle',()=>{
    const callbacks=[];
    const body={innerHTML:''};
    const env={curTab:'maint',__kyrCurV:676,window:{kyrDue:true},kyrDue:{ensure:(id,cb)=>callbacks.push(cb)},
      renderMaintGated:v=>String(v.id),renderOverview(){},renderHistory(){},renderSafetyTab(){},
      document:{getElementById:()=>body}};
    const fn=html.slice(html.indexOf('function renderMBody(v){'),html.indexOf('function closeModalUI(){'));
    vm.runInNewContext(fn,env);
    env.renderMBody({id:676});
    env.__kyrCurV='12981';
    env.renderMBody({id:12981});
    body.innerHTML='waiting';
    callbacks[1]();
    callbacks[0]();
    assert.equal(body.innerHTML,'12981');
  });
  test(file+': failed history differs from empty; requests coalesce and can be retried',async()=>{
    let calls=0;
    const e=boot(html,{token:'fixture',fetch:async () => ++calls===1?reply(503,{ok:false}):reply(200,{ok:true,entries:[]})});
    const check=()=>new Promise(resolve=>e.kyrDue.ensure(676,resolve));
    assert.deepEqual(await Promise.all([check(),check()]),[false,false]);
    assert.equal(calls,1);
    assert.match(e.kyrDue.garageOil(676,50000,true).detail,/history unavailable/);
    assert.equal(await check(),true);
    assert.equal(calls,2);
    assert.match(e.kyrDue.garageOil(676,50000,false).title,/No oil change logged/);
  });
  test(file+': a stale account response never supplies the new account’s saved-car card',async()=>{
    let resolveOld,calledOld=false;
    const e=boot(html,{token:'old',fetch:(url,{headers})=>headers.Authorization==='Bearer old'
      ?new Promise(resolve=>{resolveOld=resolve;})
      :Promise.resolve(reply(200,{ok:true,entries:[]}))});
    e.kyrDue.ensure(676,()=>{calledOld=true;});
    e.localStorage.setItem('kyr_session','new');
    assert.equal(await new Promise(resolve=>e.kyrDue.ensure(676,resolve)),true);
    resolveOld(reply(200,{ok:true,entries:[oil(10000,'2024-06-05')]}));
    await new Promise(setImmediate);
    assert.equal(calledOld,false);
    assert.match(e.kyrDue.garageOil(676,40000,false).title,/No oil change logged/);
    e.localStorage.setItem('kyr_session','');
    assert.equal(e.kyrDue.garageOil(676,40000,false).action,'maint');
  });
  test(file+': pilot owns the oil message without removing a separate older badge for another service',()=>{
    const e=boot(html,{token:'fixture'});
    e.localStorage.setItem('kyr_garage',JSON.stringify([{id:676,mileage:40000}]));
    e.kyrDue.setLog(676,[oil(10000,'2024-06-05'),{service_type:'Tire Rotation',date:'2026-08-03',mileage:31000}]);
    assert.match(e.kyrDue.badgeHTML(676),/Oil due/);
    assert.match(e.kyrDue.badgeHTML(676,true),/Tire rotation due/);
    assert.doesNotMatch(e.kyrDue.badgeHTML(676,true),/Oil due/);
  });
}
