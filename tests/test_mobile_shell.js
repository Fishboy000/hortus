/* 手机端外壳（web/js/mobile.js + web/js/boot-theme.js）：数据宿主判定、底部导航、
   抽屉开合、返回键处理、手机端入口裁剪口径。没有真浏览器，用最小假 DOM 跑。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MOBILE_SRC = fs.readFileSync(path.join(ROOT, 'web/js/mobile.js'), 'utf8');
const BOOT_SRC = fs.readFileSync(path.join(ROOT, 'web/js/boot-theme.js'), 'utf8');

/* ---------------- 最小假 DOM ---------------- */
function makeClassList(el) {
  const set = () => new Set(el.className.split(/\s+/).filter(Boolean));
  const write = (s) => { el.className = Array.from(s).join(' '); };
  return {
    contains: (c) => set().has(c),
    add: (c) => { const s = set(); s.add(c); write(s); },
    remove: (c) => { const s = set(); s.delete(c); write(s); },
    toggle: (c, on) => {
      const s = set();
      const want = on === undefined ? !s.has(c) : !!on;
      if (want) s.add(c); else s.delete(c);
      write(s);
      return want;
    },
  };
}

const elShared = {
  appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
  removeChild(child) {
    const i = this.children.indexOf(child);
    if (i >= 0) this.children.splice(i, 1);
    child.parentNode = null;
    return child;
  },
  contains(node) {
    let at = node;
    while (at) {
      if (at === this) return true;
      at = at.parentNode;
    }
    return false;
  },
  setAttribute(k, v) {
    if (k.startsWith('data-')) this.dataset[k.slice(5)] = String(v);
    else this.attrs[k] = String(v);
  },
  removeAttribute(k) {
    if (k.startsWith('data-')) delete this.dataset[k.slice(5)];
    else delete this.attrs[k];
  },
  getAttribute(k) {
    if (k.startsWith('data-')) return this.dataset[k.slice(5)] === undefined ? null : this.dataset[k.slice(5)];
    return this.attrs[k] === undefined ? null : this.attrs[k];
  },
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const c of n.children) {
        if (sel === '.mnav-btn[data-tab]' && c.className.split(/\s+/).includes('mnav-btn')
          && c.dataset.tab !== undefined) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  },
};

function makeEl(tag) {
  const el = Object.assign({
    tagName: tag.toUpperCase(),
    children: [],
    parentNode: null,
    dataset: {},
    attrs: {},
    id: '',
    className: '',
    innerHTML: '',
    type: '',
    style: {},
  }, elShared);
  el.classList = makeClassList(el);
  return el;
}

