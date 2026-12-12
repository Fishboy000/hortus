// 插件管理应用页侧状态机冒烟：库 + localStorage 缓存 → 真实宿主调用 → 工具栏图标。
// 面板本体（三点菜单 / 灰条目）由 tools/_bm_panel_probe.py 在真 Chromium 里验；
// 这里只钉「网页发回来的动作落到哪、图标怎么显隐、偏好会不会丢」。
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/plugin-mgr.js'), 'utf8');

let pass = 0, fail = 0;
function put(name, ok, got) {
  if (ok) { pass += 1; console.log('  ok  ' + name); }
  else { fail += 1; console.log('  FAIL ' + name + (got === undefined ? '' : ' :: ' + got)); }
}

function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', textContent: '', title: '', hidden: false, type: '',
    attrs: {}, children: [], listeners: {}, parentNode: null,
    get classList() {
      const self = node;
      const set = () => new Set(self.className.split(/\s+/).filter(Boolean));
      return {
        add(n) { const s = set(); s.add(n); self.className = [...s].join(' '); },
        remove(n) { const s = set(); s.delete(n); self.className = [...s].join(' '); },
        contains(n) { return set().has(n); },
        toggle(n, on) {
          const s = set();
          if (on === undefined) { s.has(n) ? s.delete(n) : s.add(n); }
          else if (on) { s.add(n); } else { s.delete(n); }
          self.className = [...s].join(' ');
        },
      };
    },
    setAttribute(k, v) { node.attrs[k] = String(v); },
    getAttribute(k) { return node.attrs[k] === undefined ? null : node.attrs[k]; },
    appendChild(c) {
      if (c.parentNode) c.parentNode.removeChild(c);
      c.parentNode = node; node.children.push(c); return c;
    },
    removeChild(c) {
      const at = node.children.indexOf(c);
      if (at >= 0) node.children.splice(at, 1);
      c.parentNode = null; return c;
    },
    addEventListener(ev, fn) { (node.listeners[ev] = node.listeners[ev] || []).push(fn); },
    fire(ev, evt) { (node.listeners[ev] || []).forEach((fn) => fn(evt || { target: node })); },
    querySelector(sel) {
      const m = /^\[data-plugin="(.+)"\]$/.exec(sel);
      if (!m) return null;
      return node.children.find((c) => c.getAttribute('data-plugin') === m[1]) || null;
    },
  };
  return node;
}

