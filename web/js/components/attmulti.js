window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件列表的选中与多选：与左树 nodemulti 同一套手势（Ctrl/⌘ 增删、Shift 范围、
// Ctrl+A 全选、点空白 / Esc 清空），但选中集只活在这里，不碰 store。
//
// 与树的一处不同：树有「主选中」（store.selectedId，正文、标题、☆ 都看它），附件没有
// 这一层，所以主选中由这里自己记（lead = 最近点的那一条），只用来决定哪一行涂深色。
//
// 为什么不放进 store：每按一次 Ctrl 就 notify 一次，会让所有订阅者白重画一遍，
// 而这里要改的只是几个 class（同 nodemulti 的注释）。附件 id 是后端给的
// `att_xxx` 字符串，与节点 id 不是同一套，所以不能复用 nodemulti。

const LEAD = 'active';      // 主选中：深一档（同 .node.active）
const SEL = 'sel';          // 多选里非主选中：淡一档 + 左侧紫条（同 .node.sel）

/* 附件 id 是后端给的 `att_f2ba6144516e` 这种**字符串**，不是数字。这里一律按字符串
   存与比：DOM 的 dataset 取回来一定是字符串，若中间夹一次 Number() 就全是 NaN，
   结果是「选中集里有、行上一个 class 都没有」。 */
function key(id) { return id === null || id === undefined ? '' : String(id); }

let ids = new Set();
let lead = null;            // 普通点击定下的那一条。Ctrl / Shift 只增减集合，不动它——
                            // 与树一致：主选中是「打开的那一个」，不该被加选顺手改掉
let anchor = null;          // Shift 范围的起点

/* 选中集不挂容器：同一份附件会同时出现在左栏附件视图与树内附件组，
   两处的行都得跟着涂色（见 rows）。保留 bind 只为了让调用方按老签名接线。 */
function bind() {}

/* ---------------- 读 ---------------- */
function has(id) { return ids.has(key(id)); }
function size() { return ids.size; }
function list() { return [...ids]; }
function leadId() { return lead; }

/* ---------------- 改 ---------------- */
/* 单击一行：收窄到它。第二次点同一行才是「打开」，由调用方判 */
function only(id) {
  const k = key(id);
  ids = new Set([k]);
  lead = k;
  anchor = k;
  repaint();
}

function clear() {
  if (!ids.size && lead === null) return;
  ids = new Set();
  lead = null;
  anchor = null;
  repaint();
}

/* Ctrl/⌘ 增删，Shift 走范围 */
function pick(id, event) {
  pruneHidden();                       // 先丢掉上一屏留下的（见下）
  if (event && event.shiftKey) return extend(key(id));
  return toggle(key(id));
}

function toggle(id) {
  const k = key(id);
  if (ids.has(k)) {
    ids.delete(k);
    if (lead === k) lead = ids.size ? list()[0] : null;
    if (anchor === k) anchor = lead;
    repaint();
    return false;
  }
  if (lead === null) lead = k;
  ids.add(k);
  anchor = k;
  repaint();
  return true;
}

/* Shift 范围：按**可见行顺序**。起点依次取 anchor → 主选中 → 本次点击，
   第三档必须存在：点过空白之后两者都是空的，否则每次 Shift 都只选出这一行。 */
function extend(toId) {
  const order = visibleIds();
  const to = order.indexOf(key(toId));
  if (to < 0) return false;
  const base = anchor !== null ? anchor : lead;
  const at = base === null ? -1 : order.indexOf(base);
  const lo = Math.min(at < 0 ? to : at, to);
  const hi = Math.max(at < 0 ? to : at, to);
  anchor = at < 0 ? key(toId) : base;
  ids = new Set(order.slice(lo, hi + 1));
  // 范围是「替换」而不是「追加」：原来的主选中可能整条落在范围外，这时得把主选中
  // 挪到这次点的终点，否则会出现「集合里没有它、它却还涂着深色」的一行。
  if (lead === null || !ids.has(lead)) lead = key(toId);
  repaint();
  return true;
}

