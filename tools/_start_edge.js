// 起始页「边界」冒烟：这一轮（拖拽 / 键盘 / 收藏面板）实测后补的边角。
//
// 每条用例起一个独立世界（假 DOM + 可控定时器 + 可编程的 startpage_* 返回值），
// 因为模块是 IIFE 单例，共享状态会让用例互相污染。
//
// 覆盖：
//   A. 拖完之后补发的 click 没来（指针在网格外松手），下一次正常点击不许被吞；
//   B. 收藏面板开着时按方向键，背后图标盘不许跟着高亮；
//   C. 焦点在搜索框里按 ↓，光标要进入图标盘第一格（否则键盘导航等于不存在）；
//   D. 收藏文件夹导航 + 跨文件夹搜索（进文件夹、搜索、清空回到该层）；
//   E. Esc 关收藏面板，body 的 bm-open 摘干净；
//   F. 图标编辑器开着时方向键不抢。
//   （收藏面板 2026-11 起是只读快速取用：原先的新增 / 删除 / 表单边角随写路径
//     一起搬去管理页了，那边的边界由 tools/_bm_ui.js + 后端测试钉。）
// 用法：node tools/_start_edge.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');

const CELL = 88;
const SIZE = 76;

function makeEl(tag, grid) {
  const matches = (el, sel) => {
    const m = /^([a-zA-Z]*)((?:[.#][\w-]+)*)$/.exec(sel);
    if (!m) return false;
    if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
    const own = el.className.split(/\s+/);
    return (m[2].match(/[.#][\w-]+/g) || []).every((p) => (p[0] === '.'
      ? own.includes(p.slice(1))
      : el.id === p.slice(1)));
  };

  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    id: '', className: '', _text: '', value: '', title: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    disabled: false, hidden: false, type: '', href: '', target: '', rel: '', draggable: true,
    listeners: {}, captureListeners: {},
    get classList() {
      const self = node;
      const set = () => new Set(self.className.split(/\s+/).filter(Boolean));
      return {
        add(...n) { const s = set(); n.forEach((x) => s.add(x)); self.className = [...s].join(' '); },
        remove(...n) { const s = set(); n.forEach((x) => s.delete(x)); self.className = [...s].join(' '); },
        contains(n) { return set().has(n); },
      };
    },
    appendChild(c) {
      if (c.parentNode) c.parentNode.removeChild(c);
      c.parentNode = node;
      node.children.push(c);
      return c;
    },
    insertBefore(c, ref) {
      if (!ref) return node.appendChild(c);
      if (c.parentNode) c.parentNode.removeChild(c);
      const at = node.children.indexOf(ref);
      c.parentNode = node;
      node.children.splice(at < 0 ? node.children.length : at, 0, c);
      return c;
    },
    removeChild(c) {
      const at = node.children.indexOf(c);
      if (at >= 0) node.children.splice(at, 1);
      c.parentNode = null;
      return c;
    },
    remove() { if (node.parentNode) node.parentNode.removeChild(node); },
    setAttribute(k, v) { node.attrs[k] = String(v); },
    getAttribute(k) { return node.attrs[k] === undefined ? null : node.attrs[k]; },
    removeAttribute(k) { delete node.attrs[k]; },
    addEventListener(type, fn, capture) {
      const box = capture ? node.captureListeners : node.listeners;
      (box[type] = box[type] || []).push(fn);
    },
    removeEventListener(type, fn) {
      [node.listeners, node.captureListeners].forEach((box) => {
        const list = box[type] || [];
        const at = list.indexOf(fn);
        if (at >= 0) list.splice(at, 1);
      });
    },
    contains(other) { let cur = other; while (cur) { if (cur === node) return true; cur = cur.parentNode; } return false; },
    closest(sel) {
      let cur = node;
      while (cur) {
        if (matches(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelector(sel) {
      const walk = (n) => {
        for (const c of n.children) {
          if (matches(c, sel)) return c;
          const hit = walk(c);
          if (hit) return hit;
        }
        return null;
      };
      return walk(node);
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.children) {
          if (matches(c, sel)) out.push(c);
          walk(c);
        }
      };
      walk(node);
      return out;
    },
    matches(sel) { return matches(node, sel); },
    /* 自由摆位：格子按 dataset.slot 折算（与 apps.js 的 placeAt 同一口径）；
       没有 slot 的元素（网格本身）回原点。`__cols` 控制每行几个。 */
    getBoundingClientRect() {
      const s = node.dataset && node.dataset.slot !== undefined
        ? Number(node.dataset.slot) : 0;
      const cols = (grid && grid.__cols) || 1;
      const col = s % cols;
      const row = Math.floor(s / cols);
      const left = col * CELL;
      const top = row * CELL;
      return { left, top, width: SIZE, height: SIZE, right: left + SIZE, bottom: top + SIZE };
    },
    focus() { if (node.__world) node.__world.activeElement = node; },
    // 拖拽投影用：克隆卡片挂到 body 上
    cloneNode(deep) {
      const c = makeEl(node.tagName, grid);
      c.className = node.className;
      c.textContent = node.textContent;
      c.title = node.title; c.type = node.type;
      c.href = node.href; c.target = node.target; c.rel = node.rel;
      c.draggable = node.draggable;
      Object.assign(c.dataset, node.dataset);
      Object.assign(c.attrs, node.attrs);
      if (deep) node.children.forEach((ch) => c.appendChild(ch.cloneNode(true)));
      return c;
    },
    scrollIntoView() {},
  };
  Object.defineProperty(node, 'textContent', {
    get() { return node._text; },
    set(v) { node._text = String(v); node.children.forEach((c) => { c.parentNode = null; }); node.children.length = 0; },
  });
  let html = '';
  Object.defineProperty(node, 'innerHTML', {
    get() { return html; },
    set(v) {
      html = String(v);
      node.children.forEach((c) => { c.parentNode = null; });
      node.children.length = 0;
    },
  });
  return node;
}

/* 可控定时器：400ms 的「吞点击」兜底、1.8 秒的删除确认都靠它推进。 */
function clockOf() {
  const queue = [];
  return {
    set(fn) { queue.push({ fn, dead: false }); return queue.length; },
    clear(id) { const t = queue[id - 1]; if (t) t.dead = true; },
    run() {
      queue.forEach((t) => { if (!t.dead) { t.dead = true; t.fn(); } });
    },
    size: () => queue.filter((t) => !t.dead).length,
  };
}

// 顺序照 web/start.html 抄。bookmarks.js 起手取 bmfolder / bmmenu / bmform / bmrows /
// bmmove，缺一个就静默 `return`（探针没有 window.console，告警看不到）——
// 表现为「收藏面板一行都画不出来」，很容易误判成渲染坏了。
const SRC = ['js/start/core.js', 'js/start/dragorder.js', 'js/start/apps-drag.js',
  'js/start/appcard.js', 'js/start/menu.js', 'js/start/bmmenu.js', 'js/start/keynav.js',
  'js/start/apps.js', 'js/start/bmfolder.js', 'js/start/bmform.js', 'js/start/bmmove.js',
  'js/start/bmrows.js', 'js/start/bmhover.js', 'js/start/bookmarks.js']
  .map((p) => fs.readFileSync(path.join(ROOT, 'web', p), 'utf8'));

/* 造一个独立世界。opts.data 是 startpage_get 的返回；opts.holdGet 时读请求挂起，
   由 world.releaseGet() 放行（模拟「打开面板还在重读」）。 */
function makeWorld(opts) {
  const opt = opts || {};
  const clock = clockOf();
  const ids = {};
  const calls = [];
  let held = null;

  const gridEl = makeEl('section');
  const listEl = makeEl('div');
  gridEl.__cols = opt.cols || 3;

  ['apps', 'app-pop', 'app-name', 'app-url', 'app-save', 'app-cancel', 'app-remove', 'app-hint',
    'app-preview', 'app-mode', 'app-text', 'app-bg', 'app-icon',
    'app-text-row', 'app-icon-row',
    'bm-btn', 'bm-scrim', 'bm-panel', 'bm-search', 'bm-list', 'bm-crumbs',
    'bm-note', 'bm-add', 'bm-folder', 'bm-close',
    'cfg-toast'].forEach((id) => {
    const node = id === 'apps' ? gridEl : (id === 'bm-list' ? listEl : makeEl('div'));
    node.id = id;
    ids[id] = node;
  });
  ids['q'] = makeEl('input');
  ids['q'].id = 'q';

  ids['apps'].hidden = true;
  ids['app-pop'].hidden = true;
  ids['bm-panel'].hidden = true;
  ids['bm-scrim'].hidden = true;

  const docListeners = {};
  const doc = {
    readyState: 'complete',
    activeElement: null,
    body: makeEl('body'),
    documentElement: makeEl('html'),
    createElement: (t) => {
      const node = makeEl(t, t === 'a' ? gridEl : null);
      node.__world = doc;
      return node;
    },
    getElementById: (id) => ids[id] || null,
    getComputedStyle: () => ({
      gridTemplateColumns: Array(gridEl.__cols).fill('88px').join(' '),
    }),
    addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
      const list = docListeners[type] || [];
      const at = list.indexOf(fn);
      if (at >= 0) list.splice(at, 1);
    },
    dispatch(type, ev) {
      const event = Object.assign({
        target: doc.body, defaultPrevented: false,
        preventDefault() { event.defaultPrevented = true; },
        stopPropagation() {},
      }, ev || {});
      (docListeners[type] || []).forEach((fn) => fn(event));
      return event;
    },
  };
  doc.__world = doc;
  Object.keys(ids).forEach((k) => { ids[k].__world = doc; });

  function fire(target, type, ev) {
    const event = Object.assign({
      target, button: 0, defaultPrevented: false, stopped: false,
      preventDefault() { event.defaultPrevented = true; },
      stopPropagation() { event.stopped = true; },
    }, ev || {});
    const chain = [];
    for (let cur = target; cur; cur = cur.parentNode) chain.push(cur);
    chain.reverse().forEach((n) => (n.captureListeners[type] || []).forEach((fn) => fn(event)));
    for (const n of chain) {
      if (event.stopped) break;
      (n.listeners[type] || []).forEach((fn) => fn(event));
    }
    return event;
  }

  function fakeFetch(url, option) {
    const name = String(url).replace('/api/', '');
    const body = JSON.parse((option && option.body) || '{}');
    calls.push([name, body]);
    if (name === 'startpage_get') {
      // 逐条拷贝：withSlots 会把 slot 写进元素对象，各用例的数据不许串味
      const apps = (opt.data.apps || []).map((a) => Object.assign({}, a));
      const payload = { ok: true, data: { apps, bookmarks: (opt.data.bookmarks || []).slice(), wallpaper: {} } };
      if (opt.holdGet) {
        return new Promise((res) => { held = () => res({ json: () => Promise.resolve(payload) }); });
      }
      return Promise.resolve({ json: () => Promise.resolve(payload) });
    }
    if (name === 'startpage_set') {
      const patch = body.patch || {};
      if (patch.apps) opt.data.apps = patch.apps.map((a) => Object.assign({}, a));
      if (patch.bookmarks) opt.data.bookmarks = patch.bookmarks.slice();
      return Promise.resolve({
        json: () => Promise.resolve({ ok: true, data: {
          apps: (opt.data.apps || []).map((a) => Object.assign({}, a)),
          bookmarks: (opt.data.bookmarks || []).slice() } }),
      });
    }
    return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: {} }) });
  }

  class FakeImage { constructor() { this.src = ''; this.alt = ''; this.onload = null; } }

  const win = {
    DGStart: {},
    document: doc,
    fetch: fakeFetch,
    Image: FakeImage,
    URL: URL,
    location: { href: 'http://127.0.0.1:8765/start.html' },
    addEventListener() {},
    setTimeout: (fn) => clock.set(fn),
    clearTimeout: (id) => clock.clear(id),
  };
  win.window = win;

  SRC.forEach((code) => {
    new Function('window', 'document', 'location', 'fetch', 'Image', 'URL', 'console',
      'setTimeout', 'clearTimeout', code)(
      win, doc, win.location, win.fetch, FakeImage, URL, console, win.setTimeout, win.clearTimeout);
  });

  return {
    ids, doc, win, clock, calls, fire, grid: gridEl, list: listEl,
    releaseGet() { if (held) { const fn = held; held = null; fn(); } },
    saves: () => calls.filter((c) => c[0] === 'startpage_set'),
    cardNodes: () => gridEl.children.filter((c) => c.className.split(/\s+/).includes('app')),
    bmRowEls: () => listEl.children.filter((c) => c.className.split(/\s+/).includes('bm-row')),
    bmNodes: () => listEl.children.filter((c) => c.className.split(/\s+/).includes('bm-row'))
      .map((r) => r.children.find((c) => c.className.split(/\s+/).includes('bm-item')))
      .filter(Boolean),
    bmFolders: () => listEl.children.filter((c) => c.className.split(/\s+/).includes('bm-folder')),
  };
}

