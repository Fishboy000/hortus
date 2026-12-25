/* 白板主入口：打开 .canvas 附件 → 替换正文区；切节点自动保存并退回正文。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const { api } = G.api;
let ctx = null;
let node = null;
let attId = null;
let state = null;
let dom = null;
let saving = false;
let autosaveTimer = null;
let saveErrShown = false;
let unwatch = null;
let boardName = '';
/* 「从这块白板跳进了某篇笔记」的一次性回执：{attId, nodeId, childId}。
   用户返回白板节点（面包屑 / 树双击 / 返回上一篇）时，把画布重新挂回来——
   那个节点的正文本来就是空的，只渲染正文等于「白板没了」，看起来像没退回去。
   ★ 只有「落在 nodeId 上」才消费：进入那篇笔记本身（childId）这一跳必须让它活着，
   否则第一次 navigate 就把回执吃掉了，返回时啥也不剩。绕去别处则作废。 */
let returnTo = null;

function expectReturn(attId, nodeId, childId) {
  returnTo = (attId && nodeId !== null && nodeId !== undefined)
    ? { attId, nodeId, childId } : null;
}

function takeReturn(nodeId) {
  if (!returnTo) return null;
  if (returnTo.nodeId === nodeId) {           // 命中：挂回画布，回执用完即弃
    const attId = returnTo.attId;
    returnTo = null;
    return attId;
  }
  if (returnTo.childId === nodeId) return null;   // 正在进入那篇笔记：回执照旧留着
  returnTo = null;                                // 去了别处：这一趟不再是「返回」
  return null;
}

function isActive() { return !!dom && !!state; }

/* 首屏点白板时树可能还没拉下来，等归属节点出现后只补齐反链与引用；
   标题始终显示白板名，不能随节点加载被覆盖。卸载时退订，别留着改别人的界面。 */
function watchOwner(nodeId) {
  if (unwatch) unwatch();
  unwatch = G.store.subscribe(() => {
    if (!isActive() || !node || !node.pending) return;
    const real = G.store.nodeOf(nodeId);
    if (!real) return;
    node = real;
    G.rightpanel.renderBacklinks(real);
    G.rightpanel.renderOutlinks(real);
    unwatch();
    unwatch = null;
  });
}

function buildDom() {
  const stage = document.createElement('div');
  stage.className = 'wb-stage';
  stage.innerHTML =
    '<div class="wb-world"><svg class="wb-wires">' +
    '<path id="wbPreview" class="wb-preview off"></path></svg>' +
    '<div class="wb-cards"></div><div class="wb-guides"></div></div>';
  return { stage, world: stage.querySelector('.wb-world'), cards: stage.querySelector('.wb-cards'),
    edges: stage.querySelector('.wb-wires'), guides: stage.querySelector('.wb-guides'),
    preview: stage.querySelector('#wbPreview'), tools: null, edgeTools: null,
    dock: null, rail: null, state: null };
}

/* 连线工具条的四颗按钮同属选中态，菜单锚在按钮下沿；方向按钮在子菜单开着时亮一下。 */
function edgeAction(act) {
  const bar = document.getElementById('wbEdgeTools');
  const r = bar.getBoundingClientRect();
  if (act === 'edge-color') {
    B.menu.colors(r.right - 4, r.bottom + 4, (c) => B.actions.run('edge-color', c));
    return;
  }
  if (act === 'edge-direction') {
    const edge = state.edges.find((e) => e.id === state.selEdge);
    B.menu.directions(r.left + r.width / 2, r.bottom + 4, B.edgeEdit.directionOf(edge),
      (d) => B.actions.run('edge-direction', d));
    const btn = bar.querySelector('[data-act="edge-direction"]');
    if (btn) btn.classList.add('on');
    return;
  }
  B.actions.run(act);
}

function toolAction(act) {
  if (act.indexOf('edge-') === 0) return edgeAction(act);
  if (act === 'color') {
    const r = document.getElementById('wbCardTools').getBoundingClientRect();
    B.menu.colors(r.right - 4, r.bottom + 4, (c) => B.actions.run('color', c));
    return;
  }
  B.actions.run(act);
}

