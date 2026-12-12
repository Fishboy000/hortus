window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 标签管理的纯计算：列表行、影响面、父子折叠。数据只读 store.tagTree
// （节点 count 已被 app.js 覆盖成命中节点数）。

const store = G.store;

function rows(sort) {
  const out = [];
  const order = (nodes) => {
    if (sort !== 'count') return nodes || [];
    return (nodes || []).slice().sort((a, b) =>
      (b.count == null ? 0 : b.count) - (a.count == null ? 0 : a.count)
      || String(a.name).localeCompare(String(b.name), 'zh'));
  };
  const walk = (nodes, depth) => {
    for (const node of order(nodes)) {
      out.push({
        path: node.path,
        name: node.name,
        depth,
        count: node.count == null ? 0 : node.count,
      });
      walk(node.children, depth + 1);
    }
  };
  walk(store.get().tagTree, 0);
  return out;
}

function impact(path, list) {
  const all = list || rows();
  const under = all.filter((r) => r.path === path || r.path.startsWith(path + '/'));
  const row = all.find((r) => r.path === path);
  return { nodes: row ? row.count : 0, tags: under.length, kids: under.length - 1 };
}

/* 父子同时勾选只按根删，和后端 delete_many 的折叠规则保持一致。 */
function prune(paths) {
  const out = [];
  for (const path of [...paths].sort()) {
    if (!out.some((root) => path === root || path.startsWith(root + '/'))) out.push(path);
  }
  return out;
}

G.tagdata = { rows, impact, prune };
})(window.Garden);
