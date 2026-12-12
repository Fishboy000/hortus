window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 底板桩：只替换真实 app 里「图谱之外」的依赖（后端、树、跳转、右键动作）。
// 图谱的渲染与交互仍是 web/js 下原样复制的真实代码，不在这个文件里重写。

const DATA = window.__GRAPH_DATA__ || { nodes: [], links: [] };
const byId = new Map(DATA.nodes.map((n) => [String(n.id), n]));
const subs = new Set();

/* 口径照 graph_service：starred_only 裁节点，include_dangling 决定幽灵在不在；
   两端不齐的边一律丢掉。 */
function graphData(params) {
  const p = params || {};
  const keepDangling = p.include_dangling !== false;
  const starred = !!p.starred_only;
  const nodes = DATA.nodes.filter((n) => (keepDangling || n.type !== 'dangling')
    && (!starred || n.is_starred));
  const ids = new Set(nodes.map((n) => String(n.id)));
  const links = DATA.links.filter((l) => ids.has(String(l.source)) && ids.has(String(l.target)));
  return Promise.resolve({
    nodes,
    links,
    stats: {
      ...DATA.stats,
      nodes: nodes.filter((n) => n.type !== 'dangling').length,
      links: links.length,
    },
  });
}

G.api = { api: {
  graphData,
  attachmentsOf: () => Promise.resolve({ items: [] }),
  attachmentsResolve: () => Promise.resolve(null),
  rename: () => { G.ui.toast('底板只读：不会写入'); return Promise.resolve(null); },
  create: () => { G.ui.toast('底板只读：不会新建'); return Promise.resolve(null); },
} };

G.store = {
  subscribe(fn) { subs.add(fn); return () => subs.delete(fn); },
  nodeOf(id) { return byId.get(String(id)) || null; },
  get() { return { tree: [] }; },
  notify() { for (const fn of subs) fn({}); },
};

G.app = {
  switchTab() {},
  syncTabs() {},
  jumpToNode() { G.ui.toast('底板里不跳转笔记'); },
};

G.ctxActions = {
  copyRef() { G.ui.toast('底板只读：复制引用名未接'); },
  copyPath() { G.ui.toast('底板只读：复制路径未接'); },
  refreshTree: () => Promise.resolve(),
  toggleStar: () => Promise.resolve(),
  editTags() { G.ui.toast('底板只读：标签编辑未接'); },
  trashNode: () => Promise.resolve(),
};
})(window.Garden);
