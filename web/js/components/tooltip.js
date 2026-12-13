window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 全局悬停提示：接管 <title> 属性的原生气泡。
// 原生提示是浏览器 / 系统画的方框，颜色、圆角、字号一个都改不了；这里换成单例
// .tip，由 css/tooltip.css 上色，和右键菜单、图谱控件提示共用一套视觉。
//
// 三个要点：
// ① 摘 title 的时机放在「悬停当下」，不是启动时全量扫一遍——九十来处 title 里
//    有一半是运行期才插进 DOM 的节点（面板、菜单、列表行），启动扫必漏；挂在
//    pointerover 上天然覆盖后插的节点。
// ② 摘掉 title 会让读屏失去描述，所以顺手补 aria-label（原来有的不动）。
// ③ 只认 title，不认 data-tip：图谱右侧控件条自己有 .gv-tip（延迟 520ms、贴图标
//    左侧），两边都接会同时冒两个气泡。那一套已经在用同一组 tokens，视觉一致。

const DELAY = 360;       // 悬停多久出提示：太短跟着鼠标乱闪，太长像没反应
const GAP = 8;           // 与元素的间距
const EDGE = 8;          // 离视口边缘的最小距离
const NATIVE = 'data-tip-native';

let bubble = null;
let timer = 0;
let owner = null;        // 当前气泡服务的元素，用来丢弃过期动画帧

function ensure() {
  if (bubble) return bubble;
  bubble = document.createElement('div');
  bubble.className = 'tip';
  bubble.setAttribute('role', 'tooltip');
  document.body.appendChild(bubble);
  return bubble;
}

/* 把 title 搬到自己的属性上并返回文案。幂等：搬过之后 title 已不在，下次直接读缓存。 */
function adopt(el) {
  const cached = el.getAttribute(NATIVE);
  if (cached !== null) return cached;
  if (!el.hasAttribute('title')) return '';
  const text = el.getAttribute('title');
  el.removeAttribute('title');
  if (!text) return '';
  el.setAttribute(NATIVE, text);
  if (!el.getAttribute('aria-label')) el.setAttribute('aria-label', text);
  return text;
}

function textOf(el) {
  const cached = el.getAttribute(NATIVE);
  return cached === null ? '' : cached;
}

/* 先量后放：气泡是 visibility:hidden 不是 display:none，宽度量得到。
   默认在元素下方；下方放不下且上方有地方就翻到上面，左右再夹进视口。 */
function place(el, tip) {
  const r = el.getBoundingClientRect();
  const w = tip.offsetWidth;
  const h = tip.offsetHeight;
  let x = r.left + r.width / 2 - w / 2;
  let y = r.bottom + GAP;
  const below = y + h > window.innerHeight - EDGE;
  if (below && r.top - GAP - h >= EDGE) y = r.top - GAP - h;
  x = Math.max(EDGE, Math.min(x, window.innerWidth - EDGE - w));
  y = Math.max(EDGE, Math.min(y, window.innerHeight - EDGE - h));
  tip.style.left = Math.round(x) + 'px';
  tip.style.top = Math.round(y) + 'px';
}

function show(el) {
  const text = adopt(el);
  if (!text) return;
  const tip = ensure();
  owner = el;
  tip.textContent = text;
  place(el, tip);                  // 先定位再亮，避免从上一处滑过来
  tip.classList.add('on');
}

function hide() {
  if (timer) { clearTimeout(timer); timer = 0; }
  owner = null;
  if (bubble) bubble.classList.remove('on');
}

function schedule(el) {
  hide();
  if (!el) return;
  if (!adopt(el)) return;          // 没有文案的 title="" 不排期
  timer = setTimeout(() => { timer = 0; show(el); }, DELAY);
}

/* 命中规则：从事件目标往上找带 title / 已搬走的祖先。气泡自己没有这两个属性，
   所以不会自指；不在文档里的孤立节点（如 <option>）closest 会自然返回 null。 */
function targetOf(node) {
  if (!node || node.nodeType !== 1) return null;
  const el = node.closest('[title], [' + NATIVE + ']');
  return el && el !== bubble ? el : null;
}

G.tooltip = { show: show, hide: hide, adopt: adopt, textOf: textOf, DELAY: DELAY, GAP: GAP };

document.addEventListener('pointerover', function (e) {
  const el = targetOf(e.target);
  if (!el || el === owner) return;
  schedule(el);
});

document.addEventListener('pointerout', function (e) {
  const el = targetOf(e.target);
  if (!el) return;
  // 在同一个按钮的子图标之间挪动不算移出
  if (e.relatedTarget && el.contains(e.relatedTarget)) return;
  hide();
});

// 按下、滚动、Esc、窗口失焦都立刻收——跟着旧位置悬空的气泡比没有更碍事
document.addEventListener('pointerdown', hide, true);
document.addEventListener('scroll', hide, true);
document.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });
window.addEventListener('blur', hide);
window.addEventListener('resize', hide);

// 键盘聚焦也给提示。鼠标点击产生的 focus 不该弹，所以只在 :focus-visible 时出
document.addEventListener('focusin', function (e) {
  const el = targetOf(e.target);
  if (!el) return;
  let visible = false;
  try { visible = el.matches(':focus-visible'); } catch (err) { visible = false; }
  if (visible) show(el);
});
document.addEventListener('focusout', hide);
})(window.Garden);
