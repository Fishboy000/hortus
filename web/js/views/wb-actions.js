/* 白板动作层：删除/改色/聚焦/编辑/新增/撤销/剪贴板/开关，附异步引用装配。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const { api } = G.api;
let ctx = null;
let undoStack = [];
let redoStack = [];
let clip = null;

function init(context) { ctx = context; undoStack = []; redoStack = []; clip = null; }

function current() {
  return JSON.stringify({ nodes: ctx.state.nodes, edges: ctx.state.edges });
}

function snapshot() {
  if (!ctx) return;
  undoStack.push(current());
  if (undoStack.length > 30) undoStack.shift();
  redoStack.length = 0;            // 新改动一进来，「重做」这条链就作废
}

function commit(msg) {
  ctx.state.dirty = true;
  ctx.rebuild();
  ctx.applyView(ctx.state.view);
  if (msg) G.ui.toast(msg);
}

/* 左栏的「白板文件层级」和画布是同一份引用：画布上增删了 file 卡，
   本地两栏先跟上（存盘时后端再按路径反解一次），层级组立刻刷新。 */
function syncLocalRefs(keepOld) {
  if (!ctx || !ctx.attId || !G.store.whiteboardOf(ctx.attId)) return;
  const wb = G.store.whiteboardOf(ctx.attId);
  const nodes = keepOld ? [...wb.referenced_node_ids] : [];
  const atts = keepOld ? [...wb.attachment_ids] : [];
  for (const n of ctx.state.nodes) {
    if (n.type !== 'file') continue;
    const nid = n.nodeId || n.levelNodeId;
    if (nid && !nodes.includes(nid)) nodes.push(nid);
    if (n.thumbId && !atts.includes(n.thumbId)) atts.push(n.thumbId);
  }
  G.store.setWhiteboardRefs(ctx.attId, nodes, atts);
  if (G.refinline) G.refinline.refresh();
  if (G.attachinline) G.attachinline.refresh();
}

function selected() { return ctx.state.nodes.find((n) => n.id === ctx.state.sel) || null; }

function labelOf(node) {
  const s = node.text || (node.ref || '').split('/').pop() || '卡片';
  const line = s.split('\n')[0];
  return line.length > 18 ? line.slice(0, 18) + '…' : line;   // toast 里别甩出两千字
}

/* 水合结果是异步到的：正在拖着卡时重建会把手势连同 pointer capture 一起换掉，
   先记一笔，等松手由 interact 补一次重建。 */
function rebuildSoon() {
  if (B.interact && B.interact.isDragging && B.interact.isDragging()) {
    ctx.state._rebuildAfterDrag = true;
    return;
  }
  ctx.rebuild();
}

function center() {
  const box = ctx.dom.stage.getBoundingClientRect(), v = ctx.state.view;
  return { x: (box.width / 2 - v.x) / v.k, y: (box.height / 2 - v.y) / v.k };
}

/* 新卡片落点：右键菜单用最后一次右键的世界坐标（interact 记的 anchor），
   世界坐标不随平移缩放变，菜单先弹后点也对得上；底部新建条固定用视图中心。 */
function spot(useCenter) {
  if (useCenter || !ctx.state.anchor) return center();
  return ctx.state.anchor;
}

/* 右键模式左上角落在点击处；center 模式让卡片中心对齐视图中心。
   w/h 得先定下来再算，否则居中的是「左上角」而不是卡片。 */
function place(node, useCenter) {
  const pt = spot(useCenter);
  node.x = useCenter ? pt.x - node.w / 2 : pt.x;
  node.y = useCenter ? pt.y - node.h / 2 : pt.y;
}

function remove(id) {
  if (!id || ctx.state.readonly) return;
  const hadRef = (ctx.state.nodes.find((n) => n.id === id) || {}).type === 'file';
  snapshot();
  const node = ctx.state.nodes.find((n) => n.id === id);
  ctx.state.nodes = ctx.state.nodes.filter((n) => n.id !== id);
  ctx.state.edges = ctx.state.edges.filter((e) => e.fromNode !== id && e.toNode !== id);
  ctx.state.sel = null;
  commit(node ? '已移除 ' + labelOf(node) : '已移除');
  if (hadRef) syncLocalRefs();
}

