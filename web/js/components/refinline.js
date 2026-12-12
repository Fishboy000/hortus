window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 当前层的「引用」组：只认 referenced_node_ids——右键「添加到其他列表（引用）」
// 挂进来的节点。正文里的 [[双链]] 是另一套（via=link），不在这里成行。
// 归属跟 currentId，与树内附件组同一条层内口径：根层与标签筛选态不画；
// 默认只露 5 行，组折叠 / 铺开状态按节点记在 sessionStorage，重启回收起。

const { api } = G.api;
const store = G.store;
const { el, toast, ICONS } = G.ui;

const PREVIEW = 5;
const COLLAPSE_KEY = 'dg-ref-inline-collapsed';
const OPEN_KEY = 'dg-ref-inline-open';

let lastOpts = null;
const closing = new Set();                        // 正在收起动画里的组（class 要等播完才落定）

/* 从引用行进入的节点，把引用方当成它的父级：面包屑显示「引用方 / 节点」，
   返回上一级也回到引用方，而不是它的真实主归属。只对这一次进入有效。 */
let navOrigin = null;

function setNavOrigin(childId, parentId) {
  navOrigin = { childId, parentId };
}

function navParentOf(id) {
  return navOrigin && navOrigin.childId === id ? navOrigin.parentId : undefined;
}

/* 面包屑与层级深度按虚拟父级走；没有来源上下文时退回真实父级 */
function parentOf(id, fallback) {
  const virtual = navParentOf(id);
  return virtual !== undefined ? virtual : (fallback ? fallback.get(id) : undefined);
}

/* 当前层换到别处，这一次「引用进入」的来源上下文即刻作废。
   父级也要放过：从白板层级退出时 navigate 先清 wbLevel 再 setCurrent(子节点)，
   中间那一刻 current 还停在父级上，认成「换层了」就把面包屑的来源整段抹掉。 */
store.subscribe(() => {
  const current = store.get().currentId;
  if (navOrigin && current !== navOrigin.childId && current !== navOrigin.parentId) {
    navOrigin = null;
  }
});

/* 当前层挂了哪些引用节点（去重、跳过自引用与已删除的悬空 id）。
   引用也是这一层的阅读内容，按与树行相同的观感排：星标优先、再按名称（数字按数值比，
   日期前缀能顺着走）。不复用挂入顺序——那会和上面的子项排不到一起。 */
function refsOf(state) {
  const id = state && state.wbLevel ? state.wbLevel.attId : state && state.currentId;
  if (id === null || id === undefined) return [];
  const owner = state.wbLevel ? store.whiteboardOf(id) : store.nodeOf(id);
  const ids = owner && Array.isArray(owner.referenced_node_ids) ? owner.referenced_node_ids : [];
  const seen = new Set();
  const out = [];
  for (const refId of ids) {
    if (refId === id || seen.has(refId)) continue;
    seen.add(refId);
    const node = store.nodeOf(refId);
    if (node) out.push(node);
  }
  out.sort((a, b) => (Number(b.is_starred) - Number(a.is_starred))
    || String(a.name || '').localeCompare(String(b.name || ''), 'zh-Hans-CN', { numeric: true }));
  return out;
}

function render(treeEl, state, opts) {
  if (opts) lastOpts = opts;
  const id = state.wbLevel ? state.wbLevel.attId : state.currentId;
  if (id === null || id === undefined) return;      // 根层没有归属节点
  if (state.activeTags.length) return;              // 标签结果是跨层的，不插组
  const refs = refsOf(state);
  if (!refs.length) return;                         // 没有引用：树保持原样
  const empty = treeEl.querySelector('.list-empty:not(.failcard)');
  if (empty) empty.remove();                        // 有引用就不该说「此文件夹为空」

  const collapsed = isCollapsed();
  const group = el('div', `ref-group${collapsed ? ' collapsed' : ''}`);
  group.dataset.node = String(id);
  const rows = el('div', 'ref-rows');
  const ownerId = id;                               // store 的键是数字 id，别先转成字符串

  const chev = el('span', 'chev', collapsed ? '▸' : '▾');
  const all = el('button', 'att-showall', isOpen(ownerId) ? '收起' : '显示全部');
  all.type = 'button';
  all.hidden = refs.length <= PREVIEW;
  all.title = isOpen(ownerId) ? `只露出前 ${PREVIEW} 个` : '展开这一层的全部引用';
  all.addEventListener('click', (event) => {
    event.stopPropagation();                        // 别让组头的收起/展开跟着触发
    toggleRows(rows, all, ownerId);
  });

  const bar = el('div', 'att-group-head ref-group-head');
  bar.append(chev, el('span', 'ref-label', '引用'), el('span', 'gcount', String(refs.length)), all);
  bar.addEventListener('click', () => toggle(group, chev));
  group.append(bar, rows);
  treeEl.appendChild(group);

  paint(rows, refs, id, opts || lastOpts || {});
  paintRows(rows, all, ownerId);
}

function isCollapsed() {
  return G.persist.readSession(COLLAPSE_KEY, '0') === '1';
}

