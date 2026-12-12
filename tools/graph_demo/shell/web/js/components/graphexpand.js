window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱可见性策略：默认只铺到二级 folder，更深的收起来，由「展开徽标」按需一层层放出来。
// 从 views/graph.js 拆出来的原因：展开状态 + 隐藏子项计数 + 新节点摆位是一套独立策略，
// 留在 graph.js 会越过 tools/map_check.py 的 300 行红线。
//
// 前提（决定了这里是纯前端）：后端 graph_service::_visible_ids 只按 include_folders /
// starred_only 裁剪，不按 depth —— 全部节点与边早就在浏览器里，展开不发请求、不写数据。

const DEPTH_CAP = 2;      // 决策①：默认只铺到二级 folder，全部 note 照常显示
const HEAVY = 1500;       // 超过这个量降级：只画一级 + 有引用的 note
const GOLD = 2.399963;    // 黄金角：兄弟绕父均匀散开，且不靠随机数，截图可复现

let nodes = [];
let byId = new Map();
let parentOf = new Map();      // String(childId) → 父 id（真节点才有的父子边）
let childrenOf = new Map();    // String(parentId) → [childId...]
let refsOf = new Map();        // String(幽灵 id) → [引用方 id...]（断链边，幽灵没有父边）
let touched = new Set();       // 降级模式用：出现在任一条边两端的节点
let heavy = false;
let expanded = new Set();      // 被点开的 folder id（原始 id，不是字符串）
let cur = { folders: false };  // 最近一次 pick() 用的开关，badges/toggle 都要按它算
let shown = [];                // 最近一次 pick() 的结果

/* parent 边在数据里是 {source: 父, target: 子}；节点 dict 不带 parent_id，
   所以父子关系只能从边反推。 */
function build(allNodes, allLinks) {
  nodes = allNodes;
  byId = new Map(nodes.map((n) => [n.id, n]));
  parentOf = new Map();
  childrenOf = new Map();
  refsOf = new Map();
  touched = new Set();
  for (const one of allLinks) {
    touched.add(one.source);
    touched.add(one.target);
    if (one.type === 'dangling') {
      const key = String(one.target);
      const refs = refsOf.get(key);
      if (refs) refs.push(one.source); else refsOf.set(key, [one.source]);
    }
    if (one.type !== 'parent') continue;
    parentOf.set(String(one.target), one.source);
    const key = String(one.source);
    const arr = childrenOf.get(key);
    if (arr) arr.push(one.target); else childrenOf.set(key, [one.target]);
  }
  heavy = nodes.length > HEAVY;
}

/* 空壳 folder：没有正文、也没有孩子。它只贡献一层父子边，点开也看不到东西，
   默认不画（「显示全部文件夹」时照常放出来）。 */
function isEmpty(n) {
  return n.type === 'folder' && !n.has_content
    && !(childrenOf.get(String(n.id)) || []).length;
}

/* 不收展时的常态可见集：降级模式只留一级与有边的 note，正常模式 folder 收到二级、note 全给。
   「只看星标」是后端 starred_only 裁好的结果，前端不能再按深度切第二刀：56 个星标里
   39 个在三级以下，再切就只剩 17 个 —— 按钮写着「只看星标」却大半看不见。 */
function baseVisible(n) {
  if (cur.starred) return true;
  if (!cur.folders && isEmpty(n)) return false;
  if (heavy) return n.level === 1 || (n.type === 'note' && touched.has(n.id));
  return n.type === 'note' || n.type === 'dangling' || n.level === 1
    || n.depth <= DEPTH_CAP || !!cur.folders;
}

/* 父节点被点开过 ⇒ 这个节点露脸。只认直接父：孙子要靠孙子那侧的父节点自己展开，
   不然点一下枢纽就把整棵子树放出来，几百个圆一次糊满屏。 */
function opened(n) {
  const pid = parentOf.get(String(n.id));
  return pid !== undefined && expanded.has(pid);
}

function pick(show) {
  cur = show || cur;
  shown = nodes.filter((n) => baseVisible(n) || opened(n));
  // 收起父级后，子级 folder 可能还留在 expanded 里（它自己已经不可见了）。
  // 不剪掉的话它的孩子会凭空出现，而父子边因为父节点不在绘制集里被丢掉 ⇒ 孤点。
  while (prune()) shown = nodes.filter((n) => baseVisible(n) || opened(n));
  return shown;
}

/* 返回是否真剪掉了东西；expanded 只会变小，所以这个循环一定停 */
function prune() {
  const ids = new Set(shown.map((n) => n.id));
  let changed = false;
  for (const key of [...expanded]) {
    if (!ids.has(key)) { expanded.delete(key); changed = true; }
  }
  return changed;
}

/* 折叠掉的话会新增多少个可见节点 */
function hiddenKids(id) {
  const kids = childrenOf.get(String(id)) || [];
  const out = [];
  for (const kid of kids) {
    const node = byId.get(kid);
    // 空壳默认就不画，别让徽标报一个点开也看不见东西的数字
    if (node && !isEmpty(node) && !baseVisible(node)) out.push(node);
  }
  return out;
}

