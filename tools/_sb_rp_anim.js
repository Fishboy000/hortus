// 右侧栏「就地展开收起」的 DOM 级回归：真实执行 ui.js + components/inlineanim.js +
// components/rpcollapse.js + components/rightpanel.js，断言
// 「首帧按偏好落定不播动画、点标题走 0↔自然高、箭头先转而 .closed 等播完才挂、
//   收拾到一半反向不跳、reduced-motion 与零高即时、transitionend 不来也能收摊」，
// 以及整栏抽屉（» / «）的宽度版：0↔152、落定才挂 .collapsed、动画期放开面板 min-width。
// 沿用 _sb_group_anim.js 的最小 DOM stub 路子，不碰浏览器、不碰真实数据。
//
// 用法：node tools/_sb_rp_anim.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');
const ROW_H = 20;                                  // 大纲/反链单行高（12px 字 + 3px 上下内边距）

/* ---------------- 最小 DOM stub ---------------- */
function makeEl(tag) {
  const classes = new Set();
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    classList: {
      add: (...n) => n.forEach((x) => classes.add(x)),
      remove: (...n) => n.forEach((x) => classes.delete(x)),
      contains: (n) => classes.has(n),
      toggle: (n, on) => {
        const want = on === undefined ? !classes.has(n) : !!on;
        if (want) classes.add(n); else classes.delete(n);
        return want;
      },
    },
    style: new Proxy({}, {
      get: (t, k) => (k in t ? t[k] : ''),
      set: (t, k, v) => { t[k] = String(v); return true; },
    }),
    dataset: {},
    children: [],
    _listeners: {},
    _parent: null,
    _text: '',
    _root: false,
    appendChild(child) { child._parent = node; node.children.push(child); return child; },
    append(...kids) { kids.forEach((k) => node.appendChild(k)); },
    removeChild(child) {
      const i = node.children.indexOf(child);
      if (i >= 0) node.children.splice(i, 1);
      child._parent = null;
      return child;
    },
    remove() { if (node._parent) node._parent.removeChild(node); },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) {
      node._listeners[type] = (node._listeners[type] || []).filter((x) => x !== fn);
    },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    attributes: {},
    setAttribute(k, v) { node.attributes[k] = String(v); },
    getAttribute(k) { return node.attributes[k]; },
    querySelectorAll(sel) { return collect(node, sel); },
    querySelector(sel) { return collect(node, sel)[0] || null; },
  };
  Object.defineProperty(node, 'className', {
    get: () => [...classes].join(' '),
    set: (v) => { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
  });
  Object.defineProperty(node, 'textContent', {
    get: () => node._text + node.children.map((c) => c.textContent).join(''),
    set: (v) => { node._text = String(v); node.children.forEach((c) => { c._parent = null; }); node.children = []; },
  });
  Object.defineProperty(node, 'firstChild', { get: () => node.children[0] || null });
  Object.defineProperty(node, 'parentNode', { get: () => node._parent });
  Object.defineProperty(node, 'parentElement', { get: () => node._parent });
  Object.defineProperty(node, 'childElementCount', { get: () => node.children.length });
  // 两件事一起模拟：折叠态（祖先 .closed → CSS display:none）量到 0；
  // 动画期读内联 height 当作插值高度（真浏览器此时 offsetHeight 也是插值）
  Object.defineProperty(node, 'offsetHeight', {
    get: () => {
      const h = node.style.height;
      if (h && /px$/.test(h)) return parseFloat(h);
      for (let p = node._parent; p; p = p._parent) {
        if (p.classList.contains('closed')) return 0;
      }
      return node.children.length * ROW_H;
    },
  });
  Object.defineProperty(node, 'scrollHeight', { get: () => node.children.length * ROW_H });
  // 宽度：内联 width 当插值；祖先 .collapsed → CSS display:none → 0；否则用 _w（.rp-body 是 152）
  Object.defineProperty(node, 'offsetWidth', {
    get: () => {
      const w = node.style.width;
      if (w && /px$/.test(w)) return parseFloat(w);
      for (let p = node._parent; p; p = p._parent) {
        if (p.classList.contains('collapsed')) return 0;
      }
      return node._w || 0;
    },
  });
  return node;
}

