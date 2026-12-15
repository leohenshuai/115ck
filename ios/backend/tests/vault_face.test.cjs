// Run the actual vault JS with WebCrypto and a synthetic native reply.
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { webcrypto: crypto } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { runInNewContext } = require('node:vm');
const src = readFileSync(join(__dirname, '../js/01-vault.js'), 'utf8');
const data = 'ck115_manager_list_enc', secrets = 'ck115_secrets_enc';
const flag = 'ck115_face_v1', verifier = 'ck115_face_ver';
const a = Buffer.alloc(32, 3), b = Buffer.alloc(32, 7);
const reply = k => ({ key: k.toString('base64'), store: 'keychain' });

function frontend(initial, native, noFace = false) {
  const stored = new Map(initial), calls = [], elements = new Map();
  function el() {
    return { children: [], style: {}, classList: { add() {}, remove() {} },
      get firstChild() { return this.children[0]; }, appendChild(n) { this.children.push(n); },
      removeChild(n) { this.children.splice(this.children.indexOf(n), 1); },
      addEventListener(name, fn) { this[name] = fn; }, focus() {} };
  }
  const card = el(), document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, el());
      return elements.get(id);
    },
    querySelectorAll: () => [], addEventListener() {}, createElement: el,
  };
  document.getElementById('lockOverlay').querySelector = () => card;
  let auto;
  const window = noFace ? {} : { webkit: { messageHandlers: { auth: { postMessage: async m => {
    calls.push({ ...m });
    return m.op === 'key' ? native(m) : {};
  } } } } };
  runInNewContext(src, { window, document, localStorage: {
    getItem: k => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v),
    removeItem: k => stored.delete(k),
  }, crypto, TextEncoder, TextDecoder, btoa, atob, setTimeout(fn, delay) { if (delay === 250) auto = fn; } });
  const box = () => card.firstChild;
  return { stored, calls, elements, vault: window.ckVault, start: () => auto(),
    actions: () => box().children.filter(e => e.click).map(e => e.textContent),
    press: label => box().children.find(e => e.textContent === label).click(),
    get: id => box().children.find(e => e.id === id),
  };
}
async function encrypted(raw, value) {
  const key = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, Buffer.from(value));
  return Buffer.concat([iv, Buffer.from(ct)]).toString('base64');
}
const stages = vm => vm.calls.filter(x => x.op === 'vault-status').map(x => x.stage);
const keyCalls = vm => vm.calls.filter(x => x.op === 'key').map(x => x.allowCreate);

test('空保险库允许创建；返回原密钥后能重复解锁', async () => {
  const vm = frontend([], () => reply(a));
  await vm.start();
  assert.deepEqual(keyCalls(vm), [true]);
  assert.equal(vm.vault.isUnlocked(), true);
  const users = [{ id: 'synthetic' }];
  await vm.vault.saveList(users);
  vm.vault.lock();
  await vm.press('使用面容 ID 解锁');
  assert.deepEqual(keyCalls(vm), [true, false]);
  assert.equal(JSON.stringify(await vm.vault.loadList()), JSON.stringify(users));
});

test('已有密文但密钥暂时找不到时不创建、不清空，重试可读回原数据', async () => {
  const initial = [[flag, '1'], [verifier, await encrypted(a, '115ck-vault-ok')], [data, await encrypted(a, '[]')]];
  let available = false;
  const vm = frontend(initial, () => available ? reply(a) : { store: 'key-missing' });
  await vm.start();
  assert.equal(vm.vault.isUnlocked(), false);
  assert.deepEqual([...vm.stored], initial);
  assert.deepEqual(vm.actions(), ['重试']);
  available = true;
  await vm.press('重试');
  assert.deepEqual(keyCalls(vm), [false, false]);
  assert.deepEqual(stages(vm), ['verifier-ok']);
  assert.equal(vm.vault.isUnlocked(), true);
});

test('标记缺失但验证密文完好时，用原密钥正常解锁', async () => {
  const initial = [[verifier, await encrypted(a, '115ck-vault-ok')], [data, await encrypted(a, '[]')]];
  const vm = frontend(initial, () => reply(a));
  await vm.start();
  assert.deepEqual(keyCalls(vm), [false]);
  assert.deepEqual([...vm.stored], initial);
  assert.equal(vm.vault.isUnlocked(), true);
});

test('验证密文缺失，只有原密钥能验证全部数据并补回校验', async () => {
  const initial = [[flag, '1'], [data, await encrypted(a, '[]')], [secrets, await encrypted(a, '{}')]];
  const vm = frontend(initial, () => reply(a));
  await vm.start();
  assert.deepEqual(stages(vm), ['verifier-absent', 'verifier-restored']);
  assert.equal(vm.vault.isUnlocked(), true);
  assert.ok(vm.stored.get(verifier));
  assert.deepEqual([...vm.stored].slice(0, 3), initial);
  const mixed = [[data, await encrypted(a, '[]')], [secrets, await encrypted(b, '{}')]];
  const blocked = frontend(mixed, () => reply(a));
  await blocked.start();
  assert.deepEqual(keyCalls(blocked), [false]);
  assert.deepEqual(stages(blocked), ['verifier-absent']);
  assert.equal(blocked.vault.isUnlocked(), false);
  assert.deepEqual([...blocked.stored], mixed);
});

test('密钥不匹配或校验密文格式损坏，保留数据且不解锁', async () => {
  for (const check of [await encrypted(b, '115ck-vault-ok'), 'invalid@']) {
    const initial = [[verifier, check], [data, await encrypted(a, '[]')]];
    const vm = frontend(initial, () => reply(a));
    await vm.start();
    assert.deepEqual(keyCalls(vm), [false]);
    assert.deepEqual(stages(vm), ['verifier-failed']);
    assert.equal(vm.vault.isUnlocked(), false);
    assert.deepEqual([...vm.stored], initial);
  }
});

test('旧密码必须先验证，才申请创建面容密钥', async () => {
  const password = 'synthetic-password';
  const old = frontend([], null, true);
  old.elements.get('lockPwd1').value = old.elements.get('lockPwd2').value = password;
  // Existing browser setup submits asynchronously.
  old.elements.get('lockSubmit').click();
  await new Promise(resolve => {
    const tick = () => old.vault.isUnlocked() ? resolve() : setTimeout(tick, 5);
    tick();
  });
  await old.vault.saveList([{ id: 'legacy' }]);
  const vm = frontend([...old.stored], () => reply(a));
  await vm.start();
  assert.deepEqual(keyCalls(vm), []);
  vm.get('faceOld').value = 'wrong-password';
  await vm.press('验证并升级');
  assert.deepEqual(keyCalls(vm), []);
  vm.get('faceOld').value = password;
  await vm.press('验证并升级');
  assert.deepEqual(keyCalls(vm), [true]);
  assert.equal(JSON.stringify(await vm.vault.loadList()), '[{"id":"legacy"}]');
});
