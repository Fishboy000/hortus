// 自动同步调度（M18）：触发时机、先 flush 再同步、隐藏/编辑中跳过、配对码失效暂停。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');
const tick = () => new Promise((r) => setTimeout(r, 0));

function bootEnv(opts = {}) {
  const busHandlers = {};
  const docEv = {};
  const winEv = {};
  const calls = { order: [], auto: 0, flush: 0, refresh: 0, toast: [], lastForce: null };
  const timers = [];
  const intervals = [];
  const backendState = {
    enabled: true, paired: true, auto_sync: true, ...(opts.state || {}),
  };
  const bus = {
    on(name, fn) { (busHandlers[name] = busHandlers[name] || []).push(fn); return () => {}; },
    emit(name, payload) { (busHandlers[name] || []).forEach((fn) => fn(payload)); },
  };
  const document = {
    visibilityState: opts.visibility || 'visible',
    activeElement: opts.activeElement || null,
    documentElement: opts.mobile ? { getAttribute: (k) => (k === 'data-host' ? 'mobile' : null) } : null,
    addEventListener(ev, fn) { docEv[ev] = fn; },
    querySelector() { return null; },
  };
  const Garden = {
    ui: { toast: (m) => calls.toast.push(m) },
    bus: { bus },
    api: {
      api: {
        syncStatus: async () => ({ ...backendState }),
        syncAuto: async (force) => {
          calls.auto += 1;
          calls.lastForce = force;
          calls.order.push('auto');
          if (opts.syncAuto) return opts.syncAuto(force);
          return { attempted: true, ok: true, changed: true, stats: { added: 1, updated: 0, deleted: 0 } };
        },
      },
    },
    app: {
      flushEditor: async () => { calls.flush += 1; calls.order.push('flush'); },
      refreshAfterSync: async () => { calls.refresh += 1; calls.order.push('refresh'); },
    },
    settingsSync: { refresh: () => { calls.panel = (calls.panel || 0) + 1; } },
    whiteboard: { isActive: () => false },
  };
  const win = {
    Garden,
    addEventListener(ev, fn) { winEv[ev] = fn; },
  };
  const ctx = {
    window: win,
    console,
    Date,
    Promise,
    setTimeout(fn, ms) { timers.push({ fn, ms, cleared: false }); return timers.length; },
    clearTimeout(id) { if (timers[id - 1]) timers[id - 1].cleared = true; },
    setInterval(fn, ms) { intervals.push({ fn, ms }); return intervals.length; },
    clearInterval() {},
    document,
  };
  vm.createContext(ctx);
  vm.runInContext(read('web/js/components/settings-sync-auto.js'), ctx);
  return {
    G: Garden, ctx, calls, timers, intervals, busHandlers, docEv, winEv, backendState,
    fireTimer(ms) {
      const t = timers.find((x) => x.ms === ms && !x.cleared);
      assert.ok(t, `未找到 ${ms}ms 定时器`);
      t.cleared = true;
      t.fn();
    },
  };
}

test('自动同步接线：脚本加载顺序、API 与静态关键字齐全', () => {
  const html = read('web/index.html');
  const iSync = html.indexOf('settings-sync.js');
  const iAuto = html.indexOf('settings-sync-auto.js');
  assert.ok(iAuto > iSync && iAuto > 0, 'settings-sync-auto.js 应在 settings-sync.js 之后引入');
  assert.ok(read('web/js/api.js').includes('syncAuto:'));
  assert.ok(read('web/js/api.js').includes('syncAutoHttp:'), '自动同步应走独立 HTTP 线程避免堵住保存');
  assert.ok(read('app/api/bridge.py').includes('"sync_auto"'), '同步接口不应持有整库 API 锁');
  assert.ok(read('web/js/app.js').includes('refreshAfterSync'));
  const auto = read('web/js/components/settings-sync-auto.js');
  for (const s of ['visibilitychange', 'syncAuto', 'flushEditor', 'SYNC_BAD_CODE', 'POLL_MS = 45000', 'MOBILE_POLL_MS = 8000', 'EDIT_DELAY = 3000', 'async function resume', 'async function onReady']) {
    assert.ok(auto.includes(s), 'auto 脚本缺少 ' + s);
  }
  const panel = read('web/js/components/settings-sync.js');
  assert.ok(panel.includes('立即同步'));
  assert.ok(panel.includes('自动同步'));
});