function toggle(group, chev) {
  const rows = group.querySelector('.ref-rows');
  if (!rows) return;
  // 收起到一半又点一下 = 重新展开（与附件组、树行同一套口径）
  const reopening = closing.has(group);
  const collapsed = !group.classList.contains('collapsed') && !reopening;
  G.persist.writeSession(COLLAPSE_KEY, collapsed ? '1' : '0');
  chev.textContent = collapsed ? '▸' : '▾';
  if (collapsed) closing.add(group);
  else closing.delete(group);
  G.inlineanim.fold(rows, (on) => group.classList.toggle('collapsed', on), collapsed,
    () => { if (collapsed) closing.delete(group); });
}

/* 展开状态按节点记：刷新还在，重启软件就没了 */
function openIds() {
  try {
    return new Set(JSON.parse(G.persist.readSession(OPEN_KEY, '[]')));
  } catch (err) {
    return new Set();
  }
}

function isOpen(id) {
  return openIds().has(String(id));
}

function setOpen(id, open) {
  const ids = openIds();
  if (open) ids.add(String(id));
  else ids.delete(String(id));
  G.persist.writeSession(OPEN_KEY, JSON.stringify([...ids]));
}

function toggleRows(rows, btn, id) {
  const open = !isOpen(id);
  setOpen(id, open);
  paintRows(rows, btn, id, true);                 // 用户点的，播动画；首帧 / 重画不播
}

/* 只切显示：收起时 CSS 藏掉第 6 行以后（有过滤词时全露，保证能搜到）。
   animate = 用户点的这一次：只动高度，不淡入淡出（前 5 行本来就在，整块淡出会闪）。 */
function paintRows(rows, btn, id, animate) {
  const open = isOpen(id);
  const set = (on) => rows.classList.toggle('folded', on);
  if (animate) G.inlineanim.fold(rows, set, !open);
  else { G.inlineanim.cancel(rows); set(!open); }
  if (!btn) return;
  btn.textContent = open ? '收起' : '显示全部';
  btn.title = open ? `只露出前 ${PREVIEW} 个` : '展开这一层的全部引用';
}

function paint(rows, refs, ownerId, opts) {
  rows.textContent = '';
  for (const node of refs) rows.appendChild(row(node, ownerId, opts));
  applyFilter(rows);                                // 刷新发生在过滤态时，新行也得先藏好
}

/* 树里的过滤是后置的：重新贴进来的行要自己补一次 */
function applyFilter(rows) {
  const q = String(store.get().filterQ || '').trim().toLowerCase();
  rows.classList.toggle('has-q', !!q);
  if (!q) return;
  for (const node of rows.querySelectorAll('.node')) {
    node.style.display = String(node.dataset.name || '').toLowerCase().includes(q) ? '' : 'none';
  }
}

function row(node, ownerId, opts) {
  const row = el('div', 'node ref-inline-row');
  row.dataset.id = node.id;
  row.dataset.type = node.type;
  row.dataset.name = node.name;
  row.tabIndex = 0;
  if (node.id === store.get().selectedId) row.classList.add('active');
  row.title = `「${nameOf(ownerId)}」引用清单里的一条 · 不在本文件夹内 · 右键可移除`;
  row.append(...rowParts(node));
  wireRow(row, node, ownerId, opts);
  return row;
}

/* 行内元素：与树行同一套（缩进占位 + 同一个文件夹图标 + 名字），
   只靠行尾的「引用」小签说明来源；锁 / 星 / 附件数 / 子项数照常。 */
function rowParts(node) {
  const chev = el('span', 'chev');                  // 占位，保持与树行相同的缩进
  chev.style.visibility = 'hidden';
  const ico = el('span', 'ico');                    // 不复用 🔗：引用也是同一类文章
  ico.innerHTML = ICONS.folder;
  const parts = [chev, ico, el('span', 'name', node.name)];
  if (node.is_encrypted) {
    const lock = el('span', 'lock-ico', '🔒');
    lock.title = '已加密';
    parts.push(lock);
  }
  if (node.is_starred) parts.push(el('span', 'star', '★'));
  const atts = store.attachmentCountOf ? store.attachmentCountOf(node.id) : 0;
  if (atts) {
    const badge = el('span', 'att-badge', `📎${atts}`);
    badge.title = `${atts} 个附件`;
    parts.push(badge);
  }
  const kids = (node.children || []).length;
  if (kids) parts.push(el('span', 'count', String(kids)));
  parts.push(el('span', 'ref-tag', '引用'));
  return parts;
}

/* 进入引用节点：先记下引用方，再走常规「进入」——面包屑与返回都按这条虚拟父级算。
   白板层级里引用方是白板，虚拟父级要取它的归属节点（attId 不是节点，面包屑会断链）。
   同时留一张一次性回执：从这块白板进的笔记，返回到归属节点时把画布挂回去。 */
function enterRef(node, ownerId, opts) {
  const wb = store.get().wbLevel;
  setNavOrigin(node.id, wb ? wb.nodeId : ownerId);
  if (wb && G.whiteboard && G.whiteboard.expectReturn) {
    G.whiteboard.expectReturn(wb.attId, wb.nodeId, node.id);
  }
  if (opts.onEnter) opts.onEnter(node.id);
}