function boot(saved, serverPrefs, opts) {
  const store = new Map(Object.entries(saved || {}));
  const fromLibrary = serverPrefs || {};
  const deferred = opts && opts.deferred ? {} : null;   // 手动放库回包，测竞态
  const byId = { bAssets: makeEl('button'), pluginShortcuts: makeEl('span') };
  const calls = { plugins: [], gate: [], state: [], theme: [], toast: [],
                  toggle: [], lang: [], menu: [], ctxmenu: [], settings: [], restore: [] };
  let curLang = 'chinese_simplified';
  let active = false;
  const root = makeEl('html');
  root.attrs['data-theme'] = 'dark';
  const doc = {
    readyState: 'complete',
    documentElement: root,
    getElementById(id) { return byId[id] || null; },
    createElement(tag) { return makeEl(tag); },
    addEventListener() {},
  };
  const sandbox = {
    console,
    document: doc,
    localStorage: {
      getItem(k) { return store.has(k) ? store.get(k) : null; },
      setItem(k, v) { store.set(k, String(v)); },
    },
    getComputedStyle() {
      return { getPropertyValue(name) {
        return ({ '--panel': '#2b2b2b', '--line': '#444', '--text': '#eee',
                  '--muted': '#999', '--hover': '#333', '--accent': '#8f83f8' })[name] || '';
      } };
    },
    MutationObserver: undefined,
  };
  sandbox.window = sandbox;
  const shell = { loadSettings() {
    if (!deferred) return { then(fn) { fn(fromLibrary); return { catch() {} }; } };
    deferred.resolve = (data) => { (deferred.thenFn || (() => {}))(data || fromLibrary); };
    return { then(fn) { deferred.thenFn = fn; return { catch() {} }; } };
  } };
  sandbox.Garden = {
    ui: { toast(text) { calls.toast.push(text); } },
    icons: { fill(node, key) { node.textContent = key; } },
    // 库读回来的是 settings 对象本身（app-shell::loadSettings 的口径）
    // opts.noShell：模拟「本文件排在 app-shell.js 之前」，G.shell 这时还不存在；
    // 用 attachShell() 在脚本跑完之后补上，配合 runTimers() 验重试。
    api: { api: { settingsSet(patch) {
      calls.settings.push(patch);
      return { catch() {} };
    } } },
    ctxmenu: { open(items, x, y) { calls.ctxmenu.push({ items, x, y }); } },
    browsertab: {
      translateActive: () => active,
      translateLangs: () => [['chinese_simplified', '简体中文'], ['english', '英语']],
      currentLang: () => curLang,
      setLang: (code) => { calls.lang.push(code); curLang = code; },
      restoreTranslatePref: (lang, auto) => {
        calls.restore.push({ lang, auto });
        if (lang) curLang = lang;
        if (typeof auto === 'boolean') active = auto;
      },
      toggleTranslate: () => { calls.toggle.push(true); active = !active; },
      refreshTranslateDecor() {},
    },
  };
  /* 假定时器：hydrate 拿不到 G.shell 时会短退避重试（见 plugin-mgr.js 的 SHELL_RETRY_MS），
     探针里不真等，由 runTimers() 手动把队列跑空。 */
  const timers = [];
  sandbox.setTimeout = (fn) => { timers.push(fn); return timers.length; };
  if (!(opts && opts.noShell)) sandbox.Garden.shell = shell;
  function runTimers() {
    let guard = 0;
    while (timers.length && guard++ < 40) timers.shift()();
    return guard;
  }
  function attachShell() { sandbox.Garden.shell = shell; }
  sandbox.hostPlugins = (v) => calls.plugins.push(v);
  sandbox.hostPluginGate = (id, on) => calls.gate.push([id, on]);
  sandbox.hostPluginState = (v) => calls.state.push(v);
  sandbox.hostPageTheme = (v) => calls.theme.push(v);
  sandbox.hostPluginMenu = (x, y) => calls.menu.push([x, y]);
  vm.createContext(sandbox);
  vm.runInContext(SRC, sandbox);
  return { sandbox, store, calls, byId, root, deferred, fromLibrary,
           timers, runTimers, attachShell };
}

function last(list) { return list[list.length - 1]; }

/* ---- A. 缺省状态与启动重放 ---- */
{
  const t = boot({});
  const st = t.sandbox.Garden.pluginmgr.state();
  put('缺省两个插件（翻译/NDM）、翻译默认钉工具栏',
    st.ndm.enabled === true && !st.ndm.shown
    && st.translate.enabled === false && st.translate.shown === true
    && !Object.prototype.hasOwnProperty.call(st, 'downloader'), JSON.stringify(st));
  put('启动时把 NDM 闸门重放给宿主', JSON.stringify(t.calls.gate[0]) === '["ndm",true]',
    JSON.stringify(t.calls.gate));
  put('主题颜色同步给网页气泡', JSON.parse(last(t.calls.theme)).accent === '#8f83f8',
    last(t.calls.theme));
}

/* ---- B. 旧插件偏好不复活 / 脏数据逐项回落 ---- */
{
  const old = boot({ 'garden.plugins.v1':
    '{"downloader":{"enabled":true,"shown":true},"ndm":{"enabled":true}}' });
  const removed = old.sandbox.Garden.pluginmgr.state();
  put('旧 downloader 偏好不会复活插件',
    !Object.prototype.hasOwnProperty.call(removed, 'downloader'), JSON.stringify(removed));
  put('旧独立键不再读取', boot({ 'garden.downloader': '1' })
    .sandbox.Garden.pluginmgr.state().downloader === undefined);
  const dirty = boot({ 'garden.plugins.v1': '{"ndm":{"enabled":true}}' });
  const st = dirty.sandbox.Garden.pluginmgr.state();
  put('脏 JSON 逐项回落：ndm 默认启用且没钉', st.ndm.enabled === true && st.ndm.shown === false,
    JSON.stringify(st));
  put('脏 JSON 不改变翻译默认值', st.translate.enabled === false && st.translate.shown === true,
    JSON.stringify(st));
}

