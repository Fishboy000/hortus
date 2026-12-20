window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 预览区（文件夹概览 / 子项折叠条）的子节点按钮：显示仍是原来的 .chip 胶囊（docview.js::chipsHTML），
// 功能与动效跟左树树行对齐——单击预览并让树跟到父层（带与树行相同的滑入动效）、
// 双击 / Enter 进入、Ctrl/Shift 多选、悬停卡、右键菜单、↑↓ 列内移焦点。
// 事件委托挂在正文容器上，innerHTML 重画后不用重新绑。

const store = G.store;
const { esc } = G.ui;
const SEL = '.fo-chips .chip';

function rowsHTML(node) {
  const kids = node.children || [];
  const shown = kids.slice(0, 24);
  let chips = '';
  for (const kid of shown) {
    chips += `<span class="chip" role="button" tabindex="0" data-id="${kid.id}">${esc(kid.name)}</span>`;
  }
  return chips + (kids.length > shown.length
    ? `<span class="chip-more">… 还有 ${kids.length - shown.length} 项</span>` : '');
}

function rowOf(target) {
  return target && target.closest ? target.closest(SEL) : null;
}

function nodeOf(row) {
  return store.nodeOf(Number(row.dataset.id));
}

function paintSel(host) {
  const m = G.nodemulti;
  const on = !!(m && (m.size() > 1 || !m.has(store.get().selectedId)));
  if (!host || !host.querySelectorAll) return;
  host.querySelectorAll(SEL).forEach((row) => {
    row.classList.toggle('sel', on && m.has(Number(row.dataset.id)));
  });
}

function onActivate(host, event, handlers) {
  const row = rowOf(event.target);
  const node = row && nodeOf(row);
  if (!node) return;
  if (event.ctrlKey || event.metaKey || event.shiftKey) {
    if (G.nodemulti) G.nodemulti.pick(node, event);
    paintSel(host);
    return;
  }
  if (G.nodemulti) G.nodemulti.only(node.id);
  handlers.onSelect(node, event);      // 同步段先把 selectedId 换成新行，再按新主选中补 .sel
  paintSel(host);
}

function onDblClick(event, handlers) {
  const row = rowOf(event.target);
  const node = row && nodeOf(row);
  if (node) handlers.onEnter(node.id);
}

function onContext(host, event) {
  const row = rowOf(event.target);
  const node = row && nodeOf(row);
  if (!node || !G.ctxmenu || !G.ctxmenuNode) return;
  event.preventDefault();
  event.stopPropagation();
  if (G.nodemulti && G.nodemulti.size() > 1 && G.nodemulti.has(node.id)) {
    G.ctxmenu.open(G.ctxmenuNodes.items(G.nodemulti.nodes()), event.clientX, event.clientY, row);
    return;
  }
  if (G.nodemulti) G.nodemulti.only(node.id);
  paintSel(host);
  G.ctxmenu.open(G.ctxmenuNode.items(node), event.clientX, event.clientY, row);
}

function onOver(event) {
  const row = rowOf(event.target);
  if (!row || (event.relatedTarget && row.contains(event.relatedTarget))) return;
  const node = nodeOf(row);
  const act = G.appside && G.appside.sidebarActions;
  if (node && act) act.onHover(node, row);
}

function onOut(event) {
  const row = rowOf(event.target);
  if (!row || (event.relatedTarget && row.contains(event.relatedTarget))) return;
  const act = G.appside && G.appside.sidebarActions;
  if (act) act.onLeave();
}

function onKey(host, event, handlers) {
  const row = rowOf(event.target);
  if (!row) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    const rows = Array.from(host.querySelectorAll(SEL));
    const next = rows[rows.indexOf(row) + (event.key === 'ArrowDown' ? 1 : -1)];
    if (next) next.focus();
    return;
  }
  if (event.key !== 'Enter') return;
  event.preventDefault();
  const node = nodeOf(row);
  if (node) handlers.onEnter(node.id);
}

function bind(host, handlers) {
  if (!host || host.__foNodesBound) return;
  host.__foNodesBound = true;
  host.addEventListener('click', (event) => onActivate(host, event, handlers));
  host.addEventListener('dblclick', (event) => onDblClick(event, handlers));
  host.addEventListener('contextmenu', (event) => onContext(host, event));
  host.addEventListener('mouseover', (event) => onOver(event));
  host.addEventListener('mouseout', (event) => onOut(event));
  host.addEventListener('keydown', (event) => onKey(host, event, handlers));
}

G.previewnodes = { rowsHTML, bind };
})(window.Garden);