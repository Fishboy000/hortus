window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右键菜单外壳：定位 / 键盘 / 关闭 / 事件委托。菜单内容由各菜单模块产出：
//   { id, label, icon, key, disabled, why, danger, run } 或 { sep: true }
// 只在 bind() 传入的宿主上拦默认菜单 —— 正文区不拦，编辑器里的复制/粘贴照旧。

const { el } = G.ui;

let menu = null;
let items = [];
let hot = -1;
let markEl = null;
const bound = new WeakSet();

function init() {
  document.addEventListener('mousedown', onDocDown, true);
  window.addEventListener('blur', close);
  window.addEventListener('resize', close);
}

/* build(event) 返回 { items, mark } 或直接返回 items 数组；mark 是要高亮的行 */
function bind(target, build) {
  if (!target || bound.has(target)) return;
  bound.add(target);
  target.addEventListener('contextmenu', (event) => {
    event.preventDefault();
    const res = build(event);
    const list = Array.isArray(res) ? res : (res && res.items);
    if (!list || !list.length) return;
    open(list, event.clientX, event.clientY, (res && res.mark) || null);
  });
  target.addEventListener('scroll', close, true);
}

function isOpen() {
  return !!menu;
}

function open(list, x, y, mark) {
  close();
  items = list;
  markEl = mark;
  if (markEl) markEl.classList.add('ctx-on');

  menu = el('div', 'ctx');
  menu.tabIndex = -1;
  menu.setAttribute('role', 'menu');
  menu.addEventListener('contextmenu', (event) => event.preventDefault());
  items.forEach((item, i) => {
    if (item.sep) {
      menu.appendChild(el('div', 'ctx-sep'));
      return;
    }
    const row = el('div', `ctx-item${item.disabled ? ' off' : ''}${item.danger ? ' danger' : ''}`);
    row.dataset.i = i;
    row.setAttribute('role', 'menuitem');
    if (item.disabled) row.setAttribute('aria-disabled', 'true');
    const ci = el('span', 'ci');
    G.icons.fill(ci, item.icon || '', 14);
    row.appendChild(ci);
    row.appendChild(el('span', 'cl', item.label));
    if (item.key) row.appendChild(el('span', 'ck', String(item.key)));
    if (item.disabled) row.title = item.why || '';
    row.addEventListener('mouseenter', () => setHot(i));
    row.addEventListener('click', () => fire(i));
    menu.appendChild(row);
  });
  document.body.appendChild(menu);
  /* 弹层之上也要能出菜单（全部对话面板里右键某一行）：--z-menu(95) 低于
     --z-dialog(96)，不提层就会被遮罩盖住——看得见、点不到。
     必须排除 [hidden]：快捷记录的遮罩关掉后仍留在 DOM 里复用，按存在与否判断
     会让之后的每个右键菜单都白白抬到弹层之上。 */
  if (document.querySelector('.ctxdlg-mask:not([hidden])')) menu.classList.add('ctx-above');
  place(x, y);
  menu.focus();
  setHot(firstEnabled());
  document.addEventListener('keydown', onKey, true);
}

/* 贴鼠标出，再夹进视口：右/下不够就翻到另一侧 */
function place(x, y) {
  const box = menu.getBoundingClientRect();
  const gap = 6;
  const left = x + box.width + gap > window.innerWidth ? Math.max(gap, x - box.width) : x;
  const top = y + box.height + gap > window.innerHeight ? Math.max(gap, y - box.height) : y;
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
}

function close() {
  if (!menu) return;
  menu.remove();
  menu = null;
  items = [];
  hot = -1;
  /* 注意：mousedown 的常驻监听由 init() 挂，这里绝不能摘——
     摘掉就会出现「第一次点空白能关，第二次起关不掉」（2026-10-28 实测 bug）。
     它内部有 `if (menu && ...)` 兜底，菜单不在时是空转。 */
  document.removeEventListener('keydown', onKey, true);
  if (markEl) markEl.classList.remove('ctx-on');
  markEl = null;
}

function firstEnabled() {
  return items.findIndex((it) => !it.sep && !it.disabled);
}

function setHot(i) {
  hot = i;
  if (!menu) return;
  menu.querySelectorAll('.ctx-item').forEach((row) => {
    row.classList.toggle('hot', Number(row.dataset.i) === i);
  });
}

function moveHot(step) {
  if (!items.length) return;
  let i = hot;
  for (let n = 0; n < items.length; n += 1) {
    i = (i + step + items.length) % items.length;
    const it = items[i];
    if (it && !it.sep && !it.disabled) {
      setHot(i);
      return;
    }
  }
}

function fire(i) {
  const it = items[i];
  if (!it || it.sep || it.disabled) return;
  close();
  if (it.run) it.run();
}

function onKey(event) {
  if (!menu) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();       // 菜单吃掉 Esc，别让 app-keys 的「返回上一级」跟着跳
    close();
  } else if (event.key === 'ArrowDown') {
    event.preventDefault();
    moveHot(1);
  } else if (event.key === 'ArrowUp') {
    event.preventDefault();
    moveHot(-1);
  } else if (event.key === 'Enter') {
    event.preventDefault();
    fire(hot);
  }
}

/* 落在菜单外部的按下就关（右键别处会先关再开新的） */
function onDocDown(event) {
  if (menu && !menu.contains(event.target)) close();
}

G.ctxmenu = { init, bind, open, close, isOpen };
})(window.Garden);
