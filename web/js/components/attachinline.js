window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 当前层附件组（方案 A）：侧栏树末尾，跟随 currentId 展示这一层的附件。
// 归属跟 currentId；根层与标签筛选下不显示；默认只露 5 行，点「显示全部」铺开。
// 展开状态只记在本次运行里（sessionStorage），重启软件回到收起。
// 行带 .node + dataset.name：↑↓ 与层级过滤沿用 sidebar / ui 的既有实现。

const { api } = G.api;
const store = G.store;
const { el, failCard } = G.ui;

const PREVIEW = 5;                                // 收起时露出的行数
const CAP_HARD = 60;                              // 铺开后的行数上限：超过才退回附件总览
const COLLAPSE_KEY = 'dg-attach-inline-collapsed';
const OPEN_KEY = 'dg-attach-inline-open';
const STATE_LABEL = { relocated: '路径已变', ambiguous: '待认领', missing: '离线' };

let seq = 0;
const closing = new Set();                        // 正在收起动画里的组（class 要等播完才落定）
const watched = new WeakSet();                    // 已挂过尺寸 / 滚动监听的树容器

function render(treeEl, state) {
  const id = state.wbLevel ? state.wbLevel.attId : state.currentId;
  if (id === null || id === undefined) return;      // 根层没有归属节点
  if (state.activeTags.length) return;              // 标签结果是跨层的，不插组
  const wb = state.wbLevel && store.whiteboardOf(id);
  const count = wb ? wb.attachment_ids.length : store.attachmentCountOf(id);
  if (!count) return;                               // 没附件：树保持原样
  const empty = treeEl.querySelector('.list-empty:not(.failcard)');
  if (empty) empty.remove();                        // 有附件就不该说「此文件夹为空」

  const my = ++seq;
  const collapsed = isCollapsed();
  const group = el('div', `att-group${collapsed ? ' collapsed' : ''}`);
  group.dataset.node = String(id);
  const rows = el('div', 'att-rows');
  group.appendChild(head(count, group, rows, id));
  group.appendChild(rows);
  treeEl.appendChild(group);
  watchTree(treeEl);
  if (!collapsed) loadRows(id, rows, my);
}

/* 铺开时把行区撑到左栏树底（「新建 / 回收站」动作条上沿）：原来固定 46vh，
   窗口偏高时铺开后底部会空出一整块。可用高 = 树容器底边 − 树底部内边距 − 行区顶边。
   树被切走 / 隐藏（量到 0 高）时不写坏值，等它回来由 ResizeObserver 补算。 */
function fitRows(rows) {
  if (!rows || !rows.isConnected || !rows.closest) return;
  const treeEl = rows.closest('.tree');
  if (!treeEl || !treeEl.getBoundingClientRect) return;
  const box = treeEl.getBoundingClientRect();
  if (!box.height) return;
  const cs = window.getComputedStyle ? window.getComputedStyle(treeEl) : null;
  const pad = cs ? parseFloat(cs.paddingBottom) || 0 : 0;
  const avail = Math.floor(box.bottom - pad - rows.getBoundingClientRect().top);
  rows.style.setProperty('--att-rows-max', `${Math.max(0, avail)}px`);
}

/* 展开态的行区顶边会随树滚动 / 窗口改高 / 左栏切回树视图而变，顶边一动可用高就得重算 */
function refit(treeEl) {
  if (!treeEl || !treeEl.querySelectorAll) return;
  treeEl.querySelectorAll('.att-group:not(.collapsed) .att-rows:not(.folded)').forEach(fitRows);
}

/* 每个树容器只挂一次监听：自身滚动（组在屏外时滚下来再撑开）+ 尺寸变化（窗口 / 侧栏视图切换） */
function watchTree(treeEl) {
  if (!treeEl || watched.has(treeEl) || !treeEl.addEventListener) return;
  watched.add(treeEl);
  treeEl.addEventListener('scroll', () => refit(treeEl), { passive: true });
  if (typeof ResizeObserver === 'function') new ResizeObserver(() => refit(treeEl)).observe(treeEl);
  else window.addEventListener('resize', () => refit(treeEl));
}

function isCollapsed() {
  return G.persist.readSession(COLLAPSE_KEY, '0') === '1';
}

/* 重建当前层的附件组（引用新增/改挂后目标层多了一条，本地造不出完整行，只能重画组）。
   与 sidebar.refreshInlineAttachments 同效，但由附件模块自己持有，避免跨模块耦合。 */
