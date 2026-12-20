// 手机端首屏预加载（M21）：目录/最近打开缓存写入、启动先画缓存、欢迎页就地重绘与原生 resume 接线。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

function makeStore() {
  const state = { tree: [], recentLib: [], stats: null, attachmentCounts: {}, loaded: false };
  const calls = { loadRecent: 0, tree: 0, recent: 0, stats: 0, att: 0 };
  return {
    state, calls,
    get: () => state,
    loadRecent: () => { calls.loadRecent += 1; },
    setTree: (tree) => { state.tree = tree || []; state.loaded = true; calls.tree += 1; },
    setRecentLib: (items) => { state.recentLib = items || []; calls.recent += 1; },
    setStats: (stats) => { state.stats = stats; calls.stats += 1; },
    setAttachmentCounts: (counts) => { state.attachmentCounts = counts || {}; calls.att += 1; },
    setTagTree: () => {},
  };
}

test('手机端目录缓存：loadAll 后写入，重启先 preloadCache 恢复树/最近/统计，再被真实数据覆盖', async () => {
  const store = makeStore();
  const ls = new Map();
  const host = { value: 'mobile' };
  const api = {
    tree: async () => [{ id: 1, name: '日记', type: 'note', children: [] }],
    attachmentsCounts: async () => ({ counts: { 1: 2 } }),
    stats: async () => ({ nodes: 1, content_nodes: 1, chars: 10 }),
    tagTree: async () => [],
    tagCounts: async () => ({}),
    recent: async () => [{ id: 1, path: ['日记'] }],
  };
  const ctx = {
    window: { Garden: { api: { api }, store, shell: { prefs: { recentLimit: 20 }, loadSettings: async () => ({}) } } },
    document: { documentElement: { getAttribute: (k) => (k === 'data-host' ? host.value : null) } },
    localStorage: {
      getItem: (k) => (ls.has(k) ? ls.get(k) : null),
      setItem: (k, v) => ls.set(k, String(v)),
    },
    setTimeout: (fn) => { fn(); return 1; },
    clearTimeout: () => {},
    console,
  };
  ctx.window.Garden.store = store;
  vm.createContext(ctx);
  vm.runInContext(read('web/js/app-data.js'), ctx);
  // app-data.js 挂在 window.Garden 上；确保取的是同一对象
  const appdata = ctx.window.Garden.appdata;
  assert.ok(appdata && appdata.preloadCache, 'app-data 应导出 preloadCache');

  await appdata.loadAll();
  appdata.saveCacheNow();
  assert.ok(ls.get('dg-lib-cache'), '目录快照应写入 localStorage');
  const cached = JSON.parse(ls.get('dg-lib-cache'));
  assert.equal(cached.tree[0].name, '日记');
  assert.equal(cached.recentLib[0].id, 1);
  assert.equal(cached.stats.chars, 10);

  // 模拟重启：新 store 空着，先走 preloadCache 立即恢复
  const store2 = makeStore();
  ctx.window.Garden.store = store2;
  // 重新执行脚本以绑定新 store
  vm.runInContext(read('web/js/app-data.js'), ctx);
  const appdata2 = ctx.window.Garden.appdata;
  assert.equal(appdata2.preloadCache(), true);
  assert.equal(store2.state.tree[0].name, '日记');
  assert.equal(store2.state.recentLib[0].id, 1);
  assert.equal(store2.state.stats.chars, 10);
  assert.equal(store2.state.attachmentCounts['1'], 2);
  assert.equal(store2.state.loaded, true);

  // 非手机宿主不读不写缓存
  host.value = 'desktop';
  const store3 = makeStore();
  ctx.window.Garden.store = store3;
  vm.runInContext(read('web/js/app-data.js'), ctx);
  assert.equal(ctx.window.Garden.appdata.preloadCache(), false);
});

test('启动预加载与同步重绘接线：占位文案、app.js、welcome.repaintRecent、原生 onResume', () => {
  const html = read('web/index.html');
  assert.ok(html.includes('正在载入目录…'));
  assert.ok(html.includes('正在加载最近打开…'));
  const app = read('web/js/app.js');
  for (const s of ['preloadCache', 'repaintRecent', 'settingsSyncAuto.onReady']) {
    assert.ok(app.includes(s), 'app.js 缺少 ' + s);
  }
  const welcome = read('web/js/views/welcome.js');
  assert.ok(welcome.includes('function repaintRecent') && welcome.includes('repaintRecent }'));
  const kt = read('android/app/src/main/java/com/hortus/mobile/MainActivity.kt');
  assert.ok(kt.includes('Garden.settingsSyncAuto.resume'), '安卓 onResume 应直接触发自动同步');
  const auto = read('web/js/components/settings-sync-auto.js');
  assert.ok(auto.includes('MOBILE_POLL_MS = 8000') && auto.includes('skipped === \'unchanged\''));
});
