// 云端同步（WebDAV 加密中转）前端接线：设置面板与自动触发策略。
// 口径：LAN 直连优先；云端按「最后一次改动 + 可配置延迟（默认 15 分钟）」静默上传；
// 关闭软件兜底由后端 lifecycle 完成。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');
const tick = () => new Promise((r) => setTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 4; i++) await tick(); };

function makeTimers() {
  let seq = 0;
  const map = new Map();
  return {
    map,
    setTimeout(fn, ms) { const id = ++seq; map.set(id, { fn, ms, interval: false }); return id; },
    clearTimeout(id) { map.delete(id); },
    setInterval(fn, ms) { const id = ++seq; map.set(id, { fn, ms, interval: true }); return id; },
    clearInterval(id) { map.delete(id); },
    find(ms) { return [...map.entries()].filter(([, t]) => t.ms === ms); },
    async fire(id) {
      const t = map.get(id);
      assert.ok(t, 'timer ' + id + ' 不存在');
      if (!t.interval) map.delete(id);
      await t.fn();
      await settle();
    },
    async fireLatest(ms) {
      const list = this.find(ms);
      assert.ok(list.length > 0, '没有 ' + ms + 'ms 的定时器');
      await this.fire(list[list.length - 1][0]);
    },
  };
}

function bootEnv(opts = {}) {
  const busHandlers = {};
  const timers = makeTimers();
  const calls = { cloud: 0, auto: 0, check: 0, lastForce: null, flush: 0, refresh: 0, toast: [], order: [] };
  const lanState = { enabled: false, paired: false, auto_sync: false, ...(opts.lan || {}) };
  const cloudState = {
    configured: true, auto_sync: true, pending: false, delay_minutes: 15,
    ...(opts.cloud || {}),
  };
  const document = {
    visibilityState: opts.visibility || 'visible',
    activeElement: null,
    documentElement: { getAttribute: () => (opts.mobile ? 'mobile' : null) },
    addEventListener() {},
    querySelector() { return null; },
  };
  const bus = {
    on(name, fn) { (busHandlers[name] = busHandlers[name] || []).push(fn); return () => {}; },
    emit(name, payload) { (busHandlers[name] || []).forEach((fn) => fn(payload)); },
  };
  const Garden = {
    ui: { toast: (m) => calls.toast.push(m) },
    bus: { bus },
    api: {
      api: {
        syncStatus: async () => ({ ...lanState }),
        cloudStatus: async () => (opts.cloudStatus ? opts.cloudStatus(cloudState) : { ...cloudState }),
        syncAuto: async (force) => {
          calls.auto += 1; calls.lastForce = force; calls.order.push('auto');
          if (opts.syncAuto) return opts.syncAuto(force);
          return { attempted: true, ok: true, changed: true, stats: {} };
        },
        cloudAutoHttp: async (force) => {
          calls.cloud += 1; calls.lastForce = force; calls.order.push('cloud');
          if (opts.cloudAuto) return opts.cloudAuto(force);
          cloudState.pending = false;
          cloudState.rev = (cloudState.rev || 0) + 1;
          return { attempted: true, ok: true, changed: true, pushed: true, rev: cloudState.rev,
            stats: { added: 1, updated: 0, deleted: 0 } };
        },
        cloudCheckHttp: async () => {
          calls.check += 1; calls.order.push('check');
          if (opts.cloudCheck) return opts.cloudCheck();
          return { attempted: true, ok: true, changed: false, skipped: 'unchanged' };
        },
      },
    },
    app: {
      flushEditor: async () => { calls.flush += 1; calls.order.push('flush'); },
      refreshAfterSync: async () => { calls.refresh += 1; calls.order.push('refresh'); },
    },
    whiteboard: { isActive: () => false },
  };
  const win = { Garden, addEventListener() {} };
  const ctx = {
    window: win, console, Date, Promise,
    setTimeout: timers.setTimeout, clearTimeout: timers.clearTimeout,
    setInterval: timers.setInterval, clearInterval: timers.clearInterval,
    document,
  };
  vm.createContext(ctx);
  vm.runInContext(read('web/js/components/settings-sync-auto.js'), ctx);
  return { G: Garden, calls, timers, cloudState, lanState, bus };
}

