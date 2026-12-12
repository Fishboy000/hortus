window.Garden = window.Garden || {};
(function (G) {
'use strict';
// UI 小工具：toast / 转义 / 数字格式化 / DOM helper。无业务逻辑。

let toastTimer = 0;

function toast(message, ms = 1600) {
  const node = document.getElementById('toast');
  if (!node) return;
  node.textContent = message;
  node.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove('show'), ms);
}

/* 页面浮层（设置 / AI 助手 / 快捷记录…）开合时通知宿主。
   内置浏览器是独立的原生窗口，永远盖在页面 DOM 之上；不报这一声，抽屉与遮罩
   就被压在底下，表现为「点了没反应」。按 key 计数：浮层叠着开时，关掉一个
   不该把浏览器掀回来。 */
const overlayKeys = new Set();
let overlayOn = false;

function overlayHold(key, on) {
  if (on) overlayKeys.add(key);
  else overlayKeys.delete(key);
  const next = overlayKeys.size > 0;
  if (next === overlayOn) return;
  overlayOn = next;
  if (typeof window.hostOverlay === 'function') window.hostOverlay(next);
}

/* 让位（dock）：浮层不把网页压下去，只请宿主把网页收窄、让出右侧一条继续显示
   （AI 助手抽屉 / 收藏夹侧栏）。压层会把整块网页掀掉、只留 #browserStage 的空白
   占位，能看见页面时就不要用 overlayHold。
   与 overlayHold 是两套状态，可同时存在；多个来源同时要位时取最大宽度，最后
   一个退场才还回整窗——各持一份状态，后开的那个不会把先开的宽度抹成 0。
   没有宿主桥（浏览器里直接打开应用页）时与 overlayHold 一样是空操作。 */
const dockKeys = new Map();
let dockWidth = -1;

function dockHold(key, width) {
  const w = Math.max(0, Number(width) || 0);
  if (w > 0) dockKeys.set(key, w);
  else dockKeys.delete(key);
  let max = 0;
  dockKeys.forEach((v) => { if (v > max) max = v; });
  if (max === dockWidth) return;       // 宽度没变就别折腾宿主重铺
  dockWidth = max;
  if (typeof window.hostDock === 'function') window.hostDock(max > 0, max);
}

// 必须连引号一起转义：markdown.js 把渲染结果拼进属性（data-wiki / href / src），
// 只挡 & < > 时正文里的一个 " 就能逃出属性、挂上 onmouseover。
function esc(str) {
  return String(str === undefined || str === null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/* 与 demo 的 fmt() 一致：万位以上折成「x.x万」 */
function fmt(n) {
  const num = Number(n) || 0;
  return num >= 10000 ? `${(num / 10000).toFixed(1)}万` : num.toLocaleString();
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function clear(node) {
  while (node && node.firstChild) node.removeChild(node.firstChild);
}

function debounce(fn, wait) {
  let timer = 0;
  const wrapped = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
  wrapped.cancel = () => clearTimeout(timer);
  return wrapped;
}

/* 绑事件前先确认元素在。缺一个按钮不该让整段装配报废：browser.js::wire() 的私有
   on() 就是因为 $('bBm') 为 null 抛 TypeError，后面 document 上的外链接管与
   ResizeObserver 全没装上，表现成「点链接没反应」而控制台只有一行报错。
   这里给装配层各文件提供同口径的共享版；只按 id，不接选择器 / options。 */
function on(id, ev, fn) {
  const node = document.getElementById(id);
  if (node) node.addEventListener(ev, fn);
  return node;
}

/* 图标：与 demo 完全相同的 16x16 SVG（颜色取自 demo 原值） */
const ICONS = {
  folder: '<svg width="13" height="13" viewBox="0 0 16 16" fill="none"><path d="M1.5 3.5A1.5 1.5 0 013 2h3l1.5 1.5H14A1.5 1.5 0 0115.5 5v7A1.5 1.5 0 0114 13.5H3A1.5 1.5 0 011.5 12V3.5z" fill="#d0a24c"/></svg>',
  note: '<svg width="13" height="13" viewBox="0 0 16 16" fill="none"><path d="M4 1.5h8A1.5 1.5 0 0113.5 3v10A1.5 1.5 0 0112 14.5H4A1.5 1.5 0 012.5 13V3A1.5 1.5 0 014 1.5z" fill="#8f8d86"/></svg>',
  home: '<svg width="13" height="13" viewBox="0 0 16 16" fill="none"><path d="M8 2l6 5v6.5a.5.5 0 01-.5.5h-3.5v-5h-4v5H2.5a.5.5 0 01-.5-.5V7l6-5z" fill="#8f8d86"/></svg>',
};

/* ↑↓ 在同一个列表里移动焦点（折叠起来的行不算，disabled 的也不算）。
   返回下一个可聚焦的行，到边界返回 null。树和左栏的历史/收藏共用。 */
function focusAdjacentRow(row, delta) {
  const scope = (row.closest && row.closest('#tree, #recentList, #favList')) || document;
  const rows = Array.from(scope.querySelectorAll('.node, .side-row'))
    .filter((item) => item.offsetParent !== null && !item.classList.contains('off'));
  const index = rows.indexOf(row);
  if (index < 0) return null;
  const next = rows[index + delta];
  if (!next) return null;
  next.focus();
  return next;
}

/* 失败态占位卡：「这次没取到」和「真的没有」必须长得不一样，否则请求失败会被
   读成一句假话（回收站是空的 / 没有附件）。className 传宿主空态自己的类名
   （side-empty / trash-empty / list-empty / rp-empty），卡片沿用它的位置和字号。 */
function failCard(opts) {
  const o = opts || {};
  const box = el('div', `${o.className || 'side-empty'} failcard`);
  box.appendChild(el('b', '', o.text || '没有取到数据'));
  if (o.hint) box.appendChild(el('div', 'failcard-hint', o.hint));
  if (o.onRetry) {
    const btn = el('button', 'failcard-retry', '重试');
    btn.type = 'button';
    btn.addEventListener('click', () => {
      btn.disabled = true;
      Promise.resolve(o.onRetry())
        .catch(() => {})
        .then(() => { btn.disabled = false; });
    });
    box.appendChild(btn);
  }
  return box;
}

/* 操作进行中：锁住这一片的按钮、把点中的那个换成「删除中…」，返回撤销函数。
   系统回收站要扫盘，一次能走十几秒；不给反馈，用户会以为没点上、反复点。 */
function busyScope(scope, btn, label) {
  const host = scope || btn;
  if (!host) return () => {};
  const buttons = host.tagName === 'BUTTON' ? [host] : Array.from(host.querySelectorAll('button'));
  const olds = buttons.map((b) => [b, b.textContent, b.disabled]);
  buttons.forEach((b) => { b.disabled = true; });
  if (btn) btn.textContent = label;
  host.classList.add('busy');
  return () => {
    olds.forEach(([b, text, disabled]) => {
      b.disabled = disabled;
      b.textContent = text;
    });
    host.classList.remove('busy');
  };
}

/* 「N 字」统一口径：按渲染后的可见正文计数——汉字/假名/韩文逐字，英文与数字按词；
   Markdown 语法、链接地址与空白都不计。 */
function bodyChars(text) {
  const src = String(text || '');
  if (!src.trim()) return 0;
  const html = G.markdown ? G.markdown.renderMarkdown(src) : src;
  const plain = html.replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
  const cjk = (plain.match(/[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g) || []).length;
  return cjk + (plain.match(/[A-Za-z0-9]+/g) || []).length;
}

G.ui = { toast, esc, fmt, el, clear, debounce, on, ICONS, focusAdjacentRow, failCard, bodyChars,
  busyScope, overlayHold, dockHold };
})(window.Garden);