function mount(c, whiteboardName) {
  ctx = c;
  dom = buildDom();
  dom.state = state;
  B.render.init(dom);
  dom.tools = B.menu.cardTools(dom.stage, toolAction);
  dom.edgeTools = B.menu.edgeTools(dom.stage, toolAction);
  dom.dock = B.menu.newDock(dom.stage, (kind) => B.actions.newAtCenter(kind));
  const core = { state, dom, attId, rebuild: () => B.render.rebuild(state),
    applyView: (v) => B.render.applyView(v) };
  B.actions.init(core);
  B.view.init(core);
  if (B.ai) {                                     // 园丁白板提案：幽灵预览 / 拖动 / 确认落板
    B.ai.bind({ attId: () => attId, state: () => state, dom,
      rebuild: () => B.render.rebuild(state), applyView: (v) => B.render.applyView(v), save });
  }
  if (G.wbLevel) {                                // 层级只借四个出入口，不碰白板内部
    G.wbLevel.bind({ attId: () => attId, state: () => state, save,
      rebuild: () => B.render.rebuild(state), snapshot: () => B.actions.snapshot() });
  }
  dom.rail = B.view.rail(dom.stage);
  B.render.rebuild(state);
  dom.stage.appendChild(dom.tools);
  dom.stage.appendChild(dom.edgeTools);

  ctx.bodyEl.classList.remove('editing');   // 白板不是编辑态：先把 textarea 那套零内边距状态拆掉
  ctx.bodyEl.classList.add('wb-active');    // 画布要铺满正文区，否则底部 60px 留白会让新建条悬空
  ctx.bodyEl.replaceChildren(dom.stage);
  /* 画布接管正文后编辑器不该再记着上一篇笔记：Esc 存盘退出会走 editView.reload()，
     那是按 editor.nodeId 重读的，留着旧 id 会把用户直接扔回刚才那篇笔记。 */
  if (G.shell && G.shell.editor && node.id !== undefined && node.id !== null) {
    G.shell.editor.nodeId = node.id;
  }
  ctx.titleEl.textContent = whiteboardName;
  ctx.metaEl.textContent = '白板 · ' + state.nodes.length + ' 张卡片';
  ctx.modeToggleEl.style.display = 'none';       // 白板不是 markdown，编辑/预览切换无意义
  G.rightpanel.renderToc('');
  G.rightpanel.renderBacklinks(node);
  G.rightpanel.renderOutlinks(node);
  B.interact.bind(dom, state);
  // 自动存盘（1.5s 心跳）：以前只在离开白板时存，手机切后台 / 进程被系统杀掉就丢掉未存的改动。
  // 桌面同样受益：停手一会儿就落盘，不用等切节点。
  if (autosaveTimer) { clearInterval(autosaveTimer); autosaveTimer = null; }
  autosaveTimer = setInterval(() => {
    if (isActive() && state && state.dirty && !saving) save();
  }, 1500);
  B.view.fit();                                   // 打开时先把全部卡片装进视口
  B.actions.hydrateAll();
  window.BoardDemo = state;                       // 探针调试句柄
}

/* 给园丁的只读快照：板子没开就返回 null（别让每轮对话都白付一段白板提示词）。
   opts 透传 since / diff，由 wb-observe 决定回全量还是一行 unchanged。 */
function observePayload(opts) {
  if (!state || !B.observe) return null;
  const meta = { attId, name: boardName, nodeId: node ? node.id : null };
  // 视口中心的世界坐标：模型说「在屏幕中间 / 当前视野里」时，自动排版从这里附近起板
  if (dom && dom.stage && state.view && dom.stage.getBoundingClientRect) {
    const box = dom.stage.getBoundingClientRect(), v = state.view;
    meta.viewport = { x: Math.round((box.width / 2 - v.x) / v.k),
      y: Math.round((box.height / 2 - v.y) / v.k) };
  }
  return B.observe.payload(state, meta, opts);
}