function focus(id) {
  const node = ctx.state.nodes.find((n) => n.id === id);
  if (!node) return;
  const box = ctx.dom.stage.getBoundingClientRect(), k = ctx.state.view.k;
  /* 卡片头顶压着一条工具条：只把卡片摆到正中，工具条会被顶出上边界，
     点完聚焦反而看不见按钮。所以按「工具条 + 间距 + 卡片」整体居中，
     等价于卡片中心落在视口中心下方 lift 处（也就是视觉焦点上移 lift）。
     lift 用真实条高算，换按钮尺寸不会漂。 */
  const barH = (ctx.dom.tools && ctx.dom.tools.offsetHeight) || 40;
  const lift = (barH + 10) / 2;
  const cardH = node.h * k;
  let top = box.height / 2 + lift - cardH / 2;        // 卡片顶边该落在的屏幕位置
  top = Math.min(Math.max(top, 8), Math.max(8, box.height - cardH - 8));   // 别顶出上下边
  ctx.state.view = { x: box.width / 2 - (node.x + node.w / 2) * k,
    y: top - node.y * k, k };
  ctx.applyView(ctx.state.view);
}

/* 编辑＝改卡片上的那段文字，不是改标题（早先是 window.prompt('卡片标题')，
   单行、还把「文本」和「标题」两个概念混在一起）。
   引用卡的文字来自文件本身，改不了；网页卡改的是地址，仍走 prompt。 */
function edit(id) {
  const node = ctx.state.nodes.find((n) => n.id === id);
  if (!node || ctx.state.readonly) return;
  if (node.type === 'web') {
    const url = window.prompt('网页地址', node.ref);
    if (url === null) return;
    snapshot();
    node.ref = url.trim().slice(0, 400);
    return commit();
  }
  if (B.geo.fileKind(node.ref) === 'note') {
    // 卡片里的正文是打开白板时读到的**快照**，序列化只写 file 路径，改了也存不下来。
    // 与其让用户白改一遍，不如直接指回笔记本身。
    return G.ui.toast('笔记正文请到笔记里改 · 白板里只显示引用快照');
  }
  if (node.ref) return G.ui.toast('引用卡的名称跟着文件走 · 白板里改不了');
  if (!B.textEdit) return G.ui.toast('文本编辑窗还没就绪');
  B.textEdit.open(node, (text) => {
    const next = text.slice(0, 2000);
    if (next === (node.text || '')) return;      // 一个字没动就不压撤销栈
    snapshot();
    node.text = next;
    commit('已更新文本');
  });
}

function inline(id, point) {
  const node = ctx.state.nodes.find((n) => n.id === id);
  if (!node || ctx.state.readonly || node.type !== 'text' || node.ref) return false;
  const card = B.render.cardEls.get(id);
  if (!card || !B.textEdit || !B.textEdit.inline) return false;
  return B.textEdit.inline(card, node, {
    x: point.x, y: point.y, snapshot,
    commit: () => commit('已更新文本'), rebuild: () => ctx.rebuild(),
  });
}

/* 双击引用/附件卡＝打开它指向的东西（不再试图改名：引用卡的文字跟着文件走）。
   这里只做分发，打开动作全部复用软件现成入口：
   笔记 → ctxActions.openNode（内部 canLeave 会先存白板再切正文）；
   图片 → lightbox（和正文里的图片链接同一套）；其余附件（含 .canvas）→ attopen.open。 */
async function openRef(id) {
  const node = ctx.state.nodes.find((n) => n.id === id);
  if (!node || !node.ref) return;
  const ref = node.ref, name = ref.split('/').pop(), kind = B.geo.fileKind(ref);
  if (kind === 'note') {
    // 双击只看内容，不离开白板；跳回正文是右键菜单「跳转到笔记」的事。
    if (!node.content) await hydrateOne(node, node.nodeId || null);   // 刚开白板就双击：先补正文快照
    const text = node.content || node.text || '';
    if (!text) return G.ui.toast('这篇笔记的正文还没载入 · 稍后再试');
    if (!B.textEdit || !B.textEdit.view) return G.ui.toast('查看窗还没就绪');
    return B.textEdit.view('查看 · ' + name.replace(/\.md$/i, ''), text);
  }
  const suffix = (/\.([a-z0-9]+)$/i.exec(name) || [])[1] || '';
  if (kind === 'image' && G.lightbox) {
    let aid = node.thumbId;
    if (!aid && api.attachmentsResolve) {
      const info = await api.attachmentsResolve(ref).catch(() => null);
      aid = info && info.id;
    }
    if (aid) return G.lightbox.open([{ id: aid, name }], 0);
  }
  return G.attopen.open(ref, suffix);
}

/* 右键「跳转到笔记」：离开白板、回正文区打开这个节点（canLeave 会先存白板）。
   附件没有可跳的节点，直接走打开文件，与双击一致。 */
