window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱可见性策略：默认只铺到二级 folder，更深的收起来，由「展开徽标」按需一层层放出来。
// 从 views/graph.js 拆出来的原因：展开状态 + 隐藏子项计数 + 新节点摆位是一套独立策略，
// 留在 graph.js 会越过 tools/map_check.py 的 300 行红线。
//
// 前提（决定了这里是纯前端）：后端 graph_service::_visible_ids 只按 include_folders /
// starred_only 裁剪，不按 depth —— 全部节点与边早就在浏览器里，展开不发请求、不写数据。

const DEPTH_CAP = 2;      // 兜底默认：面板「展开层级」会把 show.depth 传进来；2 = 只铺二级
const HEAVY = 1500;       // 超过这个量降级：只画一级 + 有引用的 note
const GOLD = 2.399963;    // 黄金角：兄弟绕父均匀散开，且不靠随机数，截图可复现

let nodes = [];
let byId = new Map();
let parentOf = new Map();      // String(childId) → 父 id（真节点才有的父子边）
let childrenOf = new Map();    // String(parentId) → [childId...]
let refsOf = new Map();        // String(幽灵 id) → [引用方 id...]（断链边，幽灵没有父边）
let canvasOf = new Map();      // String(白板 id) → 归属节点 id（canvas 边，板不是任何节点的子项）
let boardsOf = new Map();      // String(归属 id) → [白板 id...]（摆位用：同一节点下几块板要散开）
let touched = new Set();       // 降级模式用：出现在任一条边两端的节点
let heavy = false;
let expanded = new Set();      // 被点开的 folder id（原始 id，不是字符串）
let cur = { folders: false };  // 最近一次 pick() 用的开关，badges/toggle 都要按它算
let shown = [];                // 最近一次 pick() 的结果
let links = [];                // 原始边（{source,target,type} 的 id 形态）：聚焦取邻域用
let focusId = null;            // 「只看这一圈」的中心；null = 正常视图

/* parent 边在数据里是 {source: 父, target: 子}；节点 dict 不带 parent_id，
   所以父子关系只能从边反推。 */
function build(allNodes, allLinks) {
  nodes = allNodes;
  links = allLinks;
  byId = new Map(nodes.map((n) => [n.id, n]));
  parentOf = new Map();
  childrenOf = new Map();
  refsOf = new Map();
  canvasOf = new Map();
  boardsOf = new Map();
  touched = new Set();
  for (const one of allLinks) {
    touched.add(one.source);
    touched.add(one.target);
    if (one.type === 'dangling') {
      const key = String(one.target);
      const refs = refsOf.get(key);
      if (refs) refs.push(one.source); else refsOf.set(key, [one.source]);
    }
    // 白板不进 parentOf/childrenOf：它不是谁的子项，进了会让 +N 徽标把一块
    // 本来默认就显示的板算成隐藏节点，点开 folder 又冒出来一次。
    if (one.type === 'canvas') noteCanvas(one);
    if (one.type !== 'parent') continue;
    parentOf.set(String(one.target), one.source);
    const key = String(one.source);
    const arr = childrenOf.get(key);
    if (arr) arr.push(one.target); else childrenOf.set(key, [one.target]);
  }
  heavy = nodes.length > HEAVY;
}

/* canvas 边两头各记一份：板 → 归属（挂靠与摆位用），归属 → [板]（同节点多板要散开） */
function noteCanvas(one) {
  const board = String(one.target);
  canvasOf.set(board, one.source);
  const key = String(one.source);
  const arr = boardsOf.get(key);
  if (arr) arr.push(board); else boardsOf.set(key, [board]);
}

/* 空壳 folder：没有正文、也没有孩子。它只贡献一层父子边，点开也看不到东西，
   默认不画（「显示全部文件夹」时照常放出来）。 */
function isEmpty(n) {
  return n.type === 'folder' && !n.has_content
    && !(childrenOf.get(String(n.id)) || []).length;
}