function refresh() {
  const treeEl = G.shell && G.shell.dom && G.shell.dom.tree;
  if (!treeEl) return;
  treeEl.querySelectorAll('.att-group').forEach((g) => g.remove());
  render(treeEl, store.get());
}

/* 删除/摘引用后就地移除附件组里对应的一行，不重拉整个组。
   按 dataset.id 定位；删空则把整个附件组撤掉，组头计数与「显示全部」文案同步更新。 */
function dropItem(itemId) {
  const treeEl = G.shell && G.shell.dom && G.shell.dom.tree;
  if (!treeEl) return;
  const group = treeEl.querySelector('.att-group');
  if (!group) return;
  const row = group.querySelector(`.att-inline-row[data-attid="${itemId}"]`);
  if (!row) return;                         // 组里没有这一条
  row.remove();
  const remain = group.querySelectorAll('.att-inline-row');
  const gcount = group.querySelector('.att-group-head .gcount');
  if (gcount) gcount.textContent = String(remain.length);
  const more = group.querySelector('.att-more-row');
  if (more) more.remove();                  // 行数变了，旧的「其余 N 个」作废
  // 「显示全部」按钮：行数掉到预览上限以下就该藏起来
  const showall = group.querySelector('.att-showall');
  if (showall) showall.hidden = remain.length <= PREVIEW;
  if (!remain.length) group.remove();       // 删空了，整组撤掉
}

/* 展开状态按节点记在 sessionStorage：刷新还在，重启软件就没了 */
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

function head(count, group, rows, id) {
  const bar = el('div', 'att-group-head');
  bar.appendChild(el('span', 'chev', isCollapsed() ? '▸' : '▾'));
  const lab = el('span', '');
  lab.innerHTML = `${G.icons.html('clip', 13)} 附件`;
  bar.appendChild(lab);
  bar.appendChild(el('span', 'gcount', String(count)));
  const all = el('button', 'att-showall', isOpen(id) ? '收起' : '显示全部');
  all.type = 'button';
  all.hidden = count <= PREVIEW;
  all.title = isOpen(id) ? `只露出前 ${PREVIEW} 个` : '展开这一层的全部附件';
  all.addEventListener('click', (event) => {
    event.stopPropagation();                // 别让组头的收起/展开跟着触发
    toggleRows(rows, id);
  });
  bar.appendChild(all);
  bar.addEventListener('click', () => toggle(group));
  return bar;
}

function toggle(group) {
  const rows = group.querySelector('.att-rows');
  const chev = group.querySelector('.att-group-head .chev');
  if (!rows) return;
  // 收起到一半又点一下 = 重新展开（与树行的 closing 同一套口径：落定态仍记在 class 上）
  const reopening = closing.has(group);
  const collapsed = !group.classList.contains('collapsed') && !reopening;
  G.persist.writeSession(COLLAPSE_KEY, collapsed ? '1' : '0');
  chev.textContent = collapsed ? '▸' : '▾';
  if (collapsed) {
    closing.add(group);
    settle(rows, true, () => closing.delete(group));
    return;
  }
  closing.delete(group);
  // 折叠态下 render 不预取行：先摘掉折叠（容器是空的，摘了也没有高度），等行回来再播进场
  if (!rows.childElementCount) {
    group.classList.remove('collapsed');
    loadRows(group.dataset.node, rows, seq, () => growIn(rows));
    return;
  }
  settle(rows, false, null);
}

/* 组头折叠：整块 rows 被 display:none 藏掉，走 inlineanim 的高度过渡（动画期行仍在流里）。
   展开那一刻先摘 .collapsed 再补一次可用高，h1 量到的才是撑到底的新上限
   （折叠期间窗口改高过也不会拿旧值当动画终点）。 */
function settle(rows, collapsed, done) {
  const group = rows.parentElement;
  if (!group) return;
  G.inlineanim.fold(rows, (on) => {
    group.classList.toggle('collapsed', on);
    if (!on && isOpen(group.dataset.node)) fitRows(rows);
  }, collapsed, done);
}

/* 行是折叠态下现拉的：回来时从 0 长到自然高，别整块拍上去 */
function growIn(rows) {
  if (!rows.isConnected || !G.inlineanim.motionOK()) return;
  G.inlineanim.play(rows, { from: 0, to: rows.offsetHeight, fade: [0, 1] });
}

