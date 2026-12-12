window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱搜索：输入只出「命中目标列表」，点一条才定位——不再边打边跳（打一半就被
// 半截词带走）。匹配面复用后端 search（名称 / 正文 / 路径 / 附件 / 白板），图谱侧
// 另补两个只有它有的维度：标签、断链幽灵名（后端搜索看不到这两类）。
//
// 「命中在不在当前画布上」由这里算，标成「未显示」；点了怎么落，交给 graph.js 的
// pick（画布有就飞过去，没有就试展开、再不行跳笔记）。这里不碰画布。

const LIST_MAX = 20;      // 图里用不着 50 条，列表长了反而盖住画布
const HIT_CACHE_MAX = 6;  // 按词缓存后端命中：退格回上一个前缀不必再跑一趟

let deps = null;
let dd = null;
let seq = 0;
let fire = null;
const hitCache = new Map();   // 只缓存原始命中；徽标每次按当前 visSet 重算，不会过时

function init(next) {
  deps = next.deps;
  dd = next.dd;
  fire = G.ui.debounce(run, 200);
  G.gslist.bindKeys(next.input, dd);
}

/* 输入框的 input 事件直接进这里；空词立刻收起并清掉高亮 */
function onInput(text) {
  if (fire) fire(text);
}

async function run(text) {
  const q = String(text || '').trim();
  const mine = ++seq;
  if (!q) { G.gslist.hide(dd); deps.clear(); return; }
  const hits = await hitsOf(q);
  if (mine !== seq) return;                  // 迟到的旧查询：输入已经变了
  const items = merge(q, hits || []);
  deps.onList(items);                        // 计数栏写「命中 N 个」
  G.gslist.render(dd, items.slice(0, LIST_MAX), onPick);
}

/* 后端命中带一层小缓存（先进先出，最多 6 个词）。失败不进缓存，
   这样后端恢复后同一个词还能重新查。 */
async function hitsOf(q) {
  if (hitCache.has(q)) return hitCache.get(q);
  let hits = null;
  try { hits = await deps.search(q, LIST_MAX); } catch (err) { hits = null; }
  if (hits !== null) {
    if (hitCache.size >= HIT_CACHE_MAX) hitCache.delete(hitCache.keys().next().value);
    hitCache.set(q, hits);
  }
  return hits;
}

/* 点选之后把整个浮层收起（不只是下拉）：300px 宽的输入框一直悬在画布右上，
   定位完还盖着那块地方。词与上次的列表都留在 dd._gs 里，下次聚焦照旧摊回来。 */
function onPick(item) {
  const float = document.getElementById('gvSearchFloat');
  if (float) float.hidden = true;
  deps.pick(item);
}

/* 后端命中 + 本地补标签/幽灵名，按图谱 id 去重（后端先到先得，精度高的在前） */
function merge(q, hits) {
  const lower = q.toLowerCase();
  const visible = deps.visible();
  const out = [];
  const seen = new Set();
  const add = (key, view) => {
    const sk = String(key);
    if (seen.has(sk)) return;
    seen.add(sk);
    const drawn = visible.has(key) || visible.has(Number(key));
    out.push({
      key, jumpId: view.jumpId,
      label: view.label, sub: view.sub,
      badge: drawn ? '' : '未显示',
    });
  };
  for (const hit of hits) add(graphKey(hit), hitView(hit));
  localHits(lower, add);
  return out;
}

/* 后端命中 → 图谱 id：白板是 c:att_id，其余就是节点 id */
function graphKey(hit) {
  if (hit.matched_in === 'whiteboard' && hit.att_id) return 'c:' + hit.att_id;
  return hit.id;
}

function hitView(hit) {
  if (hit.matched_in === 'whiteboard') {
    return {
      label: '白板「' + (hit.board_name || '未命名白板') + '」',
      sub: '在「' + (hit.name || '未命名节点') + '」下' + (hit.snippet ? ' · ' + hit.snippet : ''),
      jumpId: hit.id,
    };
  }
  if (hit.matched_in === 'path' || hit.matched_in === 'attachment') {
    const path = hit.path || '';
    return {
      label: (hit.att_name ? '📎 ' : '') + hit.name,
      sub: hit.att_name ? hit.att_name + ' · ' + path : path,
      jumpId: hit.id,
    };
  }
  return {
    label: hit.name,
    sub: hit.matched_in === 'content' ? hit.snippet || '正文命中' : '',
    jumpId: hit.id,
  };
}

/* 只在图谱里成立的命中：节点名、标签、断链幽灵名。
   名称本来就该由后端给，这里再判一遍是为了后端没起来时搜索不整块失效（去重靠 id）。 */
function localHits(lower, add) {
  for (const n of deps.nodes()) {
    const tags = matchedTags(n.tags, lower);
    const ghost = n.type === 'dangling' && String(n.name).toLowerCase().includes(lower);
    const nameHit = ghost || String(n.name).toLowerCase().includes(lower);
    if (ghost) {
      add(n.id, { label: n.name, sub: '断链目标：库里没有这篇笔记', jumpId: null });
    } else if (tags.length) {
      add(n.id, { label: n.name, sub: '标签 · ' + tags.join(' / '), jumpId: n.id });
    } else if (nameHit) {
      add(n.id, { label: n.name, sub: '', jumpId: n.id });
    }
  }
}

function matchedTags(list, lower) {
  return (list || []).filter((t) => String(t).toLowerCase().includes(lower));
}

G.graphsearch = { init, onInput, reset };

/* 库变了（编辑/删除/重载）就把命中缓存清掉，别拿旧结果糊人 */
function reset() {
  hitCache.clear();
}
})(window.Garden);
