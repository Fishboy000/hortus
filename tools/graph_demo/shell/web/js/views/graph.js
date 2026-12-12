window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 知识图谱视图：全屏力导向图（d3 是本地静态文件 web/vendor，不是 npm 包）。
// 对外只暴露 G.graphview = { open, close, isOpen }；入口是 rail feature「graph」与顶栏 tab。
// 画布怎么画在 components/graphrender.js，谁能进画布在 components/graphexpand.js，
// 右侧面板的 DOM 在 components/graphpanel.js。
//
// 两条不能破的约定：
//   1. 双击跳回笔记一律走 G.app.jumpToNode(id)（那里负责先关图再切视图）；
//   2. 图谱面板不保存正文：正文编辑统一「打开笔记」回主编辑器，避免第二套保存链。

const { api } = G.api;
const { toast } = G.ui;

const DOM_IDS = { search: 'gvSearch', fitBtn: 'gvFit', legendBtn: 'gvLegend',
  starBtn: 'gvStar', closeBtn: 'gvClose', count: 'gvCount', notice: 'gvNotice' };

let opened = false;
let loaded = false;        // 数据已成功拿到并画过
let stale = true;          // 数据可能过期（首次进入 / 节点或正文改过）
let wired = false;
let raw = { nodes: [], links: [] };
let nodes = [];
let links = [];
let byId = new Map();
let show = { folders: false, dangling: true, starred: false, refs: false };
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
async function open() {
  cacheDom();
  wire();
  if (opened) return;                    // 顶栏 tab 与 rail 都可能触发，只画一次
  opened = true;
  if (G.app && G.app.switchTab) G.app.switchTab('graph');
  dom.view.hidden = false;
  dom.view.style.display = '';
  dom.edit.hidden = true;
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
  let data = null;
  try {
    data = await api.graphData({ include_dangling: show.dangling, starred_only: show.starred });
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
    onClick, onDblClick, onBlank: clearHighlight,
  });
  shownCount = visible.length;
  dom.notice.hidden = !G.graphexpand.isHeavy();
  if (G.graphexpand.isHeavy()) {
    dom.notice.textContent = `节点过多（${nodes.length}）：只画一级与有引用的笔记，可用搜索定位`;
  }
  dom.count.textContent = countLine(visible.length, drawn.length);
  syncPanel();                            // 重拉后节点可能没了/字段变了，面板跟上
  // 增量重绘会把 hit/near/dim 全冲掉：不补回来的话点一下徽标刚选的节点就"退色"了；
  // 全量重绘（刷新/切开关）是"重新来过"，选中态就让它跟着清掉
  if (keep) relight(); else litIds = [];
  // 图例开着时重画一次：切「显示全部文件夹」会改变密集模式，提示行要跟着出现/消失
  if (!dom.detail.hidden && G.graphpanel.shownId() === null) G.graphpanel.legend();
}

/* 计数栏：密集模式只画父子骨架，不提示的话用户会以为引用边丢了；展开过就报一声有几处 */
function countLine(vis, edges) {
  let line = `节点 ${vis} / ${nodes.length} · 边 ${edges}`;
  if (G.graphrender.isDense()) line += ' · 点击节点看全部连线';
  const k = G.graphexpand.count();
  if (k) line += ` · 已展开 ${k} 处`;
  return line;
}

/* 面板开着时，树里的改名 / 收藏 / 标签要立刻反映到面板与标签文字上。
   数据没变就什么都不做（sync 内部按指纹判），别把展开的附件区块刷掉。 */