/* ---- B2. 端口每次启动都变 → localStorage 靠不住，库值必须覆盖回来 ---- */
{
  const t = boot({}, { browser_plugins: {
    translate: { enabled: true, shown: false, lang: 'english' },
    ndm: { enabled: false, shown: true },
  } });
  const st = t.sandbox.Garden.pluginmgr.state();
  put('库里的 NDM 停用状态覆盖缓存默认值',
    st.ndm.enabled === false && st.ndm.shown === true, JSON.stringify(st));
  put('库里关着就补发 hostPluginGate(false)',
    JSON.stringify(last(t.calls.gate)) === '["ndm",false]', JSON.stringify(t.calls.gate));
  const host = t.byId.pluginShortcuts;
  put('图标显隐也按库值来',
    host.querySelector('[data-plugin="ndm"]').hidden === false
    && host.querySelector('[data-plugin="translate"]').hidden === true);
  put('库值回写缓存，下次首屏就是对的',
    JSON.parse(t.store.get('garden.plugins.v1')).ndm.enabled === false,
    t.store.get('garden.plugins.v1'));
  const r = last(t.calls.restore);
  put('库里的 auto/lang 回灌 browsertab（换 origin 后仍能自动翻译）',
    st.translate.enabled === true && r && r.auto === true && r.lang === 'english',
    JSON.stringify(t.calls.restore));
  put('回灌不靠 toggleTranslate，不和宿主状态打架', t.calls.toggle.length === 0,
    JSON.stringify(t.calls.toggle));
}

/* ---- B2b. 脚本顺序漏了 app-shell：不许静默放弃，短退避重试后补回库值 ----
   2026-12-08 的现场：plugin-mgr.js 排在 app-shell.js 之前，hydrate 早退 + 不重试，
   库值一次都没读回来，关掉的 NDM 每次启动都复活。这里把「晚到的 G.shell」钉住。 */
{
  const t = boot({}, { browser_plugins: {
    translate: { enabled: true, shown: true, lang: 'english' },
    ndm: { enabled: false, shown: false },
  } }, { noShell: true });
  const first = t.sandbox.Garden.pluginmgr.state();
  put('G.shell 还没到位时先按默认值起（NDM 是开的）', first.ndm.enabled === true,
    JSON.stringify(first));
  put('拿不到 G.shell 会排一次重试，不是直接放弃', t.timers.length === 1, t.timers.length);
  t.attachShell();                        // 模拟 app-shell.js 这时才执行完
  t.runTimers();
  const st = t.sandbox.Garden.pluginmgr.state();
  put('重试拿回库值：关掉的 NDM 不会再复活',
    st.ndm.enabled === false && st.translate.enabled === true
    && st.translate.lang === 'english', JSON.stringify(st));
  put('重试后同样补发 hostPluginGate(false)',
    JSON.stringify(last(t.calls.gate)) === '["ndm",false]', JSON.stringify(t.calls.gate));
  put('重试后库值回写缓存，下次首屏就是对的',
    JSON.parse(t.store.get('garden.plugins.v1')).ndm.enabled === false,
    t.store.get('garden.plugins.v1'));
}

/* ---- B3. 本次会话已经动过翻译：慢回包的旧库值不许盖 ---- */
{
  const t = boot({}, { browser_plugins: {
    translate: { enabled: false, shown: true, lang: 'english' },
    ndm: { enabled: true, shown: false },
  } }, { deferred: true });
  const api = t.sandbox.Garden.pluginmgr;
  api.onTranslateChanged(true);          // 本地状态已确定并落库
  t.deferred.resolve(t.fromLibrary);     // 旧库回包这时才到
  const r = last(t.calls.restore);
  put('touched 后库回包不回灌 auto', !!r && r.auto === undefined,
    JSON.stringify(t.calls.restore));
  put('touched 后库回包也不回灌语种',
    api.state().translate.lang === 'chinese_simplified', JSON.stringify(api.state()));
  put('本地确定的翻译状态已写库',
    last(t.calls.settings).browser_plugins.translate.enabled === true,
    JSON.stringify(t.calls.settings));
}

