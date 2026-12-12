// 起始页图标盘「自由摆位」的冒烟：不起浏览器，给一套假 DOM 载入
// js/start/core.js + dragorder.js + apps.js，验这些口径——
//   1. 渲染按 slot 显式定位：卡片 + 空槽（.app-hole）铺满网格；新增站点走右键菜单；
//   2. 自由拖拽：原卡留格半透明占位，投影（克隆卡）挂 body 跟指针飞，
//      命中格子与那格元素互换；格子显式 slot 定位，不依赖 SortableJS；
//   3. 松手只发一笔 startpage_set：数组顺序不变，slot 写成摆位结果；
//   4. 真拖过之后补发的那次 click 被吞掉（不许顺手开网页）；
//   5. 阈值内的按下-松手仍是普通点击（不重排、不发保存、click 不被吞）；
//   6. 删除角标上按下不开始拖；
//   7. 写回失败恢复每张卡的 slot 快照（画面与数据都不许停在半路）；
//   8. cellAt 纯函数：网格内命中唯一格，拖出网格贴最近的边格。
// 用法：node tools/_start_drag.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');

/* ---------------- 假 DOM：格子矩形按 dataset.slot 折算 ----------------
   真页面的格子位置由 CSS Grid 决定；假 DOM 里没有布局引擎，就用
   dataset.slot + __cols 直接算行列（与 apps.js 的 placeAt 同一口径）。 */
const CELL = 88;        // 列宽 76 + 间距 12
const SIZE = 76;

function makeEl(tag, grid) {
  // 够用的选择器：`tag`、`.cls`、`tag.cls`（apps.js 给的是 `a.app`）
  const matches = (el, sel) => {
    const m = /^([a-zA-Z]*)((?:\.[\w-]+)*)$/.exec(sel);
    if (!m) return false;
    if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
    const own = el.className.split(/\s+/);
    return m[2].split('.').filter(Boolean).every((c) => own.includes(c));
  };

  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', textContent: '', value: '', title: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    disabled: false, hidden: false, type: '', href: '', target: '', rel: '', draggable: true,
    listeners: {}, captureListeners: {},
    get firstChild() { return node.children[0] || null; },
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
    /* 格子矩形按 dataset.slot 折算；没有 slot 的（网格本身）回原点 */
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
    focus() { doc.activeElement = node; },
    // 拖拽投影用：克隆卡片挂到 body 上
    cloneNode(deep) {
      const c = makeEl(node.tagName, grid);
      c.className = node.className;
      c.textContent = node.textContent;
      c.title = node.title;
      c.type = node.type;
      c.href = node.href; c.target = node.target; c.rel = node.rel;
      c.draggable = node.draggable;
      Object.assign(c.dataset, node.dataset);
      Object.assign(c.attrs, node.attrs);
      if (deep) node.children.forEach((ch) => c.appendChild(ch.cloneNode(true)));
      return c;
    },
  };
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

let doc;
const ids = {};
function reg(id, tag) {
  const n = makeEl(tag);
  ids[id] = n;
  return n;
}

const grid = reg('apps', 'section');
grid.innerHTML = '';
grid.__cols = 12;
// 每列 88px 重复 12 次，与 apps.js / 后端 app_grid.COLS 同一口径
doc; // eslint 风格占位无副作用；真正赋值在下面
reg('app-pop', 'div'); reg('app-name', 'input'); reg('app-url', 'input');
reg('app-save', 'button'); reg('app-cancel', 'button');
reg('app-remove', 'button'); reg('app-hint', 'span');
// 图标三模式那一批（apps.js 的 bind 会直接摸它们，缺一个就当场 TypeError）
reg('app-preview', 'div'); reg('app-mode', 'div');
reg('app-text', 'input'); reg('app-bg', 'input'); reg('app-icon', 'input');
reg('app-text-row', 'label'); reg('app-icon-row', 'label');
reg('cfg-toast', 'div');   // apps.js 写回失败时给顶栏一条可见提示
ids['app-pop'].hidden = true;

const docListeners = {};
doc = {
  readyState: 'complete', activeElement: null,
  body: makeEl('body'), documentElement: makeEl('html'),
  createElement: (t) => makeEl(t, grid),
  getElementById: (id) => ids[id] || null,
  getComputedStyle: () => ({ gridTemplateColumns: Array(12).fill('88px').join(' ') }),
  addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
  removeEventListener(type, fn) {
    const list = docListeners[type] || [];
    const at = list.indexOf(fn);
    if (at >= 0) list.splice(at, 1);
  },
  dispatch(type, ev) {
    const event = Object.assign({
      target: doc, defaultPrevented: false,
      preventDefault() { event.defaultPrevented = true; },
      stopPropagation() {},
    }, ev || {});
    (docListeners[type] || []).forEach((fn) => fn(event));
    return event;
  },
};