function tokenMatch(el, token) {
  if (token.startsWith('#')) return el.id === token.slice(1);
  const m = token.match(/^\.([\w-]+)(?:\[data-([\w-]+)="([^"]*)"\])?$/);
  if (!m) return false;
  if (!el.className.split(/\s+/).includes(m[1])) return false;
  if (m[2] && el.dataset[m[2]] !== m[3]) return false;
  return true;
}

function closestMatch(el, selectorList) {
  let node = el;
  for (const part of selectorList.split(',')) {
    const tokens = part.trim().split(/\s+/);
    let at = node;
    if (!tokenMatch(at, tokens[tokens.length - 1])) continue;
    let ok = true;
    for (let i = tokens.length - 2; i >= 0; i--) {
      at = at.parentNode;
      while (at && !tokenMatch(at, tokens[i])) at = at.parentNode;
      if (!at) { ok = false; break; }
    }
    if (ok) return node;
  }
  return null;
}

function makeEnv({ mobile = true } = {}) {
  const root = makeEl('html');
  if (mobile) root.dataset.host = 'mobile';
  const app = makeEl('div'); app.className = 'app'; root.appendChild(app);
  const brand = makeEl('div'); brand.className = 'tb-brand'; app.appendChild(brand);
  const tabEdit = makeEl('button'); tabEdit.className = 'tab active'; tabEdit.dataset.tab = 'edit';
  const tabGraph = makeEl('button'); tabGraph.className = 'tab'; tabGraph.dataset.tab = 'graph';
  const sidebar = makeEl('aside'); sidebar.className = 'sidebar'; sidebar.id = 'sidebar';
  sidebar.offsetWidth = 300; app.appendChild(sidebar);
  const treeNode = makeEl('div'); treeNode.className = 'node'; sidebar.appendChild(treeNode);
  const railView = makeEl('button'); railView.className = 'rbtn'; railView.dataset.kind = 'view';
  const railCmd = makeEl('button'); railCmd.className = 'rbtn'; railCmd.dataset.kind = 'command';
  sidebar.appendChild(railView); sidebar.appendChild(railCmd);

  function find(node, pred) {
    if (pred(node)) return node;
    for (const c of node.children) {
      const hit = find(c, pred);
      if (hit) return hit;
    }
    return null;
  }
  const docListeners = {};
  const document = {
    documentElement: root,
    body: makeEl('body'),
    visibilityState: 'visible',
    createElement: (tag) => makeEl(tag),
    addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
    getElementById: (id) => find(root, (n) => n.id === id),
    querySelector: (sel) => {
      if (sel === '.app') return app;
      if (sel === '.tb-brand') return brand;
      if (sel === '.tab.active') {
        if (tabEdit.classList.contains('active')) return tabEdit;
        if (tabGraph.classList.contains('active')) return tabGraph;
        return null;
      }
      return null;
    },
  };
  const chromeCalls = [];
  const window = {
    Garden: { icons: { html: (n) => '<svg data-i="' + n + '"></svg>' } },
    HortusNative: { setChromeColor: (css, dark) => chromeCalls.push([css, dark]) },
    getComputedStyle: () => ({ backgroundColor: 'rgb(247, 245, 239)' }),
  };
  const settingsClosed = [];
  const gardenerClosed = [];
  const ctx = { window, document, setTimeout: (fn) => fn(), console };
  vm.runInNewContext(MOBILE_SRC, ctx);
  const G = window.Garden;
  G.settings = { open: false, isOpen() { return this.open; }, close() { settingsClosed.push(1); this.open = false; } };
  G.gardener = { open: false, isOpen() { return this.open; }, close() { gardenerClosed.push(1); this.open = false; } };
  const fire = (type, target) => {
    const ev = { target: Object.assign(Object.create(target), { closest: (sel) => closestMatch(target, sel) }),
      key: '', preventDefault() {}, stopPropagation() {} };
    (docListeners[type] || []).forEach((fn) => fn(ev));
  };
  const fireEv = (type, ev) => { (docListeners[type] || []).forEach((fn) => fn(ev)); };
  return { G, root, app, brand, tabEdit, tabGraph, sidebar, treeNode, railView, railCmd, fire, fireEv,
    chromeCalls, settingsClosed, gardenerClosed, doc: document };
}

/* ---------------- boot-theme.js 的宿主判定 ---------------- */
function runBoot(search, opts) {
  opts = opts || {};
  const root = makeEl('html');
  root.setAttribute('data-locked', '');          // index.html 上默认带 data-locked（登录门禁）
  const window = {};
  if (opts.nativeTheme) window.HortusNative = { bootTheme: () => opts.nativeTheme };
  const document = { documentElement: root };
  vm.runInNewContext(BOOT_SRC, { window, document, location: { search },
    localStorage: { getItem: () => opts.saved || '' } });
  return root;
}

test('boot-theme：只有 ?host=mobile 才挂 data-host，桌面不带参数不挂', () => {
  assert.equal(runBoot('?host=mobile').dataset.host, 'mobile');
  assert.equal(runBoot('?a=1&host=mobile&b=2').dataset.host, 'mobile');
  assert.equal(runBoot('').dataset.host, undefined);
  assert.equal(runBoot('?host=desktop').dataset.host, undefined);
  assert.equal(runBoot('?host=mobilex').dataset.host, undefined);
});

test('boot-theme 首帧主题优先级：URL theme > 原生缓存 > localStorage，缺省 light', () => {
  // 移动端本地服务每次换随机端口，WebView localStorage 按 origin 隔离经常读不到上次主题；
  // 启动地址里的 theme 来自后端 settings.theme，必须压过其他来源防闪白。
  assert.equal(runBoot('?host=mobile&theme=dark').dataset.theme, 'dark');
  assert.equal(runBoot('?host=mobile&theme=dark', { saved: 'light' }).dataset.theme, 'dark');
  assert.equal(runBoot('?host=mobile&theme=light', { saved: 'dark', nativeTheme: 'dark' }).dataset.theme, 'light');
  assert.equal(runBoot('?host=mobile', { nativeTheme: 'dark' }).dataset.theme, 'dark');
  assert.equal(runBoot('', { saved: 'dark' }).dataset.theme, 'dark');
  assert.equal(runBoot('', {}).dataset.theme, 'light');
  assert.equal(runBoot('?theme=weird', {}).dataset.theme, 'light');
});

test('手机端去登录锁（M7）：boot-theme 首帧摘 data-locked，login-gate 早退并移除门禁，桌面照旧', () => {
  // 手机端：data-locked 被摘掉 → .app 不再 visibility:hidden
  assert.equal('locked' in runBoot('?host=mobile').dataset, false);
  // 桌面端：data-locked 保留，登录门禁照旧
  assert.equal('locked' in runBoot('').dataset, true);

  const LOGIN_SRC = fs.readFileSync(path.join(ROOT, 'web/js/components/login-gate.js'), 'utf8');
  const gateParent = makeEl('body');
  const gate = makeEl('div'); gate.id = 'loginGate'; gateParent.appendChild(gate);
  let bridgeCalls = 0;
  const window = { Garden: { bridge: { call: () => { bridgeCalls += 1; }, ready: () => { bridgeCalls += 1; } } } };
  const document = {
    documentElement: { dataset: { host: 'mobile' } },
    getElementById: (id) => (id === 'loginGate' ? gate : null),
  };
  vm.runInNewContext(LOGIN_SRC, { window, document, console, setTimeout });
  assert.equal(gateParent.children.length, 0, '手机端应把 #loginGate 从 DOM 移除');
  assert.equal(bridgeCalls, 0, '手机端不应再请求 auth_status / auth_background');
  const css = fs.readFileSync(path.join(ROOT, 'web/css/mobile.css'), 'utf8');
  assert.ok(css.includes('#loginGate { display: none !important; }'));
});

test('手机端：init 建出 3 格底部导航（目录 / 新建 / 图谱；M7 去「笔记」、M8 去「设置」），桌面端不建', () => {
  const desk = makeEnv({ mobile: false });
  desk.G.mobile.init();
  assert.equal(desk.app.children.some((c) => c.id === 'mnav'), false);
  assert.equal(desk.G.mobile.isMobile(), false);

  const env = makeEnv();
  env.G.mobile.init();
  const nav = env.app.children.find((c) => c.id === 'mnav');
  assert.ok(nav, '手机端应挂出底部导航');
  assert.equal(nav.children.length, 3);
  const acts = nav.children.map((b) => b.dataset.act || b.dataset.mact);
  assert.deepEqual(acts, ['drawer', 'new', 'switchTab']);
  assert.equal(nav.children[0].id, 'mnavDrawer');
  assert.equal(nav.children[2].dataset.tab, 'graph');
  assert.equal(nav.children[1].className.includes('mnav-new'), true);
  // 没有「笔记」格（原 switchTab edit 点了没反应），也没有「设置」格（顶栏右上角齿轮已有）
  assert.equal(nav.children.some((b) => b.dataset.tab === 'edit'), false);
  assert.equal(nav.children.some((b) => b.dataset.act === 'settings'), false);
  assert.ok(nav.children.every((b) => !b.innerHTML.includes('笔记') && !b.innerHTML.includes('设置')));
});

test('抽屉开合：目录键切换、返回键先收抽屉、遮罩与节点点击收起', () => {
  const env = makeEnv();
  env.G.mobile.init();
  const m = env.G.mobile;
  const nav = env.app.children.find((c) => c.id === 'mnav');
  const drawerKey = nav.children[0];
  assert.equal(m.handleBack(), false);

  env.fire('click', drawerKey);
  assert.equal(env.root.classList.contains('mdrawer-open'), true);
  assert.equal(m.handleBack(), true);
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  env.fire('click', drawerKey);
  assert.equal(env.root.classList.contains('mdrawer-open'), true);
  env.fire('click', env.app.children.find((c) => c.id === 'mdrawerMask'));
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  env.fire('click', drawerKey);
  env.fire('click', env.treeNode);
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  env.fire('click', drawerKey);
  env.fire('click', env.railView);       // 轨道 view 类：留在抽屉里切视图，不收
  assert.equal(env.root.classList.contains('mdrawer-open'), true);
  env.fire('click', env.railCmd);        // 轨道 command 类：执行后收起
  assert.equal(env.root.classList.contains('mdrawer-open'), false);
});

test('返回键：园丁 / 设置面板开着先关浮层；底部导航高亮跟顶栏 tab 走', () => {
  const env = makeEnv();
  env.G.mobile.init();
  env.G.gardener.open = true;
  env.G.settings.open = true;
  assert.equal(env.G.mobile.handleBack(), true);   // 园丁在最上层：先关园丁，不碰设置
  assert.equal(env.gardenerClosed.length, 1);
  assert.equal(env.settingsClosed.length, 0);
  assert.equal(env.G.mobile.handleBack(), true);   // 再按一次：关设置
  assert.equal(env.settingsClosed.length, 1);

  const nav = env.app.children.find((c) => c.id === 'mnav');
  const tabs = nav.querySelectorAll('.mnav-btn[data-tab]');
  assert.equal(tabs.length, 1);            // M7 起只有「图谱」带 data-tab
  env.G.mobile.syncNav();
  assert.equal(tabs[0].classList.contains('on'), false);

  env.tabEdit.classList.remove('active');
  env.tabGraph.classList.add('active');
  env.G.mobile.syncNav();
  assert.equal(tabs[0].classList.contains('on'), true);

  // 图谱 tab 下点目录：切换入口的活归 app-tab（假环境里只是记录），抽屉照样开
  env.G.mobile.toggleDrawer();
  assert.equal(env.root.classList.contains('mdrawer-open'), true);
});

test('抽屉跟手滑出（M7）：左缘右划跟手、过阈值展开、短划回弹、竖划让给滚动、抽屉面左划收起', () => {
  const env = makeEnv();
  env.G.mobile.init();
  const noop = function () {};
  const start = (x, y, target) => ({ touches: [{ clientX: x, clientY: y }], target, cancelable: true, preventDefault: noop });
  const move = (x, y, target) => ({ touches: [{ clientX: x, clientY: y }], target, cancelable: true, preventDefault: noop });
  const end = (x, y, target) => ({ touches: [], changedTouches: [{ clientX: x, clientY: y }], target, cancelable: true, preventDefault: noop });

  // 不在左缘起手：不动
  env.fireEv('touchstart', start(100, 400, env.app));
  env.fireEv('touchmove', move(250, 400, env.app));
  assert.equal(env.root.classList.contains('mdrawer-drag'), false);
  env.fireEv('touchend', end(250, 400, env.app));
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  // 左缘起手，竖划为主：让给滚动，不拉抽屉
  env.fireEv('touchstart', start(6, 100, env.app));
  env.fireEv('touchmove', move(24, 320, env.app));
  assert.equal(env.root.classList.contains('mdrawer-drag'), false);
  env.fireEv('touchend', end(24, 320, env.app));
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  // 左缘右划 124px（抽屉宽 300 的 1/3 多）：拖动中跟手，松手展开并清掉行内样式交回过渡
  env.fireEv('touchstart', start(6, 400, env.app));
  env.fireEv('touchmove', move(130, 402, env.app));
  assert.equal(env.root.classList.contains('mdrawer-drag'), true);
  assert.equal(env.sidebar.style.transform, 'translateX(-176px)');
  assert.ok(Math.abs(Number(env.app.children.find((c) => c.id === 'mdrawerMask').style.opacity) - 124 / 300) < 0.01);
  env.fireEv('touchend', end(130, 402, env.app));
  assert.equal(env.root.classList.contains('mdrawer-open'), true);
  assert.equal(env.root.classList.contains('mdrawer-drag'), false);
  assert.equal(env.sidebar.style.transform, '');
  assert.equal(env.app.children.find((c) => c.id === 'mdrawerMask').style.opacity, '');

  // 抽屉开着：抽屉面上左划够远 → 收起
  env.fireEv('touchstart', start(200, 300, env.sidebar));
  env.fireEv('touchmove', move(50, 300, env.sidebar));
  assert.equal(env.sidebar.style.transform, 'translateX(-150px)');
  env.fireEv('touchend', end(50, 300, env.sidebar));
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  // 短划（不到 1/4 宽）→ 回弹，保持原状态
  env.fireEv('touchstart', start(6, 400, env.app));
  env.fireEv('touchmove', move(40, 400, env.app));
  env.fireEv('touchend', end(40, 400, env.app));
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  env.G.mobile.toggleDrawer();
  env.fireEv('touchstart', start(200, 300, env.sidebar));
  env.fireEv('touchmove', move(170, 300, env.sidebar));
  env.fireEv('touchend', end(170, 300, env.sidebar));
  assert.equal(env.root.classList.contains('mdrawer-open'), true);

  // 设置面板开着：左缘手势不抢
  env.G.settings.open = true;
  env.G.mobile.closeDrawer();
  env.fireEv('touchstart', start(6, 400, env.app));
  env.fireEv('touchmove', move(200, 400, env.app));
  assert.equal(env.root.classList.contains('mdrawer-drag'), false);
  env.fireEv('touchend', end(200, 400, env.app));
  assert.equal(env.root.classList.contains('mdrawer-open'), false);
});

test('顶栏花朵也能开合抽屉；页面底色与主题同步给原生壳（setChromeColor）', () => {
  const env = makeEnv();
  env.G.mobile.init();
  env.fire('click', env.brand);
  assert.equal(env.root.classList.contains('mdrawer-open'), true);
  env.fire('click', env.brand);
  assert.equal(env.root.classList.contains('mdrawer-open'), false);

  assert.deepEqual(env.chromeCalls[0], ['rgb(247, 245, 239)', false]);
  env.root.dataset.theme = 'dark';
  env.G.mobile.syncChrome();
  assert.deepEqual(env.chromeCalls[env.chromeCalls.length - 1], ['rgb(247, 245, 239)', true]);
});

test('手机端入口裁剪口径：设置藏 3 页；功能区藏 AI 助手 / 附件 / 外部接入（M8：AI 只留顶栏叶子按钮）', () => {
  const env = makeEnv();
  const m = env.G.mobile;
  for (const id of ['pet', 'keys', 'login']) assert.equal(m.settingsAllowed(id), false);
  for (const id of ['look', 'security', 'feat', 'data', 'about']) assert.equal(m.settingsAllowed(id), true);
  for (const id of ['ai', 'attachments', 'agent-access']) assert.equal(m.featureAllowed(id), false);
  for (const id of ['tree', 'recent', 'fav', 'quicknote', 'wander', 'theme']) {
    assert.equal(m.featureAllowed(id), true);
  }
});

test('mobile.css 静态守卫：抽屉打开选择器、桌宠隐藏、顶栏返回键 hidden 闸、欢迎页铺满块都在', () => {
  const css = fs.readFileSync(path.join(ROOT, 'web/css/mobile.css'), 'utf8');
  const needles = [
    '.mdrawer-open .sidebar { transform: none; }',
    '.mdrawer-drag .sidebar',
    'border-radius: 0 18px 18px 0',
    '.sidebar > .rail',
    '.rail-items::before',
    '.rail-hl { display: none; }',
    '--drawer-w: min(76vw, 360px)',
    '--mdrawer-w: var(--drawer-w);',
    '--gdrawer-w: var(--drawer-w);',
    'width: var(--mdrawer-w);',
    'width: var(--gdrawer-w);',
    'border-radius: 18px 0 0 18px;',
    '#loginGate { display: none !important; }',
    '#pet { display: none',
    '#navBack[hidden]',
    '.welcome-hero { display: block; }',
    '.welcome-actions {',
  ];
  for (const needle of needles) assert.ok(css.includes(needle), needle);
});
test('mobile-panels.css 静态守卫：每条规则都挂 data-host="mobile"，且 index.html 已引入', () => {
  const css = fs.readFileSync(path.join(ROOT, 'web/css/mobile-panels.css'), 'utf8');
  const body = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const rules = body.split('}').map((s) => s.trim()).filter(Boolean);
  assert.ok(rules.length > 0);
  for (const r of rules) assert.ok(r.startsWith('html[data-host="mobile"]'), '规则未挂手机端宿主：' + r.slice(0, 60));
  for (const needle of ['.hp-body', '.settings .btn', '.qn-dlg .btn', '.wb-rail button', '.gd-title .kind', '.ctx-item', '#graphDetail', '.bk-card .btn']) {
    assert.ok(css.includes(needle), needle);
  }
  const html = fs.readFileSync(path.join(ROOT, 'web/index.html'), 'utf8');
  assert.ok(html.includes('css/mobile-panels.css'));
  assert.ok(html.indexOf('css/mobile-panels.css') > html.indexOf('css/mobile.css'));
});

test('切后台自动保存：flush 调白板 save 与编辑器 flush，页面隐藏也触发、可见时不触发', () => {
  const env = makeEnv();
  env.G.mobile.init();
  const calls = [];
  env.G.whiteboard = { isActive: () => true, save: () => calls.push('wb') };
  env.G.shell = { editor: { dirty: true, flush: () => calls.push('ed') } };
  assert.equal(env.G.mobile.flush(), 2);
  assert.deepEqual(calls, ['wb', 'ed']);

  // 白板没开 / 编辑器不脏：不动作
  env.G.whiteboard.isActive = () => false;
  env.G.shell.editor.dirty = false;
  assert.equal(env.G.mobile.flush(), 0);

  // 页面隐藏 → 触发一次
  env.G.whiteboard.isActive = () => true;
  env.G.shell.editor.dirty = true;
  env.doc.visibilityState = 'hidden';
  env.fire('visibilitychange', env.tabEdit);
  assert.equal(calls.length, 4);
  // 页面可见 → 不动作
  env.doc.visibilityState = 'visible';
  env.fire('visibilitychange', env.tabEdit);
  assert.equal(calls.length, 4);
});
