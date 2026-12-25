window.Garden = window.Garden || {};
(function (G) {
'use strict';
const { api } = G.api;
const store = G.store;
const { toast } = G.ui;

// 浏览视图：进入文件夹 / 选中预览 / 面包屑 / 欢迎页 / 文件夹概览。
// 行为照 demo：单击只预览（列表不动），双击才进入下一层。

let ctx = null;
let loadToken = 0;
let head = null;                 // 标题下的实时字数（components/headcount.js）

function createView(refs) {
  ctx = refs;
  head = G.headcount.create(ctx);
  G.attachview.bind(ctx.bodyEl);
  G.attlinks.bind(ctx.bodyEl);
  if (G.previewnodes) {
    G.previewnodes.bind(ctx.bodyEl, { onSelect: selectChild, onEnter: (id) => navigate(id) });
  }
  if (G.breadcrumbs) {
    G.breadcrumbs.bind(ctx.crumbsEl, {
      navigate: (id) => navigate(id),
      clearTags: () => ctx.onClearTags(),
      toggleTag: (tag) => ctx.onToggleTag(tag),
    });
  }
  bindBody();
  head.bindSelection();
  return { navigate, select, jumpTo, showWelcome, rebuild, refreshActive, renderCrumbs,
    clearSelection, enterWhiteboardLevel, leaveWhiteboardLevel, refreshHead, scheduleHead };
}

/* ---------------- 导航 ---------------- */
async function navigate(id, opts) {
  // 单击树节点 / 历史列表只是暂存来源页条目（高亮预览）；只有带 keepPreviewBack 的真正进入
  // （双击节点 / Enter）才把这条来源转成可用的返回按钮，普通导航则丢弃预览来路。
  const origin = id !== null && !!(opts && opts.keepPreviewBack) && G.navhistory
    ? G.navhistory.takePreviewOrigin() : null;
  if (id !== null && G.navhistory && !(opts && opts.keepPreviewBack)) {
    G.navhistory.cancelPreview();
  }
  if (store.get().wbLevel) store.setWhiteboardLevel(null);
  if (store.get().activeTags.length) ctx.onClearTags();
  const oldDepth = depthOf(store.get().currentId);
  const newDepth = depthOf(id);
  const direction = newDepth >= oldDepth ? 'forward' : 'back';

  store.setCurrent(id);
  store.setSelected(null);
  G.sidebar.resetExpanded();
  hideHover();
  renderCrumbs();
  if (!(opts && opts.skipTree)) ctx.onRenderTree();
  animateList(direction);
  if (id === null) return showWelcome();
  /* 从某块白板跳进它的引用笔记后，退回那块白板的归属节点时把画布挂回来：
     那个节点的正文本来就是空的，只渲染正文等于「白板没了」，看着像没退回去。
     回执是一次性的（takeReturn 取走即清），去别处绕一圈再回来不会突然弹画布。 */
  const back = G.whiteboard && G.whiteboard.takeReturn ? G.whiteboard.takeReturn(id) : null;
  if (back) {
    if (!(await canLeave())) return;                 // 笔记正文还没写回去：别打开白板把它盖掉
    if (G.welcome) G.welcome.restoreChrome();
    if (await G.whiteboard.open(back)) return;
  }
  if (!origin) {
    openNode(store.nodeOf(id));
    return;
  }
  G.navhistory.aim(origin.welcome ? null : origin.id, id);
  await openNode(store.nodeOf(id));
  if (G.editView && G.editView.openId() === id && !(origin.id === id)) {
    G.navhistory.arrived(origin);
  }
}

function depthOf(id) {
  let depth = 0;
  let cur = id;
  const guard = new Set();
  while (cur !== null && cur !== undefined && !guard.has(cur)) {
    guard.add(cur);
    depth += 1;
    cur = G.refinline ? G.refinline.parentOf(cur, store.get().parentOf) : store.get().parentOf.get(cur);
  }
  return depth;
}

/* 白板文件层级：正文已是画布，不能再走 navigate（那会触发 canLeave 把画布拆掉）。
   只换左栏的层级上下文与面包屑；currentId 仍落在白板的归属节点上。 */
function enterWhiteboardLevel(info) {
  if (store.get().activeTags.length) ctx.onClearTags();
  const owner = info && info.nodeId !== undefined ? info.nodeId : null;
  store.setCurrent(owner);
  store.setSelected(null);
  store.setWhiteboardLevel(info);
  G.sidebar.resetExpanded();
  hideHover();
  renderCrumbs();
  ctx.onRenderTree();
  animateList('forward');
}

function leaveWhiteboardLevel() {
  if (!store.get().wbLevel) return;
  store.setWhiteboardLevel(null);
  renderCrumbs();
  ctx.onRenderTree();
}

async function select(node) {
  // 单击树行 / 历史列表只是高亮预览（当前位置不动）：暂存进入预览前的来源页，期间不亮返回按钮
  if (G.navhistory && G.appnav && G.appnav.previewOrigin && G.editView.openId() !== node.id) {
    G.navhistory.beginPreview(G.appnav.previewOrigin());
  }
  store.setSelected(node.id);
  refreshActive();
  hideHover();
  await openNode(node);
}

/* 预览区的子项胶囊（文件夹概览 / 折叠条）是「进入子节点」：树得跟到子节点所在的层。
   从根层单击文件夹预览时树还停在上一层，子节点那一行根本不在树里——select 只改高亮，
   看不见的 .active 等于没刷新。先把当前层挪到父文件夹（与 appnav.revealInTree 同一摆法），
   树本来就停在这一层时不动展开态；层级过滤会把要露出来的行藏掉，一并清掉。 */
async function selectChild(node) {
  const state = store.get();
  const parent = state.parentOf.get(node.id);
  const level = parent === undefined ? null : parent;
  const atLevel = state.currentId === level && !state.filterQ;
  if (!atLevel) {
    const moved = state.currentId !== level;
    const direction = depthOf(level) >= depthOf(state.currentId) ? 'forward' : 'back';
    if (G.appnav && G.appnav.clearLevelFilter) G.appnav.clearLevelFilter();
    store.setCurrent(level);
    G.sidebar.resetExpanded();
    hideHover();
    renderCrumbs();
    ctx.onRenderTree();
    if (moved) animateList(direction);      // 与双击树行进入 / navigate 同一套滑入动效
  }
  await select(node);
  G.sidebar.scrollToRow(ctx.treeEl, node.id);
}

async function jumpTo(id) {
  const node = store.nodeOf(id);
  if (!node) return;
  const parent = store.get().parentOf.get(id);
  store.setCurrent(parent === undefined ? null : parent);
  store.setSelected(id);
  G.sidebar.resetExpanded();
  hideHover();
  renderCrumbs();
  ctx.onRenderTree();
  // 「返回上一篇」回到的可能正是白板的归属节点：同 navigate，把画布挂回来
  const back = G.whiteboard && G.whiteboard.takeReturn ? G.whiteboard.takeReturn(id) : null;
  if (back) {
    if (!(await canLeave())) return;
    if (G.welcome) G.welcome.restoreChrome();
    if (await G.whiteboard.open(back)) return fadeContent();
  }
  await openNode(node);
  fadeContent();
}

/* ---------------- 打开节点 ---------------- */
/* 换节点前的闸门：防抖里没写出去的正文先写，写不进去就别走（否则看着像笔记丢了） */
async function canLeave() {
  // 白板是临时视图态：离开前先把 .canvas 写回，再让 editor 正常收尾。
  // 写不回去就**别切走**——切了内存里的画布就没了。
  if (G.whiteboard && G.whiteboard.isActive()) {
    const ok = await G.whiteboard.leave();
    if (!ok) return false;
  }
  const saved = await ctx.editor.flush();
  if (saved || !ctx.editor.dirty) {
    // 离开节点收口：后端只在「当前正文 ≠ 上一版快照」时写一版，重复切走不会堆版本。
    // 用旧 nodeId（此刻 editor 还没 load 新节点），静默发出去，不挡切换。
    const leaving = ctx.editor.nodeId;
    if (leaving !== null && leaving !== undefined) api.historyFlush(leaving).catch(() => {});
    return true;
  }
  toast('正文还没保存上，先别切走（按 Ctrl+S 重试）');
  return false;
}

/* quiet：取消选择后回到「当前文件夹」时用——不推最近访问、不写库（用户并没有打开它） */
async function openNode(node, quiet) {
  if (!node) return;
  if (!(await canLeave())) return;
  if (G.welcome) G.welcome.restoreChrome();
  const token = ++loadToken;
  const loaded = await ensureContent(node.id);
  if (token !== loadToken) return;                     // 期间已切到别的节点
  // 读失败 ≠ 空笔记：正文区只给一张重试卡，绝不让编辑器以空串为基线（见 loadfailview）
  if (loaded.failed) return G.loadfailview.show(ctx, node, openNode);
  G.loadfailview.hide();                               // 正常载入 → 收起失败占位
  const { text, locked } = loaded;
  ctx.editor.locked = locked;
  // 加密笔记的正文不进 localStorage 草稿槽（那是明文）：编辑器据此关掉本地暂存
  ctx.editor.encrypted = !!node.is_encrypted;
  if (!quiet) {
    store.pushRecent(node);
    ctx.onRenderRecent();
    // 回写库里的 recent_nodes，换设备也记得；写盘节流在后端做，这里只管发
    api.touchRecent(node.id).catch(() => {});
  }
  if (locked) {
    ctx.editor.load(node.id, '');
    G.lockedview.show(ctx, node, openNode);
    return;
  }
  ctx.editor.load(node.id, text);
  paintHead(node, ctx.editor.text);      // 捡回草稿时按编辑区那份算，别报盘上的旧字数
  ctx.editor.render();
  G.rightpanel.renderToc(text);
  G.rightpanel.renderBacklinks(node);
  G.rightpanel.renderOutlinks(node);
}

/* 正文三态：读到 / 锁定占位 / 读失败。
   「读失败」必须单独成一路。早先这里 `catch(() => null)` 把请求失败当成空串塞进缓存，
   界面看起来就是「这篇笔记没内容」；用户接着一打字（或自动保存补一轮），
   写入的基线就是那串空正文 —— 盘上的原文被静默覆盖，只剩历史版本能救。 */
async function ensureContent(id) {
  const node = store.nodeOf(id);
  const locked = !!(node && node.is_encrypted && G.encryption && !G.encryption.state().unlocked);
  const cached = store.contentOf(id);
  if (cached !== undefined && !locked) return { text: cached, locked: false };
  if (locked) return { text: '', locked: true };   // 缓存里的旧明文不可信，锁定态一律走占位
  let detail = null;
  try {
    detail = await api.detail(id);
  } catch (err) {
    detail = null;                                 // 业务错误由 api 层 toast 过，这里只标记失败
  }
  if (!detail) return { text: '', locked: false, failed: true };   // 不缓存：下次打开必须重新拉
  if (detail.locked) return { text: '', locked: true };       // 不缓存空串，解锁后必须重新拉
  const text = detail.content || '';
  store.setContent(id, text);
  return { text, locked: false };
}

function paintHead(node, text) {
  ctx.titleEl.textContent = node.name;
  if (ctx.editor.locked || G.loadfailview.isActive()) return;
  head.paint(node, text);
  ctx.modeToggleEl.style.display = '';      // 空正文也要能切进编辑态（2026-10-28 修）
  updateModeButtons();
}

/* 标题下的字数 / 选中字数由 components/headcount.js 管，这里只转一下：
   打字时 150ms 合并（十万字级 400ms），保存、切模式、选区变化都来校正。 */
function refreshHead() { if (head) head.refresh(); }
function scheduleHead() { if (head) head.schedule(); }

function updateModeButtons() {
  const editing = ctx.editor.editing;
  document.getElementById('modeEdit').classList.toggle('on', editing);
  document.getElementById('modePreview').classList.toggle('on', !editing);
}

/* ---------------- 正文渲染（预览态） ---------------- */
/* 三态都在 docview；node 认编辑器这篇而不是 selectedId（选中项可能已被清掉）。 */
function renderPreview() {
  // 附件事务/拖入/回收站还原都会触发重画；白板态下别把画布冲成 markdown
  if (G.whiteboard && G.whiteboard.isActive()) return;
  if (G.loadfailview.isActive()) return;   // 正文读失败的占位同理：重画会把它换回「空笔记」
  const node = store.nodeOf(ctx.editor.nodeId);
  if (ctx.editor.locked) {                 // 附件事务推送可能触发重画，别把锁占位盖掉
    if (node) G.lockedview.render(ctx, node, openNode);
    return;
  }
  G.docview.render(ctx.bodyEl, node, ctx.editor.text, ctx.onWrite, toggleTask);
  if (node) { G.attachview.load(node); G.attlinks.hydrate(ctx.bodyEl, node.id); }
}

/* 预览态勾选复选框：直接改正文源码（[ ] ↔ [x]），再走编辑器同一条防抖落盘。
   行号是 markdown.js 渲染时写下的 data-line；返回值只报新的勾选态给 docview 换样式。
   加密未解锁 / 白板占着正文 / 源码里这一行已经不是任务项 → null，界面保持原样。 */
function toggleTask(line) {
  const ed = ctx.editor;
  if (!ed || ed.locked) return null;
  if (G.whiteboard && G.whiteboard.isActive()) return null;
  const res = G.markdown.toggleTask(ed.text, line);
  if (!res || !ed.applyText(res.text)) return null;
  return res.done;
}

/* ---------------- 欢迎页 ---------------- */
async function showWelcome() {
  if (!(await canLeave())) return;
  G.welcome.paint(ctx);
}

/* 取消选择：正文回到「当前文件夹本身」（根目录 → 欢迎页）。刻意不 resetExpanded、
   不播动画——点一下空白不该把就地展开的枝收起来，也不该让树动一下。
   返回 false = 没取消成（正文还没保存上，这里已经 toast 过）。 */
async function clearSelection() {
  // 只有多选、没有主选中也算「有选中」：Ctrl 点出来的那串高亮得能一起收掉
  const hasMulti = !!(G.nodemulti && G.nodemulti.size());
  if (store.get().selectedId === null && !hasMulti) return false;
  if (!(await canLeave())) return false;
  store.setSelected(null);
  if (G.nodemulti) G.nodemulti.clear();
  refreshActive();
  const node = store.nodeOf(store.get().currentId);
  if (node) await openNode(node, true);
  else await showWelcome();
  return true;
}

/* 正文被外部改写（改名同步）后重读：清缓存 + 捡回滚动位置（innerHTML 会换掉） */
async function reload() {
  const id = ctx.editor.nodeId;
  const node = id === null || id === undefined ? null : store.nodeOf(id);
  if (!node) return;
  const top = ctx.bodyEl.scrollTop;
  store.clearContent(id);
  await openNode(node, true);
  ctx.bodyEl.scrollTop = top;
}

/* ---------------- 面包屑 ---------------- */
/* 路径条本身拆到 components/breadcrumbs.js：固定家图标、超长收成 …ⁿ、尾窗常驻
   最近三级、… 展开竖排全链（拖拽落点也认面板行）。这里只把当前状态递过去。 */
function renderCrumbs() {
  if (G.breadcrumbs) G.breadcrumbs.render(store.get());
}

function bindBody() {
  ctx.bodyEl.addEventListener('click', (event) => {
    const wiki = event.target.closest('.wikilink');
    if (wiki) {
      event.preventDefault();
      G.attachview.openWiki(wiki.dataset.wiki, G.appnav.jumpNote);
      return;
    }
    const anchor = event.target.closest('.anchor-link');
    if (anchor) {
      event.preventDefault();
      G.attachview.jumpAnchor(anchor.getAttribute('href'));
    }
  });
}

/* ---------------- 杂项 ---------------- */
function refreshActive() {
  const id = store.get().selectedId;
  ctx.treeEl.querySelectorAll('.node').forEach((row) => {
    row.classList.toggle('active', Number(row.dataset.id) === id);
  });
  if (ctx.bodyEl && ctx.bodyEl.querySelectorAll) {
    ctx.bodyEl.querySelectorAll('.fo-chips .chip').forEach((row) => {
      row.classList.toggle('active', Number(row.dataset.id) === id);
    });
  }
  if (G.nodemulti) G.nodemulti.repaint();   // 主选中换了，.sel 的判据跟着变，别留残影
}

function animateList(direction) {
  const tree = ctx.treeEl;
  tree.classList.remove('anim-forward', 'anim-back');
  void tree.offsetWidth;
  tree.classList.add(direction === 'back' ? 'anim-back' : 'anim-forward');
}

function fadeContent() {
  const body = ctx.bodyEl;
  body.classList.remove('anim');
  void body.offsetWidth;
  body.classList.add('anim');
}

function hideHover() {
  G.hovercard.hide();
}

function rebuild() {
  renderCrumbs();
  ctx.onRenderTree();
  refreshActive();
  const node = ctx.editor.nodeId == null ? null : store.nodeOf(ctx.editor.nodeId);
  if (node && !(G.whiteboard && G.whiteboard.isActive())) paintHead(node, ctx.editor.text);
}

G.editView = { createView, renderPreview, reload, openId: () => ctx.editor.nodeId,
  refreshHead, scheduleHead };
})(window.Garden);
