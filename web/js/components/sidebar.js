window.Garden = window.Garden || {};
(function (G) {
'use strict';
const store = G.store;
const { el, ICONS, focusAdjacentRow, failCard } = G.ui;

// 侧栏：导航树（就地展开 + 双击进入）、层级内过滤、最近访问。
// 行结构与 demo 的 buildRow 相同：.node > .chev + .ico + .name + .count。

const expanded = new Set();
let caretClickId = null;      // 箭头连点守卫：dblclick 与 click 是两个事件，见 buildRow

function renderTree(treeEl, opts) {
  const state = store.get();
  opts = { ...opts, treeEl };                  // 展开/收起动画要能定位到树容器
  treeEl.innerHTML = '';
  const kids = nodesToShow(state, opts);
  for (const node of kids) treeEl.appendChild(renderNode(node, 0, opts));
  if (!kids.length && !hasInlineAttachments(state) && !hasInlineRefs(state)) {
    // 树一份都没拿到过（loaded 只在 setTree 置真）：写「此文件夹为空」是句假话，换成带重试的
    // 失败卡；附件组照旧画（counts 可能读成功了）。白板层级例外——这一层本来就没子项。
    if (!state.loaded && !state.wbLevel && opts.onRetryTree) {
      treeEl.appendChild(failCard({ className: 'list-empty', text: '目录树没有取到',
        hint: '', onRetry: opts.onRetryTree }));
    } else {
      treeEl.appendChild(el('div', 'list-empty',
        state.wbLevel ? '（这块白板还没有引用文件）'
          : state.activeTags.length ? '（没有匹配此标签的节点）' : '（此文件夹为空）'));
    }
  }
  // 子节点在前、附件组与引用组在后（2026-10-30 拍板；引用组沿用同一层内口径）
  if (G.attachinline) G.attachinline.render(treeEl, state);
  if (G.refinline) G.refinline.render(treeEl, state, opts);
}

/* 当前层会画出附件组时，「此文件夹为空」不该再出现（标签筛选下不画组） */
function hasInlineAttachments(state) {
  if (state.activeTags.length) return false;
  if (state.wbLevel) return !!((store.whiteboardOf(state.wbLevel.attId) || {}).attachment_ids || []).length;
  return state.currentId != null && !!store.attachmentCountOf(state.currentId);
}

/* 引用组同理：右键「引用」挂进来的节点也是这一层的内容 */
function hasInlineRefs(state) {
  if (state.activeTags.length) return false;
  return !!(G.refinline && G.refinline.refsOf(state).length);
}

function nodesToShow(state, opts) {
  if (state.activeTags.length) {
    const ids = opts.tagHits || [];
    return ids.map((id) => store.nodeOf(id)).filter(Boolean);
  }
  if (state.wbLevel) return [];      // 白板层级的内容是下面两组引用，不是归属节点的子项
  return store.kidsOfFolder(state.currentId);
}

function renderNode(node, depth, opts) {
  const wrap = el('div', 'node-wrap');
  const row = buildRow(node, depth, opts);
  // 拖拽挂在这里而不是 buildRow 里：buildRow 已经顶到 50 行的红线了
  if (G.treedrag) G.treedrag.attach(row, node);
  if (G.nodemulti) G.nodemulti.mark(row, node);      // 多选高亮同理，别塞进 buildRow
  wrap.appendChild(row);
  // 不分类型：能不能就地展开只看有没有子节点
  if ((node.children || []).length && expanded.has(node.id)) {
    const kids = el('div', 'inline-children');
    for (const child of node.children) kids.appendChild(renderNode(child, depth + 1, opts));
    wrap.appendChild(kids);
  }
  return wrap;
}

function buildRow(node, depth, opts) {
  // 不分类型：能不能展开只看有没有子节点（2026-10-28 拍板，type 仅作历史字段）
  const hasKids = (node.children || []).length > 0;
  const row = el('div', 'node');
  row.style.paddingLeft = `${8 + depth * 14}px`;
  row.dataset.id = node.id;
  row.dataset.type = node.type;
  row.dataset.name = node.name;
  row.tabIndex = 0;
  if (node.id === store.get().selectedId) row.classList.add('active');

  const chev = chevron(node, hasKids, opts);

  const ico = el('span', 'ico');
  ico.innerHTML = ICONS.folder;                   // 统一图标：不再按 type 分 📁/📄
  const name = el('span', 'name', node.name);
  row.append(chev, ico, name);

  if (node.is_encrypted) {
    const lock = el('span', 'lock-ico', '🔒');
    lock.title = '已加密';
    row.appendChild(lock);
  }
  if (node.is_starred) row.appendChild(el('span', 'star', '★'));   // 收藏标记
  const atts = store.attachmentCountOf ? store.attachmentCountOf(node.id) : 0;
  if (atts) {                                     // 附件数徽标：0 不显示
    const badge = el('span', 'att-badge', `📎${atts}`);
    badge.title = `${atts} 个附件`;
    row.appendChild(badge);
  }
  if (hasKids) row.appendChild(el('span', 'count', String(node.children.length)));

  row.addEventListener('click', (event) => {
    if (event.detail <= 1) caretClickId = null;   // 从行上起手 = 新手势，清守卫
    opts.onSelect(node, event);
  });
  row.addEventListener('dblclick', (event) => {
    const fromCaret = caretClickId === node.id;
    caretClickId = null;
    if (!fromCaret && !(event.target.closest && event.target.closest('.chev'))) opts.onEnter(node.id);
  });
  row.addEventListener('mouseenter', () => opts.onHover(node, row));
  row.addEventListener('mouseleave', () => opts.onLeave());
  bindRowKeys(row, node, hasKids, opts);
  return row;
}

/* 行键盘：↑↓ 移动焦点、→ 展开、← 收起、Enter 进入。
   从 buildRow 抽出来，别把 buildRow 顶过 tools/map_check.py 的 50 行红线。 */
function bindRowKeys(row, node, hasKids, opts) {
  row.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const next = focusAdjacentRow(row, event.key === 'ArrowDown' ? 1 : -1);
      const picked = next && store.nodeOf(Number(next.dataset.id));
      if (picked) opts.onSelect(picked);       // 焦点走到哪，选择框就跟到哪
      return;
    }
    /* 键盘态直接改集合后重画，不播折叠动画（done 回调会二次重画、吞掉焦点） */
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      if (!hasKids) return;
      const open = expanded.has(node.id);
      if ((event.key === 'ArrowRight') === open) return;
      event.preventDefault();
      cancelClosing(node.id);
      if (open) expanded.delete(node.id);
      else expanded.add(node.id);
      opts.onRerender();
      const again = opts.treeEl
        && opts.treeEl.querySelector(`.node[data-id="${node.id}"]:not(.att-inline-row)`);
      if (again) again.focus({ preventScroll: true });
      return;
    }
    if (event.key !== 'Enter') return;
    event.preventDefault();
    opts.onEnter(node.id);
  });
}