const flush = () => new Promise((r) => setImmediate(r));

let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`  ok  ${name}`); return; }
  fail += 1;
  console.log(`  FAIL ${name}${detail === undefined ? '' : `  -> ${detail}`}`);
}

const APPS = [
  { id: 'a1', name: 'A', url: 'https://a.example.com/' },
  { id: 'a2', name: 'B', url: 'https://b.example.com/' },
  { id: 'a3', name: 'C', url: 'https://c.example.com/' },
];

(async () => {
  /* ---------------- A. 拖完「补发的 click 没来」不许把下一次点击吞掉 ---------------- */
  {
    const w = makeWorld({ data: { apps: APPS.slice(), bookmarks: [] } });
    await flush(); await flush();

    const first = w.cardNodes()[0];
    w.fire(first, 'pointerdown', { clientX: 10, clientY: 10 });
    w.doc.dispatch('pointermove', { clientX: 240, clientY: 10 });
    w.doc.dispatch('pointerup', { clientX: 240, clientY: 10 });
    check('拖动真的发生了（发了写回）', w.saves().length === 1, String(w.saves().length));

    /* 指针在网格外松手时，浏览器不会补那次 click —— 这里就不派发 */
    w.clock.run();

    const other = w.cardNodes()[0];
    const ev = w.fire(other, 'click');
    check('A. 补发 click 没来之后，下一次点击不被吞', ev.defaultPrevented === false,
      `defaultPrevented=${ev.defaultPrevented}`);
  }

  /* ---------------- B. 收藏面板开着时，图标盘不许抢方向键 ---------------- */
  {
    const w = makeWorld({ data: { apps: APPS.slice(), bookmarks: [{ id: 'b1', name: 'X', url: 'https://x.example.com/' }] } });
    await flush(); await flush();

    w.fire(w.ids['bm-btn'], 'click');
    await flush(); await flush();
    check('B. 面板开着', w.ids['bm-panel'].hidden === false);

    /* 焦点先落到收藏条目上（真实路径：鼠标点一下列表），再按 ↓ */
    const item = w.bmNodes()[0];
    item.focus();
    w.doc.dispatch('keydown', { key: 'ArrowDown', target: item });

    const lit = w.cardNodes().filter((c) => c.classList.contains('nav-on'));
    check('B. 面板开着时图标盘不出光标', lit.length === 0,
      lit.map((c) => c.dataset.id).join(','));
  }

  /* ---------------- C. 搜索框里按 ↓ 进入图标盘第一格 ---------------- */
  {
    const w = makeWorld({ data: { apps: APPS.slice(), bookmarks: [] } });
    await flush(); await flush();

    const q = w.ids['q'];
    q.focus();
    w.doc.dispatch('keydown', { key: 'ArrowDown', target: q });

    const lit = w.cardNodes().filter((c) => c.classList.contains('nav-on'));
    check('C. 搜索框按 ↓ 落到第一格', lit.length === 1 && lit[0].dataset.id === 'a1',
      lit.map((c) => c.dataset.id).join(','));

    /* 输入框里按 ← 仍然只改字，不许抢 */
    w.doc.dispatch('keydown', { key: 'ArrowLeft', target: q });
    check('C. 搜索框里按 ← 不抢事件', w.cardNodes().filter((c) => c.classList.contains('nav-on')).length === 1);
  }



  /* ---------------- D. 收藏文件夹导航 + 跨文件夹搜索 ---------------- */
  {
    const w = makeWorld({ data: { apps: [], bookmarks: [
      { id: 'f1', type: 'folder', name: '工作', children: [
        { id: 'b1', type: 'icon', name: '甲一', url: 'https://a.example.com/' },
        { id: 'b2', type: 'icon', name: '甲二', url: 'https://b.example.com/' },
      ] },
      { id: 'b3', type: 'icon', name: '乙', url: 'https://c.example.com/' },
    ] } });
    await flush(); await flush();
    w.fire(w.ids['bm-btn'], 'click');
    await flush(); await flush();

    check('D. 根层先画文件夹', w.bmFolders().length === 1 && w.bmNodes().length === 1,
      `folders=${w.bmFolders().length} items=${w.bmNodes().length}`);

    w.fire(w.bmFolders()[0], 'click');
    check('D. 进「工作」后 2 条', w.bmNodes().length === 2, String(w.bmNodes().length));

    /* 实测抓到的回归：编辑浏览态条目时，树节点没有 folderId，落点曾被默认成根层，
       一保存就把条目搬了家。落点必须回落到当前文件夹，网址只读（改了也不生效）。
       入口已从旧的行尾 ⋯ 改成右键菜单（菜单链路由 _start_menu.js 覆盖）；这里
       按 bookmarks.js::openItemForm 的真实 ctx 直接开表单，验的正是这段字段口径。 */
    w.win.DGStart.bmform.open({
      mode: 'edit',
      item: { id: 'b1', name: '甲一', url: 'https://a.example.com/' },  // 浏览态：无 folderId
      folderId: 'f1',                                                    // 当前在「工作」层
      tree: [{ id: 'f1', type: 'folder', name: '工作', children: [] }],
    });
    const formBox = w.ids['bm-panel'].children.find((c) => c.classList.contains('bm-form'));
    check('D. 编辑表单打开', !!formBox && formBox.hidden === false);
    const select = formBox.querySelector('select');
    check('D. 编辑条目的落点默认当前文件夹', !!select && select.value === 'f1',
      select && `value=${select.value}`);
    const inputs = formBox.querySelectorAll('input');
    check('D. 编辑时网址只读', !!inputs[1] && inputs[1].readOnly === true,
      inputs[1] && `readOnly=${inputs[1].readOnly}`);
    w.fire(formBox.querySelector('.bm-ghost'), 'click');
    check('D. 取消后表单关掉', formBox.hidden === true);

    /* 键盘：根层的文件夹行也要能被 ↓ 选中、Enter 进入；Delete 不许进待删态。 */
    w.fire(w.ids['bm-crumbs'].children.find((c) => c.textContent === '全部收藏'), 'click');
    w.ids['bm-search'].focus();
    w.doc.dispatch('keydown', { key: 'ArrowDown', target: w.ids['bm-search'] });
    const focused = w.doc.activeElement;
    check('D. ↓ 先落到文件夹行', focused.classList.contains('bm-folder')
      && focused.classList.contains('nav-on'), focused.className);
    w.doc.dispatch('keydown', { key: 'Delete', target: focused });
    check('D. 文件夹行 Delete 不进待删态', !focused.classList.contains('nav-ask'),
      focused.className);
    w.doc.dispatch('keydown', { key: 'Enter', target: focused });
    check('D. Enter 进入文件夹', w.bmNodes().length === 2, String(w.bmNodes().length));

    w.ids['bm-search'].value = '甲一';
    w.fire(w.ids['bm-search'], 'input');
    check('D. 跨文件夹搜索剩 1 条', w.bmNodes().length === 1, String(w.bmNodes().length));

    w.ids['bm-search'].value = '';
    w.fire(w.ids['bm-search'], 'input');
    check('D. 清空搜索回到该层 2 条', w.bmNodes().length === 2, String(w.bmNodes().length));
    const current = w.ids['bm-crumbs'].children
      .filter((c) => c.classList.contains('bm-crumb-on'))[0];
    check('D. 面包屑仍在「工作」', !!current && current.textContent === '工作',
      String(current && current.textContent));
  }


  /* ---------------- E. 图标编辑器开着时方向键不抢 ---------------- */
  {
    const w = makeWorld({ data: { apps: APPS.slice(), bookmarks: [] } });
    await flush(); await flush();

    w.ids['app-pop'].hidden = false;
    w.fire(w.cardNodes()[0], 'contextmenu');
    check('E. 右键开编辑器', w.ids['app-pop'].hidden === false);

    w.doc.dispatch('keydown', { key: 'ArrowDown', target: w.cardNodes()[0] });
    check('E. 编辑器开着时图标盘不出光标',
      w.cardNodes().filter((c) => c.classList.contains('nav-on')).length === 0,
      w.cardNodes().map((c) => c.className).join(' | '));
  }

  /* ---------------- F. Esc 关面板 ---------------- */
  {
    const w = makeWorld({ data: { apps: [], bookmarks: [
      { id: 'b1', name: '甲', url: 'https://a.example.com/', group: '' },
    ] } });
    await flush(); await flush();
    w.fire(w.ids['bm-btn'], 'click');
    await flush(); await flush();
    check('F. 面板开着', w.ids['bm-panel'].hidden === false);

    w.doc.dispatch('keydown', { key: 'Escape', target: w.ids['bm-search'] });
    check('F. Esc 关面板', w.ids['bm-panel'].hidden === true);
    check('F. Esc 后 body 的 bm-open 也摘掉',
      !w.doc.body.classList.contains('bm-open'), w.doc.body.className);
  }




  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
