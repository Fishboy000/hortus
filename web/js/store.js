window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 前端状态：单一数据源。语义沿用 demo —— currentId 是「当前所在文件夹」，selectedId 是「选中项」。

const state = {
  tree: [],
  roots: [],
  index: new Map(),        // id -> 节点（children 为对象数组）
  parentOf: new Map(),     // id -> parent_id
  contents: new Map(),     // id -> 正文（懒加载缓存）
  currentId: null,         // 当前文件夹
  selectedId: null,        // 选中节点
  viewMode: 'preview',     // preview | edit
  activeTags: [],          // 已选标签路径
  tagTree: [],             // 后端标签树
  stats: null,             // {nodes, content_nodes, chars}
  recent: [],              // 最近访问（本地记录：本次/本机打开过的）
  recentLib: [],           // 最近访问（库里的 recent_nodes，后端返回，带路径）
  attachmentCounts: {},    // 节点 id（字符串）→ 附件数（树徽标）
  wbLevel: null,           // 白板文件层级：{attId, name, nodeId}；非空时左栏画这块白板的引用
  whiteboards: new Map(),  // attId → 白板附件的引用字段（与 garden.json 同名的两栏）
  sideView: null,          // 左栏视图：tree | recent | fav | attachments
  filterQ: '',             // 侧栏层级内过滤词
  loaded: false,
};

const subscribers = new Set();

function get() {
  return state;
}

function subscribe(fn) {
  subscribers.add(fn);
  return () => subscribers.delete(fn);
}

function notify() {
  for (const fn of subscribers) {
    try {
      fn(state);
    } catch (err) {
      console.error('[store] 订阅者出错', err);
    }
  }
}

function setTree(tree) {
  state.tree = tree || [];
  state.roots = state.tree.map((node) => node.id);
  state.index.clear();
  state.parentOf.clear();
  const walk = (nodes, parentId) => {
    for (const node of nodes) {
      state.index.set(node.id, node);
      state.parentOf.set(node.id, parentId);
      if (node.children && node.children.length) walk(node.children, node.id);
    }
  };
  walk(state.tree, null);
  state.loaded = true;
  notify();
}

function nodeOf(id) {
  return state.index.get(id) || null;
}

function childrenOf(id) {
  const node = state.index.get(id);
  return node && node.children ? node.children : [];
}

/* 当前文件夹的子节点；id 为 null 时返回顶层 */
function kidsOfFolder(id) {
  return id === null ? state.roots.map(nodeOf).filter(Boolean) : childrenOf(id);
}

function contentOf(id) {
  return state.contents.get(id);
}

function setContent(id, text) {
  state.contents.set(id, text || '');
}

/* 加解密后正文本地缓存必须作废：锁定时拿到的是空串，不能当成真实内容 */
function clearContent(id) {
  state.contents.delete(id);
}

/* 恢复备份后整库换掉：正文缓存全部作废，否则再打开笔记会拿到旧正文。
   可选 keepId：同步刷新时保留正在编辑的那篇缓存，不打断输入。 */
function clearContents(keepId) {
  if (keepId === undefined || keepId === null) {
    state.contents.clear();
    return;
  }
  const keep = Number(keepId);
  for (const key of Array.from(state.contents.keys())) {
    if (Number(key) !== keep) state.contents.delete(key);
  }
}

function setCurrent(id) {
  state.currentId = id;
  notify();
}

function setSelected(id) {
  state.selectedId = id;
  notify();
}

function setViewMode(mode) {
  state.viewMode = mode;
  notify();
}

function setActiveTags(tags) {
  state.activeTags = [...tags];
  notify();
}

function setTagTree(tree) {
  state.tagTree = tree || [];
  notify();
}

function setStats(stats) {
  state.stats = stats || null;
  notify();
}

function setFilter(q) {
  state.filterQ = q || '';
  notify();
}

function setSideView(view) {
  state.sideView = view;
  notify();
}

function setRecentLib(items) {
  state.recentLib = Array.isArray(items) ? items : [];
  notify();
}

function setAttachmentCounts(counts) {
  state.attachmentCounts = counts || {};
  notify();
}

function attachmentCountOf(id) {
  return state.attachmentCounts[String(id)] || 0;
}