test('云端同步接线：脚本、设置面板挂载、延迟接口与关闭前保存挂钩', () => {
  const html = read('web/index.html');
  const iSync = html.indexOf('settings-sync.js');
  const iCloud = html.indexOf('settings-cloud-sync.js');
  const iData = html.indexOf('settings-data.js');
  assert.ok(iCloud > iSync && iCloud < iData, 'settings-cloud-sync.js 应在 settings-sync.js 之后、settings-data.js 之前引入');
  assert.ok(read('web/js/components/settings-data.js').includes('settingsCloudSync'));
  const api = read('web/js/api.js');
  for (const s of ['cloudStatus:', 'cloudConfigure:', 'cloudSetDelay:', 'cloudSyncHttp:', 'cloudAutoHttp:', 'cloudCheckHttp:']) {
    assert.ok(api.includes(s), 'api.js 缺少 ' + s);
  }
  const bridge = read('app/api/bridge.py');
  for (const s of ['"cloud_status"', '"cloud_configure"', '"cloud_set_delay"', '"cloud_sync"', '"cloud_auto"', '"cloud_check"']) {
    assert.ok(bridge.includes(s), 'bridge 免整库锁白名单缺少 ' + s);
  }
  const panel = read('web/js/components/settings-cloud-sync.js');
  for (const s of ['保存并同步', '立即同步', '保存延迟', 'cloudConfigure', 'cloudSetDelay', 'cloudSyncHttp',
    'delay_minutes', 'pending', 'settingsCloudSync']) {
    assert.ok(panel.includes(s), '云端设置面板缺少 ' + s);
  }
  const auto = read('web/js/components/settings-sync-auto.js');
  for (const s of ['cloudStatus', 'cloudAutoHttp', 'CLOUD_DELAY_MIN = 15', 'runScheduledCloud', 'cloudDelayChanged']) {
    assert.ok(auto.includes(s), '自动同步脚本缺少 ' + s);
  }
  const titlebar = read('web/js/components/titlebar.js');
  assert.ok(titlebar.includes('flushBeforeClose') && titlebar.includes('winClose()'),
    '标题栏关闭前应先保存编辑器再关闭窗口');
  const bootstrap = read('app/bootstrap.py');
  assert.ok(bootstrap.includes('"cloud_sync_exit"') && bootstrap.includes('.flush_on_exit'),
    '退出兜底应挂到 lifecycle');
});

test('LAN 优先：前台触发只走局域网；本地改动 3 秒走 LAN，不立即上传云端', async () => {
  const env = bootEnv({ lan: { enabled: true, paired: true, auto_sync: true } });
  await settle();
  await env.G.settingsSyncAuto.trigger('foreground');
  assert.equal(env.calls.auto, 1);
  assert.equal(env.calls.cloud, 0, '回前台不立即上传云端');
  assert.equal(env.calls.check, 1, '回前台做一次轻量云端修订号检查');
  assert.deepEqual(env.calls.order.slice(0, 2), ['flush', 'auto']);
  env.bus.emit('node:updated', {});
  env.cloudState.pending = true;
  assert.equal(env.timers.find(3000).length, 1);
  assert.equal(env.timers.find(900000).length, 1, '默认 15 分钟云端延迟');
  await env.timers.fireLatest(3000);
  assert.equal(env.calls.auto, 2, 'LAN 仍然立即（3 秒）同步');
  assert.equal(env.calls.cloud, 0, 'LAN 同步后云端仍等延迟');
  assert.equal(env.timers.find(900000).length, 1);
  await env.timers.fireLatest(900000);
  assert.equal(env.calls.cloud, 1, '到点后云端上传一次');
  assert.equal(env.calls.lastForce, false);
  assert.ok(env.calls.order.includes('flush') && env.calls.order.includes('cloud'));
  assert.equal(env.cloudState.pending, false);
});

