window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 树状栏里所有「就地展开 / 收起」共用的高度动画：子节点层（sidebar）、附件组与引用组
// （attachinline / refinline）都走这一份，时长、曲线、兜底超时只有一个口径。
// 调用方只报「从多高到多高」，这里负责过渡、裁切与收尾；播完清掉内联样式交回自然布局。
//
// 为什么高度要 JS 算：display:none 与 nth-child 藏行的折叠态没法用 CSS transition 过渡，
// 只能量出两端的真实高度，在中间用 height 过渡；裁切靠 .tree-anim 给的 overflow:hidden。

const MS = 200;                               // = --dur-base；树行 / 区块的共用时长（tools/_motion_tokens.js 锁一致性）
const EASE = 'cubic-bezier(.3,.7,.3,1)';      // = --ease-inline；与 CSS 里 .tree-anim / .w-anim 同一条曲线
const busy = new WeakMap();                   // 元素 → 在途动画句柄（同元素新动画先撤旧的）

function motionOK() {
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
  // 拖拽中不播：行高动画会晃掉落点
  if (G.treedrag && G.treedrag.isDragging && G.treedrag.isDragging()) return false;
  return true;
}

/* 动画走的轴：高度（树行 / 区块）与宽度（右栏整栏抽屉）用同一套过渡与收尾，
   只有 CSS 类与内联属性不同。 */
const AXES = {
  y: { prop: 'height', cls: 'tree-anim' },
  x: { prop: 'width', cls: 'w-anim' },
};

/* from → to 的高度过渡（可选透明度）。
   cfg = {from, to, axis, fade: [o0, o1] | 省略, ms, ease, done}。
   ms / ease 省略就用共用口径（200ms + 同一条曲线）；整栏抽屉这类行程长的单独给。
   返回 {cancel}；cancel 只清场，不调 done（调用方自己决定收尾）。 */
function play(elm, cfg) {
  if (!elm) return null;
  cancel(elm);
  const fade = cfg.fade || null;
  const ms = cfg.ms || MS;
  const ease = cfg.ease || EASE;
  const ax = AXES[cfg.axis === 'x' ? 'x' : 'y'];
  elm.classList.add(ax.cls);
  // 起点先「无过渡」落定，再放开过渡往终点走。少这一步会出两种哑火：
  // 刚摘掉 display:none 的那一帧起不了过渡；起点与终点挤在同一次样式变更里，
  // 浏览器把它当成一个「满宽→0」的过渡再立刻反向，结果宽度原地不动。
  elm.style.transition = 'none';
  elm.style[ax.prop] = `${cfg.from}px`;
  if (fade) elm.style.opacity = String(fade[0]);
  void elm.offsetHeight;                      // 强制重排，起点才生效
  // 时长与曲线写内联：调用方给了 ms 时不能靠 CSS 规则（那会盖回 200ms）
  elm.style.transition = fade
    ? `${ax.prop} ${ms}ms ${ease}, opacity ${ms}ms ${ease}`
    : `${ax.prop} ${ms}ms ${ease}`;
  void elm.offsetHeight;                      // 让过渡生效成为「变更前样式」
  elm.style[ax.prop] = `${cfg.to}px`;
  if (fade) elm.style.opacity = String(fade[1]);
  let ended = false;
  const cleanup = () => {
    clearTimeout(timer);
    elm.removeEventListener('transitionend', onEnd);
    elm.classList.remove(ax.cls);
    elm.style.transition = '';
    elm.style[ax.prop] = '';
    elm.style.opacity = '';
    if (busy.get(elm) === handle) busy.delete(elm);
  };
  const finish = () => {
    if (ended) return;
    ended = true;
    cleanup();
    if (cfg.done) cfg.done();
  };
  const onEnd = (e) => { if (!e || !e.propertyName || e.propertyName === ax.prop) finish(); };
  // 兜底按这一次的时长算：整栏抽屉给了更长的 ms，定时器不能还按 200ms 掐断
  const timer = setTimeout(finish, ms + 60);
  elm.addEventListener('transitionend', onEnd);
  const handle = { cancel() { if (ended) return; ended = true; cleanup(); } };
  busy.set(elm, handle);
  return handle;
}

/* 撤掉某元素上的在途动画（不会触发 done）。外部重画 / 状态被别处改掉时先叫一声。 */
function cancel(elm) {
  const handle = elm && busy.get(elm);
  if (handle) handle.cancel();
}

/* 「前 N 行本来就在，只多露 / 少露后半截」的折叠（.folded / .collapsed 这类 display:none）：
   动画期间一律先让全部行留在流里，只用高度裁切 —— 收起时尾部行是滑出去而不是当场消失，
   所以目标高要先真的折一次量出来，再松开。h0 === h1（≤N 行、或过滤态全露）就只落定不播。 */
function fold(elm, setFolded, collapsed, done) {
  if (!elm) { setFolded(collapsed); return null; }
  // 先量再撤：正在播的动画，offsetHeight 读到的就是插值高度（收到一半又点开不会跳）
  const h0 = elm.offsetHeight;
  cancel(elm);
  setFolded(collapsed);
  const h1 = elm.offsetHeight;
  setFolded(false);                           // 回到「全部在流」，只为了拿它当动画起点
  if (h0 === h1 || !motionOK()) { setFolded(collapsed); if (done) done(); return null; }
  return play(elm, {
    from: h0, to: h1,
    done: () => { setFolded(collapsed); if (done) done(); },
  });
}

/* 宽度过渡：整栏抽屉（右栏 var(--rp-w) / 左栏 var(--sidebar-w) 的主体滑出 / 滑回）。
   两侧行程不同，ms 与曲线由调用方给：右栏沿用共用口径，左栏行程更长，
   在 200ms 里看不出「在动」，单独放慢。 */
function slideX(elm, from, to, done, ms, ease) {
  return play(elm, { from, to, axis: 'x', done, ms, ease });
}

G.inlineanim = { play, slideX, fold, cancel, motionOK, MS, EASE };
})(window.Garden);
