/* 引用卡的「路径 → 节点 id」解析：白板 file 卡只存路径，凡是需要 id 的地方都该走这里。
   口径与后端 attachment_canvas._note_index 一致：父目录链 + 名字 + ".md"，大小写不敏感。

   早先这里是按名字全树取第一个（findByName），有同名节点就认错人：
   引用清单里多出另一篇，存盘前的撤销栈、跳转也一起去错地方。
   现在先按完整路径认；认不出再看同名是否唯一，歧义就不认（宁缺勿滥，后端存盘时会再反解一次）。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';
const B = G.whiteboard = G.whiteboard || {};

let cacheTree = null;      // 树换了（setTree 换新数组）就重建索引
let cachePaths = null;
let cacheNames = null;

function build() {
  const tree = G.store.get().tree;
  if (cacheTree === tree && cachePaths) return;
  const paths = new Map();
  const names = new Map();
  const walk = (list, prefix) => {
    for (const n of list || []) {
      const p = prefix ? prefix + '/' + n.name : n.name;
      // 同目录同名节点路径区分不出来：先登记的胜——后端 _unique_name 也只给第一个
      // 目录名不加 (2)，两边取同一个才不会被存盘回执来回改
      const key = (p + '.md').toLowerCase();
      if (!paths.has(key)) paths.set(key, n.id);
      const bare = String(n.name || '').toLowerCase();
      const hit = names.get(bare);
      if (hit === undefined) names.set(bare, n.id);
      else if (hit !== n.id) names.set(bare, null);     // 同名不止一个：标记歧义
      if (n.children && n.children.length) walk(n.children, p);
    }
  };
  walk(tree, '');
  cacheTree = tree;
  cachePaths = paths;
  cacheNames = names;
}

/* 解析结果带状态：观察层要分清「路径认不出」与「同名多篇认不准」。 */
function noteResolve(ref) {
  const rel = String(ref || '');
  if (!/\.md$/i.test(rel)) return { id: null, state: 'missing' };
  build();
  const hit = cachePaths.get(rel.toLowerCase());
  if (hit !== undefined) return { id: hit, state: 'ok' };
  const bare = rel.split('/').pop().replace(/\.md$/i, '').toLowerCase();
  const byName = cacheNames.get(bare);
  if (byName === undefined) return { id: null, state: 'missing' };
  if (byName === null) return { id: null, state: 'ambiguous' };
  return { id: byName, state: 'ok' };
}

/* ref 是画布里的相对路径（addNodeRef 用 store.pathNames 拼的，与那套口径同源） */
function noteIdOf(ref) {
  return noteResolve(ref).id;
}

B.locate = { noteIdOf, noteResolve };
})(window.Garden);
