window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 数据拉取层：树 / 附件徽标 / 统计 / 标签 / 最近访问。
// 只做「请求 → 写进 store → 该重画的喊一声」，不碰界面细节。

const { api } = G.api;
const store = G.store;

/* ---------------- 手机端首页缓存预加载 ----------------
   WebView 首帧 HTML 先显示占位，脚本/后端数据就绪前树与「最近打开」会空白几秒。
   每次数据变化后把不含正文的目录快照（树 + 最近打开 + 统计 + 附件计数）防抖写进
   localStorage；启动时先用它画一屏，再等 loadAll 拉到真实数据覆盖。只在手机宿主启用，
   桌面私密模式 localStorage 每启即清，写了也没用。 */
const CACHE_KEY = 'dg-lib-cache';
let cacheTimer = 0;

function cacheAllowed() {
  return !!(document.documentElement
    && document.documentElement.getAttribute('data-host') === 'mobile');
}

function saveCacheNow() {
  if (!cacheAllowed()) return;
  const s = store.get();
  if (!s.loaded) return;
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify({
      v: 1, tree: s.tree, recentLib: s.recentLib || [], stats: s.stats || null,
      attachmentCounts: s.attachmentCounts || {},
    }));
  } catch (err) { /* 超出配额/隐私模式就算了，不能拖慢正常使用 */ }
}

function scheduleCacheSave() {
  if (!cacheAllowed()) return;
  clearTimeout(cacheTimer);
  cacheTimer = setTimeout(() => { cacheTimer = 0; saveCacheNow(); }, 800);
}

function preloadCache() {
  if (!cacheAllowed()) return false;
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (!raw) return false;
    const c = JSON.parse(raw);
    if (!c || c.v !== 1 || !Array.isArray(c.tree) || !c.tree.length) return false;
    store.loadRecent();
    if (c.attachmentCounts && typeof c.attachmentCounts === 'object') {
      store.setAttachmentCounts(c.attachmentCounts);
    }
    if (Array.isArray(c.recentLib)) store.setRecentLib(c.recentLib);
    if (c.stats && typeof c.stats === 'object') store.setStats(c.stats);
    store.setTree(c.tree);
    return true;
  } catch (err) { return false; }
}

/* ---------------- 数据 ---------------- */
async function reloadTree(opts) {
  const [tree, counts] = await Promise.all([
    api.tree().catch(() => null),
    api.attachmentsCounts().catch(() => null),
  ]);
  if (counts) { store.setAttachmentCounts(counts.counts || {}); scheduleCacheSave(); }
  if (!tree) return false;      // 没拿到就留着上一棵树：画成空树比留着旧树更骗人
  // 整棵树要换掉了：正在拖的落点是照旧数据算的，一律作废（拖拽自己发起的重拉不会走到这，
  // 松手时已经先收摊了）
  if (G.treedrag) G.treedrag.abort();
  if (G.attachdrag) G.attachdrag.abort();
  store.setTree(tree);
  scheduleCacheSave();
  // 增删改 / 移动 / 重命名 / 星标 / 回收站恢复都会走到这里，图谱缓存随之失效
  if (G.graphview) G.graphview.invalidate();
  // 启动首屏自己并行调 loadStats，跳过这次延迟补刷，避免同一次启动拉两遍统计
  if (!(opts && opts.skipStatsSchedule)) scheduleStatsRefresh();
  return true;
}

/* 附件写操作后只刷徽标（树数据本身没变），避免整棵树重拉。
   树里的附件徽标与附件组计数一律就地更新，不重建整棵树——
   否则删/导一个附件会让导航树连同展开层级、滚动位置一起白屏重画。

   注意：本函数是「重活」——除徽标外还重建当前层附件组、重拉左栏总览，
   供「改归属」类操作（移动 / 拖拽 / 回收站恢复）使用。
   「引用」类操作（add/改挂/移除）只影响特定节点、且本体不变，应改用
   refreshAttachmentBadges（只 patch 徽标）+ 各自的精准视图刷新，避免整栏重拉。 */
async function refreshAttachmentCounts() {
  const counts = await api.attachmentsCounts().catch(() => null);
  if (!counts) return;
  store.setAttachmentCounts(counts.counts || {});
  if (G.sidebar && G.sidebar.patchCounts) G.sidebar.patchCounts();
  if (G.sidebar && G.sidebar.refreshInlineAttachments) G.sidebar.refreshInlineAttachments();
  if (store.get().sideView === 'attachments' && G.attachpanel) G.attachpanel.refresh();
}

/* 轻量版：只拉计数并就地 patch 树徽标，不重建附件组、不重拉左栏。
   供引用操作（add/改挂/移除/删除原件）使用——它们各自按节点精准刷视图，
   最后只需把树徽标数字对准，不需要 refreshAttachmentCounts 的重活。 */
async function refreshAttachmentBadges() {
  const counts = await api.attachmentsCounts().catch(() => null);
  if (!counts) return;
  store.setAttachmentCounts(counts.counts || {});
  if (G.sidebar && G.sidebar.patchCounts) G.sidebar.patchCounts();
}

let statsSeq = 0;
let statsTimer = 0;

async function loadStats() {
  const my = ++statsSeq;
  const stats = await api.stats().catch(() => null);
  if (!stats || my !== statsSeq) return;     // 迟到的响应不能覆盖新数字
  store.setStats(stats);
  scheduleCacheSave();
}

/* 节点增删、正文保存后统一从这里排队刷新：停手 300ms 内只发一次，
   统计接口在正文全部惰性加载后已经很快，不必每敲一个字都打。 */
function scheduleStatsRefresh(delay = 300) {
  clearTimeout(statsTimer);
  statsTimer = setTimeout(() => { loadStats(); }, delay);
}

async function loadTags() {
  const [tree, counts] = await Promise.all([
    api.tagTree().catch(() => null),
    api.tagCounts().catch(() => ({})),
  ]);
  if (tree) store.setTagTree(applyTagCounts(tree, counts || {}));   // 没拿到就保留上一份标签树
}

/* tags_tree 的 count 是「标签路径数」，下拉要显示的是命中节点数（tags_counts），
   在这里覆盖到树节点上，后端树结构不变 */
function applyTagCounts(nodes, counts) {
  for (const node of nodes) {
    if (typeof counts[node.path] === 'number') node.count = counts[node.path];
    if (node.children && node.children.length) applyTagCounts(node.children, counts);
  }
  return nodes;
}

async function loadRecentLib() {
  await G.shell.loadSettings();                       // 条数以设置为准，别先按默认值取一次
  const items = await api.recent(G.shell.prefs.recentLimit).catch(() => null);
  if (items) { store.setRecentLib(items); scheduleCacheSave(); }   // 没拿到就保留上一份「最近」，别画成没用过
}

async function loadAll() {
  store.loadRecent();
  await reloadTree();
  await Promise.all([loadStats(), loadTags(), loadRecentLib()]);
}

G.appdata = { reloadTree, refreshAttachmentCounts, refreshAttachmentBadges, loadStats,
  scheduleStatsRefresh, loadTags, loadRecentLib, loadAll, preloadCache, saveCacheNow };
})(window.Garden);