function chevron(node, hasKids, opts) {
  const chev = el('span', 'chev');
  if (!hasKids) {
    chev.style.visibility = 'hidden';
    chev.classList.add('ghost');     // css/caret.css：占位箭头不加热区、不显视觉盒
    return chev;
  }
  chev.textContent = expanded.has(node.id) ? '▾' : '▸';
  chev.title = '就地展开子节点';
  chev.addEventListener('click', (event) => {
    event.stopPropagation();
    caretClickId = node.id;               // 行的 dblclick 据此让开这一串手势
    toggleExpand(node.id, opts);
  });
  return chev;
}

/* ---------------- 展开 / 收起动画 ---------------- */
const closing = new Map();                    // id → 在途收起动画的取消句柄

/* 只播不判：能不能播（reduced-motion / 拖拽中）归 inlineanim 一份口径，
   附件组与引用组用的是同一个判定，别在两处各写一遍。 */
function motionOK() {
  return G.inlineanim.motionOK();
}

function rowOfId(treeEl, id) {
  // 附件行也是 .node[data-id]，但那是附件 id，排除掉（与 patchCounts 同一口径）
  return treeEl ? treeEl.querySelector(`.node[data-id="${id}"]:not(.att-inline-row)`) : null;
}

function kidsOf(treeEl, id) {
  const row = rowOfId(treeEl, id);
  const wrap = row && row.parentNode;
  if (!wrap || !wrap.classList.contains('node-wrap')) return null;
  return wrap.querySelector('.inline-children');   // 文档序第一个就是直属的那层
}