test('本地连续改动会重置云端延迟计时，旧的 15 分钟定时器被清掉', async () => {
  const env = bootEnv();
  await settle();
  env.bus.emit('node:updated', {});
  const first = env.timers.find(900000);
  assert.equal(first.length, 1);
  const firstId = first[0][0];
  env.bus.emit('node:updated', {});
  const second = env.timers.find(900000);
  assert.equal(second.length, 1);
  assert.notEqual(second[0][0], firstId, '第二次改动应换成新的倒计时');
  assert.equal(env.timers.map.has(firstId), false);
});

test('云端延迟可配置：5 分钟按 300000ms 调度，0 分钟按立即调度', async () => {
  const env = bootEnv({ cloud: { delay_minutes: 5 } });
  await settle();
  env.bus.emit('node:updated', {});
  assert.equal(env.timers.find(300000).length, 1);
  const env0 = bootEnv({ cloud: { delay_minutes: 0 } });
  await settle();
  env0.bus.emit('node:updated', {});
  assert.equal(env0.timers.find(0).length, 1);
});

test('延迟到点但后端 pending=false 时跳过云端上传', async () => {
  const env = bootEnv();
  await settle();
  env.bus.emit('node:updated', {});
  env.cloudState.pending = false;   // 例如已被手动「立即同步」传完了
  await env.timers.fireLatest(900000);
  assert.equal(env.calls.cloud, 0);
});

test('启动/回前台发现未上传改动时，只安排延迟，不立即抢跑云端', async () => {
  const env = bootEnv({ cloud: { pending: true } });
  await settle();
  await env.G.settingsSyncAuto.onReady();
  assert.equal(env.calls.cloud, 0, '启动时不立即上传云端');
  assert.equal(env.calls.check, 1, '启动只做轻量云端检查');
  assert.equal(env.timers.find(900000).length, 1, '有 pending 时安排 15 分钟延迟');
  await env.timers.fireLatest(900000);
  assert.equal(env.calls.cloud, 1);
});

test('云端口令/密码错误：提示一次并暂停自动同步，之后不再自动请求', async () => {
  const env = bootEnv({
    cloud: { pending: true },
    cloudAuto: () => ({ attempted: true, ok: false, error: 'CLOUD_BAD_PASS', message: '同步口令不对' }),
  });
  await settle();
  env.bus.emit('node:updated', {});
  await env.timers.fireLatest(900000);
  assert.equal(env.calls.cloud, 1);
  assert.equal(env.calls.toast.length, 1);
  assert.match(env.calls.toast[0], /口令/);
  assert.equal(env.G.settingsSyncAuto.state().cloud.auto_sync, false);
  env.bus.emit('node:updated', {});
  await settle();
  assert.equal(env.timers.find(900000).length, 0, '暂停后编辑不再排云端定时器');
  await env.G.settingsSyncAuto.onReady();
  assert.equal(env.calls.cloud, 1, '暂停后不会自动再请求云端');
});

test('手动 LAN 立即同步走 force 且不触发云端；token 失效只提示一次', async () => {
  const env = bootEnv({
    lan: { enabled: true, paired: true, auto_sync: true },
    syncAuto: (force) => force
      ? { attempted: true, ok: true, changed: true, stats: { added: 1 } }
      : { attempted: true, ok: false, error: 'SYNC_BAD_CODE', message: '配对码无效' },
  });
  await settle();
  await env.G.settingsSyncAuto.trigger('manual', { force: true, notify: true });
  assert.equal(env.calls.auto, 1);
  assert.equal(env.calls.lastForce, true);
  assert.equal(env.calls.cloud, 0, 'LAN 立即同步不触发云端');
  assert.match(env.calls.toast[env.calls.toast.length - 1], /同步完成.*新增 1/);
  env.timers.find(45000); // 轮询定时器存在
  await env.G.settingsSyncAuto.trigger('poll');
  assert.equal(env.calls.auto, 2);
  assert.equal(env.calls.toast.filter((m) => /配对码/.test(m)).length, 1);
});

