window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 知识图谱视图：全屏力导向图（d3 是本地静态文件 web/vendor，首次开图才注入）。
// 对外只暴露 G.graphview = { open, close, isOpen }；入口是 rail feature「graph」与顶栏 tab。
// 画布怎么画在 components/graphrender.js，谁能进画布在 components/graphexpand.js，
// 左侧面板的 DOM 在 components/graphpanel.js。
//
// 两条不能破的约定：
//   1. 双击跳回笔记一律走 G.app.jumpToNode(id)（那里负责先关图再切视图）；
//   2. 图谱面板不保存正文：正文编辑统一「打开笔记」回主编辑器，避免第二套保存链。

const { api } = G.api;
const { toast } = G.ui;

const DOM_IDS = { search: 'gvSearch', searchDd: 'gvSearchDd', fitBtn: 'gvFit', legendBtn: 'gvLegend',
  starBtn: 'gvStar', closeBtn: 'gvClose', count: 'gvCount', notice: 'gvNotice' };

/* 「只看这一圈」开关要动画面，画布那几步留在本文件（graphfocus 只记状态与浮标） */
const FOCUS_HOOKS = {
  redraw: () => apply(false),
  refit: () => { if (G.graphrender.refit) G.graphrender.refit(); },
  scale: () => G.graphrender.scale(),
  centerOn: (id, k) => {
    const d = byId.get(id) || byId.get(Number(id));
    if (d) G.graphrender.centerOn(d, k);
  },
  light: (id) => { litIds = [id]; G.graphrender.highlight(id); },
  unlight: () => { litIds = []; },
  hidePanel: () => G.graphpanel.hide(),
  syncBar: () => G.graphzoom.sync(show),
};

let opened = false;
let loaded = false;        // 数据已成功拿到并画过
let stale = true;          // 数据可能过期（首次进入 / 节点或正文改过）
let wired = false;
let raw = { nodes: [], links: [] };
let nodes = [];
let links = [];
let byId = new Map();
/* 展开层级：面板「图例与开关」里的分段控件写的档位，存 ui_state（localStorage 先行）。
   值是节点深度上限（根 = 0），'all' 表示不设限。刷新后按存值恢复，不回到默认档。 */
const DEPTH_KEY = 'dg-graph-depth';
const DEPTH_FALLBACK = 3;
function readDepth() {
  const raw = G.persist ? G.persist.readStr(DEPTH_KEY, String(DEPTH_FALLBACK)) : String(DEPTH_FALLBACK);
  if (raw === 'all') return Infinity;
  const n = Number(raw);
  // 只认 1–7：库里最深 7 层，越界值一律退回默认档，别让坏值把图收成空
  return Number.isFinite(n) && n >= 1 ? Math.min(7, Math.floor(n)) : DEPTH_FALLBACK;
}

let show = { folders: false, dangling: true, starred: false, refs: false, depth: readDepth() };
let shownCount = 0;        // 上一次画了多少个可见节点：展开前的跨档检查要用
let visSet = new Set();    // 上一次真正进过画布的 id，收起态判断用
let litIds = [];           // 当前选中/搜到的一批 id，增量重绘后要补回去

const dom = {};

function cacheDom() {
  dom.edit = document.getElementById('view-edit');
  dom.view = document.getElementById('view-graph');
  dom.canvas = document.getElementById('graphCanvas');
  dom.detail = document.getElementById('graphDetail');
  for (const key of Object.keys(DOM_IDS)) dom[key] = document.getElementById(DOM_IDS[key]);
}

/* ---------------- 打开 / 关闭 ---------------- */
/* d3（280KB）只有图谱用：首次开图才注入，不占首屏。注入失败清掉 pending，
   下次开图重试；加载期间用户切走由 open() 里的 opened 复查兜住。 */