/* 高度 0 ↔ 自然高 + 淡入淡出。过渡、超时兜底与收尾都在 inlineanim 里，
   这里只把「子层这块是整块出现 / 整块消失」翻成两端高度。 */
function playHeight(kids, open, done) {
  const h = kids.scrollHeight;
  return G.inlineanim.play(kids, {
    from: open ? 0 : h,
    to: open ? h : 0,
    fade: open ? [0, 1] : [1, 0],
    done,
  });
}

function cancelClosing(id) {
  const t = closing.get(id);
  if (t) { t.cancel(); closing.delete(id); }
}

function cancelAllClosing() {
  for (const t of closing.values()) t.cancel();
  closing.clear();
}

function toggleExpand(id, opts) {
  const treeEl = opts.treeEl;
  const wasClosing = closing.has(id);
  if (wasClosing) cancelClosing(id);          // 收起播到一半又点一下 = 重新展开
  if (!expanded.has(id) || wasClosing) {
    expanded.add(id);
    opts.onRerender();
    const kids = kidsOf(treeEl, id);
    if (kids && motionOK()) playHeight(kids, true, null);
    return;
  }
  const kids = kidsOf(treeEl, id);
  const row = rowOfId(treeEl, id);
  const chev = row && row.querySelector('.chev');
  if (chev) chev.textContent = '▸';           // 收起方向先给箭头反馈；展开方向由重画负责
  if (!kids || !motionOK()) {
    expanded.delete(id);
    opts.onRerender();
    return;
  }
  closing.set(id, playHeight(kids, false, () => {
    closing.delete(id);
    // 动画期间别人重画过树（数据同步等）：容器已 detach，以最新展开集合为准，别反向覆盖
    if (!kids.isConnected) return;
    expanded.delete(id);
    opts.onRerender();
  }));
}

/* 过滤的判定与祖先补全已拆到 components/treefilter.js：那边是「哪些行该显示」，
   这边是「一行怎么画」，两边各自压在红线以内。这里只留两个窄口子给过滤改展开集合。 */
function expandId(id) {
  if (expanded.has(id)) return false;
  expanded.add(id);
  return true;
}

function unexpandId(id) {
  expanded.delete(id);
}

/* 切换文件夹时把就地展开状态清掉 */
function resetExpanded() {
  cancelAllClosing();
  expanded.clear();
  if (G.treefilter) G.treefilter.forget();      // 过滤自动展开的那批也跟着新层级作废
}

/* 拖拽悬停时用：把一个折叠的父节点展开（调用方自己负责重画） */
function expandNode(id) {
  const revived = closing.has(id);            // 收起动画播到一半被拖拽悬停撞上：撤掉动画，算展开
  cancelClosing(id);
  if (expanded.has(id) && !revived) return false;
  expanded.add(id);
  return true;
}

function isExpanded(id) {
  return expanded.has(id);
}

/* 祖先链（根 → 父）：父级缺失或成环就截断——画不出来的层级展开也没意义 */
function ancestorChain(id) {
  const state = store.get();
  const chain = [];
  const seen = new Set([id]);
  let cur = state.parentOf.get(id);
  while (cur !== null && cur !== undefined && !seen.has(cur)) {
    seen.add(cur);
    if (!state.index.has(cur)) break;
    chain.unshift(cur);
    cur = state.parentOf.get(cur);
  }
  return chain;
}

/* 「展开到该节点」：祖先链逐层加进就地展开集合，返回链（调用方据此决定树落到第几层） */
function reveal(id) {
  const chain = ancestorChain(id);
  for (const aid of chain) { cancelClosing(aid); expanded.add(aid); }
  return chain;
}

/* 让选中行滚进可视区；用矩形差算，不依赖树容器是否被定位（offsetParent 不可靠）。
   返回 false = 这一行根本不在当前层（孤儿 / 父级缺失），调用方自行兜底。 */
