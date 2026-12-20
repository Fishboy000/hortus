window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件左栏视图：范围、取数、缓存、打开与右键。
// 范围跟着「从哪一层打开」走：根层 = 全部，子层 = 该层及其全部子孙（见 attachscope）。
// 画行 / 网格 / 空态在 components/attachlist.js，写操作在 components/attachmenu.js。

const { api } = G.api;
const store = G.store;
const scope = G.attachscope;
const { el, toast } = G.ui;

const MAX_ROWS = 300;                   // 一次铺上千行会卡，超出走筛选
const THUMB_W = 96;                     // 38px 行缩略图，96 覆盖 DPR 2（见 config 白名单）

let els = null;
let scopeId;                            // 显式钉住的范围（正文「查看全部」），消费一次即清
let viewNodeId;                         // 当前列表对应哪个节点（供移除引用等写操作取上下文）
let items = [];
let mode = 'list';
let keyword = '';
let seq = 0;
let lastKey = null;                     // 上一次成功取到的是哪个作用域
let painted = null;                     // 上一屏画的是哪个作用域（判「选择集要不要清」）
let failed = false;                     // 当前列表是「没拿到」而不是「真没有」
let skelTimer = 0;                      // 骨架的延迟定时器
let skelShown = false;                  // 这一屏是否铺过骨架（决定数据回来要不要淡入）
let jumpReturn = null;                  // 从附件页跳去所属节点时的浏览现场：回来时还原（范围 / 筛选 / 滚动 / 选中）

function init() {
  els = {
    host: document.getElementById('attachList'),
    count: document.getElementById('attachCount'),
    filter: document.getElementById('attachFilter'),
    modeBtn: document.getElementById('attachModeBtn'),
    importBtn: document.getElementById('attachImportBtn'),
    auditBtn: document.getElementById('attachAuditBtn'),
  };
  if (!els.host) return;
  G.attmulti.bind({ host: els.host });
  // 只有附件页的右键菜单带「前往所属节点」：树内附件组 / 正文附件卡走 attachpanel.menu 本身，不带这个入口
  G.attachlist.init({ click: onClick, open: openItem,
                      menu: (item, event, ctxNodeId) => menu(item, event, ctxNodeId, undefined, true),
                      retry: refresh, kindLabel: () => G.attfilter.kindLabel() });
  bindToolbar();
  G.attfilter.init({
    onChange: () => render(),           // 类型 / 关键词变了
    onToggleScope: () => {              // 「当前层级 / 全部附件」只在这里翻牌
      scope.pinAll(!scope.isPinnedAll());
      render();
    },
  });
}

function bindToolbar() {
  // 每敲一个字都发一次全库请求的话，代价是 1086 条记录、约 250KB 一往返，
  // 而且每次回来都重建 300 行 DOM——输入「小矮人」就是三次。防抖只挡请求，
  // keyword 立刻更新，所以 180ms 内继续敲的字会合并进同一次。
  const runFilter = G.ui.debounce(() => render(), 180);
  els.filter.addEventListener('input', (event) => {
    keyword = event.target.value;
    runFilter();
  });
  els.modeBtn.addEventListener('click', () => {
    mode = mode === 'list' ? 'grid' : 'list';
    G.icons.fill(els.modeBtn, mode === 'list' ? 'grid' : 'list', 13);
    paint();
  });
  els.importBtn.addEventListener('click', () => G.attachmenu.importFile());
  els.auditBtn.addEventListener('click', () => G.attachaudit.open({ onApplied: refresh }));
}

/* 进入视图：上一次手点的「全部附件」不带进来，否则换了层级还是全库，
   看起来像范围没跟着层级走。唯一例外是从「前往所属节点」跳走又退回来：
   还原跳走前的浏览现场，继续接着看原来的列表。 */
function enter() {
  const snap = returnSnapshot();
  jumpReturn = null;
  if (snap) return restoreView(snap);
  scope.reset();
  G.attfilter.resetKind();
  return render();
}

/* 只有「跳去所属节点、人还在那一篇（或退回了跳前那一篇）」才还原现场；
   中途点去别的节点就是常规的按当前层级看附件。正文「查看全部」等显式 setScope 不抢。 */
