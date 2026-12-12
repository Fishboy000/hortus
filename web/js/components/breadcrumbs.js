window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 面包屑横条：家 / …ⁿ / 祖父 / 父 / 当前。家与 … 固定，尾窗常驻最近三级；
// 全链浮层在 crumbpath，层级链在 crumbchain，这里只管横条与开合时机。
const store = G.store;
const { el, clear, ICONS } = G.ui;

const TAIL = 3;          // 尾窗：祖父 / 父 / 当前
const OPEN_MS = 80;      // 悬停展开的缓冲，避免扫过时闪
const CLOSE_MS = 180;    // 离开后面板再留一会儿，够指针从 … 挪进面板

let box = null;
let opts = null;
let more = null;         // 当前这颗 …（重画即换）
let showTimer = 0;
let hideTimer = 0;

function bind(boxEl, options) {
  box = boxEl;
  opts = options || {};
  box.addEventListener('click', onClick);
  box.addEventListener('mouseover', onOver);
  box.addEventListener('mouseout', onOut);
  box.addEventListener('keydown', onKey);
  window.addEventListener('resize', close);
}

function render(state) {
  if (!box) return;
  close();
  clear(box);
  more = null;
  box.classList.toggle('tags', !!(state.activeTags && state.activeTags.length));
  if (state.activeTags && state.activeTags.length) paintTags(state);
  else paintPath(G.crumbchain.itemsOf(state));
  if (!state.activeTags || !state.activeTags.length) box.scrollLeft = 0;
}

function paintPath(items) {
  addHome();
  const cut = Math.max(0, items.length - TAIL);
  if (cut) addMore(cut);
  for (const item of items.slice(cut)) addCrumb(item);
}

function addHome() {
  const home = el('span', 'crumb home');
  home.innerHTML = ICONS.home;
  home.title = '返回根目录';
  home.dataset.id = '';
  box.appendChild(home);
}

function addMore(n) {
  box.appendChild(el('span', 'sep', '/'));
  more = el('span', 'crumb more');
  more.dataset.more = '1';
  more.tabIndex = 0;
  more.setAttribute('role', 'button');
  more.title = `展开完整层级（前面还有 ${n} 层）`;
  more.appendChild(el('span', 'cm-dot', '…'));
  more.appendChild(el('span', 'cm-n', String(n)));
  box.appendChild(more);
}

function addCrumb(item) {
  box.appendChild(el('span', 'sep', '/'));
  const crumb = el('span', `crumb${item.current ? ' current' : ''}`);
  if (item.id !== undefined && item.id !== null) crumb.dataset.id = item.id;
  if (item.wb !== undefined && item.wb !== null) crumb.dataset.wb = item.wb;
  crumb.dataset.name = item.name;
  crumb.title = item.name;
  crumb.appendChild(el('span', 'tx', item.name));
  box.appendChild(crumb);
}

function paintTags(state) {
  box.appendChild(el('span', 'crumb current', '按标签筛选'));
  for (const path of state.activeTags) {
    const chip = el('span', 'crumb', `${path} `);
    chip.insertAdjacentHTML('beforeend', G.icons.html('close', 11));
    chip.title = '点击移除';
    chip.dataset.tag = path;
    box.appendChild(chip);
  }
  const clearAll = el('span', 'crumb', '清除全部');
  clearAll.dataset.clear = '1';
  box.appendChild(clearAll);
  box.scrollLeft = box.scrollWidth;
}

function onClick(event) {
  const crumb = event.target.closest('.crumb');
  if (!crumb) return;
  if (crumb.dataset.more) return togglePath(crumb);
  if (crumb.classList.contains('current')) return;
  if (crumb.dataset.clear) return opts.clearTags && opts.clearTags();
  if (crumb.dataset.tag) return opts.toggleTag && opts.toggleTag(crumb.dataset.tag);
  opts.navigate(crumb.dataset.id === '' ? null : Number(crumb.dataset.id));
}

function onKey(event) {
  if (event.key !== 'Enter' && event.key !== ' ') return;
  const hit = event.target.closest && event.target.closest('.crumb.more');
  if (!hit) return;
  event.preventDefault();
  togglePath(hit);
}

function togglePath(anchor) {
  if (G.crumbpath.isOpen()) return close();
  openPath(anchor);
}

function onOver(event) {
  if (!more) return;
  const hit = event.target.closest('.crumb.more');
  if (!hit) return;
  cancelHide();
  if (G.crumbpath.isOpen()) return;
  clearTimeout(showTimer);
  showTimer = setTimeout(() => { if (more === hit) openPath(hit); }, OPEN_MS);
}

function onOut(event) {
  const hit = event.target.closest('.crumb.more');
  if (!hit || hit.contains(event.relatedTarget)) return;
  clearTimeout(showTimer);
  if (G.crumbpath.isOpen()) scheduleHide();
}

function scheduleHide() {
  clearTimeout(hideTimer);
  hideTimer = setTimeout(close, CLOSE_MS);
}

function cancelHide() {
  clearTimeout(hideTimer);
}

/* 拖拽中鼠标事件会被 pointermove 的 preventDefault 掐掉，由 treedrag / attachdrag
   每帧调这里：指针压到 … 就展开，面板行由 targetAt 当落点。 */
function hover(x, y) {
  if (!more || G.crumbpath.isOpen()) return;
  const r = more.getBoundingClientRect();
  if (x < r.left || x > r.right || y < r.top || y > r.bottom) return;
  openPath(more);
}

function openPath(anchor) {
  const items = G.crumbchain.itemsOf(store.get());
  if (!items.length) return;
  more = anchor;
  G.crumbpath.open(anchor, items, {
    countOf: (id) => store.childrenOf(id).length,
    onPick: (item) => opts.navigate(item.id),
    onEnter: cancelHide,
    onLeave: scheduleHide,
    onClosed: () => {
      clearTimeout(showTimer);
      clearTimeout(hideTimer);
      showTimer = 0;
      hideTimer = 0;
    },
  });
}

function close() {
  clearTimeout(showTimer);
  clearTimeout(hideTimer);
  showTimer = 0;
  hideTimer = 0;
  G.crumbpath.close();
}

/* 面包屑与浮层行统一成 { el, id, name }：id 为 null 只可能是家图标（根目录）。
   treedrop / attachdrag 靠这个把「拖到某一级」落在看得见的那一格上。 */
function targetAt(x, y) {
  for (const zone of [box, G.crumbpath.panelEl()]) {
    if (!zone) continue;
    const outer = zone.getBoundingClientRect();
    if (x < outer.left || x > outer.right || y < outer.top || y > outer.bottom) continue;
    for (const node of zone.querySelectorAll('.crumb, .cp-row')) {
      const r = node.getBoundingClientRect();
      if (x < r.left || x > r.right || y < r.top || y > r.bottom) continue;
      if (node.classList.contains('home')) return { el: node, id: null, name: '根目录' };
      const id = Number(node.dataset.id);
      if (!id) continue;
      return { el: node, id, name: node.dataset.name || '上一层' };
    }
  }
  return null;
}

G.breadcrumbs = { bind, render, close, hover, targetAt, isOpen: () => G.crumbpath.isOpen() };
})(window.Garden);