let d3pending = null;
function loadD3() {
  if (window.d3) return Promise.resolve();
  if (!d3pending) {
    d3pending = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = 'vendor/d3.v7.min.js';
      s.onload = () => resolve();
      s.onerror = () => { d3pending = null; reject(new Error('d3 加载失败')); };
      document.head.appendChild(s);
    });
  }
  return d3pending;
}

async function open() {
  cacheDom();
  wire();
  if (opened) return;                    // 顶栏 tab 与 rail 都可能触发，只画一次
  opened = true;
  if (G.app && G.app.switchTab) G.app.switchTab('graph');
  dom.view.hidden = false;
  dom.view.style.display = '';
  dom.edit.hidden = true;
  try {
    await loadD3();
  } catch (err) {
    toast('图谱组件加载失败，请刷新重试');
    close();
    return;
  }
  if (!opened) return;                   // d3 还在路上时用户已经切走
  // 数据没变就直接复用上次的画布：不请求、不重排，视口与节点位置原样保留。
  // 窗口大小变过（关闭期间 resize 被跳过）才重新适配一次。
  if (loaded && !stale) {
    if (G.graphrender.resize(measure())) G.graphrender.fit();
    return;
  }
  await reload();
}

function close() {
  cacheDom();
  if (!opened) return;
  opened = false;
  // 菜单挂在 body 上，关图时一并收掉，免得它悬在笔记视图上
  if (G.ctxmenu) G.ctxmenu.close();
  // 布局没收敛就被关掉（比如刚打开就双击跳走）：坐标不可复用，下次进入重新拉
  if (!G.graphrender.pause()) { loaded = false; stale = true; }
  dom.view.hidden = true;
  dom.view.style.display = 'none';
  dom.edit.hidden = false;
  // switchTab('graph') 曾把 #view-edit 的 inline display 设成 none，
  // 只清 hidden 属性是修不回来的 —— 不补这一行，跳回笔记后整块正文区是空白。
  dom.edit.style.display = '';
  G.graphpanel.hide();
  // 顶栏 tab 跟着回到「笔记编辑」，否则跳回笔记后 tab 还亮着「知识图谱」
  if (G.app && G.app.syncTabs) G.app.syncTabs('edit');
}

function isOpen() {
  return opened;
}

async function reload() {
  // 首开时 app.js 才刚 await persist.load()，模块顶层那次 readDepth 只读到 localStorage；
  // 这里重读一次，把后端 ui_state 里的档位捞回来（改档只走 redraw，不会被这行冲掉）
  show.depth = readDepth();
  let data = null;
  try {
    data = await G.graphbloom.wrap(api.graphData({ include_dangling: show.dangling, starred_only: show.starred }));
  } catch (err) {
    return false;                        // api 层已 toast；保留旧图，下次进入再试
  }
  // 请求期间用户可能已经切走：别在隐藏的画布上算一个 320×240 的布局
  if (!opened) return false;
  // 网络失败时 api 返回 fallback（stats 为空），不能当成有效数据缓存
  if (!data || !data.stats || !data.stats.generated_at) return false;
  raw.nodes = data.nodes || [];
  raw.links = data.links || [];
  apply();
  loaded = true;
  stale = false;
  return true;
}

/* 节点或正文改过：只标脏，等下次进入图谱再拉，不在后台重排。 */
function invalidate() {
  stale = true;
  G.graphsearch.reset();                 // 库变了：搜索的命中缓存一并作废
}

/* keep=true 是增量重绘（点展开/收起徽标）：graphrender 会保住当前缩放与平移，
   只把新节点的坐标摆到父节点外围。全量重绘（首开、刷新、切开关）才重新适配。 */