function returnSnapshot() {
  const snap = jumpReturn;
  if (!snap || scopeId !== undefined) return null;
  if (snap.loose) return snap;                 // 跳转被未保存守卫拦下，但左栏已被切去树
  const sel = store.get().selectedId;
  const same = (a) => a !== null && a !== undefined && String(a) === String(sel);
  return same(snap.targetId) || same(snap.fromId) ? snap : null;
}

/* 范围用 hold 钉住（左树仍选中目标节点，不钉的话下一次 render 会被 levelId 带跑）；
   列表画完再补选中与滚动——侧栏 hidden 期间 scrollTop 会丢，必须重新写回。 */
async function restoreView(snap) {
  scope.hold(snap.viewNodeId);
  keyword = snap.keyword || '';
  if (els.filter) els.filter.value = keyword;
  G.attfilter.setKind(snap.kind || '');
  await render();
  G.attmulti.restore(snap.selIds, snap.selLead);
  G.attmulti.pruneMissing(new Set(items.map((it) => it.id)));
  G.attmulti.repaint();
  const host = els && els.host;
  if (!host) return;
  const top = Math.max(0, Number(snap.scrollTop) || 0);
  host.scrollTop = top;
  requestAnimationFrame(() => {                 // 首帧布局落定后再补一次，防被夹到 0
    if (els && els.host === host && store.get().sideView === 'attachments') host.scrollTop = top;
  });
}

/* 钉住这次要看的范围（正文「查看全部」给节点，设置 / 对账给 null）；
   不给就是「跟着层级走」，由 scope.take 每次现算。 */
function setScope(id) {
  scopeId = id;
}

async function render() {
  if (!els) return;
  const id = scope.take(scopeId);
  scopeId = undefined;
  const my = ++seq;                     // 命中缓存也要 ++：在途请求回来不许盖掉这一屏
  const kind = G.attfilter.currentKind();
  const key = `${id === null ? '' : id}|${keyword}|${kind}`;
  viewNodeId = id;
  G.attfilter.setScope(id === null, scope.label(id), scope.levelId() !== null);

  const hit = scope.get(key);           // 同一层级再点一次：直接复用，不再请求
  if (hit) {
    items = hit.items;
    failed = false;
    lastKey = key;
    G.attfilter.render(hit.counts);
    paint();
    return;
  }

  let res = null;
  scheduleSkeleton(my);
  try {
    res = await api.attachmentsList(id === null ? undefined : id, id !== null, keyword, kind);
  } catch (err) {
    res = null;
  }
  clearTimeout(skelTimer);              // 数据已在手上，别再让骨架晚到一步盖上来
  if (my !== seq) return;               // 连点时只认最后一次请求
  if (!res) {
    // 同一个作用域就留着上一份列表；换了作用域不能拿别处的数据顶替，只能明说没拿到
    if (key === lastKey) return;
    G.attfilter.render(null);           // 占位撤掉：这次确实没有统计
    items = [];
    failed = true;
    lastKey = null;
  } else {
    items = res.items || [];
    failed = false;
    lastKey = key;
    scope.put(key, items, res.counts);  // 失败的结果不进缓存：下一次还得重试
    G.attfilter.render(res.counts);     // 失败时不清条数：那是上一份有效数据，不是 0
  }
  paint();
  if (skelShown) {                      // 骨架 → 真实列表：淡一下，别硬切
    skelShown = false;
    fadeIn();
  }
}

/* 未命中缓存时，150ms 后才铺骨架：本机秒回的情况不闪；
   已有旧列表也不铺，避免把上一屏内容顶掉。 */
function scheduleSkeleton(my) {
  if (!els || !els.host || els.host.children.length) return;
  clearTimeout(skelTimer);
  skelTimer = setTimeout(() => {
    if (my !== seq || !els || !els.host || els.host.children.length) return;
    skelShown = true;
    G.attfilter.skeleton();                 // 先把类型条的高度占住，列表才不会下移
    G.attachlist.skeleton(els.host, skeletonRows(els.host));
  }, 150);
}

/* 骨架铺满可视区：行数与真实条目一致（列表 50px 一行、网格 118px 一卡），
   这样数据回来只是原地换内容，不会出现「几行灰条 → 一整屏列表」的高度跳变。 */