/* Ctrl+A：当前可见的行全选（网格 / 列表同一套，截断在 maxRows 之外的选不到） */
function selectAll() {
  const order = visibleIds();
  if (!order.length) return 0;
  ids = new Set(order);
  lead = order[0];
  anchor = order[0];
  repaint();
  return ids.size;
}

/* 选中集只该留住眼睛看得见的行。左栏从「附件」翻回树、换了节点、折叠了整组之后，
   上一屏选中的东西一行都没涂色，却还占着「已选 N 项」的计数——右键一次就会写出
   「其中 N 项不在当前列表里」，批量动作全被挡掉（用户实测：选 4 个却显示 5 个，
   其中 1 个「不存在」）。根因不是计数算错，是选中集跨视图留着而那一屏已经没了。
   一条可见行都没有时（面板关着 / 整组折叠）不做判断，否则会误清刚选好的一批。 */
function pruneHidden() {
  const live = new Set(visibleIds());
  if (!live.size) return;
  let changed = false;
  for (const id of [...ids]) {
    if (live.has(id)) continue;
    ids.delete(id);
    changed = true;
  }
  if (lead !== null && !ids.has(lead)) lead = ids.size ? list()[0] : null;
  if (anchor !== null && !ids.has(anchor)) anchor = null;
  if (changed) repaint();
}

/* 列表重画之后：已经不在这一屏里的 id 不能留着，否则菜单上会写出一个搬不动的数。
   present 是「这批数据带来了哪些 id」，再加上此刻 DOM 里还真有的行——同一条附件
   可能只出现在树内附件组（附件视图没列它），那也得留着。调用方要在重建 DOM
   **之后**调这个，否则看见的是上一屏的行，删掉的东西会被留下来。 */
function pruneMissing(present) {
  if (!ids.size) return;
  const keys = new Set();
  for (const raw of present || []) keys.add(key(raw));
  for (const id of visibleIds()) keys.add(id);
  let changed = false;
  for (const id of [...ids]) {
    if (!keys.has(id)) {
      ids.delete(id);
      changed = true;
    }
  }
  if (lead !== null && !keys.has(lead)) lead = ids.size ? list()[0] : null;
  if (anchor !== null && !keys.has(anchor)) anchor = null;
  if (changed) repaint();
}

/* 从附件页跳去所属节点再回来：按跳走前记下的选中集与主选中原样复原（render 时可能已清过） */
function restore(nextIds, nextLead) {
  const keep = new Set();
  for (const raw of nextIds || []) {
    const k = key(raw);
    if (k) keep.add(k);
  }
  ids = keep;
  const want = key(nextLead);
  lead = keep.has(want) ? want : (keep.size ? [...keep][0] : null);
  anchor = lead;
  repaint();
}

/* ---------------- 画 ---------------- */
/* 同一份附件可能在两处出现：左栏附件视图（`.att-row[data-id]`）与树内附件组
   （`.node.att-inline-row[data-attid]`）。选中集只有一份，所以两处一起刷。 */
function repaint() {
  for (const row of rows()) {
    const id = rowId(row);
    const selected = ids.has(id);
    row.classList.toggle(LEAD, selected && id === lead);
    row.classList.toggle(SEL, selected && id !== lead);
  }
}

function rowId(row) {
  const raw = row.dataset.attid !== undefined ? row.dataset.attid : row.dataset.id;
  return raw === undefined ? '' : String(raw);
}

function rows() {
  return [...document.querySelectorAll(
    '#attachList .att-row[data-id], .att-inline-row[data-attid]',
  )].filter((row) => row.offsetParent !== null);
}

function visibleIds() {
  const seen = new Set();
  const out = [];
  for (const row of rows()) {
    const id = rowId(row);
    if (!id || seen.has(id)) continue;   // 同一附件挂在多个展开节点下：只算一次
    seen.add(id);
    out.push(id);
  }
  return out;
}

G.attmulti = { bind, has, size, list, leadId, only, clear, pick, selectAll, restore,
               pruneMissing, pruneHidden, repaint, visibleIds };
})(window.Garden);