/* 从 start 往上找最近的可见祖先；只有「两头都可见」的边才画得出来，所以这个锚点就是
   该节点在画布上的归属。找不到（链断掉）返回 undefined。 */
function upFrom(start, ids) {
  let p = parentOf.get(String(start));
  let hops = 0;
  while (p !== undefined && hops < 64) {
    if (ids.has(p)) return p;
    p = parentOf.get(String(p));
    hops += 1;
  }
  return undefined;
}

/* 深度收敛只藏 folder、note 照常画，两边不一视同仁的后果：父级不可见 ⇒ 父子边因两端不齐
   被整条丢掉 ⇒ note 变成孤点（实测默认档 39 个）。断链幽灵同理：它的引用方若是被藏起来的
   folder，dangling 边也画不出来（默认档 9 个）。这里给每个「没有可见边」的可见节点补一条
   到最近可见祖先的挂靠边 —— 只进绘制层，不改数据；展开出中间父级后自然消失。 */
function hang() {
  const ids = new Set(shown.map((n) => n.id));
  const out = [];
  for (const n of shown) {
    const pid = parentOf.get(String(n.id));
    if (pid !== undefined) {
      if (ids.has(pid)) continue;                 // 父可见：原边照画
      const from = upFrom(pid, ids);
      if (from !== undefined) out.push({ source: from, target: n.id, type: 'parent' });
      continue;
    }
    if (n.type !== 'dangling') continue;
    const refs = refsOf.get(String(n.id)) || [];
    if (refs.some((r) => ids.has(r))) continue;   // 已有可见引用方：原边照画
    for (const r of refs) {
      const from = upFrom(r, ids);
      if (from !== undefined) { out.push({ source: from, target: n.id, type: 'dangling' }); break; }
    }
  }
  return out;
}

/* 徽标数据：Map(String(id) → '+N' / '−N')。没有隐藏子项的节点不进这张表 ⇒ 不画徽标。
   「显示全部文件夹」时全都可见，这张表自然为空，展开功能在密集模式下就是 no-op。 */
function badges() {
  const out = new Map();
  for (const n of shown) {
    const hid = hiddenKids(n.id).length;
    if (hid) out.set(String(n.id), `${expanded.has(n.id) ? '−' : '+'}${hid}`);
  }
  return out;
}

/* 新放出来的节点必须先有坐标：d3 对缺 x/y 的节点按 phyllotaxis 从原点撒，
   会看到一批点从画布中心炸出去。摆在父节点外围，力导只需微调；
   老节点全是钉死的（fx/fy），不会跟着动。 */
function seed(size) {
  for (const n of shown) {
    if (n.x !== undefined && !Number.isNaN(n.x)) continue;
    const pid = parentOf.get(String(n.id));
    const p = pid === undefined ? null : byId.get(pid);
    const px = p && p.x !== undefined ? p.x : size.w / 2;
    const py = p && p.y !== undefined ? p.y : size.h / 2;
    const sibs = childrenOf.get(String(pid)) || [];
    const i = Math.max(0, sibs.indexOf(n.id));
    const r = 26 + (i % 4) * 9;
    n.x = px + Math.cos(i * GOLD) * r;
    n.y = py + Math.sin(i * GOLD) * r;
  }
}

/* 点徽标：已展开就收起，没展开就展开。
   ctx = { shown: 当前可见数, dense: 现在是不是密集模式, denseAt: 数量→是否进密集 }
   拦跨档：密集模式一开引用边整片收起（.dense .gv-link{opacity:0}），
   用户视角就是"点一下线全没了"。已经在密集模式里则照常展开——反正不是这次点的锅。 */
function toggle(id, ctx) {
  if (expanded.has(id)) {
    expanded.delete(id);
    return { ok: true, add: 0 };
  }
  const add = hiddenKids(id).length;
  if (!ctx.dense && ctx.denseAt(ctx.shown + add)) {
    return { ok: false, add, why: `展开会新增 ${add} 个节点并切入密集模式（连线会收起），请用搜索定位` };
  }
  expanded.add(id);
  return { ok: true, add };
}

/* 交回给 views/graph.js 的两样：计数栏文案、降级提示。
   clear() 只把 expanded 清空、不重绘，目前是自测脚本复位状态用的入口：
   「重置视图」走的是 graphrender.relayout()，只解钉重排，不动用户展开的那几处。 */
function count() { return expanded.size; }
function isHeavy() { return heavy; }
function total() { return nodes.length; }
function clear() { expanded.clear(); }

/* 展开集合的只读出口：画徽标时要按「是不是已展开」切实心/空心。
   别让 graphdraw 去匹配 '+N' / '−N' 的首字符 —— 文案格式一改就静默失效。 */
function openSet() { return expanded; }

G.graphexpand = { build, pick, badges, hang, seed, toggle, count, isHeavy, total, clear, openSet };
})(window.Garden);