/* 不收展时的常态可见集：降级模式只留一级与有边的 note；正常模式按「展开层级」收——
   2026-12-01 用户定「一刀切」：note、有正文 folder 不再豁免深度，面板选 2 就真只画到第 2 层，
   更深的全部收进 +N 徽标，点一下逐个展开。
   「只看星标」是后端 starred_only 裁好的结果，前端不能再按深度切第二刀：56 个星标里
   39 个在三级以下，再切就只剩 17 个 —— 按钮写着「只看星标」却大半看不见。 */
function depthCap() {
  return cur.depth == null ? DEPTH_CAP : cur.depth;
}

function baseVisible(n) {
  // 白板是「默认显示的附件节点」：它挂在某个节点下、不对应任何树位置，
  // 深度收敛与降级模式都不该把它吞掉（它本来就不占层级）。
  if (n.type === 'board') return true;
  if (cur.starred) return true;
  if (!cur.folders && isEmpty(n)) return false;
  if (heavy) return n.level === 1 || (n.type === 'note' && touched.has(n.id));
  if (cur.folders) return true;
  return n.type === 'dangling' || n.depth <= depthCap();
}

/* 父节点被点开过 ⇒ 这个节点露脸。只认直接父：孙子要靠孙子那侧的父节点自己展开，
   不然点一下枢纽就把整棵子树放出来，几百个圆一次糊满屏。 */
function opened(n) {
  const pid = parentOf.get(String(n.id));
  return pid !== undefined && expanded.has(pid);
}

/* 「只看这一圈」（2026-12-02）：选中一个节点，只留它两跳内的邻域。
   跟层级档 / 星标 / 密集模式都无关 —— 那是全局筛选，这是局部查看，两者不该互相解释。
   邻域按原始边算（父子 + 引用 + 断链 + 白板归属都算「挨着」）。 */
function setFocus(id) { focusId = id == null ? null : id; return focusId; }
function focus() { return focusId; }

function around(center, hops) {
  const keep = new Set([String(center)]);
  let ring = [String(center)];
  for (let i = 0; i < hops; i += 1) {
    const next = [];
    for (const one of links) {
      const src = String(one.source);
      const dst = String(one.target);
      if (ring.includes(src) && !keep.has(dst)) { keep.add(dst); next.push(dst); }
      if (ring.includes(dst) && !keep.has(src)) { keep.add(src); next.push(src); }
    }
    ring = next;                              // 已纳入的不再扩散：两跳就是两圈
  }
  return keep;
}

/* 这个节点是不是已经在这张聚焦图里：graphfocus 拿它区分「换中心」与「圈内点一下」。
   跟 pick() 同一份 around() 口径，圈的范围不许在两处各算一遍。 */
function focusHas(id) {
  return focusId != null && around(focusId, 2).has(String(id));
}

function pick(show) {
  cur = show || cur;
  const hub = focusId == null ? null : (byId.get(focusId) || byId.get(Number(focusId)));
  if (hub) {                                 // id 有数字和字符串两种来路，两头都认
    const keep = around(hub.id, 2);
    // 聚焦也要更新 shown：badges/hiddenKids 的口径跟着这张图走，不能留着上一张全图的集合
    shown = nodes.filter((n) => keep.has(String(n.id)));
    return shown;
  }
  shown = withPath(nodes.filter((n) => baseVisible(n) || opened(n)));
  // 收起父级后，子级 folder 可能还留在 expanded 里（它自己已经不可见了）。
  // 不剪掉的话它的孩子会凭空出现，而父子边因为父节点不在绘制集里被丢掉 ⇒ 孤点。
  while (prune()) shown = withPath(nodes.filter((n) => baseVisible(n) || opened(n)));
  return shown;
}

/* 路径补全：可见节点到根之间的中间 folder 一并拉进来。
   不补的话「父被深度裁掉、孙却可见」只能靠 hang 跨层挂到祖父，画出来就是父辈缺席、
   孙辈直连 —— 几百节点时整张图会变成一棵棵从枢纽炸出去的放射星。
   空壳（没正文也没孩子）不补：它点开也没东西。 */
