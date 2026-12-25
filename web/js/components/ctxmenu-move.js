window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 「移动到…」弹层：目标文件夹选择器。自身与子孙、以及当前所在位置都不可选。
// 目标列表直接从 store 的树里走，不额外请求后端。
//
// 两个入口共用同一个选择器：
//   open(node)        移动**节点**   → api.move（可落到根目录）
//   openNodes(nodes)  移动**多选的一组** → nodes_move_many，禁选目标取整组子孙的并集
//   openAttachment(it) 移动**附件** → api.attachments_move（只能落到某个节点，根目录挂不了附件）
// 快捷记录借用同一个 openTarget（foldersOnly + currentText）选存入文件夹。
// 范围模式 openScopePicker 也复用这棵树（点一行加入一个范围、可连续点）；
// 「已选范围」管理器、父子收敛与上限规则拆在 components/scope-picker.js，
// 这里只留树的渲染管线与两个入口，文档锚点 ctxmenu-move.js::openTarget 不动。
//
// 标题不带引号：`移动「111」` 里的直角引号挨着数字时，屏幕上和方括号几乎一样，
// 看着像把 id 塞进数组了（真有人这么报过）。名字本身足够，不必再包一层。

const { api } = G.api;
const store = G.store;
const { el, toast } = G.ui;

/* 自定义范围最多几个根：与 app/config.py 的 ai_scope_max_ids 对齐。
   后端只把每个根展开成并集、不校验数量，所以这道闸放在选择器这里；
   调用方可以传 maxIds 覆盖（探针用小值验证边界）。 */
const SCOPE_MAX_DEFAULT = 200;

/* ---------------- 节点 ---------------- */
function open(node, handlers) {
  const banned = new Set([node.id].concat(descendantIds(node.id)));
  const current = store.get().parentOf.get(node.id);
  openTarget({
    title: `移动 ${node.name}`,
    hint: '',
    banned, current, allowRoot: true,
    onPick: (pickId, close) => submitNode(node, pickId, close, handlers),
  });
}

function submitNode(node, pickId, close, handlers) {
  const where = pickId === null ? '根目录' : `「${nameOf(pickId)}」`;
  // 单条右键也走 movecommit：它负责重拉树 + 重画 + 撤销气泡，别再直调 api.move
  G.movecommit.run([node.id], pickId, undefined, `已把「${node.name}」移到${where}`)
    .then((ok) => {
      if (!ok) return;
      close();
      if (handlers && handlers.onMoved) handlers.onMoved(pickId);
    });
}

/* ---------------- 多选 ---------------- */
/* 禁选目标 = 每个成员自身 + 它们各自的子树（并集）：只要有一个成员在里面就不能当目标，
   否则父级搬进子级、或子级搬进父级的新位置，都会绕出环。 */
function openNodes(nodes, handlers) {
  const list = nodes || [];
  if (!list.length) return;
  const banned = new Set();
  for (const node of list) {
    banned.add(node.id);
    for (const child of descendantIds(node.id)) banned.add(child);
  }
  openTarget({
    title: `移动 ${list.length} 项`,
    hint: '',
    banned,
    current: sharedParent(list),
    allowRoot: true,
    onPick: (pickId, close) => submitNodes(list, pickId, close, handlers),
  });
}

/* 全部同父才标「已在此处」——父级不同的多项，那一行标谁都不对 */
function sharedParent(list) {
  const first = store.get().parentOf.get(list[0].id);
  return list.every((node) => store.get().parentOf.get(node.id) === first) ? first : undefined;
}

function submitNodes(list, pickId, close, handlers) {
  const ids = list.map((node) => node.id);
  const where = pickId === null ? '根目录' : `「${nameOf(pickId)}」`;
  G.movecommit.run(ids, pickId, undefined, `已把 ${ids.length} 项移到${where}`)
    .then((ok) => {
      if (!ok) return;
      close();
      if (handlers && handlers.onMoved) handlers.onMoved(pickId);
    });
}

/* ---------------- 附件 ---------------- */
/* 只改归属：后端 mode=relocate 会把文件一起搬到目标节点的附件目录，
   与「目录结构 = 归属」的既有口径一致（导入 / 删除都是真动盘）。
   落到根目录没有意义——附件必须挂在一个节点上，所以这一路不显示根目录行。
   fromNodeId：这次是从哪一层点的（树内附件组 / 正文卡片 / 左栏总览）。
   搬完那一层不该再留着它；不带的话后端只能按记录里的主归属猜，老数据猜不出。 */