/* 元素上派发：先捕获（根→目标）再冒泡（目标→根），跟真 DOM 一个方向 */
function fire(target, type, ev) {
  const event = Object.assign({
    target, button: 0,
    defaultPrevented: false, stopped: false,
    preventDefault() { event.defaultPrevented = true; },
    stopPropagation() { event.stopped = true; },
  }, ev || {});
  const path = [];
  for (let cur = target; cur; cur = cur.parentNode) path.push(cur);
  path.reverse().forEach((n) => (n.captureListeners[type] || []).forEach((fn) => fn(event)));
  for (const n of path) {
    if (event.stopped) break;
    (n.listeners[type] || []).forEach((fn) => fn(event));
  }
  return event;
}

/* ---------------- 假 fetch ---------------- */
const APPS = [
  { id: 'a1', name: '哔哩哔哩', url: 'https://www.bilibili.com/' },
  { id: 'a2', name: 'GitHub', url: 'https://github.com/' },
  { id: 'a3', name: 'MDN', url: 'https://developer.mozilla.org/' },
];
let failSave = false;
const calls = [];
function fakeFetch(url, opts) {
  const name = String(url).replace('/api/', '');
  const body = JSON.parse((opts && opts.body) || '{}');
  calls.push([name, body]);
  if (name === 'startpage_get') {
    return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: { apps: APPS, bookmarks: [] } }) });
  }
  if (failSave) {
    return Promise.resolve({ json: () => Promise.resolve({ ok: false, error: { message: '磁盘写入失败' } }) });
  }
  return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: { apps: body.patch.apps } }) });
}

class FakeImage {
  constructor() { this.src = ''; this.alt = ''; this.onload = null; }
}

const timers = [];
const win = {
  DGStart: {},
  document: doc,
  fetch: fakeFetch,
  Image: FakeImage,
  URL: URL,
  location: { href: 'http://127.0.0.1:8765/start.html' },
  addEventListener() {},
  // 定时器只排队、不推进：「吞点击兜底」要在 400ms 内保持生效，
  // 之前写成立即执行会把 swallow 当场清掉，测出「拖完的 click 没被吞」的假失败。
  setTimeout: (fn) => { timers.push(fn); return timers.length; },
  clearTimeout() {},
};
win.window = win;

function load(src) {
  const code = fs.readFileSync(path.join(ROOT, 'web', src), 'utf8');
  new Function('window', 'document', 'location', 'fetch', 'Image', 'URL', 'console',
    'getComputedStyle', 'setTimeout', 'clearTimeout', code)(
    win, doc, win.location, win.fetch, FakeImage, URL, console,
    doc.getComputedStyle, win.setTimeout, win.clearTimeout);
}
['js/start/core.js', 'js/start/dragorder.js', 'js/start/apps-drag.js',
  'js/start/appcard.js', 'js/start/apps.js'].forEach(load);

/* ---------------- 断言 ---------------- */
let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`[PASS] ${name}`); }
  else { fail += 1; console.log(`[FAIL] ${name} ${detail || ''}`); }
}
const cls = (n) => (n.className || '').split(/\s+/);
const cards = () => grid.children.filter((c) => cls(c).includes('app'));
const holes = () => grid.children.filter((c) => cls(c).includes('app-hole'));
const slotsOf = (el) => Number(el.dataset.slot);
const cardIds = () => cards().map((c) => c.dataset.id);
const cardById = (id) => cards().find((c) => c.dataset.id === id);
const saves = () => calls.filter((c) => c[0] === 'startpage_set');
const flush = () => new Promise((r) => setImmediate(r));

/* 把某张卡拖到指针 (x, y)：按下 → 越过阈值 → 到落点 → 松手 */
function dragTo(id, x, y) {
  const card = cardById(id);
  const at = slotsOf(card);
  fire(card, 'pointerdown', { clientX: at % 12 * CELL + 2, clientY: Math.floor(at / 12) * CELL + 2 });
  doc.dispatch('pointermove', { clientX: at % 12 * CELL + 40, clientY: Math.floor(at / 12) * CELL + 2 });
  doc.dispatch('pointermove', { clientX: x, clientY: y === undefined ? 10 : y });
  return card;
}