function scrollToRow(treeEl, id) {
  const row = treeEl && treeEl.querySelector(`.node[data-id="${id}"]`);
  if (!row) return false;
  const box = treeEl.getBoundingClientRect();
  const rect = row.getBoundingClientRect();
  if (rect.top < box.top) treeEl.scrollTop -= box.top - rect.top + 8;
  else if (rect.bottom > box.bottom) treeEl.scrollTop += rect.bottom - box.bottom + 8;
  return true;
}

/* 就地更新导航树的附件徽标：附件写操作后只改 .att-badge 数字，不重建整棵树。
   徽标挂在 .node 行里（buildRow 的 .att-badge）。附件组（.att-group）的刷新
   由 refreshInlineAttachments 统一负责，这里不碰，避免重复劳动。 */
function patchCounts() {
  // 只命中导航树行：附件组里的附件行也是 .node[data-id]，但那是「附件 id」不是「节点 id」，
  // 混进来会按附件 id 去查节点计数、给附件行误加徽标。用 :not(.att-inline-row) 排除。
  const rows = document.querySelectorAll('.node[data-id]:not(.att-inline-row)');
  for (const row of rows) {
    const id = row.dataset.id;
    const n = store.attachmentCountOf ? store.attachmentCountOf(id) : 0;
    let badge = row.querySelector('.att-badge');
    if (n) {
      if (badge) {
        badge.textContent = `📎${n}`;
        badge.title = `${n} 个附件`;
      } else {
        // 原来没徽标、现在有了：插到子节点计数 .count 之前（若有），否则追加到行尾
        badge = el('span', 'att-badge', `📎${n}`);
        badge.title = `${n} 个附件`;
        const countEl = row.querySelector('.count');
        if (countEl) row.insertBefore(badge, countEl);
        else row.appendChild(badge);
      }
    } else if (badge) {
      badge.remove();                         // 归零：移除徽标
    }
  }
}

/* 附件写操作后定向重建当前层的附件组（只重建组，不重建整棵树）。
   由 appdata.refreshAttachmentCounts 在 setAttachmentCounts 之后调用。 */
function refreshInlineAttachments() {
  const state = store.get();
  if (!G.attachinline) return;
  const host = G.shell && G.shell.dom && G.shell.dom.tree;
  if (!host) return;
  // 摘掉当前层既有的附件组（若有），再按最新计数重画
  host.querySelectorAll('.att-group').forEach((g) => g.remove());
  G.attachinline.render(host, state);
}

/* 空白区菜单用：整棵树一次铺开 / 收起（批量操作不播动画，避免满树同时过渡） */
function expandAll() {
  cancelAllClosing();
  const state = store.get();
  for (const node of state.index.values()) {
    if ((node.children || []).length) expanded.add(node.id);
  }
}

function collapseAll() {
  cancelAllClosing();
  expanded.clear();
}

/* 行内改名：把 .name 换成 input，Enter 提交 / Esc 取消 / 失焦提交。
   返回 false 表示这一行不在当前树里（调用方自行定位）。 */
function beginRename(treeEl, id, handlers) {
  const row = treeEl ? treeEl.querySelector(`.node[data-id="${id}"]`) : null;
  const nameEl = row ? row.querySelector('.name') : null;
  if (!nameEl) return false;

  const input = document.createElement('input');
  input.className = 'node-rename';
  input.value = nameEl.textContent;
  nameEl.replaceWith(input);
  input.focus();
  input.select();

  let done = false;
  const finish = (save) => {
    if (done) return;
    done = true;
    const original = nameEl.textContent;
    const next = input.value.trim();
    input.remove();
    row.insertBefore(nameEl, row.querySelector('.count') || null);   // 先还原，再交给调用方重画
    handlers.onDone(save && next && next !== original ? next : null);
  };
  input.addEventListener('keydown', (event) => {
    event.stopPropagation();                                        // 别让 F2/Delete 等全局快捷键接管
    if (event.key === 'Enter') { event.preventDefault(); finish(true); }
    else if (event.key === 'Escape') { event.preventDefault(); finish(false); }
  });
  input.addEventListener('blur', () => finish(true));
  input.addEventListener('click', (event) => event.stopPropagation());
  return true;
}

G.sidebar = { renderTree, resetExpanded, expandAll, collapseAll, beginRename,
  reveal, scrollToRow, expandNode, expandId, unexpandId, isExpanded, patchCounts, refreshInlineAttachments };
})(window.Garden);
