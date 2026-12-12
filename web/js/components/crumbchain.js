window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 面包屑的数据链：普通层取到当前节点自己；白板层在归属节点链尾再挂一块白板。
// 引用组进入的节点按虚拟父级走，与「返回上一级」同一口径。

function itemsOf(state) {
  if (state.wbLevel) {
    const items = chainOf(state.wbLevel.nodeId).map((one) => ({ id: one.id, name: one.name }));
    items.push({ name: state.wbLevel.name, wb: state.wbLevel.attId, current: true });
    return items;
  }
  if (state.currentId === null || state.currentId === undefined) return [];
  const chain = chainOf(state.currentId);
  return chain.map((one, i) => ({ id: one.id, name: one.name, current: i === chain.length - 1 }));
}

function chainOf(id) {
  const path = [];
  const guard = new Set();
  let cur = id;
  while (cur !== null && cur !== undefined && !guard.has(cur)) {
    guard.add(cur);
    const node = G.store.nodeOf(cur);
    if (!node) break;
    path.unshift({ id: node.id, name: node.name });
    cur = G.refinline ? G.refinline.parentOf(cur, G.store.get().parentOf) : G.store.get().parentOf.get(cur);
  }
  return path;
}

G.crumbchain = { itemsOf, chainOf };
})(window.Garden);