/* 白板层级里的单击只做高亮，不换正文。
   常规层级「单击 = 选中 + 预览正文」没问题，但这一层挂在白板上：换正文要走
   `canLeave` → 把 .canvas 存盘并拆掉画布，于是点一下引用行整块白板就没了，
   而且 currentId 不变（select 不动层级），面包屑上那块还带 current 类点不回去 ——
   界面就卡成「左树还在白板节点下、正文已经是那篇笔记」。双击才是进入。 */
function highlightOnly(node) {
  store.setSelected(node.id);
  if (G.shell && G.shell.view && G.shell.view.refreshActive) G.shell.view.refreshActive();
  if (G.appside && G.appside.refreshStar) G.appside.refreshStar();
}

function wireRow(row, node, ownerId, opts) {
  row.addEventListener('click', (event) => {
    if (store.get().wbLevel) {
      // Ctrl/Shift 多选照旧（只动高亮），其余一律只高亮
      if (event.ctrlKey || event.metaKey || event.shiftKey) {
        if (G.nodemulti) G.nodemulti.pick(node, event);
        return;
      }
      if (G.nodemulti) G.nodemulti.only(node.id);
      return highlightOnly(node);
    }
    if (opts.onSelect) opts.onSelect(node, event);
  });
  row.addEventListener('dblclick', () => enterRef(node, ownerId, opts));
  row.addEventListener('mouseenter', () => opts.onHover && opts.onHover(node, row));
  row.addEventListener('mouseleave', () => opts.onLeave && opts.onLeave());
  row.addEventListener('contextmenu', (event) => {
    event.preventDefault();
    event.stopPropagation();                        // 树容器自己的菜单会按 .node 抢，别让它接管
    askRemove(node, ownerId);
  });
  row.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const next = G.ui.focusAdjacentRow(row, event.key === 'ArrowDown' ? 1 : -1);
      const picked = next && next.dataset.id !== undefined
        ? store.nodeOf(Number(next.dataset.id)) : null;
      if (picked && opts.onSelect) opts.onSelect(picked);
      return;
    }
    if (event.key !== 'Enter') return;
    event.preventDefault();
    enterRef(node, ownerId, opts);
  });
}

/* 右键移除：只从这一层的清单里摘掉，节点本身、它在别处的位置都不动 */
function askRemove(node, ownerId) {
  // 白板层级交给层级自己做：它还要连带删画布上那张卡，两栏的确认话术也得一致
  if (store.get().wbLevel && G.wbLevel) {
    return G.wbLevel.askRemove('node', node.id, node.name, node.name);
  }
  G.ctxmenuDialog.open({
    title: '移除引用',
    okText: '移除引用',
    hint: `从「${nameOf(ownerId)}」的引用清单移除「${node.name}」？`,
    onOk: async (close) => {
      close();
      const res = await api.refRemove(node.id, ownerId).catch(() => null);
      if (!res) return;
      if (!res.changed) return toast('这条引用已经不在了');
      toast(`已从「${nameOf(ownerId)}」移除对「${node.name}」的引用`);
      G.refinline.remove(ownerId, node.id);
    },
  });
}

/* 写操作成功后让内存与左树跟上：owner 是清单所属节点，refId 是清单里的那一项。 */
function add(ownerId, refId) {
  store.addReferenced(ownerId, refId);
  refresh();
  syncOpenViews(ownerId, refId);
}

function remove(ownerId, refId) {
  store.removeReferenced(ownerId, refId);
  refresh();
  syncOpenViews(ownerId, refId);
  if (G.graphview) G.graphview.invalidate();
}

/* 正文正显示 owner 时它的出链变了；正显示 ref 时它的反链变了。只刷对得上的那一侧。 */
function syncOpenViews(ownerId, refId) {
  const openId = G.editView && G.editView.openId ? G.editView.openId() : null;
  if (openId === null || openId === undefined || !G.rightpanel) return;
  if (String(openId) === String(ownerId) && G.rightpanel.renderOutlinks) {
    G.rightpanel.renderOutlinks(store.nodeOf(ownerId));
  }
  if (String(openId) === String(refId) && G.rightpanel.renderBacklinks) {
    G.rightpanel.renderBacklinks(store.nodeOf(refId));
  }
}

/* 重建当前层的引用组（只重建组，不重画整棵树） */
function refresh() {
  const treeEl = G.shell && G.shell.dom && G.shell.dom.tree;
  if (!treeEl) return;
  treeEl.querySelectorAll('.ref-group').forEach((group) => group.remove());
  render(treeEl, store.get(), lastOpts);
}

function nameOf(id) {
  const wb = store.whiteboardOf(id);
  if (wb) return wb.name;
  const node = store.nodeOf(id);
  return node && node.name ? node.name : '当前层';
}

G.refinline = { render, refresh, refsOf, add, remove, navParentOf, parentOf };
})(window.Garden);
