window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 「编辑标签…」弹层：把后端 tags_tree 直接铺成可勾选的多级列表。
// 每个节点自带 path，点谁就把谁加/减进该节点的 tags；保存走 api.setTags。

const { api } = G.api;
const store = G.store;
const { el, toast } = G.ui;

function open(node, handlers) {
  const chosen = new Set(node.tags || []);
  const ui = G.ctxmenuDialog.open({
    title: `编辑标签 · ${node.name}`,
    hint: '',
    okText: '保存',
    onOk: (close) => submit(node, chosen, close, handlers),
  });

  const tree = store.get().tagTree || [];
  if (!tree.length) ui.body.appendChild(el('div', 'ctxdlg-empty', '后端还没有任何标签'));
  else renderLevel(ui.body, tree, 1, chosen);
}

function submit(node, chosen, close, handlers) {
  const tags = Array.from(chosen);
  api.setTags(node.id, tags).then((res) => {
    if (!res) return;
    close();
    toast(tags.length ? `已保存 ${tags.length} 个标签` : '已清空标签');
    if (handlers && handlers.onSaved) handlers.onSaved(tags);
  });
}

function renderLevel(host, nodes, depth, chosen) {
  for (const item of nodes) {
    host.appendChild(tagRow(item, depth, chosen));
    if (item.children && item.children.length) renderLevel(host, item.children, depth + 1, chosen);
  }
}

function tagRow(item, depth, chosen) {
  const on = chosen.has(item.path);
  const row = el('div', `tagpick-row${on ? ' on' : ''}`);
  row.style.paddingLeft = `${8 + (depth - 1) * 16}px`;
  row.dataset.path = item.path;
  const box = el('span', 'box');
  if (on) G.icons.fill(box, 'check', 10);
  row.appendChild(box);
  row.appendChild(el('span', 'tn', item.name));
  if (item.count) row.appendChild(el('span', 'tc', String(item.count)));
  row.addEventListener('click', () => {
    if (chosen.has(item.path)) chosen.delete(item.path);
    else chosen.add(item.path);
    const now = chosen.has(item.path);
    row.classList.toggle('on', now);
    const boxEl = row.querySelector('.box');
    if (now) G.icons.fill(boxEl, 'check', 10);
    else boxEl.innerHTML = '';
  });
  return row;
}

G.ctxmenuTags = { open };
})(window.Garden);