test('忙碌时云端定时器 5 秒后重试，而不是丢掉本次上传', async () => {
  let release = null;
  const env = bootEnv({
    lan: { enabled: true, paired: true, auto_sync: true },
    cloud: { pending: true },
    syncAuto: () => new Promise((resolve) => { release = () => resolve({ attempted: true, ok: true, changed: false }); }),
  });
  await settle();
  env.bus.emit('node:updated', {});        // 安排 15 分钟云端定时器
  assert.equal(env.timers.find(900000).length, 1);
  const running = env.G.settingsSyncAuto.trigger('edit');
  await settle();
  assert.equal(typeof release, 'function');
  await env.timers.fireLatest(900000);     // busy → 改排 5000ms
  assert.equal(env.calls.cloud, 0);
  assert.equal(env.timers.find(5000).length, 1);
  release();
  await running;
  await env.timers.fireLatest(5000);
  assert.equal(env.calls.cloud, 1);
});

test('云端到点检查 pending 期间被 LAN 抢占 busy：不并发跑，5 秒后重试', async () => {
  let gate = false;
  let resolveStatus = null;
  let releaseLan = null;
  const env = bootEnv({
    lan: { enabled: true, paired: true, auto_sync: true },
    cloud: { pending: true },
    cloudStatus: (state) => (gate
      ? new Promise((resolve) => { resolveStatus = () => resolve({ ...state }); })
      : Promise.resolve({ ...state })),
    syncAuto: () => new Promise((resolve) => {
      releaseLan = () => resolve({ attempted: true, ok: true, changed: false });
    }),
  });
  await settle();
  env.bus.emit('node:updated', {});
  gate = true;
  const cloudTick = env.timers.fireLatest(900000);
  await tick();
  await tick();
  const lanRun = env.G.settingsSyncAuto.trigger('edit');
  await settle();
  assert.equal(typeof releaseLan, 'function', 'LAN 应已占用 busy');
  assert.equal(typeof resolveStatus, 'function', '定时器应正卡在 loadState');
  resolveStatus();
  await cloudTick;
  await settle();
  assert.equal(env.calls.cloud, 0, 'busy 期间云端不能与 LAN 并发');
  assert.equal(env.timers.find(5000).length, 1, '改排 5 秒后重试');
  gate = false;
  releaseLan();
  await lanRun;
  await env.timers.fireLatest(5000);
  assert.equal(env.calls.cloud, 1);
});

test('改延迟后按新延迟重置倒计时', async () => {
  const env = bootEnv({ cloud: { pending: true } });
  await settle();
  env.bus.emit('node:updated', {});
  env.cloudState.delay_minutes = 30;
  await env.G.settingsSyncAuto.cloudDelayChanged();
  assert.equal(env.timers.find(1800000).length, 1);
  assert.equal(env.timers.find(900000).length, 0);
});

test('启动/回前台轻量云端检查：有对端新修订才刷新，不提前上传；LAN 未启用时也能检查', async () => {
  const env = bootEnv({
    cloudCheck: () => ({ attempted: true, ok: true, changed: true, pushed: false, stats: { added: 2 } }),
  });
  await settle();
  env.calls.refresh = 0;
  await env.G.settingsSyncAuto.trigger('foreground');
  assert.equal(env.calls.auto, 0, 'LAN 未启用时跳过局域网同步');
  assert.equal(env.calls.check, 1);
  assert.equal(env.calls.cloud, 0, '只拉取合并，不提前上传');
  assert.equal(env.calls.refresh, 1);
  assert.ok(env.calls.order.includes('check'));
});

test('轮询不做云端检查；启动/回前台无云端变化时不刷新', async () => {
  const env = bootEnv({
    lan: { enabled: true, paired: true, auto_sync: true },
    syncAuto: () => ({ attempted: true, ok: true, changed: false }),
  });
  await settle();
  env.calls.refresh = 0;
  await env.G.settingsSyncAuto.trigger('poll');
  assert.equal(env.calls.auto, 1);
  assert.equal(env.calls.check, 0, '常驻轮询不能变成云端轮询');
  await env.G.settingsSyncAuto.trigger('foreground');
  assert.equal(env.calls.auto, 2);
  assert.equal(env.calls.check, 1);
  assert.equal(env.calls.refresh, 0);
  assert.equal(env.calls.cloud, 0);
});