function skeletonRows(host) {
  const w = host.clientWidth - 16;              // .side-list 左右 padding 8
  const h = host.clientHeight - 18;             // 上 6 / 下 12
  if (mode === 'grid') {
    const cols = Math.max(1, Math.floor((w + 8) / 92));
    return Math.max(6, Math.min(Math.ceil(h / 126) * cols, 36));
  }
  return Math.max(6, Math.min(Math.floor(h / 50), 24));
}

/* 整体淡入：先 remove 再强制重排，连续刷新也能重播（与左栏切视图同一手法） */
function fadeIn() {
  const host = els && els.host;
  if (!host) return;
  host.classList.remove('att-fresh');
  void host.offsetWidth;
  host.classList.add('att-fresh');
}

/* 数据变过才重拉：附件增删改 / 归属变化都由 attachments:changed 汇到这里，
   「又打开了同一页」不算变化，交给缓存。 */
function refresh() {
  scope.clear();
  return render();
}

/* 删除/移除引用后就地剔除这一条，不重拉整个列表（重拉会让整栏白屏一闪）。
   删除原件是全局性的——任何列表里这条都该消失；移除引用时调用方会先判断
   当前视图是否就是被摘引用的节点，再决定是 dropItem 还是退回 render() 全量拉。 */
/* 剔除后就地重画；选择集由 paint 里的 pruneMissing 收尾 */
function dropItem(itemId) {
  if (!els) return;
  const before = items.length;
  items = items.filter((it) => it.id !== itemId);
  if (items.length === before) return;  // 列表里本来就没有，别白画
  scope.clear();                        // 缓存里那几份也少了这条，不能留着下次又冒出来
  paint();
}

/* ---------------- 单击：先选中，再点一次才打开 ---------------- */
/* 与左树一致（行上点一下只是选中高亮，再点才「进去」），这里「进去」= 打开文件 /
   lightbox。双击能开是这个规则的副产品，不必再挂 dblclick——否则第二下会被开两次。
   树内附件组也调这里（pool 是它自己那一批图片，lightbox 左右切换要看它）。 */
function onClick(item, event, pool) {
  if (event && (event.ctrlKey || event.metaKey || event.shiftKey)) {
    G.attmulti.pick(item.id, event);
    return;
  }
  if (G.attmulti.size() === 1 && G.attmulti.leadId() === String(item.id)) {
    openItem(item, pool);
    return;
  }
  G.attmulti.only(item.id);
}

function paint() {
  if (!els) return;
  if (painted !== lastKey) {            // 换了范围 / 关键词：上一屏的选择不该跟着走
    painted = lastKey;
    G.attmulti.clear();
  }
  if (els.count) els.count.textContent = G.attachlist.countText({ items, maxRows: MAX_ROWS });
  G.attachlist.paint({ host: els.host, items, mode, failed, keyword,
                       maxRows: MAX_ROWS, thumbWidth: THUMB_W, viewNodeId });
  G.attmulti.pruneMissing(new Set(items.map((it) => it.id)));   // 必须在重建 DOM 之后
  G.attmulti.repaint();                 // 行是新建的，选中态得重新涂
  G.attmulti.pruneHidden();             // 只留这一屏真有的行（跨视图留下的那些清掉）
}

function imageItems(pool) {
  return (pool || items)
    .filter((item) => item.exists && G.attachlist.isImage(item))
    .map((item) => ({ id: item.id, name: item.name }));
}

/* pool 由树内附件组传入：lightbox 的左右切换要覆盖它自己那一批图片 */
async function openItem(item, pool) {
  if (!item.exists) return toast('文件不在了，可在对账里认领或忽略');
  const pics = imageItems(pool);
  const at = pics.findIndex((pic) => pic.id === item.id);
  if (at >= 0 && G.lightbox) return G.lightbox.open(pics, at);
  await G.attopen.open(item.id, item.suffix);   // 白板接管正文；网页走内置浏览器标签
}