/* ---- B4. browser.js 要用的接口必须导出，语种也要落库 ---- */
{
  const t = boot({});
  const api = t.sandbox.Garden.pluginmgr;
  put('导出 onTranslateChanged / onLangChanged / publish',
    typeof api.onTranslateChanged === 'function'
    && typeof api.onLangChanged === 'function'
    && typeof api.publish === 'function');
  api.onLangChanged('english');
  put('选语种写进库的 translate.lang',
    last(t.calls.settings).browser_plugins.translate.lang === 'english',
    JSON.stringify(t.calls.settings));
  put('选语种同步进首屏缓存',
    JSON.parse(t.store.get('garden.plugins.v1')).translate.lang === 'english',
    t.store.get('garden.plugins.v1'));
  const before = t.calls.settings.length;
  api.onLangChanged('klingon');
  put('清单外语种不落库', t.calls.settings.length === before,
    JSON.stringify(t.calls.settings));
}

/* ---- C. 点 puzzle 把完整偏好推给宿主 ---- */
{
  const t = boot({});
  t.byId.bAssets.fire('click');
  const sent = JSON.parse(last(t.calls.plugins));
  put('打开面板推完整 prefs', sent.ndm && sent.translate
    && typeof sent.ndm.enabled === 'boolean' && !sent.downloader, last(t.calls.plugins));
  put('prefs 带 shown', typeof sent.ndm.shown === 'boolean', last(t.calls.plugins));
}

/* ---- D. 网页三点菜单的动作落到真实桥 ---- */
{
  const t = boot({});
  const api = t.sandbox.Garden.pluginmgr;
  api.onHostAction(JSON.stringify({ act: 'toggle', id: 'downloader', on: true }));
  put('已删除的 downloader 动作不落宿主', t.calls.gate.length === 1,
    JSON.stringify(t.calls.gate));
  put('已删除的 downloader 动作不改偏好',
    !Object.prototype.hasOwnProperty.call(t.sandbox.Garden.pluginmgr.state(), 'downloader'));
  api.onHostAction(JSON.stringify({ act: 'toggle', id: 'ndm', on: false }));
  put('NDM 开关落 hostPluginGate(false)',
    JSON.stringify(last(t.calls.gate)) === '["ndm",false]', JSON.stringify(t.calls.gate));
  put('偏好写进 localStorage',
    JSON.parse(t.store.get('garden.plugins.v1')).ndm.enabled === false,
    t.store.get('garden.plugins.v1'));
  put('偏好同时写进库（重启后还在）',
    t.calls.settings.length > 0
    && last(t.calls.settings).browser_plugins.ndm.enabled === false,
    JSON.stringify(t.calls.settings));
  api.onHostAction(JSON.stringify({ act: 'toggle', id: 'unknown', on: true }));
  put('未知 id 不炸也不落偏好', t.sandbox.Garden.pluginmgr.state().unknown === undefined);

  /* 翻译：面板右键菜单选语种 → browsertab.setLang；下发的 prefs 带语言清单 */
  api.onHostAction(JSON.stringify({ act: 'lang', id: 'translate', code: 'english' }));
  put('选语种落到 browsertab.setLang',
    last(t.calls.lang) === 'english', JSON.stringify(t.calls.lang));
  t.byId.bAssets.fire('click');
  const pushed = JSON.parse(last(t.calls.plugins));
  put('下发面板的载荷带语言清单与刚选的语种',
    Array.isArray(pushed.langs) && pushed.langs.length === 2
    && pushed.currentLang === 'english', last(t.calls.plugins));
}