async function jumpRef(id) {
  const node = ctx.state.nodes.find((n) => n.id === id);
  if (!node || !node.ref) return;
  const ref = node.ref;
  if (B.geo.fileKind(ref) !== 'note') return openRef(id);
  // 内存期精确 id 优先；从磁盘读回来的卡只有路径，按路径认（别按名字——同名会跳错）
  const target = (node.nodeId && G.store.nodeOf(node.nodeId))
    || G.store.nodeOf(B.locate.noteIdOf(ref));
  if (!target) return G.ui.toast('找不到这篇笔记 · 可能已被改名或移走');
  if (G.ctxActions && G.ctxActions.openNode) return G.ctxActions.openNode(target);
  return G.editView && G.editView.select(target);
}

/* 笔记引用：复用「把 X 引用到…」那套节点选择器（吸顶搜索 + 可折叠树），
   选中的节点转成 file 卡，只写路径、不写 garden.json（A 方案） */
function addNodeRef(useCenter) {
  if (ctx.state.readonly) return;
  const target = G.ctxmenuMove;
  if (!target) return G.ui.toast('引用选择器还没就绪');
  target.openTarget({
    title: '选择要引用的笔记', hint: '', okText: '添加到白板', allowRoot: false,
    onPick: (pickId, close) => {
      close();
      const node = G.store.nodeOf(pickId);
      if (!node) return;
      // pathNames 已经把目标节点自己算进链尾（甲/乙），再拼一次名字会变成 甲/乙/乙.md
      const parts = G.store.pathNames ? G.store.pathNames(pickId) : [node.name];
      // 落点在选完的这一刻才算：挑笔记期间可能平移过视图，中心已经变了
      addFileCard(parts.join('/') + '.md', pickId, useCenter);
    },
  });
}

function addFileCard(ref, nodeId, useCenter) {
  snapshot();
  const node = B.geo.makeNode('file', 0, 0, '', ref);
  place(node, useCenter);
  if (nodeId) node.nodeId = nodeId;      // 双击打开时可精确落回这篇笔记（内存期；存盘只写路径）
  ctx.state.nodes.push(node);
  ctx.state.sel = node.id;
  commit('已添加引用');
  // 有 nodeId（笔记引用）按 id 取正文；没有（附件选择窗只给路径）按 ref 解析。
  // 两种都要水合——图片/视频卡的缩略图就靠这一步补，漏了就是一张空框。
  hydrateOne(node, nodeId);
  syncLocalRefs();
}

/* 附件引用：选择窗给 item，用相对路径画 file 卡（引用同时投影到附件记录的两栏） */
function addAttachmentCard(useCenter) {
  if (ctx.state.readonly) return;
  if (!B.pickAttachment) return G.ui.toast('附件选择器还没就绪');
  B.pickAttachment((item) =>
    addFileCard(item.rel || item.relative_path || item.name, null, useCenter));
}

/* 异步水合：笔记卡取正文，图片/视频卡取缩略图地址。失败不影响画布本身。 */
async function hydrateOne(node, nodeId) {
  const kind = B.geo.fileKind(node.ref);
  if (kind === 'note') {
    // 路径解析优先于「按名字找」：同名节点在真实库里就有 7 组，
    // 认错人会让引用栏多出一行、跳转也去错地方（见 wb-ref-locate）。
    const id = nodeId || B.locate.noteIdOf(node.ref);
    if (!id) return;
    node.levelNodeId = id;             // 只给白板层级认引用行用；nodeId 留给精确打开那篇笔记
    syncLocalRefs(true);               // 水合只补 id，绝不能把还没认出的卡从引用栏抹掉
    const detail = await api.detail(id).catch(() => null);
    if (detail) { node.content = detail.content || ''; rebuildSoon(); }
  } else if (kind === 'image' || kind === 'video') {
    const info = await api.attachmentsResolve(node.ref).catch(() => null);
    if (info && info.id) {
      const id = encodeURIComponent(info.id);
      // 视频缩略图走封面接口：图片那套 ?w= 对视频只会发回原视频字节，<img> 解不出来。
      // 封面没缓存时后端回 404，渲染层会交给 attachcover 现场抽一帧（见 wb-render.js）。
      node.thumbId = info.id;
      node.thumbUrl = kind === 'video'
        ? '/attachment/' + id + '/cover?w=360'
        : '/attachment/' + id + '?w=360';
      syncLocalRefs(true);
      rebuildSoon();
    }
  }
}

function hydrateAll() {
  for (const node of ctx.state.nodes) {
    if (!node.ref) continue;
    hydrateOne(node, null);
  }
}