function toggleRows(rows, id) {
  const open = !isOpen(id);
  setOpen(id, open);
  if (open && !rows.childElementCount) loadRows(id, rows, seq);
  else paintRows(rows, id, true);            // 用户点的，播动画；首帧 / 重画不播
}

/* 只切显示：收起时 CSS 藏掉第 6 行以后（有过滤词时全露，保证能搜到）。
   animate = 用户点的这一次：只动高度，不淡入淡出（前 5 行本来就在，整块淡出会闪）。 */
function paintRows(rows, id, animate) {
  if (G.attmulti) {
    G.attmulti.repaint();             // 行是新贴的，选中态得重涂一遍
    G.attmulti.pruneHidden();         // 左栏附件视图留下的选中在这一屏没有行，清掉（别再算进「已选 N 项」）
  }
  const open = isOpen(id);
  if (open) fitRows(rows);          // 先量可用高：下面量 h1 与落定高度都靠它撑到底
  const set = (on) => rows.classList.toggle('folded', on);
  if (animate) G.inlineanim.fold(rows, set, !open);
  else { G.inlineanim.cancel(rows); set(!open); }
  const btn = rows.parentElement && rows.parentElement.querySelector('.att-showall');
  if (!btn) return;
  btn.textContent = open ? '收起' : '显示全部';
  btn.title = open ? `只露出前 ${PREVIEW} 个` : '展开这一层的全部附件';
}

/* 白板层级：附件清单来自附件记录自己的 attachment_ids（与普通节点同名字段），
   行数据仍走附件总接口，本地按 id 过滤——不用为白板再开一套附件查询。 */
async function loadWbRows(id, rows, my, after) {
  const wb = store.whiteboardOf(id);
  const ids = new Set((wb && wb.attachment_ids || []).map(String));
  const res = await api.attachmentsList(null, true, '').catch(() => null);
  if (my !== seq || !rows.isConnected || rows.childElementCount) return;
  if (!res) {
    rows.appendChild(failCard({ className: 'list-empty', text: '附件没有取到',
      onRetry: () => { rows.textContent = ''; loadWbRows(id, rows, seq); } }));
    paintRows(rows, id);
    return;
  }
  const items = (res.items || []).filter((it) => ids.has(String(it.id))).slice(0, CAP_HARD);
  for (const item of items) rows.appendChild(row(item, items, id));
  paintRows(rows, id);
  applyFilter(rows);
  if (after) after();
}

async function loadRows(id, rows, my, after) {
  if (store.get().wbLevel) return loadWbRows(id, rows, my, after);
  let res = null;
  try {
    res = await api.attachmentsList(id, false, '');
  } catch (err) {
    res = null;                                     // api 已经 toast，这里只管把「没拿到」画出来
  }
  if (my !== seq || !rows.isConnected) return;      // 期间已经切走 / 重画
  if (rows.childElementCount) return;               // 连点「显示全部」时只认第一份结果
  if (!res) {
    rows.appendChild(failCard({
      className: 'list-empty', text: '附件没有取到',
      onRetry: () => { rows.textContent = ''; loadRows(id, rows, seq); },
    }));
    paintRows(rows, id);                            // 「收起」按钮还得能按回去
    return;
  }
  const items = res.items || [];
  const shown = items.slice(0, CAP_HARD);
  for (const item of shown) rows.appendChild(row(item, items, id));
  if (items.length > shown.length) rows.appendChild(moreRow(id, items.length - shown.length));
  paintRows(rows, id);
  applyFilter(rows);
  if (after) after();                              // 组头展开后才拉的行：画完再播进场
}

/* owner = 这一组挂在哪一层。引用条目的写操作（仅移除引用 / 删除）必须知道它，
   否则只能退回左栏总览的 scope，指错了节点就把引用摘到了别处。 */
