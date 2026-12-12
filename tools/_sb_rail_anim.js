// 左侧栏整栏抽屉（Ctrl+B / 轨道三横线）的 DOM 级回归：真实执行
// components/inlineanim.js + app-rail.js，断言
// 「启动落定不播、收起 280→0 与展开 0→280 都挂 .w-anim 走过渡、
//   .collapsed 等 transitionend 才挂、收起一半再点反向不跳、
//   reduced-motion 与按钮态即时、transitionend 不来也能靠超时收摊」，
// 另外静态核对 sidebar.css 里有 .sidebar-main.w-anim 的过渡与子块冻结。
// 沿用 _sb_rp_anim.js 的最小 DOM stub 路子，不碰浏览器、不碰真实数据。
//
// 用法：node tools/_sb_rail_anim.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const WEB = path.join(__dirname, '..', 'web');
const JS = (name) => fs.readFileSync(path.join(WEB, 'js', name), 'utf8');

let pass = 0;
const fails = [];
function ok(name, cond, extra) {
  if (cond) { pass += 1; return; }
  fails.push(extra ? `${name} —— ${extra}` : name);
}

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
    style: {},
    dataset: {},
    children: [],
    _listeners: {},
    _parent: null,
    _w: 0,
    _attrs: {},
    appendChild(child) { child._parent = node; node.children.push(child); return child; },
    append(...kids) { kids.forEach((k) => node.appendChild(k)); },
    removeChild(child) {
      const i = node.children.indexOf(child);
      if (i >= 0) node.children.splice(i, 1);
      child._parent = null;
      return child;
    },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) {
      node._listeners[type] = (node._listeners[type] || []).filter((x) => x !== fn);
    },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    setAttribute(k, v) { node._attrs[k] = String(v); },
    getAttribute(k) { return node._attrs[k]; },
    querySelector(sel) { return collect(node, sel)[0] || null; },
  };
  // 宽度：内联 width 当插值；祖先 .collapsed = CSS display:none，量到 0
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
  Object.defineProperty(node, 'offsetHeight', { get: () => 100 });
  Object.defineProperty(node, 'parentNode', { get: () => node._parent });
  Object.defineProperty(node, 'className', {
    get: () => [...classes].join(' '),
    set: (v) => { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
  });
  return node;
}

function matches(el, sel) {
  const classes = [];
  const rest = String(sel).replace(/\.([\w-]+)/g, (_, c) => { classes.push(c); return ''; });
  if (rest.trim()) throw new Error(`stub 不支持的选择器: ${sel}`);
  return classes.every((c) => el.classList.contains(c));
}

function collect(root, sel) {
  const out = [];
  (function walk(n) {
    n.children.forEach((c) => { if (matches(c, sel)) out.push(c); walk(c); });
  })(root);
  return out;
}

function bus(target) {
  target._listeners = {};
  target.addEventListener = (type, fn) => { (target._listeners[type] ||= []).push(fn); };
  target.removeEventListener = (type, fn) => {
    target._listeners[type] = (target._listeners[type] || []).filter((x) => x !== fn);
  };
  return target;
}

/* ---------------- 左栏真实结构（照 index.html 138-185 行） ---------------- */
const sidebar = makeEl('aside');
sidebar.classList.add('sidebar');
const railBox = makeEl('div');
railBox.classList.add('rail');
const railToggle = makeEl('button');
railToggle.classList.add('rbtn', 'open');
railToggle.setAttribute('aria-expanded', 'true');
railBox.appendChild(railToggle);
const main = makeEl('div');
main.classList.add('sidebar-main');
main._w = 280;                                     // CSS 里 .sidebar-main 是定宽 280px
sidebar.append(railBox, main);

const doc = bus({ body: makeEl('body'), documentElement: makeEl('html') });
doc.createElement = (tag) => makeEl(tag);
doc.getElementById = (id) => (id === 'railToggle' ? railToggle : null);

let reduced = false;
const win = bus({ Garden: {}, document: doc, console, matchMedia: () => ({ matches: reduced }) });