function openAttachment(item, fromNodeId) {
  openTarget({
    title: `移动附件 ${item.name || '(未命名附件)'}`,
    hint: '',
    okText: '移动到此处',
    banned: new Set(), current: item.node_id, allowRoot: false,
    onPick: (pickId, close) => submitAttachment(item, pickId, close, fromNodeId),
  });
}

function submitAttachment(item, pickId, close, fromNodeId) {
  return api.attachmentsMove(item.id, pickId, 'relocate', fromNodeId).then(async (res) => {
    if (!res) return;
    if (close) close();
    // 树结构没变（只换了归属）：刷徽标 + 重画附件组 + 附件总览
    await G.appdata.refreshAttachmentCounts();
    if (G.attachview && G.attachview.reload) G.attachview.reload();   // 正文那块也得少一张
    const message = `已把「${item.name || '附件'}」移到「${nameOf(pickId)}」`;
    if (G.moveundo) G.moveundo.notify(message);
    else toast(message);
    // 撞名被拒时 api 层已 toast，对话框不关，用户可以直接改选别的节点
  }).catch(() => {});
}

/* 多选的一批附件：一个目标、一次确认，后端按单条 relocate 串行搬。
   current 只在「全部同属一个节点」时才标——归属不齐的标谁都不对（同 sharedParent）。 */
function openAttachments(items, fromNodeId) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return;
  if (list.length === 1) return openAttachment(list[0], fromNodeId);
  const homes = [...new Set(list.map((it) => it.node_id))];
  openTarget({
    title: `移动 ${list.length} 个附件`,
    hint: '',
    okText: `移动到此处（${list.length} 个）`,
    banned: new Set(), current: homes.length === 1 ? homes[0] : undefined,
    allowRoot: false,
    onPick: (pickId, close) => submitAttachments(list, pickId, close, fromNodeId),
  });
}

async function submitAttachments(list, pickId, close, fromNodeId) {
  if (close) close();
  const items = list.map((item) => ({
    id: item.id, node_id: pickId, mode: 'relocate', from_node_id: fromNodeId,
  }));
  const res = await api.attachmentsMoveMany(items).catch(() => null);
  if (!res) return;                               // api.call 已 toast 真实错误，别再说「一个也没搬动」
  const moved = res.moved || [], failed = res.failed || [];
  if (!moved.length && !failed.length) return;
  const where = nameOf(pickId);
  if (moved.length) {
    if (G.attmulti) G.attmulti.clear();
    if (G.attachpanel && G.attachpanel.refreshAll) G.attachpanel.refreshAll();
    if (G.attachinline && G.attachinline.refresh) G.attachinline.refresh();
    if (G.attachview && G.attachview.reload) G.attachview.reload();
  }
  if (!moved.length) return toast(`一个也没搬动：${failed[0].message}`);
  const message = failed.length
    ? `已把 ${moved.length} 个附件移到「${where}」，${failed.length} 个没成功：${failed[0].message}`
    : `已把 ${moved.length} 个附件移到「${where}」`;
  if (G.moveundo) G.moveundo.notify(message);
  else toast(message);
}

/* ---------------- 一键「移动到该节点下」 ---------------- */
/* 目标由调用方用 G.attachscope.hereTarget 定好（这一栏的节点 / 全库时左树当前层），
   这里只跳过选择器直接提交：搬盘、刷徽标、重画正文卡片与 toast 全部复用 submit…，
   免得两条路各维护一份收尾。close 为 null = 没有弹层要关。 */
function moveAttachmentHere(item, targetId, fromNodeId) {
  return submitAttachment(item, targetId, null, fromNodeId);
}

function moveAttachmentsHere(list, targetId, fromNodeId) {
  return submitAttachments(list, targetId, null, fromNodeId);
}

/* ---------------- 添加引用（节点 / 附件共用） ----------------
   与「移动到…」同用 openTarget 选择器：吸顶搜索 + 可折叠树，跨层直接搜。
   区别：目标是「引用方」而非新归属，自身 / 已有引用不重复添；根目录挂不了引用。 */
/* ---------------- 共用选择器 ---------------- */
/* 树选择器的弹层外壳统一走选择器档：底栏取消 / 操作与欢迎页主按钮同款 */
const openPicker = (conf) => G.ctxmenuDialog.open(Object.assign({ picker: true }, conf));

function openTarget(opts) {
  const conf = opts || {};
  // banned 必须存在：addRow 一进门就 banned.has()，调用方只想「选一个」不传禁选集时
  // 会直接抛 TypeError（面板空白、控制台一句 Cannot read properties of undefined）。
  conf.banned = conf.banned || new Set();
  // undefined = 还没选；null = 根目录。带 selectedId 的入口进来就已经有选中项，确定可直接按。
  const pick = { id: conf.selectedId };
  const ui = openPicker({
    title: conf.title,
    hint: conf.hint,
    okText: conf.okText || '移动到此处',
    okDisabled: pick.id === undefined,
    onOk: (close) => {
      if (pick.id === undefined) return;
      conf.onPick(pick.id, close);
    },
  });
  fill(ui, conf, pick);
}