/* 单段选择器：.a.b、:not(.c)、后代组合（被测代码只用到这些） */
function matches(el, sel) {
  let rest = String(sel);
  const nots = [];
  rest = rest.replace(/:not\(([^)]*)\)/g, (_, s) => { nots.push(s); return ''; });
  const classes = [];
  rest = rest.replace(/\.([\w-]+)/g, (_, c) => { classes.push(c); return ''; });
  const attrs = [];
  rest = rest.replace(/\[([\w-]+)="([^"]*)"\]/g, (_, k, v) => { attrs.push([k, v]); return ''; });
  if (rest.trim()) throw new Error(`stub 不支持的选择器: ${sel}`);
  return classes.every((c) => el.classList.contains(c))
    && attrs.every(([k, v]) => String(el.dataset[k.replace(/^data-/, '')]) === v)
    && nots.every((s) => !matches(el, s));
}
function matchesChain(el, sel) {
  const parts = String(sel).trim().split(/\s+/);
  if (parts.length === 1) return matches(el, parts[0]);
  if (!matches(el, parts[parts.length - 1])) return false;
  let cur = el.parentNode;
  let i = parts.length - 2;
  while (cur && i >= 0) {
    if (matches(cur, parts[i])) i -= 1;
    cur = cur.parentNode;
  }
  return i < 0;
}
function collect(root, sel) {
  const out = [];
  (function walk(n) {
    n.children.forEach((c) => { if (matchesChain(c, sel)) out.push(c); walk(c); });
  })(root);
  return out;
}

function bus(target) {
  target._listeners = {};
  target.addEventListener = (type, fn) => { (target._listeners[type] ||= []).push(fn); };
  target.removeEventListener = (type, fn) => {
    target._listeners[type] = (target._listeners[type] || []).filter((x) => x !== fn);
  };
  target.dispatch = (type, event) => { (target._listeners[type] || []).slice().forEach((fn) => fn(event)); };
  return target;
}

/* ---------------- 右栏真实结构（照 index.html 215-232 行） ---------------- */
const panel = makeEl('aside');
panel.classList.add('right-panel');
const rail = makeEl('div');
rail.classList.add('rp-rail');
const rpToggle = makeEl('button');
rpToggle.classList.add('open');            // 与 index.html 静态骨架一致（初始展开 → »）
rail.appendChild(rpToggle);
const body = makeEl('div');
body.classList.add('rp-body');
body._w = 152;                                     // CSS 里 .rp-body 是定宽 152px
body._root = true;

function section(id, title, listId, rows) {
  const sec = makeEl('div');
  sec.classList.add('rp-section');
  sec.id = id;
  const head = makeEl('div');
  head.classList.add('rp-title');
  const caret = makeEl('span');
  caret.classList.add('rp-caret');
  caret.textContent = '▾';
  head.appendChild(caret);
  head.appendChild(makeEl('span'));
  const list = makeEl('div');
  list.classList.add('rp-list');
  list.id = listId;
  for (let i = 0; i < rows; i += 1) {
    const row = makeEl('div');
    row.classList.add('rp-item');
    row.textContent = `行${i}`;
    list.appendChild(row);
  }
  sec.appendChild(head);
  sec.appendChild(list);
  return sec;
}

const tocSection = section('tocSection', '大纲', 'tocList', 6);
const blSection = section('blSection', '反链', 'backlinkList', 4);
const olSection = section('olSection', '引用', 'outlinkList', 3);
body.append(tocSection, blSection, olSection);
panel.append(rail, body);

const byId = {
  rightPanel: panel, rpToggle, rpBody: body,
  tocSection, tocList: tocSection.querySelector('.rp-list'),
  blSection, backlinkList: blSection.querySelector('.rp-list'), blCount: makeEl('span'),
  olSection, outlinkList: olSection.querySelector('.rp-list'), olCount: makeEl('span'),
};