test('本地改动停顿 3 秒触发自动同步：先 flush 再 syncAuto 再刷新视图', async () => {
  const env = bootEnv();
  await tick();
  env.timers.length = 0; // 丢弃启动 2s 的 boot 定时器
  env.G.bus.bus.emit('node:updated', { id: 1 });
  assert.equal(env.timers.filter((t) => t.ms === 3000).length, 1);
  env.fireTimer(3000);
  await tick();
  await tick();
  assert.equal(env.calls.auto, 1);
  assert.equal(env.calls.flush, 1);
  assert.equal(env.calls.refresh, 1);
  assert.deepEqual(env.calls.order, ['flush', 'auto', 'refresh']);
  // 同步写回触发的 tree:reloaded(source=sync) 不能再排一次本地改动同步
  env.timers.length = 0;
  env.G.bus.bus.emit('tree:reloaded', { source: 'sync' });
  assert.equal(env.timers.filter((t) => t.ms === 3000).length, 0);
  env.G.bus.bus.emit('tree:reloaded', {});
  assert.equal(env.timers.filter((t) => t.ms === 3000).length, 1);
});

test('隐藏、正在输入框编辑和未配对时跳过自动触发', async () => {
  const env = bootEnv({ activeElement: { tagName: 'TEXTAREA' } });
  await tick();
  env.timers.length = 0;
  assert.equal(await env.G.settingsSyncAuto.trigger('poll'), null);
  assert.equal(env.calls.auto, 0);
  env.ctx.document.activeElement = null;
  await env.G.settingsSyncAuto.trigger('poll');
  assert.equal(env.calls.auto, 1);
  env.ctx.document.visibilityState = 'hidden';
  assert.equal(await env.G.settingsSyncAuto.trigger('foreground'), null);
  assert.equal(env.calls.auto, 1);
  env.ctx.document.visibilityState = 'visible';
  env.backendState.paired = false;
  await env.G.settingsSyncAuto.refreshState();
  assert.equal(await env.G.settingsSyncAuto.trigger('foreground'), null);
});

test('配对码失效：提示一次并暂停；手动立即同步 force 传参并提示结果', async () => {
  const env = bootEnv({
    syncAuto: () => ({ attempted: true, ok: false, error: 'SYNC_BAD_CODE', message: 'bad' }),
  });
  await tick();
  env.timers.length = 0;
  await env.G.settingsSyncAuto.trigger('foreground');
  assert.equal(env.calls.auto, 1);
  assert.equal(env.calls.toast.length, 1);
  assert.match(env.calls.toast[0], /配对码/);
  assert.equal(env.G.settingsSyncAuto.state().auto_sync, false);
  env.backendState.auto_sync = false;
  await env.G.settingsSyncAuto.trigger('foreground');
  assert.equal(env.calls.auto, 1, '暂停后不再重复请求');

  const env2 = bootEnv({
    syncAuto: () => ({ attempted: true, ok: true, changed: false, stats: { added: 2, updated: 1, deleted: 0 } }),
  });
  await tick();
  env2.timers.length = 0;
  await env2.G.settingsSyncAuto.trigger('manual', { force: true, notify: true });
  assert.equal(env2.calls.lastForce, true);
  assert.equal(env2.calls.refresh, 0);
  assert.match(env2.calls.toast[0], /同步完成.*新增 2.*更新 1.*删除 0/);
});

test('前台恢复 visibilitychange 会重新读状态并自动同步', async () => {
  const env = bootEnv({ visibility: 'hidden' });
  await tick();
  env.timers.length = 0;
  env.ctx.document.visibilityState = 'visible';
  env.docEv.visibilitychange();
  await tick();
  await tick();
  assert.equal(env.calls.auto, 1);
});

test('手机宿主每 8 秒轻量轮询；桌面保持 45 秒；resume/onReady 立即催同步', async () => {
  const env = bootEnv({ mobile: true });
  await tick();
  assert.equal(env.intervals[0].ms, 8000);
  env.timers.length = 0;
  await env.G.settingsSyncAuto.resume();
  await tick(); await tick();
  assert.equal(env.calls.auto, 1, '原生 onResume 调 resume 应立即同步');
  const env2 = bootEnv();
  await tick();
  assert.equal(env2.intervals[0].ms, 45000);
  const boot = env2.timers.find((t) => t.ms === 2000 && !t.cleared);
  assert.ok(boot);
  await env2.G.settingsSyncAuto.onReady();
  await tick(); await tick();
  assert.equal(boot.cleared, true, '首屏就绪后应取消兜底 2 秒定时');
  assert.equal(env2.calls.auto, 1);
  await env2.G.settingsSyncAuto.onReady();
  await tick();
  assert.equal(env2.calls.auto, 1, 'onReady 只触发一次');
});

test('轻量检查 unchanged：不读状态、不刷新、不弹气泡', async () => {
  const env = bootEnv({
    syncAuto: () => ({ attempted: true, ok: true, changed: false, skipped: 'unchanged',
      stats: { added: 0, updated: 0, deleted: 0 } }),
  });
  await tick();
  env.timers.length = 0;
  await env.G.settingsSyncAuto.trigger('poll');
  assert.equal(env.calls.auto, 1);
  assert.equal(env.calls.refresh, 0);
  assert.equal(env.calls.toast.length, 0);
});