function apply(keep) {
  nodes = raw.nodes;
  links = raw.links.map((l) => ({ source: l.source, target: l.target, type: l.type }));
  byId = new Map(nodes.map((n) => [n.id, n]));
  G.graphexpand.build(nodes, links);
  const visible = G.graphexpand.pick(show);
  const size = measure();
  // 只给增量重绘摆坐标：首次全量渲染让 d3 自己按 phyllotaxis 铺开。
  // 都摆的话 239 个节点会挤进父节点周围几十像素，斥力一推就炸成上万像素的摊（fit 后 0.07x）。
  if (keep) G.graphexpand.seed(size);
  visSet = new Set(visible.map((n) => n.id));
  // forceLink 会把元素里的 source/target 换成节点对象，给它一份副本，别污染 links
  const drawn = links.filter((l) => visSet.has(l.source) && visSet.has(l.target))
    .map((l) => ({ source: l.source, target: l.target, type: l.type }));
  // 父级被深度收敛藏掉时，父子边两头不齐会被整条丢掉 ⇒ 笔记成了孤点；
  // 给它们补一条到最近可见祖先的挂靠边（只画不写数据，展开父级后自动回落到直连）
  for (const edge of G.graphexpand.hang()) drawn.push(edge);
  G.graphrender.render({
    canvas: dom.canvas, visible, links: drawn, allLinks: links, size, refs: show.refs,
    badges: G.graphexpand.badges(), expanded: G.graphexpand.openSet(),
    onExpand: toggleExpand, keep: !!keep,
    onClick, onDblClick, onBlank: blankClick,
  });
  shownCount = visible.length;
  dom.notice.hidden = !G.graphexpand.isHeavy();
  if (G.graphexpand.isHeavy()) {
    dom.notice.textContent = `节点过多（${nodes.length}）：只画一级与有引用的笔记，可用搜索定位`;
  }
  G.graphhud.count(visible.length, drawn.length, nodes.length);
  G.graphpanel.syncStore();                            // 重拉后节点可能没了/字段变了，面板跟上
  // 增量重绘会把 hit/near/dim 全冲掉：不补回来的话点一下徽标刚选的节点就"退色"了；
  // 全量重绘（刷新/切开关）是"重新来过"，选中态就让它跟着清掉
  if (keep) relight(); else litIds = [];
  // 图例开着时重画一次：切「显示全部文件夹」会改变密集模式，提示行要跟着出现/消失
  if (!dom.detail.hidden && G.graphpanel.shownId() === null) G.graphpanel.legend();
  if (G.graphzoom) G.graphzoom.sync(show);   // 图标条开关态跟 show 走（只看星标 → 星星点亮）
  if (G.graphfocus) G.graphfocus.sync();     // 浮标跟着「开关开着 + 真在聚焦」两件事走
}

function measure() {
  const box = dom.canvas.getBoundingClientRect();
  return { w: Math.max(320, box.width), h: Math.max(240, box.height) };
}

/* ---------------- 事件接线 ---------------- */
function wire() {
  if (wired || !dom.view) return;
  wired = true;
  G.graphpanel.init({
    links: () => links,
    open: jumpTo,
    openBoard,
    state: () => ({ ...show, dense: G.graphrender.isDense() }),
    // 断链开关会重新请求后端参数；没等结果回来就切走的话，下次进入必须重拉
    set: (key, on) => { show[key] = on; if (key === 'dangling') stale = true; },
    // 展开层级：只改可见集，数据没变，不必 stale；写档位后由面板接着调 redraw
    setDepth: (cap) => {
      show.depth = cap;
      if (G.persist) G.persist.set(DEPTH_KEY, cap === Infinity ? 'all' : String(cap));
    },
    redraw: () => apply(),
    // 引用线常显只切画布 class：重排一次会把用户当前看的位置抖掉
    refs: (on) => G.graphrender.setRefs(on),
    reload,
  });
  // 树数据变了（改名/收藏/标签/回收站）就同步面板；面板没开时 syncStore 直接返回
  G.store.subscribe(() => G.graphpanel.syncStore());
  // 右键菜单：绑在画布容器上（SVG 每次重画都会换，容器不换），菜单内容交给 ctxmenu-graph
  G.ctxmenu.bind(dom.canvas, (event) => G.ctxmenuGraph.build(event));
  // 搜索只出目标列表，点一条才定位（取数 / 画列表在 components/graphsearch.js）
  G.graphsearch.init({ input: dom.search, dd: dom.searchDd, deps: searchDeps() });
  dom.search.addEventListener('input', () => G.graphsearch.onInput(dom.search.value));
  dom.closeBtn.addEventListener('click', () => close());
  // 「只看这一圈」的状态机在 components/graphfocus.js，画布那几步由 FOCUS_HOOKS 注入；
  // 浮标与点击绑定也归它自己（module 顶部就能拿到 #gvFocusBack，不必在这里多插一手）
  G.graphfocus.init(FOCUS_HOOKS);
  G.graphhud.init({ box: dom.count });     // 左下计数栏，文案在 components/graphhud.js
  // 「重置视图」= 解钉重新分布 → 收敛后再钉住并适配（见 graphrender.settle）
  dom.fitBtn.addEventListener('click', () => {
    if (!G.graphrender.relayout()) toast('图还没画出来');
  });
  dom.legendBtn.addEventListener('click', toggleLegend);
  G.graphzoom.bind(dom.view);              // 右下角图标条（缩放 / 适配）
  dom.starBtn.addEventListener('click', toggleStarMode);
  // 隐藏时 measure() 会量到 0，把画布写成 320×240；打开时再统一量一次并适配
  window.addEventListener('resize', () => {
    if (!dom.view.hidden) G.graphrender.resize(measure());
  });
}