function setStarred(id, on) {
  const node = state.index.get(id);
  if (!node) return;
  node.is_starred = !!on;
  notify();
}

/* 引用清单（referenced_node_ids）的就地维护：id 不存名，节点移动不会断。
   写操作已经落库，这里只让内存跟上，避免为一条引用重拉整棵树。 */
function addReferenced(ownerId, refId) {
  const node = state.index.get(ownerId);
  if (!node) return;
  const refs = Array.isArray(node.referenced_node_ids) ? node.referenced_node_ids : [];
  if (refs.includes(refId)) return;
  node.referenced_node_ids = [...refs, refId];
  notify();
}

function removeReferenced(ownerId, refId) {
  const node = state.index.get(ownerId);
  if (!node || !Array.isArray(node.referenced_node_ids)) return;
  node.referenced_node_ids = node.referenced_node_ids.filter((id) => id !== refId);
  notify();
}

/* 白板附件记录的两栏引用：字段与 garden.json 里的普通节点完全同名。
   打开白板时由 canvas_read 带回，画布里增删引用卡时本地先跟上，存盘再落库。 */
function whiteboardOf(id) {
  return state.whiteboards.get(String(id)) || null;
}

/* 两栏只认数组：记录被手改坏（存成字符串/数字）时，后面的 .filter/.map 会直接抛，
   一块白板打不开不值得。非数组一律当空。 */
function idList(value) {
  return Array.isArray(value) ? value : [];
}

function setWhiteboard(info) {
  if (!info || !info.id) return;
  state.whiteboards.set(String(info.id), {
    id: String(info.id), name: info.name || '未命名白板', node_id: info.node_id,
    referenced_node_ids: idList(info.referenced_node_ids),
    attachment_ids: idList(info.attachment_ids),
  });
  notify();
}

function setWhiteboardRefs(id, nodeIds, attIds) {
  const wb = whiteboardOf(id);
  if (!wb) return;
  wb.referenced_node_ids = idList(nodeIds);
  wb.attachment_ids = idList(attIds);
  notify();
}

function markWhiteboardRef(id, kind, target, add) {
  const wb = whiteboardOf(id);
  if (!wb) return;
  const field = kind === 'node' ? 'referenced_node_ids' : 'attachment_ids';
  const list = wb[field].filter((v) => String(v) !== String(target));
  if (add) list.push(target);
  wb[field] = list;
  notify();
}

function setWhiteboardLevel(info) {
  state.wbLevel = info || null;
  notify();
}

function starredNodes() {
  return [...state.index.values()].filter((node) => node.is_starred);
}

/* 从根到该节点的名称链；父节点缺失或成环时截断 */
function pathNames(id) {
  const names = [];
  const seen = new Set();
  let cur = id;
  while (cur !== null && cur !== undefined && !seen.has(cur)) {
    seen.add(cur);
    const node = state.index.get(cur);
    if (!node) break;
    names.unshift(node.name);
    cur = state.parentOf.get(cur);
  }
  return names;
}

function pushRecent(node) {
  if (!node) return;
  const brief = { id: node.id, name: node.name, type: node.type };
  state.recent = [brief, ...state.recent.filter((r) => r.id !== node.id)].slice(0, 20);
  try {
    localStorage.setItem('dg-recent', JSON.stringify(state.recent));
  } catch (err) {
    console.warn('[store] 最近访问无法记忆', err);
  }
}

function loadRecent() {
  try {
    const raw = localStorage.getItem('dg-recent');
    state.recent = raw ? JSON.parse(raw) : [];
  } catch (err) {
    state.recent = [];
  }
}

G.store = {
  get, subscribe, notify, setTree, nodeOf, childrenOf, kidsOfFolder,
  contentOf, setContent, clearContent, clearContents, setCurrent, setSelected, setViewMode,
  setActiveTags, setTagTree, setStats, setFilter, pushRecent, loadRecent,
  setSideView, setRecentLib, setStarred, starredNodes, pathNames,
  setAttachmentCounts, attachmentCountOf, addReferenced, removeReferenced,
  whiteboardOf, setWhiteboard, setWhiteboardRefs, markWhiteboardRef, setWhiteboardLevel,
};
})(window.Garden);
