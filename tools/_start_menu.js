// 起始页右键菜单冒烟（假 DOM）：`js/start/menu.js` + `apps.js` 的接线。
//
// 为什么单独一份：这一批把「编辑 / 删除」从图标角标搬到了右键菜单，用户报的
// 三条现象里有两条落在这条链路上——
//   ① 右键图标也把站点开出来（宿主 REPORT_JS 把 auxclick 当开新标签）；
//   ② 点图标角的「⋯ / ×」只会打开站点，编辑器根本不出现（同一段脚本在
//      document 捕获阶段 preventDefault + stopPropagation，按钮收不到 click）。
// 这里钉住起始页这一侧：右键出菜单、菜单项动作打到哪里、Esc / 点外面关、
// 输入框上不拦原生菜单、贴右下角时翻到另一侧。
//
// 用法：node tools/_start_menu.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');

/* ---------------- 假元素 ---------------- */

function makeEl(tag) {
  /* 选择器只支持逗号分隔的「tag / .class / #id」简单组合——够 menu.js 用的
     （'a.app' 与那串 SKIP 选择器），真 DOM 的复杂选择器这里不做 */
  const matches = (el, sel) => String(sel).split(',').some((one) => {
    const s = one.trim();
    const m = /^([a-zA-Z]*)((?:[.#][\w-]+)*)$/.exec(s);
    if (!m) return false;
    if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
    const own = el.className.split(/\s+/);
    return (m[2].match(/[.#][\w-]+/g) || []).every((p) => (p[0] === '.'
      ? own.includes(p.slice(1))
      : el.id === p.slice(1)));
  });

  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    id: '', className: '', textContent: '', value: '', title: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    hidden: false, type: '', href: '', target: '', rel: '', draggable: true,
    listeners: {}, captureListeners: {}, focused: false,
    get classList() {
      const self = node;
      const set = () => new Set(self.className.split(/\s+/).filter(Boolean));
      return {
        add(...n) { const s = set(); n.forEach((x) => s.add(x)); self.className = [...s].join(' '); },
        remove(...n) { const s = set(); n.forEach((x) => s.delete(x)); self.className = [...s].join(' '); },
        contains(n) { return set().has(n); },
        toggle(n, on) {
          const s = set();
          const want = on === undefined ? !s.has(n) : !!on;
          if (want) s.add(n); else s.delete(n);
          self.className = [...s].join(' ');
        },
      };
    },
    appendChild(c) {
      if (c.parentNode) c.parentNode.removeChild(c);
      c.parentNode = node;
      node.children.push(c);
      return c;
    },
    removeChild(c) {
      const at = node.children.indexOf(c);
      if (at >= 0) node.children.splice(at, 1);
      c.parentNode = null;
      return c;
    },
    remove() { if (node.parentNode) node.parentNode.removeChild(node); },
    /* apps.js 的 render 是 innerHTML='' 再重画；不清子节点，卡片会越叠越多 */
    get innerHTML() { return ''; },
    set innerHTML(v) {
      if (v) return;
      node.children.forEach((c) => { c.parentNode = null; });
      node.children.length = 0;
    },
    setAttribute(k, v) { node.attrs[k] = String(v); },
    getAttribute(k) { return node.attrs[k] === undefined ? null : node.attrs[k]; },
    removeAttribute(k) { delete node.attrs[k]; },
    focus() { node.focused = true; },
    contains(other) {
      let cur = other;
      while (cur) { if (cur === node) return true; cur = cur.parentNode; }
      return false;
    },
    closest(sel) {
      let cur = node;
      while (cur) {
        if (cur.tagName && matches(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        n.children.forEach((c) => { if (matches(c, sel)) out.push(c); walk(c); });
      };
      walk(node);
      return out;
    },
    getBoundingClientRect() {
      // 菜单尺寸给个真值，好让 place 的「翻到另一侧」能测出来
      const w = node.className.includes('start-menu') ? 158 : 0;
      const h = node.className.includes('start-menu') ? 96 : 0;
      return { x: 0, y: 0, left: 0, top: 0, right: w, bottom: h, width: w, height: h };
    },
    addEventListener(type, fn, capture) {
      const box = capture ? node.captureListeners : node.listeners;
      (box[type] = box[type] || []).push(fn);
    },
    removeEventListener(type, fn, capture) {
      const box = capture ? node.captureListeners : node.listeners;
      const at = (box[type] || []).indexOf(fn);
      if (at >= 0) box[type].splice(at, 1);
    },
    dispatch(type, ev) {
      const event = Object.assign({
        target: node, button: 0, defaultPrevented: false,
        preventDefault() { event.defaultPrevented = true; },
        stopPropagation() { event.stopped = true; },
      }, ev || {});
      /* 捕获：根 → 目标；冒泡：目标 → 根。两个方向都得按序，否则「根上的
         stopPropagation」会抢在目标自己的处理函数之前把事件掐掉。 */
      const chain = [];
      for (let cur = node; cur; cur = cur.parentNode) chain.push(cur);
      chain.slice().reverse()
        .forEach((n) => (n.captureListeners[type] || []).forEach((fn) => fn(event)));
      for (const n of chain) {
        if (event.stopped) break;
        (n.listeners[type] || []).forEach((fn) => fn(event));
      }
      return event;
    },
  };
  return node;
}

/* ---------------- 假世界 ---------------- */

const ids = {};
function reg(id, tag) { ids[id] = makeEl(tag); return ids[id]; }

const grid = reg('apps', 'section');
grid.hidden = false;
reg('app-pop', 'div'); reg('app-name', 'input'); reg('app-url', 'input');
reg('app-save', 'button'); reg('app-cancel', 'button');
reg('app-remove', 'button'); reg('app-hint', 'span');
reg('app-preview', 'div'); reg('app-mode', 'div');
reg('app-text', 'input'); reg('app-bg', 'input'); reg('app-icon', 'input');
reg('app-text-row', 'label'); reg('app-icon-row', 'label');
reg('wall-btn', 'button'); reg('wall-pop', 'div');
reg('bm-btn', 'button'); reg('bm-panel', 'div');
/* 收藏面板的两种条目：dataset 形状与 bmrows.js 真 DOM 一致，menu.js 靠它分辨
   文件夹 / 网址；父节点必须是 bm-panel，closest 才能命中。 */
const bmFolderRow = reg('bm-folder-row', 'div');
bmFolderRow.className = 'bm-folder bm-entry';
bmFolderRow.dataset.folder = 'f1';
const bmItemRow = reg('bm-item-row', 'div');
bmItemRow.className = 'bm-row bm-entry';
bmItemRow.dataset.url = 'https://example.com/';
ids['bm-panel'].appendChild(bmFolderRow);
ids['bm-panel'].appendChild(bmItemRow);
reg('q', 'input');
/* 弹层与输入框的 class 要跟真页面一致：menu.js 的 SKIP 选择器按 class 认它们 */
ids['app-pop'].className = 'app-pop';
ids['wall-pop'].className = 'wall-pop';
ids['bm-panel'].className = 'bm-panel';
ids['q'].className = 'search-input';
ids['app-pop'].hidden = true;
ids['wall-pop'].hidden = true;
ids['bm-panel'].hidden = true;

const body = makeEl('body');
const docListeners = {};
const doc = {
  readyState: 'complete', activeElement: null, body,
  getElementById: (id) => ids[id] || null,
  createElement: (tag) => makeEl(tag),
  addEventListener(type, fn, capture) {
    const box = capture ? 'capture' : 'bubble';
    docListeners[type] = docListeners[type] || { capture: [], bubble: [] };
    docListeners[type][box].push(fn);
  },
  removeEventListener(type, fn, capture) {
    const box = capture ? 'capture' : 'bubble';
    const list = (docListeners[type] || {})[box] || [];
    const at = list.indexOf(fn);
    if (at >= 0) list.splice(at, 1);
  },
  dispatch(type, ev) {
    const event = Object.assign({
      target: body, button: 0, defaultPrevented: false,
      preventDefault() { event.defaultPrevented = true; },
      stopPropagation() { event.stopped = true; },
    }, ev || {});
    const box = docListeners[type] || { capture: [], bubble: [] };
    box.capture.forEach((fn) => fn(event));
    if (event.stopped) return event;
    box.bubble.forEach((fn) => fn(event));
    return event;
  },
};

/* 元素上派发。假 DOM 里 grid 没挂进 body，元素自己冒不到 document，
   所以补一次「文档这一层」的监听（menu.js 的 contextmenu 就挂在 document 上）。 */
function fire(target, type, ev) {
  const box = docListeners[type] || { capture: [], bubble: [] };
  const event = target.dispatch(type, ev);
  /* 元素链上有人 stopPropagation 就到不了 document（真 DOM 就是这样，
     菜单就是靠这条把「点编辑器外面就关」的文档级 click 挡住） */
  if (event.stopped) return event;
  box.capture.forEach((fn) => fn(event));
  box.bubble.forEach((fn) => fn(event));
  return event;
}

const APPS = [
  { id: 'a1', name: '哔哩哔哩', url: 'https://www.bilibili.com/', x: 0, y: 0 },
  { id: 'a2', name: 'GitHub', url: 'https://github.com/', x: 1, y: 0 },
];
const calls = [];
function fakeFetch(url, opts) {
  const name = String(url).replace('/api/', '');
  const payload = JSON.parse((opts && opts.body) || '{}');
  calls.push([name, payload]);
  if (name === 'startpage_get') {
    return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: { apps: APPS, bookmarks: [] } }) });
  }
  return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: { apps: (payload.patch || {}).apps || [] } }) });
}