function add(type, useCenter) {
  if (ctx.state.readonly) return;
  let ref = '';
  if (type === 'web') {
    const url = window.prompt('网页地址', 'https://');
    if (!url || !url.trim()) return;
    ref = url.trim();
  }
  snapshot();
  const label = { text: '新文本', note: '新笔记引用', media: '新媒体', web: '', group: '分组' }[type] || '新卡片';
  const node = B.geo.makeNode(type, 0, 0, label, ref,
    type === 'note' ? '这是新笔记的实际内容。\n双击卡片可编辑。' : '');
  if (type === 'group') { node.w = 420; node.h = 260; }
  place(node, useCenter);
  ctx.state.nodes.push(node);
  ctx.state.sel = node.id;
  commit('已添加' + (label || '网页'));
  if (type !== 'web') hydrateOne(node, null);
}

/* 底部新建条的唯一入口：总是落在视图中心，不吃上次右键留下的 anchor
   （右键菜单关了 anchor 还在，不清掉的话点「新建」会跑到上一次右键的位置） */
function newAtCenter(kind) {
  if (kind === 'node') return addNodeRef(true);
  if (kind === 'attachment') return addAttachmentCard(true);
  return add(kind, true);
}

function paste() {
  if (ctx.state.readonly) return;
  if (!clip) return G.ui.toast('剪贴板是空的 · 选中卡片按 Ctrl+C 复制');
  snapshot();
  const node = JSON.parse(JSON.stringify(clip));
  node.id = B.geo.uid('n');
  // 有 anchor 就贴在右键处（左上角对齐），没有就把卡片摆到视图中心
  place(node, !ctx.state.anchor);
  ctx.state.nodes.push(node);
  ctx.state.sel = node.id;
  commit('已粘贴');
  hydrateOne(node, null);
  syncLocalRefs();
}

function copy() {
  const node = selected();
  if (!node) return;
  clip = JSON.parse(JSON.stringify(node));
  G.ui.toast('已复制');
}

/* 撤销 / 重做：两条栈互喂。快照在「操作前」压，所以 undo 先把现场推进 redo 再回退。 */
function swap(snapText, msg) {
  const snap = JSON.parse(snapText);
  ctx.state.nodes = snap.nodes;
  ctx.state.edges = snap.edges;
  ctx.state.sel = null;
  ctx.state.selEdge = null;
  commit(msg);
  syncLocalRefs();
}

function undo() {
  if (!undoStack.length || ctx.state.readonly) return;
  redoStack.push(current());
  if (redoStack.length > 30) redoStack.shift();
  swap(undoStack.pop(), '已撤销');
}

function redo() {
  if (!redoStack.length || ctx.state.readonly) return;
  undoStack.push(current());
  if (undoStack.length > 30) undoStack.shift();
  swap(redoStack.pop(), '已重做');
}

function canUndo() { return undoStack.length > 0; }
function canRedo() { return redoStack.length > 0; }

function run(act, arg) {
  const id = ctx.state.sel;
  const blocked = ['delete', 'edit', 'color', 'paste', 'undo', 'redo',
    'edge-delete', 'edge-color', 'edge-direction', 'edge-label'];
  if (ctx.state.readonly && blocked.includes(act)) return;
  // 连线操作有独立的选中态（selEdge），别走下面按 sel 取卡片的那套
  if (act.indexOf('edge-') === 0) return B.edgeEdit && B.edgeEdit.run(act, arg, ctx);
  if (act === 'delete') return remove(id);
  if (act === 'focus') return focus(id);
  if (act === 'open') return openRef(arg === undefined ? id : arg);
  if (act === 'jump') return jumpRef(arg === undefined ? id : arg);
  if (act === 'edit') return edit(arg === undefined ? id : arg);
  if (act === 'color') {
    const node = selected();
    if (!node) return;
    snapshot();
    node.color = arg;
    commit();
    return;
  }
  if (act === 'add-node') return addNodeRef();
  if (act === 'add-attachment') return addAttachmentCard();
  if (act.indexOf('add-') === 0) return add(act.slice(4));
  if (act === 'paste') return paste();
  if (act === 'copy') return copy();
  if (act === 'undo') return undo();
  if (act === 'redo') return redo();
  if (act === 'grid' || act === 'snap' || act === 'readonly') {
    ctx.state[act] = !ctx.state[act];
    commit();
  }
}

B.actions = { init, snapshot, run, newAtCenter, hydrateAll, hydrateOne, canUndo, canRedo, inline };
})(window.Garden);