/* 计时器可控：兜底超时 FALLBACK=260ms，测试里手动放行 */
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

const load = (src) => new Function('window', 'document', 'setTimeout', 'clearTimeout', src);

/* app-rail.js 在模块顶层就取 G.shell，必须先把外壳 stub 挂上去再加载 */
const saved = {};
win.Garden.persist = {
  set: (k, v) => { saved[k] = v; },
  readStr: () => '0',
};
win.Garden.shell = { dom: { sidebar, railToggle, railItems: null, moreMenu: null } };

load(JS('components/inlineanim.js'))(win, doc, fakeSetTimeout, fakeClearTimeout);
load(JS('app-rail.js'))(win, doc, fakeSetTimeout, fakeClearTimeout);

const G = win.Garden;
const A = G.apprail;
const endOf = (elm) => elm.dispatch('transitionend', { propertyName: 'width' });
const hasWAnim = () => main.classList.contains('w-anim');

/* ---------------- 1. 启动落定：按偏好回放，不播 ---------------- */
A.settleRail(false);
ok('落定展开：无动画类', !hasWAnim());
ok('落定展开：无内联宽', main.style.width === '');
ok('落定展开：不挂 collapsed', !sidebar.classList.contains('collapsed'));
ok('落定展开：按钮显示叉号', railToggle.classList.contains('open'));
ok('落定展开：记住了自然宽 280', main._w === 280);

A.settleRail(true);
ok('落定收起：挂 collapsed', sidebar.classList.contains('collapsed'));
ok('落定收起：按钮回三横线', !railToggle.classList.contains('open'));
ok('落定收起：aria-expanded=false', railToggle.getAttribute('aria-expanded') === 'false');
ok('落定收起：无动画类', !hasWAnim());
ok('落定收起：状态口径一致', A.isRailCollapsed() === true);

/* ---------------- 2. 收起：280 → 0，落定才挂 collapsed ---------------- */
A.settleRail(false);
A.setRailCollapsed(true);
ok('收起：动画类挂上', hasWAnim());
ok('收起：宽度起点 280 终点 0', main.style.width === '0px', `width=${main.style.width}`);
ok('收起：走单独的 300ms 而不是共用 200ms',
  /300ms/.test(String(main.style.transition || '')), `transition=${main.style.transition}`);
ok('收起：collapsed 还没挂（等播完）', !sidebar.classList.contains('collapsed'));
ok('收起：按钮已换（不等 200ms）', !railToggle.classList.contains('open'));
ok('收起：偏好已写回', saved['dg-rail'] === '1');
ok('收起：状态口径立刻是收起', A.isRailCollapsed() === true);
endOf(main);
ok('收起落定：撤掉动画类', !hasWAnim());
ok('收起落定：清空内联宽', main.style.width === '');
ok('收起落定：collapsed 挂上', sidebar.classList.contains('collapsed'));

/* ---------------- 3. 展开：0 → 280 ---------------- */
A.setRailCollapsed(false);
ok('展开：collapsed 先摘掉（回流程好量宽）', !sidebar.classList.contains('collapsed'));
ok('展开：动画类挂上', hasWAnim());
ok('展开：宽度终点 280', main.style.width === '280px', `width=${main.style.width}`);
ok('展开：按钮先变', railToggle.classList.contains('open'));
endOf(main);
ok('展开落定：撤掉动画类', !hasWAnim());
ok('展开落定：清空内联宽（交回 CSS）', main.style.width === '');
ok('展开落定：不挂 collapsed', !sidebar.classList.contains('collapsed'));

/* ---------------- 4. 收起播到一半再点：反向不跳 ---------------- */
A.setRailCollapsed(true);
main.style.width = '150px';                        // 模拟播到一半的插值宽
ok('半途：状态已是收起', A.isRailCollapsed() === true);
A.toggleRail();                                    // 再点 = 要展开
ok('半途反向：目标翻成展开', A.isRailCollapsed() === false);
ok('半途反向：宽度改走向 280', main.style.width === '280px', `width=${main.style.width}`);
ok('半途反向：collapsed 仍未挂', !sidebar.classList.contains('collapsed'));
endOf(main);
ok('半途反向落定：不挂 collapsed', !sidebar.classList.contains('collapsed'));
ok('半途反向落定：无动画类', !hasWAnim());