const timers = new Map();
let timerSeq = 0;
const win = {
  document: doc, innerWidth: 1000, innerHeight: 800,
  location: { href: 'http://127.0.0.1:8765/start.html' },
  fetch: fakeFetch, Image: function Image() {}, URL,
  addEventListener() {}, removeEventListener() {},
  // 计时器只登记不立即执行：menu.js 的删除两段式要靠它保留 armed 状态。
  // apps.js 的提示条隐藏不参与断言，不执行无副作用。
  setTimeout: (fn) => { const id = ++timerSeq; timers.set(id, fn); return id; },
  clearTimeout: (id) => { timers.delete(id); },
};
win.window = win;

function load(src) {
  const code = fs.readFileSync(path.join(ROOT, 'web', src), 'utf8');
  new Function('window', 'document', 'location', 'fetch', 'Image', 'URL', 'console',
    'getComputedStyle', 'setTimeout', 'clearTimeout', code)(
    win, doc, win.location, win.fetch, win.Image, URL, console,
    () => ({ getPropertyValue: () => '', gridTemplateColumns: '' }),
    win.setTimeout, win.clearTimeout);
}
['js/start/core.js', 'js/start/appcard.js', 'js/start/menu.js',
  'js/start/apps.js'].forEach(load);

/* 模拟 bookmarks.js 的注册：菜单项自带 run，menu.js 执行时不该再找 opt.run。 */
const bmCalls = [];
win.DGStart.menu.setEntryMenu((id, kind) => {
  bmCalls.push('factory:' + id + ':' + kind);
  if (kind === 'folder') return [
    { label: '工作', head: true }, { sep: true },
    { label: '重命名…', act: 'bm-rename', run: () => bmCalls.push('rename') },
    { label: '移动…', act: 'bm-folder-move', run: () => bmCalls.push('mv-folder') },
    { label: '删除文件夹', act: 'bm-remove', danger: true,
      run: () => bmCalls.push('rm-folder') },
  ];
  return [
    { label: '某收藏', head: true }, { sep: true },
    { label: '编辑 / 命名…', act: 'bm-edit', run: () => bmCalls.push('edit') },
    { label: '移动…', act: 'bm-move', run: () => bmCalls.push('move') },
    { label: '删除收藏', act: 'bm-remove', danger: true,
      run: () => bmCalls.push('rm-item') },
  ];
});

