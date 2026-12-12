window.Garden = window.Garden || {};
(function (G) {
'use strict';
const store = G.store;
const { el, clear } = G.ui;

// 标签下拉：三级（tag-l1 / tag-l2 / tag-l3），结构与 demo 一致。
// 计数取 tags_counts（命中节点数），tags_tree 自带的 count 是标签路径数，app.js 里覆盖。
// 展开状态是会话级：刷新还在、重启软件回到默认展开（G.persist.readSession）。

const EXPAND_KEY = 'dg-tag-expanded';
const tagExpanded = {};

function loadExpanded() {
  try {
    const raw = G.persist.readSession(EXPAND_KEY, '');
    Object.assign(tagExpanded, raw ? JSON.parse(raw) : {});
  } catch (err) {
    console.warn('[tags] 展开状态读取失败', err);
  }
}

function saveExpanded() {
  G.persist.writeSession(EXPAND_KEY, JSON.stringify(tagExpanded));
}

function isOpen(path, fallback) {
  return tagExpanded[path] === undefined ? fallback : tagExpanded[path] !== false;
}

function render(root, actions) {
  const state = store.get();
  const selected = state.activeTags;
  clear(root);
  root.appendChild(header(selected, actions));
  if (!state.tagTree.length) {
    root.appendChild(el('div', 'list-empty', '还没有任何标签'));
    return;
  }
  for (const l1 of state.tagTree) root.appendChild(level1(l1, selected, actions));
  const manage = el('div', 'tag-manage', '管理标签');
  manage.addEventListener('click', () => actions.onManage());
  root.appendChild(manage);
}

function header(selected, actions) {
  const head = el('div', 'tag-head');
  head.appendChild(el('span', 'tag-head-label',
    selected.length ? `已选 ${selected.length} 个 · 同时满足` : '按标签筛选'));
  if (selected.length) {
    const btn = el('span', 'tag-clear', '清除');
    btn.addEventListener('click', (event) => {
      event.stopPropagation();
      actions.onClear();
    });
    head.appendChild(btn);
  }
  return head;
}

/* 行骨架：caret 只管展开，行本身管筛选（父级也能直接选中） */
function rowFor(node, cls, selected, actions) {
  const row = el('div', cls);
  const hasKids = !!(node.children && node.children.length);
  const open = hasKids && isOpen(node.path, true);
  row.classList.toggle('open', open);
  row.classList.toggle('on', selected.includes(node.path));

  const caret = el('span', 'tcaret', hasKids ? (open ? '▾' : '▸') : '');
  if (!hasKids) caret.classList.add('ghost');
  if (hasKids) {
    caret.addEventListener('click', (event) => {
      event.stopPropagation();
      tagExpanded[node.path] = !open;
      saveExpanded();
      actions.onRerender();
    });
  }
  row.appendChild(caret);
  row.appendChild(el('span', 'tname', node.name));
  row.appendChild(el('span', 'tcnt', String(node.count == null ? 0 : node.count)));
  row.addEventListener('click', (event) => {
    event.stopPropagation();
    actions.onToggle(node.path);
  });
  return row;
}

function leafRow(node, selected, actions) {
  const row = el('div', 'tag-l3');
  row.classList.toggle('on', selected.includes(node.path));
  row.appendChild(el('span', 'tname', node.name));
  row.appendChild(el('span', 'tcnt', String(node.count == null ? 0 : node.count)));
  row.addEventListener('click', (event) => {
    event.stopPropagation();
    actions.onToggle(node.path);
  });
  return row;
}

function level1(node, selected, actions) {
  const wrap = el('div');
  wrap.appendChild(rowFor(node, 'tag-l1', selected, actions));
  if (node.children && node.children.length && isOpen(node.path, true)) {
    for (const l2 of node.children) wrap.appendChild(level2(l2, selected, actions));
  }
  return wrap;
}

function level2(node, selected, actions) {
  const sub = el('div', 'tag-sub');
  sub.appendChild(rowFor(node, 'tag-l2', selected, actions));
  if (node.children && node.children.length && isOpen(node.path, true)) {
    for (const l3 of node.children) sub.appendChild(leafRow(l3, selected, actions));
  }
  return sub;
}

G.tagpanel = { render, loadExpanded };
})(window.Garden);