function withPath(list) {
  if (cur.folders) return list;                 // 全放时本来就都在
  const ids = new Set(list.map((n) => n.id));
  const out = list.slice();
  for (const n of list) {
    let p = parentOf.get(String(n.id));
    let hops = 0;
    while (p !== undefined && hops < 64) {
      if (!ids.has(p)) {
        const up = byId.get(p);
        if (up && !isEmpty(up)) { ids.add(p); out.push(up); }
      }
      p = parentOf.get(String(p));
      hops += 1;
    }
  }
  return out;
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

/* 折叠掉的话会新增多少个可见节点（按「不收展」的常态集算，不看当前 expanded：
   否则展开之后孩子全进了 shown，hiddenKids 归零，−N 徽标跟着消失，用户就没法再点一下收起）。
   空壳默认就不画，别让徽标报一个点开也看不见东西的数字。 */
function baseVisibleSet() {
  return new Set(withPath(nodes.filter((n) => baseVisible(n))).map((n) => n.id));
}
function hiddenKids(id, baseIds) {
  const ids = baseIds || baseVisibleSet();
  const kids = childrenOf.get(String(id)) || [];
  const out = [];
  for (const kid of kids) {
    const node = byId.get(kid);
    if (node && !isEmpty(node) && !ids.has(node.id)) out.push(node);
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
  // 聚焦是「真实子树局部」，两头都在集合里；挂靠边是给"父被深度裁掉"的场景补的，
  // 在这个集合上算会挂到远处的不可见祖先，画出来就是一串射出屏幕的长线
  if (focusId != null) return [];
  const ids = new Set(shown.map((n) => n.id));
  const out = [];
  for (const n of shown) {
    if (n.type === 'board') {
      const owner = canvasOf.get(String(n.id));
      if (owner !== undefined && !ids.has(owner)) {
        const from = upFrom(owner, ids);
        if (from !== undefined) out.push({ source: from, target: n.id, type: 'canvas' });
      }
      continue;
    }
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
  // 聚焦是只读的局部视图：pick() 只取两跳邻域，展开/收起在那边不生效，徽标画出来也点不动
  if (focusId != null) return out;
  const baseIds = baseVisibleSet();
  for (const n of shown) {
    const hid = hiddenKids(n.id, baseIds).length;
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
    // 白板没有 parent 边：锚点取归属节点，同属一节点的几块板按序散开，免得叠成一个点
    const anchor = pid === undefined ? canvasOf.get(String(n.id)) : pid;
    const p = anchor === undefined ? null : byId.get(anchor);
    const px = p && p.x !== undefined ? p.x : size.w / 2;
    const py = p && p.y !== undefined ? p.y : size.h / 2;
    const sibs = pid === undefined
      ? (boardsOf.get(String(anchor)) || []) : (childrenOf.get(String(pid)) || []);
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

/* 搜索定位用：把某节点沿途还没展开的祖先一次全展开。
   要么全露、要么一个都不展——跨密集档就整体拒绝，不留半开的中间态；
   ctx 与 toggle 同一套字段（shown / dense / denseAt）。 */
function reveal(id, ctx) {
  if (heavy) return { ok: false, add: 0, why: '图太大已降级为只画一级，请在笔记里查看' };
  const chain = [];
  let p = parentOf.get(String(id));
  let hops = 0;
  while (p !== undefined && hops < 64) {
    if (!expanded.has(p)) chain.push(p);
    p = parentOf.get(String(p));
    hops += 1;
  }
  if (!chain.length) return { ok: true, add: 0 };
  // 相邻祖先的隐藏子项会重叠，add 是「估计量」：只用于跨档判断，宁严勿松
  const add = chain.reduce((sum, pid) => sum + hiddenKids(pid).length, 0);
  if (!ctx.dense && ctx.denseAt(ctx.shown + add)) {
    return { ok: false, add, why: `展开会新增 ${add} 个节点并切入密集模式（连线会收起）` };
  }
  for (const pid of chain) expanded.add(pid);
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

G.graphexpand = { build, pick, badges, hang, seed, toggle, reveal, count, isHeavy, total, clear, openSet,
  setFocus, focus, focusHas };
})(window.Garden);