/* ---------------- 断言 ---------------- */

let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`[PASS] ${name}`); }
  else { fail += 1; console.log(`[FAIL] ${name} ${detail || ''}`); }
}
const cls = (n) => (n.className || '').split(/\s+/);
const cards = () => grid.children.filter((c) => cls(c).includes('app'));
const menuEl = () => body.children.find((c) => cls(c).includes('start-menu')) || null;
const rows = () => {
  const m = menuEl();
  if (!m) return [];
  return m.children.filter((c) => cls(c).includes('menu-item') || cls(c).includes('menu-head'));
};
const labels = () => rows().map((r) => r.textContent);
const acts = () => rows().map((r) => (r.dataset.i === undefined ? '-' : m_act(r))).join(',');
function m_act(row) {
  const at = Number(row.dataset.i);
  return (win.DGStart.menu && win.DGStart.menu.cardItems('x')) ? (at === 1 ? 'edit'
    : at === 2 ? 'remove' : '?') : '?';
}
const clickRow = (text) => {
  const row = rows().find((r) => r.textContent === text);
  if (!row) return false;
  fire(row, 'click');
  return true;
};
const flush = () => new Promise((r) => setImmediate(r));

(async function run() {
  await flush();
  await flush();

  check('画出两张卡片', cards().length === 2, `got ${cards().length}`);
  check('卡片上没有「× / ⋯」角标', cards().every((c) => c.children.length === 2),
    cards().map((c) => c.children.length).join(','));

  /* ---- ① 右键卡片：出菜单 ---- */
  let ev = fire(cards()[1], 'contextmenu', { clientX: 300, clientY: 200 });
  check('右键卡片的默认菜单被拦掉', ev.defaultPrevented === true);
  check('右键卡片弹出菜单', !!menuEl());
  check('菜单第一行是站名（认得出点的是哪个）', labels()[0] === 'GitHub',
    JSON.stringify(labels()));
  check('菜单动作是 编辑 / 删除', labels().slice(1).join('/') === '编辑/删除',
    JSON.stringify(labels()));
  const delRow = rows().find((r) => r.textContent === '删除');
  check('删除行标红', !!delRow && cls(delRow).includes('danger'));
  check('第一项默认高亮（键盘直接 Enter 就能用）',
    !!rows()[1] && cls(rows()[1]).includes('hot'));

  /* ---- ② 点「编辑」：关菜单、开编辑器、填的是点到那个站点 ---- */
  check('点编辑', clickRow('编辑'));
  check('点完菜单关掉', !menuEl());
  check('点编辑打开编辑器', ids['app-pop'].hidden === false);
  check('编辑器里是 GitHub 的地址', ids['app-name'].value === 'GitHub'
    && ids['app-url'].value === 'https://github.com/',
    `${ids['app-name'].value} ${ids['app-url'].value}`);
  ids['app-pop'].hidden = true;

  /* ---- ③ 空白处右键：全局入口 ---- */
  ev = fire(grid, 'contextmenu', { clientX: 10, clientY: 10 });
  check('空白处右键也拦原生菜单', ev.defaultPrevented === true);
  check('空白处菜单是 添加站点 / 壁纸设置 / 收藏夹',
    labels().join('/') === '添加站点/壁纸设置/收藏夹', JSON.stringify(labels()));

  /* ---- ④ Esc 关 ---- */
  doc.dispatch('keydown', { key: 'Escape' });
  check('Esc 关菜单', !menuEl(), labels().join('/'));

  /* ---- ⑤ 点菜单外面关 ---- */
  fire(grid, 'contextmenu', { clientX: 10, clientY: 10 });
  check('重新打开菜单', !!menuEl());
  doc.dispatch('mousedown', { target: cards()[0] });
  check('点厨单外面关掉', !menuEl());

  /* ---- ⑥ 输入框上右键：不拦（要粘贴） ---- */
  const evInput = fire(ids['q'], 'contextmenu', { clientX: 10, clientY: 10 });
  check('搜索框上的右键留给原生菜单', evInput.defaultPrevented === false);
  check('搜索框上右键不出菜单', !menuEl());

  /* ---- ⑦ 编辑器里右键：也不拦 ---- */
  const evPop = fire(ids['app-pop'], 'contextmenu', { clientX: 10, clientY: 10 });
  check('编辑弹层里的右键留给原生菜单', evPop.defaultPrevented === false);
  check('编辑弹层里右键不出菜单', !menuEl());

  /* ---- ⑧ 键盘：↓ 换高亮、Enter 执行 ---- */
  fire(cards()[0], 'contextmenu', { clientX: 20, clientY: 20 });
  doc.dispatch('keydown', { key: 'ArrowDown' });
  check('↓ 把高亮移到「删除」',
    !!rows()[2] && cls(rows()[2]).includes('hot'), rows().map((r) => r.className).join('|'));
  calls.length = 0;
  doc.dispatch('keydown', { key: 'Enter' });
  check('Enter 第一次只改文案、菜单不关', !!menuEl()
    && rows()[2].textContent === '再点一次删除', rows().map((r) => r.textContent).join('/'));
  doc.dispatch('keydown', { key: 'Enter' });
  await flush();
  check('Enter 第二次才执行「删除」：菜单关掉', !menuEl());
  check('删除只发一笔 startpage_set', calls.length === 1
    && calls[0][0] === 'startpage_set', JSON.stringify(calls.map((c) => c[0])));
  const saved = (calls[0] && calls[0][1].patch.apps) || [];
  /* ⑧ 右键的是 cards()[0]＝哔哩哔哩（APPS 的第一条），删掉它、GitHub 留下 */
  check('删掉的是右键那一张（GitHub 留下、哔哩哔哩没了）',
    saved.length === 1 && saved[0].id === 'a2', JSON.stringify(saved.map((a) => a.id)));
  check('删完重画：只剩一张卡', cards().length === 1, `got ${cards().length}`);

  /* ---- ⑨ 贴右下角：翻到鼠标左侧 / 上方 ---- */
  win.innerWidth = 1000;
  win.innerHeight = 300;
  fire(cards()[0], 'contextmenu', { clientX: 900, clientY: 280 });
  const m = menuEl();
  check('右侧放不下时翻到鼠标左边', !!m && m.style.left === '742px', m && m.style.left);
  check('下方放不下时翻到鼠标上方', !!m && m.style.top === '184px', m && m.style.top);
  doc.dispatch('keydown', { key: 'Escape' });

  /* ---- ⑨b 视口比菜单还矮：place 仍把坐标夹在视口内（真机 90px 窗口踩过） ---- */
  {
    // CSS 的 max-height:calc(100vh - 12px) 先把菜单从 105 压到 78；place 拿到的
    // 是 getBoundingClientRect 的真实高度，不是设计高度。
    const h = Math.min(105, 90 - 12);
    const p = win.DGStart.menu.place(300, 80, 158, h, 320, 90);
    check('极矮窗口菜单不越出底边', p.top >= 6 && p.top + h <= 90, JSON.stringify(p));
    check('极矮窗口菜单不越出右边', p.left >= 6 && p.left + 158 <= 320, JSON.stringify(p));
  }

  /* ---- ⑩ 菜单开着时键盘导航让位（方向键改高亮，不挪图标盘光标） ---- */
  fire(cards()[0], 'contextmenu', { clientX: 20, clientY: 20 });
  doc.dispatch('keydown', { key: 'ArrowRight' });
  check('菜单开着时方向键不落到图标盘（卡片不出现 nav-on）',
    cards().every((c) => !cls(c).includes('nav-on')),
    cards().map((c) => c.className).join('|'));
  doc.dispatch('keydown', { key: 'Escape' });

  /* ---- ⑤ 收藏条目右键：文件夹 / 网址各一套，动作走自带 run ---- */
  ev = fire(bmFolderRow, 'contextmenu', { clientX: 60, clientY: 80 });
  check('右键文件夹拦默认菜单', ev.defaultPrevented === true);
  check('文件夹菜单工厂拿到 f1:folder',
    bmCalls[bmCalls.length - 1] === 'factory:f1:folder', bmCalls.join(','));
  check('文件夹菜单是 重命名 / 移动 / 删除文件夹',
    labels().filter(Boolean).join('/') === '工作/重命名…/移动…/删除文件夹',
    JSON.stringify(labels()));
  const rename = rows().find((r) => r.textContent === '重命名…');
  fire(rename, 'click');
  check('菜单项自带 run 被执行（不再绕 opt.run）', bmCalls.includes('rename'));

  ev = fire(bmItemRow, 'contextmenu', { clientX: 60, clientY: 80 });
  check('网址菜单工厂拿到 url:item',
    bmCalls[bmCalls.length - 1] === 'factory:https://example.com/:item', bmCalls.join(','));
  check('网址菜单含 编辑 / 移动 / 删除',
    labels().some((l) => l === '编辑 / 命名…') && labels().some((l) => l === '移动…')
    && labels().some((l) => l === '删除收藏'), JSON.stringify(labels()));
  const mv = rows().find((r) => r.textContent === '移动…');
  fire(mv, 'click');
  check('网址的移动菜单项执行自己的 run', bmCalls.includes('move'));

  ev = fire(ids['bm-panel'], 'contextmenu', { clientX: 10, clientY: 10 });
  check('收藏面板空白留原生菜单（仍可复制粘贴）', ev.defaultPrevented !== true);

  /* ---- ⑥ 删除两段式：第一次点只换文案，第二次才真删；点别项/关菜单作废 ---- */
  const rmCount = () => bmCalls.filter((x) => x === 'rm-folder').length;
  fire(bmFolderRow, 'contextmenu', { clientX: 60, clientY: 80 });
  const rmRow = () => rows().find((r) => r.textContent === '删除文件夹'
    || r.textContent === '再点一次删除');
  const rm0 = rmCount();
  fire(rmRow(), 'click');
  check('危险项第一次点：菜单不关、文案变「再点一次删除」',
    !!menuEl() && rows().some((r) => r.textContent === '再点一次删除'),
    rows().map((r) => r.textContent).join('/'));
  check('第一次点没有触发删除 run', rmCount() === rm0, bmCalls.join(','));
  fire(rmRow(), 'click');
  check('危险项第二次点：执行删除 run、菜单关闭',
    !menuEl() && rmCount() === rm0 + 1, bmCalls.join(','));

  //  armed 作废：第一次点后点别的项，不该留下待删状态
  fire(bmFolderRow, 'contextmenu', { clientX: 60, clientY: 80 });
  fire(rmRow(), 'click');
  fire(rows().find((r) => r.textContent === '重命名…'), 'click');
  const rmAfterOther = rmCount();
  fire(bmFolderRow, 'contextmenu', { clientX: 60, clientY: 80 });
  check('点别的项后重开菜单，文案复原（armed 已清）',
    rows().some((r) => r.textContent === '删除文件夹')
    && !rows().some((r) => r.textContent === '再点一次删除'),
    rows().map((r) => r.textContent).join('/'));
  check('作废期间没有多触发删除', rmCount() === rmAfterOther, bmCalls.join(','));
  doc.dispatch('keydown', { key: 'Escape' });

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
