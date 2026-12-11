const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

function storage(allowWrite = true) {
  const values = new Map();
  return {
    getItem: key => values.get(key) ?? null,
    setItem(key, value) {
      if (!allowWrite) throw new Error('Storage disabled');
      values.set(key, String(value));
    },
    removeItem: key => values.delete(key),
  };
}

const vehicles = {
  1: {id: 1, make: 'Honda', model: 'Civic', year: 2020},
  2: {id: 2, make: 'Toyota', model: 'Corolla', year: 2020},
  3: {id: 3, make: 'Ford', model: 'Escape', year: 2020},
};

function boot(html, opts = {}) {
  const nodes = new Map();
  const elem = id => {
    if (!nodes.has(id)) nodes.set(id, {
      innerHTML: '', textContent: '', hidden: true,
      focus() { this.focused = true; },
      classList: {add() {}, remove() {}},
      firstChild: {innerHTML: ''},
      querySelector: () => ({}),
    });
    return nodes.get(id);
  };
  const localStorage = opts.localStorage || storage();
  const sessionStorage = storage();
  sessionStorage.setItem('kyr_last_vehicle', '1');
  if (opts.fetch) localStorage.setItem('kyr_session', 'unit-test-token');
  const env = {
    __kyrCurV: 1, __kyrPushedModal: true, VEH: vehicles,
    localStorage, sessionStorage, fetch: opts.fetch,
    kyrPro: () => false, setTimeout: () => 0,
    clearTimeout() {},
    document: {readyState: 'complete', getElementById: elem},
    scrollTo() {},
    closeModalUI() { env.__kyrCurV = null; },
    switchTab(tab) { env.tab = tab; },
  };
  env.window = env;
  const i = html.indexOf('/*WRENCH_GARAGE_v1*/');
  assert.ok(i >= 0);
  vm.runInNewContext(html.slice(i, html.indexOf('</script>', i)), env);
  return {env, elem, saved: () => JSON.parse(localStorage.getItem('kyr_garage') || '[]')};
}

for (const file of ['wrench_demo.html', 'wrench_deploy/index.html']) {
  const html = fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
  test(file + ': labeled native save action is available without an account', () => {
    assert.match(html, /<button type="button" class="m-garage-button" id="m-garage-button"[^>]*>Save to Garage<\/button>/);
    const {env, elem, saved} = boot(html);
    env.kyrGarageSyncAction('1');
    assert.equal(elem('m-garage-action').hidden, false);
    assert.equal(elem('m-garage-button').textContent, 'Save to Garage');
    assert.match(elem('m-garage-hint').textContent, /No account needed/);
    env.kyrGarageAction();
    assert.deepEqual(saved().map(rec => rec.id), [1]);
    assert.equal(elem('m-garage-button').textContent, 'View Garage');
    assert.match(elem('m-garage-hint').textContent, /Saved in this browser/);
    assert.equal(env.__kyrCurV, 1, 'saving keeps specifications open');
    env.kyrGarageAction();
    assert.deepEqual(saved().map(rec => rec.id), [1], 'View Garage never removes the vehicle');
    assert.equal(env.__kyrCurV, null);
    assert.equal(env.__kyrPushedModal, false);
    assert.equal(env.sessionStorage.getItem('kyr_last_vehicle'), null);
    assert.equal(env.tab, 'garage');
    assert.equal(elem('kyr-garage-strip').focused, true);
  });

  test(file + ': saved states survive reload, free capacity and explicit remove stay intact', () => {
    const localStorage = storage();
    let {env, elem, saved} = boot(html, {localStorage});
    env.kyrGarageAction();
    env.__kyrCurV = 2;
    env.kyrGarageAction();
    ({env, elem, saved} = boot(html, {localStorage}));
    env.kyrGarageSyncAction(1);
    assert.equal(elem('m-garage-button').textContent, 'View Garage');
    env.__kyrCurV = 3;
    env.kyrGarageSyncAction(3);
    env.kyrGarageAction();
    assert.deepEqual(saved().map(rec => rec.id), [1, 2]);
    assert.equal(elem('m-garage-button').textContent, 'Save to Garage');
    assert.match(elem('kyr-g-toast').firstChild.innerHTML, /Garage full/);
    env.kyrGarageDel(0);
    assert.deepEqual(saved().map(rec => rec.id), [2]);
    env.kyrGarageSyncAction(1);
    assert.equal(elem('m-garage-button').textContent, 'Save to Garage');
    env.kyrGarageSyncAction(999);
    assert.equal(elem('m-garage-action').hidden, true);
  });

  test(file + ': blocked browser storage cannot report a successful save', () => {
    const {env, elem, saved} = boot(html, {localStorage: storage(false)});
    env.kyrGarageSyncAction(1);
    env.kyrGarageAction();
    assert.deepEqual(saved(), []);
    assert.equal(elem('m-garage-button').textContent, 'Save to Garage');
    assert.match(elem('m-garage-hint').textContent, /Could not save/);
  });

  test(file + ': signed-in rejection rolls back without updating a different car to saved', async () => {
    let finish;
    const fetch = () => new Promise(resolve => { finish = resolve; });
    const {env, elem, saved} = boot(html, {fetch});
    env.kyrGarageSyncAction(1);
    env.kyrGarageAction();
    assert.deepEqual(saved().map(rec => rec.id), [1]);
    env.__kyrCurV = 2;
    env.kyrGarageSyncAction(2);
    finish({status: 400, json: async () => ({ok: false, error: 'Could not save.'})});
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(saved(), []);
    assert.equal(elem('m-garage-button').textContent, 'Save to Garage');
    assert.equal(env.__kyrCurV, 2);
    assert.match(elem('kyr-g-toast').firstChild.innerHTML, /Could not save/);
  });
}