function toggleLegend() {
  if (dom.detail.hidden) G.graphpanel.legend();
  else G.graphpanel.hide();
}

/* ---------------- 交互 ---------------- */
/* 单击只做「看关系」：高亮一跳邻居（2026-12-09 用户反馈详情框总挡视线后改）。
   详情按需：右键「节点详情」；搜索命中仍自动开。面板开着别的节点/图例就先收掉。
   「只看这一圈」的判定在 graphfocus.click，返回 false 就落回这里的高亮老路。 */
function onClick(event, d) {
  event.stopPropagation();
  const shown = G.graphpanel.shownId();
  if (!dom.detail.hidden && (shown === null || String(shown) !== String(d.id))) G.graphpanel.hide();
  if (G.graphfocus && G.graphfocus.click(d.id)) return;
  litIds = [d.id];
  G.graphrender.highlight(d.id);
}

/* 展开徽标：只放直接子级，孙子要靠子级自己的徽标再点开 —— 一次爆出整棵子树会糊满屏。
   收起时 graphexpand 会把失效的展开项剪掉，深层展开跟着一起收回，不留孤点。 */
function toggleExpand(id) {
  const res = G.graphexpand.toggle(id, expandCtx());
  if (!res.ok) { toast(res.why); return; }
  apply(true);                             // 增量重绘：保住用户当前的缩放与平移
}

/* 展开前的跨档检查要用当前可见量：徽标展开与搜索定位共用这一份口径 */
function expandCtx() {
  return { shown: shownCount, dense: G.graphrender.isDense(),
    denseAt: G.graphrender.isDenseAt };
}

/* 增量重绘会重建整张 SVG，hit/near/dim 全冲掉；展开/收起之后把选中态补回来。
   这次没进画布的节点不补 —— 高亮一个看不见的点没有意义。 */
function relight() {
  const alive = litIds.filter((one) => visSet.has(one));
  litIds = alive;
  if (alive.length) G.graphrender.highlight(alive.length === 1 ? alive[0] : alive);
}

function onDblClick(event, d) {
  event.stopPropagation();
  if (String(d.id).indexOf('d:') === 0) {
    toast('这是断链幽灵节点，没有对应笔记');
    return;
  }
  if (d.type === 'board') { openBoard(d); return; }
  jumpTo(d.id);
}

/* 白板节点双击/面板按钮的落点：先关图（白板画在正文区，图谱是全屏覆盖层），再按附件 id 打开。
   不跳归属笔记：用户点的就是那块板，绕回笔记还得再点一次。
   打开成功补亮「返回图谱」——与 jumpTo 的 backGraph 口径对齐（2026-12-09 用户反馈）。 */