/* ---------------- 5. 连点两次（都在动画里）：回到原状 ---------------- */
main._w = 280;
A.settleRail(false);
A.toggleRail();                                    // 收
A.toggleRail();                                    // 立刻再点 = 开
ok('连点：目标回到展开', A.isRailCollapsed() === false);
endOf(main);
ok('连点：最终仍是展开', !sidebar.classList.contains('collapsed'));
ok('连点：最终无内联宽', main.style.width === '');

/* ---------------- 6. reduced-motion：即时落定，不播 ---------------- */
reduced = true;
A.settleRail(false);
A.setRailCollapsed(true);
ok('减弱动效：不挂动画类', !hasWAnim());
ok('减弱动效：立刻挂 collapsed', sidebar.classList.contains('collapsed'));
ok('减弱动效：无内联宽', main.style.width === '');
A.setRailCollapsed(false);
ok('减弱动效展开：立刻可见', !sidebar.classList.contains('collapsed'));
reduced = false;

/* ---------------- 7. transitionend 不来：超时兜底也收摊 ---------------- */
A.settleRail(false);
A.setRailCollapsed(true);
ok('兜底前：还在动画中', hasWAnim());
fireTimers();
ok('兜底：超时后撤掉动画类', !hasWAnim());
ok('兜底：超时后 collapsed 照样挂上', sidebar.classList.contains('collapsed'));

/* ---------------- 8. 三次连续切换后不留内联残渣 ---------------- */
A.settleRail(false);
A.setRailCollapsed(true); endOf(main);
A.setRailCollapsed(false); endOf(main);
A.setRailCollapsed(true); endOf(main);
ok('连切三轮：无动画类残留', !hasWAnim());
ok('连切三轮：无内联宽残留', main.style.width === '');
ok('连切三轮：collapsed 与目标一致', sidebar.classList.contains('collapsed'));

/* ---------------- 9. 静态核对 CSS ---------------- */
const css = fs.readFileSync(path.join(WEB, 'css', 'sidebar.css'), 'utf8');
ok('CSS：.sidebar-main.w-anim 放开 min-width', /\.sidebar-main\.w-anim\s*\{[^}]*min-width:\s*0/.test(css));
ok('CSS：.sidebar-main.w-anim 有 width 过渡', /\.sidebar-main\.w-anim\s*\{[^}]*transition:\s*width/.test(css));
ok('CSS：动画期子块冻结宽走 var(--sidebar-w)', /\.sidebar-main\.w-anim\s*>\s*\*\s*\{[^}]*width:\s*var\(--sidebar-w\)/.test(css));
ok('CSS：落定态仍是 display:none', /\.sidebar\.collapsed\s+\.sidebar-main\s*\{[^}]*display:\s*none/.test(css));
// 回归（2026-11-08）：曾写 flex:none 想「冻结子块」，但 .sidebar-main 是 column，
// flex 管的是高度，会盖掉 .side-view{flex:1}，树区 701→326px、底部按钮排跳 375px。
const freezeRule = (css.match(/\.sidebar-main\.w-anim\s*>\s*\*\s*\{([^}]*)\}/) || [])[1] || '';
ok('CSS：冻结规则不许写 flex（会塌掉 .side-view 高度）', !/\bflex\s*:/.test(freezeRule));
const sideviews = fs.readFileSync(path.join(WEB, 'css', 'sideviews.css'), 'utf8');
ok('CSS：.side-view 仍是 flex:1 撑满剩余高度', /\.side-view\s*\{[^}]*flex:\s*1/.test(sideviews));

/* ---------------- 汇总 ---------------- */
const total = pass + fails.length;
if (fails.length) {
  console.log(`FAIL ${pass}/${total}`);
  fails.forEach((f) => console.log(`  ✗ ${f}`));
  process.exit(1);
}
console.log(`OK ${pass}/${total}`);