/* ---------------- 右键菜单（写动作在 components/attachmenu.js） ---------------- */
/* ctxNodeId = 这一栏看的是哪个节点。树内附件组与正文卡片会把各自所属节点显式传进来，
   不传时退回本栏的 viewNodeId——写操作一定要知道「从哪个节点摘引用」，不能靠猜。

   引用条目不做「移动到…」或普通「删除（进回收站）」：那是搬走或删掉别人的原件。
   改挂 / 仅移除引用只改这一层；重命名 / 删除原件会明确点名原件，并提示它影响所有引用方。 */
/* ---------------- 右键：多选（批量） ---------------- */
/* 右键落在「本栏选中集」里、且选了 2 项以上才走批量；点在选区外先收窄成单选——
   右键也是「点了这一行」，不该让它继续留在旧选区里。只认附件栏与树内附件组
   的行（正文卡片 / 别处的 .node 不参与），否则在树里点一个节点会误判成批量。 */
function bulkTarget(item, event) {
  if (!G.attmulti || G.attmulti.size() < 2) return false;
  const node = event && event.target;
  if (!node || !node.closest) return false;
  if (!node.closest('#attachList') && !node.closest('.att-inline-row')) return false;
  if (!G.attmulti.has(item.id)) {
    G.attmulti.only(item.id);            // 点在选区外：先收窄，再按单选出菜单
    return false;
  }
  return true;
}

/* 附件栏右键直接插入：把这一条拼成 `[名字](名字)` 塞进当前笔记的光标处。
   正文不在编辑态就没有 textarea，insert() 会返回 false，提示先切编辑。 */
function insertIntoNote(item) {
  const ed = G.shell && G.shell.editor;
  if (!ed || !ed.insert(G.markdownMedia.linkText(item.name, item.id))) {
    return toast('先切到编辑态，并把光标放在要插入的位置');
  }
}

/* pool：树内附件组传自己那一组（它只画了一层的附件），不传就是本栏列表。
   菜单组装在 components/attachmenu.js::bulkMenu——那边才知道怎么批量写。
   fromLibrary：只有附件页传 true，菜单才出现「前往所属节点」。 */
function menu(item, event, ctxNodeId, pool, fromLibrary) {
  const referenced = item.is_ref === true;   // 后端标记：主归属在别的节点 = 只是被引用到这儿
  const ctx = ctxNodeId !== undefined ? ctxNodeId : viewNodeId;
  if (bulkTarget(item, event)) return G.attachmenu.bulkMenu(pool || items, event, ctx);
  const here = G.attachscope.hereTarget(ctx);   // 一键入口的目标：这一栏的节点 / 全库时左树当前层
  // 前三项与正文里的附件链接右键共用一份（attachmenu.quickItems），别在这边另写一遍
  const head = [
    ...(fromLibrary ? [jumpOwnerItem(item), { sep: true }] : []),
    ...G.attachmenu.quickItems(item, () => openItem(item)),
    { label: '插入到当前笔记', icon: '✎', run: () => insertIntoNote(item) },
    { sep: true },
    { label: '添加到其他节点引用…', icon: '⛓',
      run: () => G.refpicker.openAttachmentRef(item, (targetId) => G.attachpanel.addRefAfter(targetId)) },
  ];
  const tail = referenced
    ? [
        { label: '把这条引用改挂到…', icon: '⇄',
          run: () => G.refpicker.rehangAttachmentRef(item, ctx,
            (targetId) => G.attachpanel.rehangRefAfter(item.id, ctx, targetId)) },
        { label: '仅移除引用', icon: '🔓',
          run: () => G.refpicker.removeAttachmentRef(item, () => G.attachpanel.removeRefAfter(item.id, ctx), ctx) },
        { sep: true },
        { label: '重命名原件…', icon: '✎', run: () => G.attachmenu.rename(item) },
        { label: '删除原件…', icon: '🗑', danger: true, run: () => G.attachmenu.remove(item, ctx) },
      ]
    : [
        { sep: true },
        hereItem(item, here, ctx),
        { label: '移动到…', icon: '📁', run: () => G.ctxmenuMove.openAttachment(item, ctx) },
        { label: '重命名…', icon: '✎', run: () => G.attachmenu.rename(item) },
        { label: '删除（进回收站）', icon: '🗑', danger: true, run: () => G.attachmenu.remove(item, ctx) },
      ];
  G.ctxmenu.open([...head, ...tail], event.clientX, event.clientY);
}