/* 附件改名 / 移动后：后端已经把磁盘上的画布卡补好了（`AttachmentOps::_rewrite`），
   但**正开着**的白板内存里还是旧路径 —— 再存一次盘就会把旧路径写回去，左栏引用也会
   认不出、整栏被清空。这里把内存里的卡一起换掉并重新水合缩略图。
   不改 dirty：磁盘内容后端已写好，这里只对齐内存，没必要逼出一次多余的存盘。 */
function relinkRefs(oldRef, newRef) {
  if (!state || !oldRef || !newRef || oldRef === newRef) return 0;
  const changed = B.geo.relinkCards(state.nodes, oldRef, newRef);
  for (const n of changed) {
    if (B.actions && B.actions.hydrateOne) B.actions.hydrateOne(n, null);
  }
  if (changed.length && ctx && ctx.rebuild) ctx.rebuild();
  return changed.length;
}

/* ctx 不依赖 editView 内部：白板只碰标题/正文/切换按钮四个 DOM，欢迎页同款写法 */
function viewContext() {
  return {
    bodyEl: document.getElementById('body'),
    titleEl: document.getElementById('title'),
    metaEl: document.getElementById('meta'),
    modeToggleEl: document.getElementById('modeToggle'),
  };
}

async function open(attIdOrRef, viewCtx) {
  let id = String(attIdOrRef || '').replace(/^attachment:\/\//, '');
  const c = viewCtx || viewContext();
  if (!c.bodyEl) { G.ui.toast('白板还没就绪'); return false; }
  // 入参不一定附件 id：画布里的 .canvas 引用卡、正文附件链接给的都是相对路径。
  // 先换 id 再决定要不要离开当前白板——换不成时界面得原样留着（拆了就是白屏）。
  if (!id || /[\/.]/.test(id)) {
    const info = id ? await api.attachmentsResolve(id).catch(() => null) : null;
    if (!info || !info.id) { G.ui.toast('找不到这块白板 · 可能已被移动或删除'); return false; }
    id = String(info.id);
  }
  if (isActive() && attId === id) return true;   // 同一张重复点：不重开，保住当前视口
  // 先读新板再离开旧板：读不出来（文件损坏/被删）时旧画布还留在屏幕上，不会白屏
  const raw = await api.attachmentsCanvasRead(id).catch(() => null);
  if (!raw) { G.ui.toast('白板文件读不出来'); return false; }
  if (isActive() && !(await leave())) return false;  // 先存旧的一张，别让切板吃掉改动
  const activeId = G.editView && G.editView.openId ? G.editView.openId() : G.store.get().selectedId;
  const current = G.store.nodeOf(activeId) || G.store.nodeOf(G.store.get().selectedId);
  // 顶部标题只认白板附件名；归属节点仅用于反链、引用与返回原文。
  // ★ 两者都查不到时不能拒绝打开：首屏刚启动、树还没拉下来（或归属节点被删）时，
  //   白板内容是好的、附件也能读出来，只因为前端树上还没有这个节点就说「先选中一个节点」，
  //   用户得先点一篇笔记再回来——正是「刚打开页面直接点白板不渲染」的根因。
  const whiteboardName = String(raw.name || id).replace(/\.canvas$/i, '') || '未命名白板';
  boardName = whiteboardName;
  const owner = raw.node_id === null || raw.node_id === undefined
    ? null : G.store.nodeOf(raw.node_id);
  const host = owner || current || {
    id: raw.node_id,
    name: whiteboardName,
    children: [],
    pending: true,                      // 标一下：反链与引用等树就绪再补
  };
  attId = id;
  node = host;
  state = B.geo.parseCanvas(raw.content);
  returnTo = null;                     // 画布已经挂回来了，别让这条回执再触发一次
  // 引用两栏与画布同源：读回来先喂给 store，左栏「白板文件层级」直接按它画组。
  if (G.wbLevel) G.wbLevel.enter(raw, id);
  if (G.welcome) G.welcome.restoreChrome();
  mount(c, whiteboardName);
  if (host.pending) watchOwner(raw.node_id);
  return true;
}

async function save() {
  if (!isActive() || !state.dirty || saving) return true;
  saving = true;
  const text = B.geo.serializeCanvas(state);
  const ok = await api.attachmentsCanvasWrite(attId, text).catch(() => null);
  saving = false;
  if (!ok) {
    // 自动存盘每 1.5s 重试一次：失败提示只弹第一回，免得一直刷屏
    if (!saveErrShown) { G.ui.toast('白板保存失败，内容还在内存里'); saveErrShown = true; }
    return false;
  }
  saveErrShown = false;
  state.dirty = false;
  // 后端按画布里的 file 卡反解出两栏引用，左栏层级按同一份口径刷新。
  if (G.wbLevel) G.wbLevel.syncAfterSave(attId, ok);
  return true;
}

/* 切节点/回欢迎页：canLeave 调这里；保存成功才把 DOM 交还给正文渲染。
   存盘失败时**保留界面**——拆掉就等于把内存里的改动一起扔了，用户连重试都没机会。 */
async function leave() {
  if (!isActive()) return true;
  const ok = await save();
  if (!ok) return false;
  unmount();
  return true;
}

function unmount() {
  if (autosaveTimer) { clearInterval(autosaveTimer); autosaveTimer = null; }
  saveErrShown = false;
  if (unwatch) { unwatch(); unwatch = null; }
  if (G.shell && G.shell.view && G.shell.view.leaveWhiteboardLevel) {
    G.shell.view.leaveWhiteboardLevel();
  }
  B.menu.close();
  B.interact.unbind();
  if (B.ai) B.ai.clear('unmounted');       // 关板 / 切板时拆掉未确认的幽灵预览（不写 state）
  if (dom && dom.stage && dom.stage.parentNode) dom.stage.remove();
  if (ctx && ctx.bodyEl) ctx.bodyEl.classList.remove('wb-active');
  if (ctx && ctx.modeToggleEl) ctx.modeToggleEl.style.display = '';
  state = null;
  dom = null;
  ctx = null;
  node = null;
  attId = null;
  boardName = '';
  window.BoardDemo = null;
}

/* 附件点击入口：attopen 认出 .canvas 后转到这里 */
async function openFromAttachment(ref) { return open(ref); }

/* 新建白板三个入口共用：挂当前节点下，与新建节点同一口径 */
async function createForCurrent(parentId) {
  const id = parentId || (G.store.get().selectedId !== null
    ? G.store.get().selectedId : (G.editView && G.editView.openId && G.editView.openId()));
  if (id === null || id === undefined) return G.ui.toast('先选中一个节点');
  const res = await api.attachmentsCanvasCreate(Number(id), '未命名白板');
  if (!res) return G.ui.toast('新建白板失败');
  G.ui.toast('已新建白板');
  if (G.editView && G.editView.reload) G.editView.reload();
  return res;
}

/* 右键「新建白板」：建在树的当前层（currentFolder），不是选中节点 */
function createIn(parentId) {
  return createForCurrent(parentId === undefined ? null : parentId);
}

/* 选择窗：新建按钮 / 双击空白 / 右键「新建白板」共用 */
function chooser(parentId) {
  const body = document.createElement('div');
  body.className = 'wb-chooser';
  body.textContent = '在当前节点下新建：';
  G.ctxmenuDialog.open({
    title: '新建', body, okText: '新建列表', altText: '新建白板', hint: '',
    onOk: (close) => { close(); if (G.appnode) G.appnode.createNode(); },
    onAlt: (close) => { close(); createForCurrent(parentId); },
  });
}

G.whiteboard = Object.assign(B, { open, openFromAttachment, save, leave, isActive,
  createForCurrent, createIn, chooser, unmount, expectReturn, takeReturn, relinkRefs,
  observePayload });
})(window.Garden);
