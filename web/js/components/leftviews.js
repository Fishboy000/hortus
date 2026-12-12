window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 左栏的「最近访问」「收藏」两个视图。树视图在 components/sidebar.js。
// 只读 store，点击/双击通过回调交给 views/edit.js —— 与树视图保持同一套语义：
// 单击打开（预览），双击回到树里定位。

const store = G.store;
const { el, ICONS, focusAdjacentRow } = G.ui;

const RECENT_LIMIT = 10;   // 没有传入条数时的默认值；实际值来自设置（max_recent_nodes）

function icon() {
  return ICONS.folder;      // 不分类型：左栏统一一个图标（2026-10-28 拍板）
}

function tail(path) {
  if (!path || !path.length) return '根目录';
  return path.slice(-2).join(' / ');
}

/* 选中会让列表重渲染（行被换掉），焦点得按 id 找回来，否则 ↑↓ 只走一步就丢焦点。
   做法：记下 id，等这次渲染把行建好再聚焦（轮询撑不过异步 detail 的耗时）。 */
let pendingFocusId = null;

function applyPendingFocus(listEl) {
  if (pendingFocusId === null || !listEl) return;
  const hit = listEl.querySelector(`.side-row[data-id="${pendingFocusId}"]`);
  if (!hit) return;
  hit.focus();
  pendingFocusId = null;
}

function queueFocus(id) {
  pendingFocusId = id;
  setTimeout(() => { pendingFocusId = null; }, 1200);   // 没等到渲染就别留着抢焦点
}

function row(node, path, opts) {
  const box = el('div', 'side-row');
  box.dataset.id = node.id;
  box.tabIndex = 0;
  if (node.id === store.get().selectedId) box.classList.add('active');

  const ico = el('span', 'ico');
  ico.innerHTML = icon(node.type);
  box.appendChild(ico);
  box.appendChild(el('span', 'nm', node.name));

  const tag = el('span', 'path', tail(path));
  tag.title = path && path.length ? path.join(' / ') : '根目录';
  box.appendChild(tag);

  box.title = `${node.name} · ${tag.title}`;
  box.addEventListener('click', () => opts.onOpen(node));
  box.addEventListener('dblclick', () => opts.onEnter(node));
  box.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const next = focusAdjacentRow(box, event.key === 'ArrowDown' ? 1 : -1);
      const picked = next && store.nodeOf(Number(next.dataset.id));
      if (picked) {
        queueFocus(picked.id);
        opts.onOpen(picked);
      }
      return;
    }
    if (event.key === 'Enter') {
      event.preventDefault();
      opts.onOpen(node);
    }
  });
  return box;
}

function empty(host, title, hint) {
  const box = el('div', 'side-empty');
  box.appendChild(el('b', '', title));
  box.appendChild(document.createTextNode(hint));
  host.appendChild(box);
}

function setCount(node, n, unit) {
  if (node) node.textContent = n ? `${n} ${unit}` : '';
}

/* ---------------- 这一屏的顺序快照 ----------------
   在「历史浏览」里点开一条，底层照旧记一次「刚打开」（pushRecent + touchRecent），
   但如果当场按新顺序重画，行会当着人的面换位——刚想点第二条，它已经挪到第一位去了。
   所以顺序冻结在当前这一屏：谁点开都只换高亮，位置不动；切走再进来才按最新记录重排
   （app-side 进视图时调 resetOrder）。记录本身不受影响，换设备照样记得。 */
let orderIds = null;

function resetOrder() {
  orderIds = null;
}

/* 按快照排：快照里有的保持原位；快照之后才冒出来的排在最后——
   它是新打开的、本来就不在这一屏的顺序里，插到中间比放末尾更乱。 */
function freezeOrder(entries) {
  if (!orderIds) {
    orderIds = entries.map((item) => item.node.id);
    return entries;
  }
  const pool = new Map(entries.map((item) => [item.node.id, item]));
  const out = [];
  for (const id of orderIds) {
    const hit = pool.get(id);
    if (!hit) continue;                 // 已删 / 已不再展示：跳过，不占位
    pool.delete(id);
    out.push(hit);
  }
  for (const item of pool.values()) out.push(item);
  return out;
}

/* 最近访问：本机新打开的排最前，其后按库里 recent_nodes 的顺序；按 id 去重，条数由设置决定 */
function recentEntries(limit) {
  const state = store.get();
  const lib = state.recentLib || [];
  const libIds = new Set(lib.map((item) => item.id));
  const out = [];
  const seen = new Set();

  for (const item of state.recent) {
    if (seen.has(item.id) || libIds.has(item.id)) continue;
    const node = store.nodeOf(item.id);
    if (!node) continue;
    seen.add(item.id);
    out.push({ node, path: store.pathNames(item.id) });
  }
  for (const item of lib) {
    if (seen.has(item.id)) continue;
    const node = store.nodeOf(item.id);
    if (!node) continue;
    seen.add(item.id);
    out.push({ node, path: item.path || store.pathNames(item.id) });
  }
  return out.slice(0, limit);
}

function renderRecent(listEl, countEl, opts, limit) {
  if (!listEl) return;
  listEl.textContent = '';
  const cap = Number.isInteger(limit) ? limit : RECENT_LIMIT;
  const entries = recentEntries(cap);
  setCount(countEl, entries.length, '条');
  if (!entries.length) {
    empty(listEl, '还没有打开过笔记', '浏览过的节点会出现在这里');
    return;
  }
  for (const item of freezeOrder(entries)) listEl.appendChild(row(item.node, item.path, opts));
  applyPendingFocus(listEl);
}

function renderStarred(listEl, countEl, opts) {
  if (!listEl) return;
  listEl.textContent = '';
  const nodes = store.starredNodes();
  setCount(countEl, nodes.length, '个');
  if (!nodes.length) {
    empty(listEl, '还没有收藏', '打开一篇笔记，点标题右侧的 ☆ 加星');
    return;
  }
  const group = el('div', 'fav-group');
  const head = el('div', 'gtitle');
  head.appendChild(el('span', '', '★ 星标'));
  group.appendChild(head);
  for (const node of nodes) {
    group.appendChild(row(node, store.pathNames(node.id), opts));
  }
  listEl.appendChild(group);
  applyPendingFocus(listEl);
}

/* 选中项变化后同步高亮（不重渲染，避免列表跳动） */
function markActive() {
  const id = store.get().selectedId;
  document.querySelectorAll('.side-row').forEach((item) => {
    item.classList.toggle('active', Number(item.dataset.id) === id);
  });
}

G.leftviews = { renderRecent, renderStarred, markActive, resetOrder };
})(window.Garden);