/* 一键搬到「这一栏的节点」：不开选择器，直接改归属。右侧灰字写出目标名，
   免得和行上小字（那是原件主归属）混成一个意思；没目标 / 已在此处就置灰说明。
   无归属（node_id 为空）的老记录不拦——搬过来正好把「引用」认领成「归属」。 */
function hereItem(item, here, ctx) {
  const off = (why) => ({ label: '移动到该节点下', icon: '⤵', disabled: true, why });
  if (!here) return off('先在左树选中一个节点，或用「移动到…」挑目标');
  if (String(item.node_id) === String(here.id)) return off(`已经归属「${here.name}」，无需移动`);
  return { label: '移动到该节点下', icon: '⤵', key: `→ ${here.short}`,
    run: () => G.ctxmenuMove.moveAttachmentHere(item, here.id, ctx) };
}

/* 附件页独有的「前往所属节点」：主归属看 node_id，老记录 node_id 为空时退回
   source_node_id（与后端 attachment_service.py::_brief 的 owner 口径一致）。
   入口只挂在附件页右键菜单上——树内附件组 / 正文附件卡人已经在那篇笔记里，不必再跳。 */
function ownerIdOf(item) {
  const raw = item.node_id !== null && item.node_id !== undefined && item.node_id !== ''
    ? item.node_id : item.source_node_id;
  const id = Number(raw);
  return raw === null || raw === undefined || raw === '' || !Number.isFinite(id) ? null : id;
}

function jumpOwnerItem(item) {
  const id = ownerIdOf(item);
  if (id === null) return { label: '前往所属节点', icon: '🌳', disabled: true, why: '这条附件没有归属节点' };
  const name = item.node_name || '';
  const short = name.length > 12 ? `${name.slice(0, 11)}…` : name;
  return { label: '前往所属节点', icon: '🌳', key: short ? `→ ${short}` : '',
    run: () => jumpOwner(item, id) };
}

/* 走唯一跳转入口 jumpToNode：切到树、定位并打开所属节点（未保存守卫 / 树过期重拉 /
   节点已删的提示都在那边）；同时记下此刻的浏览现场，供回来时还原。
   打开成功后请 attachview 在正文附件区找到这张卡并高亮；跳转被拦下时别去做定位。 */
async function jumpOwner(item, id) {
  const snap = { viewNodeId: viewNodeId === undefined ? null : viewNodeId,
    keyword, kind: G.attfilter.currentKind(),
    scrollTop: els && els.host ? els.host.scrollTop : 0,
    selIds: G.attmulti.list(), selLead: G.attmulti.leadId(),
    targetId: id, fromId: G.editView && G.editView.openId ? G.editView.openId() : null };
  const ok = await G.appnav.jumpToNode(id, { fresh: true });   // 不算从上一篇笔记跳来，不亮「返回原文」
  if (!ok && store.get().sideView === 'attachments') return;   // 没离开附件页，现场还在
  jumpReturn = ok ? snap : { ...snap, loose: true };
  if (ok && G.attachview && G.attachview.focusItem) G.attachview.focusItem(item.id, id);
}

// openItem / menu / isImage / itemUrl 也供树内附件组复用，别在那边再抄一份菜单
// refTag / refreshAll / dropAfter / removeRefAfter / addRefAfter / rehangRefAfter
// 拆在 components/attachments-refs.js，加载后挂回 G.attachpanel。
G.attachpanel = { init, enter, render, refresh, dropItem, setScope, openItem, click: onClick, menu,
                  isImage: (item) => G.attachlist.isImage(item),
                  isVideo: (item) => G.attachlist.isVideo(item),
                  itemUrl: (item, w) => G.attachlist.url(item, w),
                  getScopeId: () => scopeId, getViewNodeId: () => viewNodeId,
                  fillThumb: (box, item, w) => G.attachlist.fillThumb(box, item, w),
                  fillVideoThumb: (box, item, w) => G.attachlist.fillVideoThumb(box, item, w),
                  cardThumbWidth: G.attachlist.CARD_W };
})(window.Garden);
