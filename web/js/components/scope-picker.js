window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 范围选择器的「一组范围根」规则，从 ctxmenu-move.js 拆出（该文件 506 行越 400 红线）。
// 树的渲染管线（fill / paint / addRow / keepSet / viewTree）仍留在 ctxmenu-move.js：
// 单选 openTarget 与范围 openScopePicker 共用它，文档锚点也指向那边，不动。
//
// 本文件与渲染管线之间只有两个约定：
//   view.tree      —— 当前视图树（paint 时挂上），判祖先 / 后代都按它算
//   view.repaint() —— 重画树并保住滚动位置，由 fill 注入（这里不反向依赖渲染管线）
// 其余 conf / pick / okBtn 都从 view 上取，两个入口弹层外壳一致。
//
// 收敛口径与批量移动「父子同时选中只搬最上层」一致：后端 resolve_scope 用 set
// 合并各根的子树，下层根不会多给权限，留着只会白占名额、把 scope_text 的「N 个根」报虚高。

const store = G.store;
const { el, toast } = G.ui;

/* ---------------- 集合收敛 ---------------- */
/* 只留最上层的根：历史存档 / 老数据可能带着冗余根，打开时就收敛一次。
   只改草稿，取消不会落到调用方。 */
function normalizeScope(ids, tree) {
  const keep = new Set(ids);
  let merged = 0;
  for (const id of ids) {
    if (!keep.has(id)) continue;
    if ((ancestorIds(tree, id) || []).some((pid) => keep.has(pid))) {
      keep.delete(id);
      merged += 1;
    }
  }
  return { ids: ids.filter((id) => keep.has(id)), merged };
}

function ancestorIds(nodes, id, chain) {
  for (const item of nodes) {
    if (item.id === id) return chain || [];
    const hit = ancestorIds(item.children || [], id, (chain || []).concat(item.id));
    if (hit) return hit;
  }
  return null;
}

/* 已加入范围的深层节点若还折叠着，打开弹层时看不见，先把它们的祖先链展开。
   单选选择器没有 ids（undefined）→ 返回空集，折叠态照旧只开第一层。 */
function initialOpen(tree, ids) {
  const open = new Set();
  for (const id of ids || []) {
    for (const pid of ancestorIds(tree, id) || []) open.add(pid);
  }
  return open;
}

/* 最近的已选祖先：有值 = 这个节点已经落在某个上层范围里 */
function scopeAncestor(tree, ids, id) {
  let hit;
  for (const pid of ancestorIds(tree, id) || []) if (ids.has(pid)) hit = pid;
  return hit;
}

/* 某节点的全部后代 id：点父节点时用它把已选的下层根并进来 */
function subtreeIds(nodes, id) {
  let sub = null;
  const seek = (list) => {
    for (const item of list) {
      if (item.id === id) { sub = item; return true; }
      if (seek(item.children || [])) return true;
    }
    return false;
  };
  seek(nodes);
  const out = new Set();
  const walk = (list) => {
    for (const item of list) { out.add(item.id); walk(item.children || []); }
  };
  if (sub) walk(sub.children || []);
  return out;
}

/* ---------------- 已选范围管理器 ---------------- */
/* 放在吸顶区里，滚树找节点时始终看得见已经收了哪些。 */
function buildScopeBox(view, bar) {
  const box = el('div', 'pick-scope');
  const head = el('div', 'pick-scope-head');
  view.scopeCount = el('span', 'pick-scope-n');
  view.scopeClear = el('button', 'pick-scope-clear', '清空');
  view.scopeClear.type = 'button';
  view.scopeClear.addEventListener('click', () => { view.pick.ids.clear(); view.repaint(); });
  head.appendChild(view.scopeCount);
  head.appendChild(view.scopeClear);
  view.scopeList = el('div', 'pick-scope-list');
  view.scopeWarn = el('div', 'pick-scope-warn');
  view.scopeWarn.hidden = true;
  box.appendChild(head);
  box.appendChild(view.scopeWarn);
  box.appendChild(view.scopeList);
  bar.appendChild(box);
}

function paintScope(view) {
  const ids = [...view.pick.ids];
  const max = view.conf.maxIds;
  const full = !!max && ids.length === max;
  const over = !!max && ids.length > max;
  view.scopeCount.textContent = max
    ? `已选范围 · ${ids.length} / ${max}`
    : `已选范围 · ${ids.length} 个`;
  view.scopeCount.classList.toggle('full', full);
  view.scopeCount.classList.toggle('over', over);
  view.scopeClear.disabled = !ids.length;
  const box = view.scopeList;
  box.textContent = '';
  for (const id of ids) {
    const chip = el('span', 'pick-chip');
    chip.title = (store.pathNames(id) || []).join(' / ');
    chip.appendChild(el('span', 'pick-chip-n', nameOf(id)));
    const x = el('button', 'pick-chip-x', '×');
    x.type = 'button';
    x.title = '移出范围';
    x.addEventListener('click', () => { view.pick.ids.delete(id); view.repaint(); });
    chip.appendChild(x);
    box.appendChild(chip);
  }
  if (!ids.length) {
    box.appendChild(el('span', 'pick-scope-empty', '点下面的节点加入范围，可连续选多个'));
  }
  // 上限不只靠一闪而过的 toast：满额/超限时管理器里留一条常驻提醒
  view.scopeWarn.hidden = !(full || over);
  if (full || over) {
    view.scopeWarn.textContent = over
      ? `超出上限 ${ids.length - max} 个，请先移除才能应用范围`
      : `已达上限 ${max} 个，再选请先移除一些`;
  }
  if (view.okBtn) view.okBtn.disabled = over;   // 超限不允许提交，移除到限额内自动恢复
}

/* 范围模式的行点击：点一行纳入一个范围，弹层不关，可以接着点下一个。
   被上层范围盖住的节点只提示不加入；反过来点父节点会把它下面已选的根并进来，
   始终维持一组互不覆盖的最小根集合。 */
function bindScopeRow(view, item, row, covered) {
  const { conf, pick } = view;
  row.addEventListener('click', () => {
    if (covered !== undefined) {
      toast(`「${item.label}」已在「${nameOf(covered)}」范围内，无需重复选择`);
      return;
    }
    if (pick.ids.has(item.id)) return;         // 已在范围里：重复点不增不减，移除交给管理器
    const under = subtreeIds(view.tree, item.id);
    const absorbed = [...pick.ids].filter((id) => under.has(id));
    const next = pick.ids.size - absorbed.length + 1;
    if (conf.maxIds && next > conf.maxIds) {
      toast(`最多只能选 ${conf.maxIds} 个范围根，已达上限；请先移除一些再继续`);
      paintScope(view);
      return;
    }
    for (const id of absorbed) pick.ids.delete(id);
    pick.ids.add(item.id);
    // 搜索命中的深层节点收进来后，清空搜索时也要能顺着祖先链看到它
    for (const pid of ancestorIds(view.tree, item.id) || []) view.open.add(pid);
    if (absorbed.length) {
      toast(`「${item.label}」已包含 ${absorbed.length} 个下层范围，已合并为 1 个`);
    }
    view.repaint();                            // 选中态 / 已包含标记跟着整组变，滚动位置保住
  });
}

function nameOf(id) {
  const node = store.nodeOf(id);
  return node && node.name ? node.name : '目标节点';
}

G.scopePicker = { normalizeScope, ancestorIds, initialOpen, scopeAncestor, buildScopeBox,
  paintScope, bindScopeRow };
})(window.Garden);