(async function run() {
  await flush();
  await flush();

  check('画出 3 张卡片', cards().length === 3, `cards=${cardIds().join(',')}`);
  check('空槽把网格铺满（2 行 × 12 列 - 3 卡）', holes().length === 21, `holes=${holes().length}`);
  check('卡片按 slot 折算格子（a1 → 0 行 0 列）',
    cardById('a1').style.gridColumn === '1' && cardById('a1').style.gridRow === '1',
    JSON.stringify(cardById('a1').style));
  check('卡片关掉原生链接拖动', cards().every((c) => c.draggable === false));

  /* ---- 正拖：a1（slot0）拖到 col2 = slot2（a3 的格）——占位 + 同列下推 ----
     落格口径是「占这个位置，他让开」：同列该行及以下整体下移一格（不是交换）。 */
  calls.length = 0;
  const card = dragTo('a1', 2 * CELL + 38);
  const ghost = doc.body.children.find((c) => cls(c).includes('app-ghost'));
  check('拖动中原卡当半透明占位（.app-dragging）', cls(card).includes('app-dragging'), card.className);
  check('投影挂 body 跟指针（位置 = 指针 - 按下偏移）',
    !!ghost && ghost.style.left === `${2 * CELL + 38 - 2}px` && ghost.style.top === '8px',
    ghost ? `left=${ghost.style.left} top=${ghost.style.top}` : 'no ghost');
  check('拖动中 body 带 .drag-sorting', cls(doc.body).includes('drag-sorting'), doc.body.className);
  check('落点不画蓝框（无 .hot）', ![...grid.children].some((c) => cls(c).includes('hot')),
    grid.children[2].className);
  check('投影尺寸对齐原卡（角标隐藏交给 CSS）', !!ghost && ghost.style.width === `${SIZE}px`,
    ghost ? ghost.style.width : 'no ghost');

  doc.dispatch('pointerup', { clientX: 2 * CELL + 38, clientY: 10 });
  await flush();

  check('松手投影消失', !doc.body.children.some((c) => cls(c).includes('app-ghost')));
  check('让位完成：a1 到 slot2、a3 下推到同列下一行（slot14）',
    slotsOf(cardById('a1')) === 2 && slotsOf(cardById('a3')) === 14,
    `${slotsOf(cardById('a1'))},${slotsOf(cardById('a2'))},${slotsOf(cardById('a3'))}`);
  check('松手摘掉 .app-dragging', !cls(cardById('a1')).includes('app-dragging'), cardById('a1').className);
  check('松手仍无高亮残留', ![...grid.children].some((c) => cls(c).includes('hot')));

  const wrote = saves();
  check('只发一笔 startpage_set', wrote.length === 1, `got ${wrote.length}`);
  const sent = (wrote[0] && wrote[0][1].patch.apps) || [];
  /* 被拖的那张会被挪到数组末尾——坐标是唯一口径，顺序无所谓，所以按 id 比 */
  check('坐标写成摆位结果（x/y，不再有 slot）',
    JSON.stringify(sent.map((a) => [a.id, a.x, a.y]).sort()) ===
      JSON.stringify([['a1', 2, 0], ['a2', 1, 0], ['a3', 2, 1]]),
    JSON.stringify(sent.map((a) => [a.id, a.x, a.y])));

  // 拖完补发的那次 click：不许开网页
  let ev = fire(cardById('a1'), 'click');
  check('拖完补发的 click 被吞', ev.defaultPrevented === true);
  ev = fire(cardById('a2'), 'click');
  check('再点一次恢复正常点击', ev.defaultPrevented === false);

  /* ---- 拖到空格：直接落，无交换 ---- */
  calls.length = 0;
  dragTo('a1', 4 * CELL + 38);          // slot4 是空槽
  doc.dispatch('pointerup', { clientX: 4 * CELL + 38, clientY: 10 });
  await flush();
  check('拖进空槽：a1 到 slot4', slotsOf(cardById('a1')) === 4, String(slotsOf(cardById('a1'))));
  check('落进空槽只发一笔', saves().length === 1, `got ${saves().length}`);

  /* ---- 阈值内：不是拖动，是点击 ----
     先补上「拖到空格」松手后的那次补发 click（真实序列里它必然出现，
     被吞是设计行为），再验阈值内交互不被误吞。 */
  fire(cardById('a1'), 'click');
  calls.length = 0;
  const small = cardById('a1');
  fire(small, 'pointerdown', { clientX: 10, clientY: 10 });
  doc.dispatch('pointermove', { clientX: 12, clientY: 11 });
  doc.dispatch('pointerup', { clientX: 12, clientY: 11 });
  await flush();
  check('阈值内不重排', slotsOf(small) === 4, String(slotsOf(small)));
  check('阈值内不发保存', saves().length === 0, `got ${saves().length}`);
  ev = fire(small, 'click');
  check('阈值内 click 不算被吞', ev.defaultPrevented === false);

  /* ---- 右键按下：既不开始拖，也不发保存 ----
     卡片上已经没有「× / ⋯」角标了（编辑 / 删除在右键菜单里），但右键按在卡上
     必须原地不动：dragorder 只认左键，这条钉住那个判断。 */
  calls.length = 0;
  fire(cardById('a1'), 'pointerdown', { clientX: 10, clientY: 10, button: 2 });
  doc.dispatch('pointermove', { clientX: 300, clientY: 10 });
  doc.dispatch('pointerup', { clientX: 300, clientY: 10 });
  await flush();
  check('右键按下不拖整盘', slotsOf(cardById('a1')) === 4, String(slotsOf(cardById('a1'))));
  check('右键按下不发保存', calls.length === 0, JSON.stringify(calls.map((c) => c[0])));
  check('右键按下不摘 href（不是拖动）', cardById('a1').getAttribute('href') !== null);

  /* ---- 写回失败：恢复 slot 快照 ---- */
  failSave = true;
  calls.length = 0;
  dragTo('a1', 2 * CELL + 38);          // slot4 → slot2（a3 的格，让位）
  doc.dispatch('pointerup', { clientX: 2 * CELL + 38, clientY: 10 });
  await flush();
  await flush();
  check('写回失败回到拖动前的摆位',
    slotsOf(cardById('a1')) === 4 && slotsOf(cardById('a3')) === 14,
    `${slotsOf(cardById('a1'))},${slotsOf(cardById('a3'))}`);
  check('失败时给出提示', /失败/.test(ids['app-hint'].textContent), ids['app-hint'].textContent);
  check('失败时顶栏有可见提示（右键删除时弹层不开）',
    ids['cfg-toast'].hidden === false && /失败/.test(ids['cfg-toast'].textContent),
    `${ids['cfg-toast'].hidden} ${ids['cfg-toast'].textContent}`);
  failSave = false;

  /* ---- href 摘还与「无高亮」回归 ----
     ① 蓝框已整体撤掉（只留跟手虚像）：沿拖动路径不能再冒出任何 .hot。
     ② href 摘还是「拖完不开网页」的硬保险：拖动开始摘，吞点击窗口过了还——
        没了 href 的链接点了也绝不导航，不依赖 click 真的被拦到。 */
  timers.splice(0).forEach((fn) => fn());     // 上一段的吞点击窗口到点（click 一直没来）
  check('窗口过期 href 自动还原', cardById('a1').getAttribute('href') !== null,
    String(cardById('a1').getAttribute('href')));

  calls.length = 0;
  const hot = () => grid.children.filter((c) => cls(c).includes('hot')).length;
  const c1 = cardById('a1');                  // 此刻在 slot4
  fire(c1, 'pointerdown', { clientX: 4 * CELL + 2, clientY: 2 });
  doc.dispatch('pointermove', { clientX: 4 * CELL + 40, clientY: 2 });
  check('拖动开始 href 被摘掉', c1.getAttribute('href') === null, String(c1.getAttribute('href')));
  doc.dispatch('pointermove', { clientX: 1 * CELL + 40, clientY: 2 });   // 与 a2 交换
  check('换过一格后仍无蓝框', hot() === 0, `got ${hot()}`);
  doc.dispatch('pointermove', { clientX: 2 * CELL + 40, clientY: 2 });   // 再挪去空格
  check('换过两格后仍无蓝框', hot() === 0, `got ${hot()}`);
  doc.dispatch('pointerup', { clientX: 2 * CELL + 40, clientY: 2 });
  await flush();
  check('松手后无高亮残留', hot() === 0, `got ${hot()}`);

  // 吞点击窗口内，document 捕获层也拦（网格外松手时补发 click 不经过 grid）
  const docEv = doc.dispatch('click', {});
  check('document 捕获层也吞补发 click', docEv.defaultPrevented === true);
  check('吞掉补发 click 后 href 立刻还原',
    c1.getAttribute('href') !== null, String(c1.getAttribute('href')));
  ev = fire(cardById('a1'), 'click');
  check('吞过后再点不被误吞', ev.defaultPrevented === false);

  /* ---- cellAt 纯函数 ---- */
  const ca = win.DGStart.dragOrder.cellAt;
  const cellRect = (slot) => {
    const col = slot % 12;
    const row = Math.floor(slot / 12);
    return { slot, rect: { left: col * CELL, top: row * CELL, width: SIZE, height: SIZE,
      right: col * CELL + SIZE, bottom: row * CELL + SIZE } };
  };
  const cells = [0, 1, 2, 12, 13].map(cellRect);
  check('格内命中唯一格', ca(cells, 40, 10) === 0, String(ca(cells, 40, 10)));
  check('越过第一格中点命中第二格', ca(cells, 120, 10) === 1, String(ca(cells, 120, 10)));
  check('第二行命中 slot12', ca(cells, 40, 100) === 12, String(ca(cells, 100, 100)));
  check('拖出网格上方贴最近边格', ca(cells, 40, -50) === 0, String(ca(cells, 40, -50)));
  check('拖出网格右侧贴最近边格', ca(cells, 900, 10) === 2, String(ca(cells, 900, 10)));
  check('空格子表回 -1', ca([], 40, 10) === -1, String(ca([], 40, 10)));

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