test('下次上传时间：本地改动后按配置延迟给出，同步完成后清空', async () => {
  const env = bootEnv();
  await settle();
  assert.equal(env.G.settingsSyncAuto.nextUploadAt(), 0);
  const before = Date.now();
  env.bus.emit('node:updated', {});
  const due = env.G.settingsSyncAuto.nextUploadAt();
  assert.ok(due >= before + 900000 && due <= Date.now() + 900000 + 50, '默认 15 分钟后上传');
  env.cloudState.pending = false;
  await env.G.settingsSyncAuto.refreshState();
  assert.equal(env.G.settingsSyncAuto.nextUploadAt(), 0, '云端已是最新时清空倒计时');
  assert.equal(env.timers.find(900000).length, 0);
});

test('设置面板：显示下次上传时间、失败原因与重试入口', async () => {
  const uiCalls = { sync: 0, toast: [], status: 0 };
  const dueAt = new Date(2026, 11, 21, 19, 30, 0).getTime();
  const cloudState = {
    configured: true, auto_sync: true, pending: true, delay_minutes: 15,
    url: 'https://dav.example/dav/', user: 'u', rev: 3, peers: ['安卓手机'],
    last_sync: '2026-12-21 18:54:09', last_result: { added: 1, updated: 0, deleted: 0 },
    last_error: { code: 'CLOUD_AUTH_FAILED', message: '网盘应用密码不对', at: '2026-12-21 19:01:00' },
  };
  const document = { activeElement: null, querySelector: () => null };
  const Garden = {
    ui: {
      el: (tag, cls, text) => {
        const n = fakeElement(tag);
        n.className = cls || '';
        n.textContent = text || '';
        return n;
      },
      toast: (m) => uiCalls.toast.push(m),
    },
    settingsDataParts: {
      group: () => fakeElement('div'),
      kvRow: (k, v) => {
        const n = fakeElement('div');
        n.textContent = `${k}: ${v}`;
        return n;
      },
    },
    api: {
      api: {
        cloudStatus: async () => { uiCalls.status += 1; return { ...cloudState }; },
        cloudSyncHttp: async () => {
          uiCalls.sync += 1;
          cloudState.last_error = {};
          cloudState.pending = false;
          return { changed: false, pushed: false, stats: { added: 0, updated: 0, deleted: 0 } };
        },
      },
    },
    settingsSyncAuto: { nextUploadAt: () => dueAt, refreshState: () => {} },
  };
  const win = { Garden };
  const ctx = {
    window: win, console, Date, Promise, document,
    localStorage: { getItem: () => null, setItem() {} },
  };
  vm.createContext(ctx);
  vm.runInContext(read('web/js/components/settings-cloud-sync.js'), ctx);
  const wrap = Garden.settingsCloudSync.group();
  await settle();
  const nodes = allNodes(wrap);
  const text = nodes.map((n) => n.textContent).join(' ');
  assert.match(text, /下次上传/);
  assert.match(text, /2026-12-21 19:30:00/);
  assert.match(text, /最近错误/);
  assert.match(text, /网盘应用密码不对/);
  const retry = nodes.find((n) => n.tagName === 'BUTTON' && n.textContent === '重试同步');
  assert.ok(retry, '有失败原因时应提供重试入口');
  await retry.listeners.click();
  await settle();
  assert.equal(uiCalls.sync, 1);
  assert.ok(uiCalls.toast.some((m) => /云端同步完成/.test(m)));
});