/* 范围选择器：复用上面同一棵树（吸顶搜索 / 可折叠 / 禁选 / 图标），
   但选中态是「一组 id」——点一行就把那一个节点纳入范围，可以接着点下一个。
   已选范围由弹层里的管理器列出，单个移除或清空都在那里做。
   确定才把整组交回 onPick；取消（× / Esc / 遮罩 / 取消按钮）不改调用方状态。 */
function openScopePicker(opts) {
  const conf = opts || {};
  conf.banned = conf.banned || new Set();
  conf.multi = true;
  conf.allowRoot = false;                 // 范围根必须是真实节点，没有「根目录」这一行
  conf.maxIds = Number(conf.maxIds) > 0 ? Math.floor(Number(conf.maxIds)) : SCOPE_MAX_DEFAULT;
  // 历史存档 / 老数据可能带着冗余根，打开时就收敛一次（只改草稿，取消不会落到调用方）
  const norm = G.scopePicker.normalizeScope([...new Set(conf.selectedIds || [])], viewTree(conf));
  const pick = { ids: new Set(norm.ids) };
  const ui = openPicker({
    title: conf.title,
    hint: conf.hint,
    okText: conf.okText || '应用范围',
    okDisabled: false,                     // 全清空 = 不要自定义范围，由调用方回退档位
    onOk: (close) => conf.onPick([...pick.ids], close),
  });
  fill(ui, conf, pick);
  if (norm.merged) toast(`已把 ${norm.merged} 个被上层范围包含的节点合并掉`);
  if (pick.ids.size > conf.maxIds) {
    toast(`已选 ${pick.ids.size} 个范围，超过 ${conf.maxIds} 个上限，请先移除一些`);
  }
  return ui;
}

/* 重画树时保住滚动位置：真正滚的是 .ctxdlg-body（.pick-tree 自己不滚），
   清空 list 的瞬间 body 会被压矮、浏览器把 scrollTop 钳到 0，得手动放回去。
   搜索框在吸顶区，不会被重建，焦点也不动。 */
function repaint(view) {
  const hostTop = (view.host && view.host.scrollTop) || 0;
  const listTop = view.list.scrollTop || 0;
  paint(view);
  view.list.scrollTop = listTop;
  if (view.host) view.host.scrollTop = hostTop;
}

/* 选择器 = 一个吸顶搜索框 + 一棵可折叠的树。
   旧版一次铺开整棵树：几百个节点全平铺，找目标只能顺着滚，滚过头就得重来。
   现在默认只开第一层，按箭头逐层下钻；要跨层找就直接搜，命中项连同祖先链一起留下。
   搜索不写进 view.open，清空后折叠状态原样回来。
   范围模式在搜索框下多一块「已选范围」管理器（scope-picker.js）；已选深层节点的
   祖先链初值（view.open）由它的 initialOpen 给。 */
function fill(ui, conf, pick) {
  const view = { host: ui.body, okBtn: ui.okBtn, conf, pick,
    open: G.scopePicker.initialOpen(viewTree(conf), pick.ids), query: '', treeCount: 0 };
  // 范围管理器的按钮回调只通过 view.repaint() 重画，不反向依赖本文件的 paint
  view.repaint = () => repaint(view);
  const bar = el('div', 'pick-search');
  const input = el('input');
  input.type = 'search';
  input.placeholder = '搜索节点名…';
  input.addEventListener('input', () => { view.query = input.value.trim(); paint(view); });
  bar.appendChild(input);

  if (conf.multi) G.scopePicker.buildScopeBox(view, bar);

  view.list = el('div', 'pick-tree');
  view.host.appendChild(bar);
  view.host.appendChild(view.list);
  paint(view);
}

function viewTree(conf) {
  return conf.foldersOnly ? folderOnlyTree(store.get().tree) : store.get().tree;
}

