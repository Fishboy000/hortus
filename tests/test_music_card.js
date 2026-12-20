const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const CARD_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-card.js'), 'utf8');

/* 只测「桌宠唤出」这一个入口的行为，不装 DOM：startFromPet 只碰
   musicPlayer 的公开接口，卡片是否挂载由 state 决定（未挂载时 state 为 null）。 */
function makePlayer(over) {
  const calls = { toggle: [], restore: [], loadSource: [], init: 0, subscribe: 0 };
  const base = {
    init: () => { calls.init += 1; },
    subscribe: (fn) => { calls.subscribe += 1; calls.listener = fn; return () => {}; },
    snapshot: () => ({ playing: false, volume: 0.64 }),
    track: () => ({ id: 'a' }),
    wantsPlay: () => false,
    toggle: (on) => { calls.toggle.push(on); return Promise.resolve(); },
    restore: async (play) => { calls.restore.push(play); return true; },
    loadSource: async (id) => { calls.loadSource.push(id); return 3; },
    source: () => ({ id: '', name: '整个曲库' })
  };
  const player = Object.assign(base, over || {});
  return { player, calls };
}

function load(over) {
  const { player, calls } = makePlayer(over);
  const toasts = [];
  const G = {
    musicPlayer: player,
    ui: { toast: (text) => toasts.push(text) },
    musicMenu: { close() {}, isOpen() { return false; } },
    musicCardMenu: { bind() {}, closeQueue() {} },
    ctxmenu: { close() {} },
    elasticSlider: { mount: () => ({ destroy() {}, setValue() {} }) }
  };
  const context = { window: { Garden: G }, document: {}, console };
  context.window.window = context.window;
  vm.createContext(context);
  vm.runInContext(CARD_SRC, context);
  return { G, calls, toasts };
}

test('唤出：本次运行装过曲但停在暂停 → 直接起播，不重拉来源', async () => {
  const { G, calls } = load();
  const ok = await G.musicCard.startFromPet();
  assert.deepEqual(calls.toggle, [true]);
  assert.deepEqual(calls.restore, []);
  assert.deepEqual(calls.loadSource, []);
  assert.equal(ok, undefined);          // 旧契约：花瓣 run 不看返回值
});

test('唤出：没有队列但有存档 → 按 play=true 恢复', async () => {
  const { G, calls } = load({ track: () => null });
  await G.musicCard.startFromPet();
  assert.deepEqual(calls.restore, [true]);
  assert.deepEqual(calls.loadSource, []);
});

test('唤出：没有队列也没有存档 → 从上次来源重拉并起播', async () => {
  const { G, calls } = load({ track: () => null, restore: async (play) => { calls.restore.push(play); return false; } });
  await G.musicCard.startFromPet();
  assert.deepEqual(calls.loadSource, ['']);
  assert.deepEqual(calls.toggle, [true]);
});

test('唤出：已经在放 → 只展开，不重装也不打断', async () => {
  const { G, calls } = load({ snapshot: () => ({ playing: true, volume: 0.64 }) });
  await G.musicCard.startFromPet();
  assert.deepEqual(calls.toggle, []);
  assert.deepEqual(calls.restore, []);
  assert.deepEqual(calls.loadSource, []);
});

test('唤出：空曲库不假装播放，只提示', async () => {
  const { G, calls, toasts } = load({ track: () => null, restore: async () => false, loadSource: async () => 0 });
  await G.musicCard.startFromPet();
  assert.deepEqual(calls.toggle, []);
  assert.equal(toasts.length, 1);
  assert.match(toasts[0], /曲库/);
});