const doc = bus({ body: makeEl('body'), documentElement: makeEl('html') });
doc.createElement = (tag) => makeEl(tag);
doc.getElementById = (id) => byId[id] || null;
doc.querySelector = () => null;                    // scrollFromIntoView 找不着行就地返回
doc.querySelectorAll = (sel) => collect(body, sel);

let reduced = false;
const win = bus({ Garden: {}, document: doc, console, matchMedia: () => ({ matches: reduced }) });

/* 计时器可控：动画兜底超时 260ms，测试里手动放行 */
const timers = [];
let timerSeq = 0;
function fakeSetTimeout(fn, ms) {
  timerSeq += 1;
  timers.push({ id: timerSeq, fn, ms, dead: false });
  return timerSeq;
}
function fakeClearTimeout(id) {
  const t = timers.find((x) => x.id === id);
  if (t) t.dead = true;
}
function fireTimers() {
  timers.filter((t) => !t.dead).forEach((t) => { t.dead = true; t.fn(); });
}

const args = [win, doc, fakeSetTimeout, fakeClearTimeout];
const load = (src) => new Function('window', 'document', 'setTimeout', 'clearTimeout', src);

/* ---------------- Garden 部件 stub ---------------- */
const G = win.Garden;
G.ui = {
  el: (tag, cls, text) => {
    const n = makeEl(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  },
  clear: (n) => { n.children.forEach((c) => { c._parent = null; }); n.children = []; n._text = ''; },
  failCard: () => makeEl('div'),
  toast: () => {},
};
G.store = { get: () => ({ currentId: 1 }), nodeOf: (id) => ({ id, name: '笔记' }) };
G.api = {
  api: {
    refBacklinks: () => Promise.resolve({
      items: [{ id: 7, name: '来源', via: 'link', snippet: '片段' }], total: 1,
    }),
  },
};
G.markdown = { slug: (s) => String(s).toLowerCase() };
const prefs = {};
const written = {};
G.persist = {
  readStr: (k, def) => (k in prefs ? prefs[k] : (def === undefined ? null : def)),
  set: (k, v) => { written[k] = v; prefs[k] = v; },
  load: () => Promise.resolve(),
};

load(JS('ui.js'))(...args);
load(JS('components/inlineanim.js'))(...args);
load(JS('components/rpcollapse.js'))(...args);
load(JS('components/rightpanel.js'))(...args);

/* ---------------- 断言器 ---------------- */
let passed = 0;
let failed = 0;
function eq(actual, expected, label) {
  if (JSON.stringify(actual) === JSON.stringify(expected)) {
    passed += 1;
  } else {
    failed += 1;
    console.log(`  ✗ ${label}\n      实际 ${JSON.stringify(actual)} / 期望 ${JSON.stringify(expected)}`);
  }
}
function ok(cond, label) { eq(!!cond, true, label); }

const listOf = (sec) => sec.querySelector('.rp-list');
const caretOf = (sec) => sec.querySelector('.rp-caret');
const endAnim = (el) => el.dispatch('transitionend', { propertyName: 'height' });
const endWidth = (el) => el.dispatch('transitionend', { propertyName: 'width' });
const flush = async () => { for (let i = 0; i < 4; i += 1) await Promise.resolve(); };

(async function run() {
  console.log('首帧：按偏好落定，不播动画');
  G.rightpanel.init({});
  await flush();
  eq(tocSection.classList.contains('closed'), false, '大纲默认展开');
  eq(blSection.classList.contains('closed'), true, '反链默认收起');
  eq(olSection.classList.contains('closed'), true, '引用默认收起');
  eq(listOf(tocSection).classList.contains('tree-anim'), false, '首帧不挂动画态');
  eq(listOf(tocSection).style.height, '', '首帧不写内联高度');
  eq(rpToggle.classList.contains('open'), true, '首帧箭头落定在 » 方向');
  eq(rpToggle.classList.contains('no-anim'), false, '首帧落定后撤掉 no-anim（不留无过渡态）');

  console.log('大纲：收起走自然高 → 0，箭头先转、.closed 等播完');
  G.rightpanel.toggleSection('toc');
  const tocList = listOf(tocSection);
  eq(tocList.classList.contains('tree-anim'), true, '挂上动画态');
  eq(tocList.style.height, '0px', '目标高度 0');
  eq(tocSection.classList.contains('closed'), false, '动画期还不能挂 .closed（行要在流里）');
  eq(caretOf(tocSection).classList.contains('rot'), true, '箭头立刻转（不等高度）');
  eq(written['dg-rp-toc'], '0', '偏好已落库');
  endAnim(tocList);
  eq(tocList.style.height, '', '播完清内联高度');
  eq(tocList.classList.contains('tree-anim'), false, '播完摘动画态');
  eq(tocSection.classList.contains('closed'), true, '落定才挂 .closed（display:none）');
  eq(caretOf(tocSection).classList.contains('rot'), false, '落定后 .rot 交给 .closed 接管');

  console.log('大纲：再展开从 0 长上来');
  G.rightpanel.toggleSection('toc');
  eq(tocList.style.height, `${6 * ROW_H}px`, '从 0 飞到自然高');
  eq(caretOf(tocSection).classList.contains('rot'), false, '展开时箭头立刻回正');
  eq(tocSection.classList.contains('closed'), false, '动画期已是展开态');
  endAnim(tocList);
  eq(tocList.style.height, '', '播完交回自然布局');
  eq(tocSection.classList.contains('closed'), false, '展开落定');
  eq(written['dg-rp-toc'], '1', '偏好已落库');

  console.log('中途反向：收拾到一半又点开，起点用插值高度不跳');
  G.rightpanel.toggleSection('toc');            // 开始收
  tocList.style.height = '70px';                 // 模拟收起播到 70px 处（真浏览器 offsetHeight 就是它）
  G.rightpanel.toggleSection('toc');             // 又点开
  eq(tocList.style.height, `${6 * ROW_H}px`, '从 70 继续长回自然高');
  endAnim(tocList);
  eq(tocSection.classList.contains('closed'), false, '最终是展开态');

  console.log('中途反向：展开到一半又收起，起点同样用插值');
  G.rightpanel.toggleSection('toc');             // 块 1 落在展开态，先收起
  endAnim(tocList);
  eq(tocSection.classList.contains('closed'), true, '先回到收起态');
  G.rightpanel.toggleSection('toc');             // 展开中
  tocList.style.height = '48px';                 // 模拟长到 48px 处
  G.rightpanel.toggleSection('toc');             // 又点 → 收
  eq(tocList.style.height, '0px', '从 48 收回 0');
  eq(caretOf(tocSection).classList.contains('rot'), true, '箭头立刻转');
  endAnim(tocList);
  eq(tocSection.classList.contains('closed'), true, '最终是收起态');
  G.rightpanel.toggleSection('toc');
  endAnim(tocList);

  console.log('反链：点开才展开，滚动等落定后再做');
  eq(blSection.classList.contains('closed'), true, '起点收起');
  G.rightpanel.toggleSection('bl');
  eq(blSection.classList.contains('closed'), false, '动画期展开态');
  eq(listOf(blSection).style.height, `${4 * ROW_H}px`, '从 0 长到 4 行高');
  eq(written['dg-rp-bl'], '1', '偏好已落库');
  endAnim(listOf(blSection));
  eq(listOf(blSection).style.height, '', '播完交回自然布局');

  console.log('反链：收起时不触发滚动收尾（done 只挂在展开方向）');
  let doneCount = 0;
  const origQS = doc.querySelector;
  doc.querySelector = (sel) => { doneCount += 1; return origQS(sel); };
  G.rightpanel.toggleSection('bl');
  endAnim(listOf(blSection));
  eq(doneCount, 0, '收起方向不调 scrollFromIntoView');
  doc.querySelector = origQS;

  console.log('引用：同一套');
  G.rightpanel.toggleSection('ol');
  eq(olSection.classList.contains('closed'), false, '展开中');
  endAnim(listOf(olSection));
  eq(olSection.classList.contains('closed'), false, '展开落定');
  G.rightpanel.toggleSection('ol');
  endAnim(listOf(olSection));
  eq(olSection.classList.contains('closed'), true, '收起落定');

  console.log('重画列表：撤掉在途动画，别让残留高度裁掉新行');
  G.rightpanel.toggleSection('bl');             // 上一段落在收起态，这里点开
  eq(listOf(blSection).classList.contains('tree-anim'), true, '展开动画在途');
  await G.rightpanel.renderBacklinks({ id: 1, name: '来源' });
  eq(listOf(blSection).classList.contains('tree-anim'), false, '重画撤掉动画态');
  eq(listOf(blSection).style.height, '', '重画不留内联高度');
  eq(listOf(blSection).children.length, 1, '新行照常贴上');
  G.rightpanel.toggleSection('bl');
  endAnim(listOf(blSection));

  console.log('整栏抽屉：收起走 152 → 0，.collapsed 等播完才挂');
  eq(panel.classList.contains('collapsed'), false, '起点展开');
  G.rightpanel.togglePanel();
  eq(body.classList.contains('w-anim'), true, '挂上宽度动画态');
  eq(body.style.width, '0px', '目标宽 0');
  eq(panel.classList.contains('collapsed'), false, '动画期 body 还在流里，不能挂 .collapsed');
  eq(panel.style.minWidth, '0', '动画期放开面板自身的 min-content 下限');
  // 过渡时长现在写内联（左栏那条 280px 走 300ms，右栏沿用共用 200ms），
  // 不能再靠 CSS 规则；播完必须清掉，否则残留会盖住 CSS 的兜底声明。
  eq(/200ms/.test(String(body.style.transition || '')), true,
    `动画期内联 transition 带共用 200ms（实际 ${body.style.transition}）`);
  eq(rpToggle.classList.contains('open'), false, '收起：箭头同一帧切到 « 方向（走直线态翻转）');
  eq(written['dg-rp'], '1', '偏好已落库');
  endWidth(body);
  eq(body.style.width, '', '播完清内联宽度');
  eq(body.style.transition, '', '播完清内联 transition');
  eq(body.classList.contains('w-anim'), false, '播完摘动画态');
  eq(panel.classList.contains('collapsed'), true, '落定才挂 .collapsed（display:none）');
  eq(panel.style.minWidth, '', '落定交回 min-width');

  console.log('整栏抽屉：再点从 0 滑回 152');
  G.rightpanel.togglePanel();
  eq(body.style.width, '152px', '从 0 飞到自然宽');
  eq(panel.classList.contains('collapsed'), false, '展开即刻摘 .collapsed');
  eq(rpToggle.classList.contains('open'), true, '展开：箭头同一帧切回 » 方向');
  endWidth(body);
  eq(body.style.width, '', '播完交回自然布局');
  eq(panel.classList.contains('collapsed'), false, '展开落定');

  console.log('整栏抽屉：收一半又点开，起点用插值宽不跳');
  G.rightpanel.togglePanel();                       // 开始收
  body.style.width = '70px';                        // 模拟收到 70px 处
  G.rightpanel.togglePanel();                       // 又点开
  eq(body.style.width, '152px', '从 70 继续滑回自然宽');
  endWidth(body);
  eq(panel.classList.contains('collapsed'), false, '最终是展开态');

  console.log('整栏抽屉：展开一半又点收，同样用插值');
  G.rightpanel.togglePanel();                       // 收
  endWidth(body);
  G.rightpanel.togglePanel();                       // 展开中
  body.style.width = '60px';                        // 模拟长到 60px 处
  G.rightpanel.togglePanel();                       // 又点收
  eq(body.style.width, '0px', '从 60 收回 0');
  endWidth(body);
  eq(panel.classList.contains('collapsed'), true, '最终是收起态');

  console.log('整栏抽屉：reduced-motion 与兜底超时');
  reduced = true;
  G.rightpanel.togglePanel();
  eq(body.classList.contains('w-anim'), false, '不挂动画态');
  eq(body.style.width, '', '不写内联宽');
  eq(panel.classList.contains('collapsed'), false, '目标态直接落定');
  eq(rpToggle.classList.contains('open'), true, 'reduced-motion 下箭头方向照样同步（过渡由 CSS 关掉）');
  reduced = false;
  G.rightpanel.togglePanel();                       // 收（走动画）
  eq(panel.classList.contains('collapsed'), false, '动画在途');
  fireTimers();
  eq(body.style.width, '', '超时清内联宽');
  eq(panel.classList.contains('collapsed'), true, '超时也落定到收起态');

  console.log('reduced-motion：不播动画，直接落定');
  reduced = true;
  G.rightpanel.toggleSection('ol');
  eq(olSection.classList.contains('closed'), false, '目标态直接落定');
  eq(listOf(olSection).classList.contains('tree-anim'), false, '不挂动画态');
  eq(listOf(olSection).style.height, '', '不写内联高度');
  eq(caretOf(olSection).classList.contains('rot'), false, '箭头不滞留');
  G.rightpanel.toggleSection('ol');
  eq(olSection.classList.contains('closed'), true, '收起也即时');
  reduced = false;

  console.log('兜底超时：transitionend 不来也能收摊');
  G.rightpanel.toggleSection('ol');
  eq(olSection.classList.contains('closed'), false, '动画在途');
  fireTimers();
  eq(listOf(olSection).style.height, '', '超时清内联高度');
  eq(listOf(olSection).classList.contains('tree-anim'), false, '超时摘动画态');
  eq(olSection.classList.contains('closed'), false, '落定到展开态');

  console.log('偏好到达后重放：落定不播（不挂 tree-anim）');
  prefs['dg-rp-toc'] = '0';
  prefs['dg-rp-bl'] = '0';
  G.rightpanel.init({});
  await flush();
  eq(tocSection.classList.contains('closed'), true, '大纲按后端偏好收起');
  eq(listOf(tocSection).classList.contains('tree-anim'), false, '重放不播动画');
  eq(listOf(tocSection).style.height, '', '重放不写内联高度');
  eq(caretOf(tocSection).classList.contains('rot'), false, '重放不留箭头临时态');

  console.log('静态核对：唤出箭头是直线段形变，不是字符替换');
  const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
  const rpCss = fs.readFileSync(path.join(__dirname, '..', 'web', 'css', 'rightpanel.css'), 'utf8');
  const rpcSrc = JS('components/rpcollapse.js');
  const btnTag = (html.match(/<button class="rp-toggle[^>]*>[\s\S]*?<\/button>/) || [])[0] || '';
  eq((btnTag.match(/class="rp-chev"/g) || []).length, 2, '按钮里两条折线（« / » 各由两笔直线组成）');
  ok(/polyline/.test(btnTag) && !/[«»]/.test(btnTag), '箭头是 SVG 折线，按钮里没有硬编码 « / » 字符');
  ok(/\.rp-toggle\.open\s+\.rp-chev\s*\{[^}]*scaleX\(-1\)/.test(rpCss), '.open 用 scaleX(-1) 翻转');
  ok(/\.rp-chev\s*\{[^}]*transform-box:\s*fill-box/.test(rpCss), '各绕自身中心翻，中途才是两条竖直直线');
  ok(/\.rp-chev\s*\{[^}]*transition:\s*transform\s*var\(--dur-base\)/.test(rpCss), '箭头走 --dur-base，与整栏抽屉同时起停');
  ok(/\.rp-toggle\.no-anim\s+\.rp-chev\s*\{[^}]*transition:\s*none/.test(rpCss), '首帧有 no-anim 兜底，不会开场翻一下');
  ok(/prefers-reduced-motion[\s\S]{0,160}transition:\s*none/.test(rpCss), 'reduced-motion 关掉箭头过渡');
  ok(!/textContent\s*=\s*collapsed\s*\?/.test(rpcSrc), 'JS 不再按字符替换箭头');
  ok(/paintArrow\(btn, collapsed, true\)/.test(rpcSrc) &&
     /paintArrow\(btn, collapsed, false\)/.test(rpcSrc), '落定不播 / 点击播，两条路径都切方向');

  console.log(`\n${passed} 通过 / ${failed} 失败`);
  if (failed) process.exit(1);
})().catch((err) => { console.error(err); process.exit(1); });