function paint(view) {
  const q = view.query.toLowerCase();
  const tree = viewTree(view.conf);
  view.tree = tree;                         // addRow 判祖先/后代时按同一棵树，不重复取
  const keep = q ? keepSet(tree, q) : null;
  view.list.textContent = '';
  view.treeCount = 0;

  if (view.conf.allowRoot !== false) {
    addRow(view, { id: null, label: view.conf.rootLabel || '根目录', depth: 0, kids: 0 });
  }
  const walk = (nodes, depth) => {
    for (const item of nodes) {
      if (keep && !keep.has(item.id)) continue;
      const children = item.children || [];
      addRow(view, { id: item.id, label: item.name, type: item.type, depth, kids: children.length });
      // 搜索时一律展开：留着折叠会让命中项藏在看不见的层里
      if (children.length && (q || view.open.has(item.id))) walk(children, depth + 1);
    }
  };
  walk(tree, view.conf.allowRoot !== false ? 1 : 0);

  if (q && !view.treeCount) view.list.appendChild(el('div', 'ctxdlg-empty', '没有匹配的节点'));
  if (view.conf.multi) G.scopePicker.paintScope(view);
}

/* 只留文件夹：笔记本身不能当目标，但可能夹在层级中间，把它下面的文件夹提到同一层 */
function folderOnlyTree(nodes) {
  const out = [];
  for (const item of nodes) {
    const kids = folderOnlyTree(item.children || []);
    if (item.type === 'folder') out.push({ id: item.id, name: item.name, children: kids });
    else out.push(...kids);
  }
  return out;
}

/* 命中集合：名字含关键字的节点，加上它们的整条祖先链。
   祖先不命中但要留，否则命中的那一行没有路径可循。 */
function keepSet(nodes, q) {
  const keep = new Set();
  const walk = (list) => {
    let any = false;
    for (const item of list) {
      const self = String(item.name || '').toLowerCase().includes(q);
      const kid = walk(item.children || []);
      if (self || kid) { keep.add(item.id); any = true; }
    }
    return any;
  };
  walk(nodes);
  return keep;
}

function addRow(view, item) {
  const { conf, pick, okBtn } = view;
  const off = item.id !== null && (conf.banned.has(item.id) || item.id === conf.current);
  const why = item.id === conf.current
    ? (conf.currentText || '已在此处') : '不能移动到自身或自己的子级';
  const on = conf.multi ? pick.ids.has(item.id) : pick.id === item.id;
  // 已落在某个上层范围里的节点：不再允许单独加入，行上直接标出来
  const covered = conf.multi && !on && item.id !== null
    ? G.scopePicker.scopeAncestor(view.tree, pick.ids, item.id) : undefined;
  const row = el('div', `pick${off ? ' off' : ''}${on ? ' on' : ''}${covered !== undefined ? ' covered' : ''}`);
  row.style.paddingLeft = `${8 + item.depth * 16}px`;
  if (covered !== undefined) {
    row.title = `「${nameOf(covered)}」已包含这个节点，无需重复选择`;
  }

  const caret = el('span', 'pc', item.kids ? (view.query || view.open.has(item.id) ? '▾' : '▸') : '');
  if (item.kids && !view.query) {
    caret.addEventListener('click', (event) => {
      event.stopPropagation();                   // 点箭头只折叠，不顺带选中这一行
      if (view.open.has(item.id)) view.open.delete(item.id);
      else view.open.add(item.id);
      repaint(view);
    });
  }
  row.appendChild(caret);
  const pi = el('span', 'pi');
  G.icons.fill(pi, item.id === null ? (conf.rootIcon || 'home')
    : (conf.multi && item.type === 'note' ? 'doc' : 'folder'), 14);
  row.appendChild(pi);
  row.appendChild(el('span', 'pn', item.label));
  const pm = el('span', 'pm', off ? why
    : (on && conf.multi ? '已加入' : (covered !== undefined ? '已包含' : '')));
  row.appendChild(pm);

  if (item.id !== null) view.treeCount += 1;
  if (off) {
    row.title = why;
  } else if (conf.multi) {
    G.scopePicker.bindScopeRow(view, item, row, covered);
  } else {
    row.addEventListener('click', () => {
      if (pick.id === item.id) return okBtn.click();   // 再点已选行 = 确认（同底部主按钮）
      pick.id = item.id;
      view.list.querySelectorAll('.pick').forEach((p) => p.classList.remove('on'));
      row.classList.add('on');
      okBtn.disabled = false;
    });
  }
  view.list.appendChild(row);
}

/* 自身子孙 id：只用来禁选，不参与提交 */
function descendantIds(id) {
  const out = [];
  const walk = (pid) => {
    for (const child of store.childrenOf(pid)) {
      out.push(child.id);
      walk(child.id);
    }
  };
  walk(id);
  return out;
}

function nameOf(id) {
  const node = store.nodeOf(id);
  return node && node.name ? node.name : '目标节点';
}

G.ctxmenuMove = { open, openNodes, openAttachment, openAttachments,
                  moveAttachmentHere, moveAttachmentsHere, openTarget, openScopePicker };
})(window.Garden);