function fakeElement(tag) {
  const node = {
    tagName: String(tag).toUpperCase(), className: '', textContent: '', value: '',
    type: '', disabled: false, title: '', min: '', max: '', step: '',
    placeholder: '', autocomplete: '', spellcheck: false, isConnected: true,
    parentElement: null, children: [], listeners: {}, focused: false,
    appendChild(child) { child.parentElement = this; this.children.push(child); return child; },
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    click() { const fn = this.listeners.click; return fn ? fn({ preventDefault() {} }) : undefined; },
    querySelector(sel) { return findIn(this, sel); },
    focus() { this.focused = true; },
  };
  return node;
}
function allNodes(root) {
  const out = [root];
  for (const child of root.children || []) out.push(...allNodes(child));
  return out;
}
function hasClass(node, cls) {
  return String(node.className || '').split(/\s+/).includes(cls);
}
function findIn(root, sel) {
  if (sel.includes('nth-child(1)') || sel.includes('nth-child(2)')) {
    const form = findIn(root, '.cloud-form');
    if (!form) return null;
    return form.children[sel.includes('nth-child(1)') ? 0 : 1] || null;
  }
  const cls = sel.replace(/^\./, '').split(/\s+/).pop();
  return allNodes(root).find((n) => hasClass(n, cls)) || null;
}

test('设置面板：显示待上传与默认 15 分钟，保存延迟校验并热更新调度', async () => {
  const uiCalls = { setDelay: [], toast: [], delayChanged: 0 };
  const storage = {};
  const cloudState = {
    configured: true, auto_sync: true, pending: true, delay_minutes: 15,
    url: 'https://dav.example/dav/', user: 'u', rev: 3, peers: [], last_sync: '2026-12-21 10:00:00',
    last_result: { added: 1, updated: 0, deleted: 0 }, last_error: {},
  };
  const document = { activeElement: null, querySelector: () => null };
  const Garden = {
    ui: {
      el: (tag, cls, text) => {
        const n = fakeElement(tag);
        n.className = cls || '';
        n.textContent = text || '';
        return n;
      },
      toast: (m) => uiCalls.toast.push(m),
    },
    settingsDataParts: {
      group: () => fakeElement('div'),
      kvRow: (k, v) => {
        const n = fakeElement('div');
        n.textContent = `${k}: ${v}`;
        return n;
      },
    },
    api: {
      api: {
        cloudStatus: async () => ({ ...cloudState }),
        cloudSetDelay: async (minutes) => {
          uiCalls.setDelay.push(minutes);
          cloudState.delay_minutes = minutes;
          return { ...cloudState };
        },
      },
    },
    settingsSyncAuto: { cloudDelayChanged: async () => { uiCalls.delayChanged += 1; } },
  };
  const win = { Garden };
  const ctx = {
    window: win, console, Date, Promise, document,
    localStorage: { getItem: (k) => storage[k] || null, setItem: (k, v) => { storage[k] = String(v); } },
  };
  vm.createContext(ctx);
  vm.runInContext(read('web/js/components/settings-cloud-sync.js'), ctx);
  const wrap = Garden.settingsCloudSync.group();
  await settle();
  const nodes = allNodes(wrap);
  const delayInput = nodes.find((n) => hasClass(n, 'cloud-delay-input'));
  assert.equal(delayInput.value, '15');
  const text = nodes.map((n) => n.textContent).join(' ');
  assert.match(text, /有改动待上传/);
  assert.match(text, /云端延迟 15 分钟/);
  const saveDelay = nodes.find((n) => n.tagName === 'BUTTON' && n.textContent === '保存延迟');
  assert.ok(saveDelay, '缺少保存延迟按钮');
  delayInput.value = '5';
  await saveDelay.listeners.click();
  await settle();
  assert.deepEqual(uiCalls.setDelay, [5]);
  assert.equal(delayInput.value, '5');
  assert.equal(uiCalls.delayChanged, 1);
  assert.ok(uiCalls.toast.some((m) => /5 分钟/.test(m)));
  delayInput.value = '1.5';
  await saveDelay.listeners.click();
  await settle();
  assert.deepEqual(uiCalls.setDelay, [5], '非法延迟不应提交');
  assert.ok(uiCalls.toast.some((m) => /整数分钟/.test(m)));
  assert.equal(delayInput.focused, true);
});