function syncPanel() {
  const id = G.graphpanel.shownId();
  if (id === null) return;
  const d = byId.get(id) || byId.get(Number(id));
  if (!d) { G.graphpanel.hide(); return; }
  const tree = G.store.nodeOf(d.id);
  if (!tree) return;                      // 幽灵节点没有树数据
  if (tree.name !== d.name) {
    d.name = tree.name;
    G.graphrender.setName(d.id, d.name);
  }
  if (!!tree.is_starred !== !!d.is_starred) {
    d.is_starred = !!tree.is_starred;
    G.graphrender.setStarred(d.id, d.is_starred);
  }
  d.tags = (tree.tags || []).slice();
  G.graphpanel.sync(d);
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
    state: () => ({ ...show, dense: G.graphrender.isDense() }),
    // 断链开关会重新请求后端参数；没等结果回来就切走的话，下次进入必须重拉
    set: (key, on) => { show[key] = on; if (key === 'dangling') stale = true; },
    redraw: () => apply(),
    // 引用线常显只切画布 class：重排一次会把用户当前看的位置抖掉
    refs: (on) => G.graphrender.setRefs(on),
    reload,
  });
  // 树数据变了（改名/收藏/标签/回收站）就同步面板；面板没开时 syncPanel 直接返回
  G.store.subscribe(syncPanel);
  // 右键菜单：绑在画布容器上（SVG 每次重画都会换，容器不换），菜单内容交给 ctxmenu-graph
  G.ctxmenu.bind(dom.canvas, (event) => G.ctxmenuGraph.build(event));
  dom.search.addEventListener('input', () => search(dom.search.value));
  dom.closeBtn.addEventListener('click', () => close());
  // 「重置视图」= 解钉重新分布 → 收敛后再钉住并适配（见 graphrender.settle）
  dom.fitBtn.addEventListener('click', () => {
    if (!G.graphrender.relayout()) toast('图还没画出来');
  });
  dom.legendBtn.addEventListener('click', toggleLegend);
  dom.starBtn.addEventListener('click', async () => {
    show.starred = !show.starred;
    stale = true;                          // 请求没回来就被切走时，别让旧图冒充新结果
    dom.starBtn.classList.toggle('on', show.starred);
    await reload();
  });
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
function onClick(event, d) {
  event.stopPropagation();
  litIds = [d.id];
  G.graphrender.highlight(d.id);
  G.graphpanel.show(d);
}

/* 展开徽标：只放直接子级，孙子要靠子级自己的徽标再点开 —— 一次爆出整棵子树会糊满屏。
   收起时 graphexpand 会把失效的展开项剪掉，深层展开跟着一起收回，不留孤点。 */
function toggleExpand(id) {
  const res = G.graphexpand.toggle(id, {
    shown: shownCount, dense: G.graphrender.isDense(), denseAt: G.graphrender.isDenseAt,
  });
  if (!res.ok) { toast(res.why); return; }
  apply(true);                             // 增量重绘：保住用户当前的缩放与平移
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
  jumpTo(d.id);
}

function jumpTo(id) {
  if (G.app && G.app.jumpToNode) G.app.jumpToNode(id, { backGraph: true });
  else close();
}

function clearHighlight() {
  litIds = [];
  G.graphrender.clearHighlight();
  G.graphpanel.hide();
}

function search(keyword) {
  const q = keyword.trim().toLowerCase();
  if (!q) {
    clearHighlight();
    return;
  }
  const hits = nodes.filter((n) => String(n.name).toLowerCase().includes(q)
    || (n.tags || []).some((t) => String(t).toLowerCase().includes(q)));
  if (!hits.length) {
    toast('没有匹配的节点');
    return;
  }
  const first = hits[0];
  litIds = hits.map((n) => n.id);
  G.graphrender.highlight(litIds);
  G.graphrender.flyTo(byId.get(first.id) || first);
  G.graphpanel.show(byId.get(first.id) || first);
  dom.count.textContent = `命中 ${hits.length} 个：${hits.slice(0, 3).map((n) => n.name).join(' / ')}`;
}

/* nodeOf 给右键菜单用：dataset 取到的是字符串，真节点 id 是数字，两头都认 */
G.graphview = { open, close, isOpen, invalidate, fit: () => G.graphrender.fit(), reload,
  nodeOf: (id) => byId.get(id) || byId.get(Number(id)) || null };
})(window.Garden);