/* ---- E. 工具栏图标：显示 / 停用 / 点击切换，图标节点不重写 ---- */
{
  const t = boot({ 'garden.plugins.v1': JSON.stringify({
    downloader: { enabled: true, shown: true }, ndm: { enabled: false, shown: true },
  }) });
  const host = t.byId.pluginShortcuts;
  const nd = host.querySelector('[data-plugin="ndm"]');
  const tr = host.querySelector('[data-plugin="translate"]');
  put('只渲染翻译和 NDM 两个图标', !host.querySelector('[data-plugin="downloader"]')
    && !!nd && !!tr && nd.hidden === false && tr.hidden === false);
  const beforeToggle = t.calls.toggle.length;
  tr.fire('click');
  put('翻译图标点击交给 browsertab.toggleTranslate',
    t.calls.toggle.length === beforeToggle + 1, JSON.stringify(t.calls.toggle));
  put('停用的图标淡下去', nd.classList.contains('off'), nd.className);
  const icon = nd.children[0];
  nd.fire('click');
  put('点图标即快速启用 NDM', JSON.stringify(last(t.calls.gate)) === '["ndm",true]',
    JSON.stringify(t.calls.gate));
  put('图标节点没被重写（click 才不会丢派发）', nd.children[0] === icon);
  put('点完图标恢复', !nd.classList.contains('off'));
  t.sandbox.Garden.pluginmgr.setPref('ndm', 'shown', false);
  put('隐藏只设 hidden 不删按钮', nd.hidden === true && nd.parentNode === host);
  put('隐藏后仍在 DOM 里但不发占位', host.children.length === 2);
}

/* ---- E2. 翻译图标右键：拦原生菜单 + 语种浮层走宿主桥 ---- */
{
  const t = boot({});
  const tr = t.byId.pluginShortcuts.querySelector('[data-plugin="translate"]');
  let prevented = false;
  tr.fire('contextmenu', {
    target: tr, clientX: 812, clientY: 46,
    preventDefault() { prevented = true; },
  });
  put('右键先拦掉 Edge 原生菜单', prevented === true);
  put('右键坐标为网页浮层让路（hostPluginMenu）',
    JSON.stringify(t.calls.menu) === '[[812,46]]', JSON.stringify(t.calls.menu));
  put('右键前先推最新语种给网页', t.calls.state.length >= 1,
    JSON.stringify(t.calls.state.length));
  put('真机右键不再弹应用页 ctxmenu', t.calls.ctxmenu.length === 0,
    JSON.stringify(t.calls.ctxmenu));

  /* 纯浏览器预览（无宿主桥）：退回应用页菜单，仍要拦原生右键。 */
  const p = boot({});
  delete p.sandbox.hostPluginMenu;
  const ptr = p.byId.pluginShortcuts.querySelector('[data-plugin="translate"]');
  let pPrevented = false;
  ptr.fire('contextmenu', {
    target: ptr, clientX: 20, clientY: 30,
    preventDefault() { pPrevented = true; },
  });
  put('无宿主桥时也拦原生右键', pPrevented === true);
  put('无宿主桥退回应用页菜单', p.calls.ctxmenu.length === 1
    && p.calls.ctxmenu[0].items.length === 2, JSON.stringify(p.calls.ctxmenu));
  p.calls.ctxmenu[0].items[1].run();
  put('回退菜单选语种仍落 browsertab.setLang', last(p.calls.lang) === 'english',
    JSON.stringify(p.calls.lang));
}

/* ---- F. 没有宿主桥时静默降级 ---- */
{
  const t = boot({});
  delete t.sandbox.hostPluginGate;
  delete t.sandbox.hostPlugins;
  t.sandbox.Garden.pluginmgr.setPref('ndm', 'enabled', true);
  t.byId.bAssets.fire('click');
  put('宿主不在不抛错，落盘照常', last(t.calls.toast).indexOf('原生窗口') >= 0,
    JSON.stringify(t.calls.toast));
}

console.log('\n' + pass + ' passed, ' + fail + ' failed');
process.exit(fail ? 1 : 0);