function row(item, pool, owner) {
  const dead = item.exists === false;
  const node = el('div', `node att-inline-row${dead ? ' dead' : ''}${item.is_ref ? ' is-ref' : ''}`);
  node.dataset.name = item.name || '';
  node.dataset.attid = item.id;             // 附件行用 data-attid，别占 .node 的 data-id（那是节点 id）
  node._attItem = item;                     // F2 改名按选中 id 找回条目（左栏附件视图同样挂了一份）
  node.tabIndex = 0;
  // 悬停先说清楚这份文件是这层的原件，还是从别的节点引用过来的
  node.title = item.is_ref
    ? `引用自「${item.node_name || '其它节点'}」· ${item.rel || item.name || ''}`
    : (item.rel || item.name || '');
  node.appendChild(thumb(item));
  node.appendChild(body(item));
  // 单击先选中、再点一次才打开（与左栏附件视图同一条规则，行为收在
  // views/attachments.js::onClick 里，别在这儿再写一份）。Enter 仍是直接打开。
  node.addEventListener('click', (event) => {
    if (G.attachpanel && G.attachpanel.click) return G.attachpanel.click(item, event, pool);
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (G.attmulti && G.attmulti.size() === 1 && G.attmulti.leadId() === String(item.id)) {
      return open(item, pool);
    }
    if (G.attmulti) G.attmulti.only(item.id);
  });
  node.addEventListener('contextmenu', (event) => {
    event.preventDefault();
    event.stopPropagation();          // 树容器自己的右键菜单会按 .node 抢，别让它接管
    if (store.get().wbLevel && G.wbLevel) {
      return G.wbLevel.askRemove('attachment', item.id, item.rel, item.name);
    }
    if (G.attachpanel) G.attachpanel.menu(item, event, owner, pool);
  });
  // Enter 直接打开，不复用上面的两击逻辑（键盘用户按一次就该开，不是要按两下）
  node.addEventListener('keydown', (event) => keydown(event, item, pool));
  // 拖到某个节点行上：原件 = 改归属（搬文件），引用 = 改挂（只挪这条引用），别混为一谈
  // 白板层级里的附件不能拖去改挂：那样只改 garden.json，画布上的卡不会动
  if (G.attachdrag && !store.get().wbLevel) G.attachdrag.attach(node, item, owner);
  return node;
}

function thumb(item) {
  const box = el('div', 'att-thumb');
  if (item.exists === false) {
    box.appendChild(el('span', 'att-ext', '离线'));
    return box;
  }
  if (G.attachpanel && G.attachpanel.isImage(item)) {
    G.attachpanel.fillThumb(box, item, 96);     // 行先出，图后到；96 = 38px@2x
    return box;
  }
  if (G.attachpanel && G.attachpanel.isVideo && G.attachpanel.isVideo(item)) {
    G.attachpanel.fillVideoThumb(box, item, 96);   // 树内同一张封面缓存，别只在这边写「MP4」
    return box;
  }
  box.appendChild(el('span', 'att-ext', (item.suffix || '文件').toUpperCase().slice(0, 4)));
  return box;
}

function body(item) {
  const box = el('div', 'att-body');
  const nameRow = el('div', 'att-rname');
  nameRow.appendChild(el('span', 'att-name', item.name || '(未命名附件)'));
  // 引用条目打标：和左栏附件总览同一个徽标，别在这里另造一个
  if (item.is_ref) {
    nameRow.appendChild(G.attachpanel && G.attachpanel.refTag
      ? G.attachpanel.refTag(item) : el('span', 'att-ref-tag', '引用'));
  }
  box.appendChild(nameRow);
  const label = STATE_LABEL[item.state];
  if (label) {
    const meta = el('div', 'att-meta');
    meta.appendChild(el('span', `att-state st-${item.state}`, label));
    box.appendChild(meta);
  }
  return box;
}

function moreRow(id, rest) {
  const node = el('div', 'att-more-row', `其余 ${rest} 个在附件总览里看 →`);
  node.tabIndex = 0;
  node.addEventListener('click', () => openAll(id));
  node.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    openAll(id);
  });
  return node;
}

/* ↑↓ 在整棵树里走（子节点行与附件行同一顺序） */
function keydown(event, item, pool) {
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    G.ui.focusAdjacentRow(event.currentTarget, event.key === 'ArrowDown' ? 1 : -1);
    return;
  }
  if (event.key !== 'Enter') return;
  event.preventDefault();
  if (item) open(item, pool);
  else event.currentTarget.click();
}

/* 树里的过滤是后置的：异步贴进来的行要自己补一次 */
function applyFilter(host) {
  const q = String(store.get().filterQ || '').trim().toLowerCase();
  if (!q) return;
  host.querySelectorAll('.node').forEach((node) => {
    node.style.display = String(node.dataset.name || '').toLowerCase().includes(q) ? '' : 'none';
  });
}

function open(item, pool) {
  if (G.attachpanel && G.attachpanel.openItem) return G.attachpanel.openItem(item, pool);
  G.attopen.open(item.id, item.suffix);
}

function openAll(id) {
  if (G.app && G.app.openAttachments) G.app.openAttachments(id);
}

G.attachinline = { render, dropItem, refresh };
})(window.Garden);