function openBoard(d) {
  close();
  if (!G.whiteboard || !G.whiteboard.open) { toast('白板组件还没加载，刷新重试'); return; }
  Promise.resolve(G.whiteboard.open(d.att_id))
    .then((ok) => { if (ok && G.apptab) G.apptab.setBackGraphVisible(true); })
    .catch(() => toast('白板打开失败'));
}

function jumpTo(id) {
  if (G.app && G.app.jumpToNode) G.app.jumpToNode(id, { backGraph: true });
  else close();
}

function clearHighlight() {
  litIds = [];
  G.graphrender.clearHighlight();
  G.graphpanel.hide();
  G.graphhud.reset();
}

/* 点空白 = 撤掉这一个动作（2026-12-03）：真在聚焦时跟 Esc 同义——回全图、开关不动；
   没在聚焦才走「去高亮」那条老路径，别让空白点击在开关开着时反而什么都不做 */
function blankClick() {
  if (G.graphfocus.exit()) return;
  clearHighlight();
}

/* ---------------- 搜索：只给三样真东西 ---------------- */
/* 词怎么取、列表怎么画在 components/graphsearch.js；这里交出「当前加载的节点、
   当前画布上的可见集、点了去哪」——不把画布状态复制到那边去。 */
function searchDeps() {
  return {
    nodes: () => nodes,
    visible: () => visSet,
    search: (q, limit) => api.search(q, limit),
    pick: pickHit,
    clear: clearHighlight,
    onList: (items) => G.graphhud.hits(items),
  };
}

/* 一条命中的落点：画布上有 → 高亮 + 飞过去 + 开面板（搜索是明确「找它」，仍自动开）；
   画布上没有 → 试就地展开沿途祖先，仍不可见（或密集模式拦下）就送去笔记并说明原因。 */
function pickHit(item) {
  const d = byId.get(item.key) || byId.get(Number(item.key));
  if (d && visSet.has(d.id)) {
    litIds = [d.id];
    G.graphrender.highlight(d.id);
    G.graphrender.flyTo(d);
    G.graphpanel.show(d);
    return;
  }
  const rev = d ? G.graphexpand.reveal(d.id, expandCtx()) : { ok: false, why: '' };
  if (d && rev.ok && revealThen(d)) return;
  if (item.jumpId != null) {
    G.appnav.jumpNote(Number(item.jumpId));
    toast((rev.why || '当前视图未显示该节点') + '，已打开笔记');
    return;
  }
  toast(rev.why || '这个节点在当前视图里没有落点');
}

/* 展开后重排一次，节点进了画布就照常定位（搜索命中仍自动开详情）；没进（父链断掉等）返回 false 交给兜底 */
function revealThen(d) {
  apply(true);
  if (!visSet.has(d.id)) return false;
  litIds = [d.id];
  G.graphrender.highlight(d.id);
  G.graphrender.flyTo(d);
  G.graphpanel.show(d);
  return true;
}

/* 只看星标：重拉数据后按 show.starred 重画。请求没回来就被切走时，stale 会挡住旧图冒充新结果 */
async function toggleStarMode() {
  show.starred = !show.starred;
  stale = true;
  dom.starBtn.classList.toggle('on', show.starred);
  await reload();
}

/* nodeOf 给右键菜单用：dataset 取到的是字符串，真节点 id 是数字，两头都认 */
G.graphview = { open, close, isOpen, invalidate, fit: () => G.graphrender.fit(), reload,
  apply: (keep) => apply(keep), clear: clearHighlight,
  focusMode: () => G.graphfocus.on(),
  setFocusMode: (on) => G.graphfocus.set(on),
  enterFocus: (id) => G.graphfocus.enter(id),
  exitFocus: () => G.graphfocus.exit(),
  openBoard,
  nodeOf: (id) => byId.get(id) || byId.get(Number(id)) || null };
})(window.Garden);
