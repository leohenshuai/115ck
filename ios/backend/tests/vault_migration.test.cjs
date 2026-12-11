// 仅使用测试数据，经过实际 WebCrypto 与页面保险库入口。
const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { runInNewContext } = require("node:vm");
const { test } = require("node:test");

const source = readFileSync(join(__dirname, "../js/01-vault.js"), "utf8");
const legacyKey = "ck115_manager_list";
const dataKey = "ck115_manager_list_enc";
const fixture = [{ id: "legacy-fixture" }];

async function openVault() {
  const stored = new Map();
  const elements = new Map();
  const faults = { write: false, remove: false };
  let onUnlock;
  const unlocked = new Promise(resolve => { onUnlock = resolve; });
  const window = { ckManagerInit: onUnlock };
  const document = {
    getElementById(id) {
      if (!elements.has(id)) {
        elements.set(id, {
          style: {},
          classList: { add() {}, remove() {} },
          addEventListener(event, handler) { this[event] = handler; }
        });
      }
      return elements.get(id);
    },
    querySelectorAll() { return []; },
    addEventListener() {}
  };
  const localStorage = {
    getItem(key) { return stored.get(key) ?? null; },
    setItem(key, value) {
      if (key === dataKey && faults.write) throw new Error("fixture quota failure");
      stored.set(key, String(value));
    },
    removeItem(key) {
      if (key === legacyKey && faults.remove) throw new Error("fixture interruption");
      stored.delete(key);
    }
  };
  runInNewContext(source, {
    window, document, localStorage, crypto: webcrypto, btoa, atob,
    TextEncoder, TextDecoder, setTimeout() {}
  });
  elements.get("lockPwd1").value = elements.get("lockPwd2").value = "test-passphrase";
  elements.get("lockSubmit").click();
  await unlocked;
  return { vault: window.ckVault, stored, faults };
}

test("写入失败保留旧列表与现有密文，重试可合并", async () => {
  const { vault, stored, faults } = await openVault();
  const existing = [{ id: "encrypted-fixture" }];
  await vault.saveList(existing);
  const original = stored.get(dataKey);
  stored.set(legacyKey, JSON.stringify(fixture));
  faults.write = true;
  await assert.rejects(vault.loadList(), /quota failure/);
  assert.equal(stored.get(dataKey), original);
  assert.equal(stored.get(legacyKey), JSON.stringify(fixture));
  faults.write = false;
  assert.equal(JSON.stringify(await vault.loadList()), JSON.stringify([...existing, ...fixture]));
  assert.equal(stored.has(legacyKey), false);
});

test("密文已写入但旧列表删除中断时，重试不会重复导入", async () => {
  const { vault, stored, faults } = await openVault();
  stored.set(legacyKey, JSON.stringify(fixture));
  faults.remove = true;
  await assert.rejects(vault.loadList(), /fixture interruption/);
  assert.ok(stored.has(dataKey));
  faults.remove = false;
  assert.equal(JSON.stringify(await vault.loadList()), JSON.stringify(fixture));
  assert.equal(stored.has(legacyKey), false);
  assert.equal(JSON.stringify(await vault.loadList()), JSON.stringify(fixture));
});

test("现有密文损坏时，旧列表与原密文均保留", async () => {
  const { vault, stored } = await openVault();
  stored.set(dataKey, "invalid-ciphertext");
  stored.set(legacyKey, JSON.stringify(fixture));
  await assert.rejects(vault.loadList());
  assert.equal(stored.get(dataKey), "invalid-ciphertext");
  assert.equal(stored.get(legacyKey), JSON.stringify(fixture));
});
