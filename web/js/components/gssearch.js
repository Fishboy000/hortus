window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 顶栏全局搜索：笔记页与知识图谱共用同一个输入框、同一套目标逻辑。
//   · 目标：后端 search_query（名称 / 正文 / 路径 / 附件 / 白板，最多 20 条）
//     + 本地补图谱才看得见的标签命中与断链幽灵名；白板命中映射成画布 id `c:<att_id>`。
//   · 点击去哪儿在 pick() 里按「点击那一刻」的场景判定：
//     图谱开着 → G.graphview.pickHit（高亮 / 展开沿途祖先 / 飞过去 + 开详情）；
//     否则 → 笔记跳转（白板直接打开那块板，普通命中 jumpNote）。
//     场景不在输入搜索时记下来：在图谱里搜完列表、切去笔记再点，走的是笔记跳转。
//   · 列表与键盘由 G.gslist 画（.gs-* 行 + ↑↓ / Enter / Esc）。

const LIST_MAX = 20;
const HIT_CACHE_MAX = 6;

let input = null;
let dd = null;
let fire = null;
let seq = 0;
let last = null;              // { query, items } 最近一次结果：切换 tab 后按新场景重画徽标
const hitCache = new Map();   // 只缓存后端原始命中（失败不进缓存）；徽标每次按当前可见集重算

function init(opts) {
  input = opts.input;
  dd = opts.dd;
  fire = G.ui.debounce(run, 200);
  input.addEventListener('input', () => fire(input.value));
  G.gslist.bindKeys(input, dd);
}

async function run(text) {
  const q = String(text || '').trim();
  const mine = ++seq;
  if (!q) {
    last = null;
    G.gslist.hide(dd);
    if (inGraph() && G.graphview.clear) G.graphview.clear();
    return;
  }
  const hits = await hitsOf(q);
  if (mine !== seq) return;                  // 迟到的旧查询：输入已经变了
  const items = merge(q, hits || []);
  last = { query: q, items };
  render(items);
  if (inGraph() && G.graphhud && G.graphhud.hits) G.graphhud.hits(items);
}

/* 后端命中按词缓存（最多 6 个词）。失败不进缓存，后端恢复后同一个词还能重新查。 */
async function hitsOf(q) {
  if (hitCache.has(q)) return hitCache.get(q);
  let hits = null;
  try { hits = await G.api.api.search(q, LIST_MAX); } catch (err) { hits = null; }
  if (hits !== null) {
    if (hitCache.size >= HIT_CACHE_MAX) hitCache.delete(hitCache.keys().next().value);
    hitCache.set(q, hits);
  }
  return hits;
}

/* 列表画法：图谱开着才给不在画布上的命中打「未显示」徽标；笔记页不画徽标。 */
function render(items) {
  const out = items.slice(0, LIST_MAX).map((it) => Object.assign({}, it, { badge: badgeOf(it) }));
  G.gslist.render(dd, out, pick);
}

function badgeOf(item) {
  if (!inGraph() || !item) return '';
  const gv = G.graphview;
  const shown = gv.isShown ? gv.isShown(item.key) : false;
  return shown ? '' : '未显示';
}

/* 点一条（鼠标 / Enter）：先把输入框清干净，再按此刻场景分派。
   不沿用搜索时的场景——列表还在，人已经切去别的 tab 时以当前 tab 为准。 */
function pick(item) {
  if (!item) return;
  clearInput();
  if (inGraph()) {
    if (G.graphview.pickHit) G.graphview.pickHit(item);
    return;
  }
  pickNote(item);
}

async function pickNote(item) {
  G.apptab.switchTab('edit');
  if (G.appnav.clearLevelFilter) G.appnav.clearLevelFilter();
  if (G.graphhud && G.graphhud.reset) G.graphhud.reset();
  if (item.matchedIn === 'ghost' || item.id == null) {
    G.ui.toast('这是断链幽灵节点，没有对应笔记');
    return;
  }
  if (item.matchedIn === 'whiteboard' && item.attId) {
    /* 白板结果的目标是那块板，不是只打开归属节点：先走一次正常跳转（保留未保存守卫
       与导航栈），再把左树落进归属节点，最后直接打开白板。 */
    if (!(await G.appnav.jumpNote(Number(item.id)))) return;
    if (G.appnav.enterNode) G.appnav.enterNode(Number(item.id));
    if (G.whiteboard && G.whiteboard.open) {
      const opened = await G.whiteboard.open(item.attId).catch(() => false);
      if (!opened) G.ui.toast('白板打开失败');
    }
    return;
  }
  await G.appnav.jumpNote(Number(item.id));
}

/* 后端命中 + 本地补标签 / 幽灵名，按图谱 id 去重（后端先到先得，精度高的在前） */
function merge(q, hits) {
  const lower = q.toLowerCase();
  const out = [];
  const seen = new Set();
  const add = (key, item) => {
    const sk = String(key);
    if (seen.has(sk)) return;
    seen.add(sk);
    out.push(item);
  };
  for (const hit of hits) {
    const item = hitView(hit);
    if (item) add(item.key, item);
  }
  localHits(lower, add);
  return out;
}

/* 后端命中 → 统一目标：key 是图谱画布 id（白板 c:<att_id>），id 是笔记节点 id，
   matchedIn / attId 供笔记跳转分白板；jumpId 留给图谱里展开失败时的笔记兜底。 */
function hitView(hit) {
  const id = hit.id;
  const base = { id, jumpId: id, matchedIn: hit.matched_in || 'name', attId: hit.att_id || '' };
  if (hit.matched_in === 'whiteboard') {
    return Object.assign(base, {
      key: hit.att_id ? 'c:' + hit.att_id : id,
      label: '白板「' + (hit.board_name || '未命名白板') + '」',
      sub: '在「' + (hit.name || '未命名节点') + '」下' + (hit.snippet ? ' · ' + hit.snippet : ''),
    });
  }
  if (hit.matched_in === 'path' || hit.matched_in === 'attachment') {
    const path = hit.path || '';
    return Object.assign(base, {
      key: id,
      label: (hit.att_name ? '📎 ' : '') + hit.name,
      sub: hit.att_name ? hit.att_name + ' · ' + path : path,
    });
  }
  return Object.assign(base, {
    key: id,
    label: hit.name,
    sub: hit.matched_in === 'content' ? (hit.snippet || '正文命中') : '',
  });
}

/* 本地补两维：标签命中、断链幽灵名（后端搜索看不见这两类）。
   名称也在这里兜一遍——后端没起来时仍能按名称出列表（去重靠 key）。 */
function localHits(lower, add) {
  const nodes = (G.graphview && G.graphview.allNodes) ? G.graphview.allNodes() : [];
  for (const n of nodes) {
    if (n.type === 'board') {
      if (!String(n.name).toLowerCase().includes(lower)) continue;
      add(n.id, { key: n.id, id: n.owner, jumpId: n.owner, matchedIn: 'whiteboard',
        attId: n.att_id || '', label: '白板「' + n.name + '」',
        sub: '在「' + (n.owner_name || '未命名节点') + '」下' });
      continue;
    }
    const tags = matchedTags(n.tags, lower);
    const ghost = n.type === 'dangling' && String(n.name).toLowerCase().includes(lower);
    if (ghost) {
      add(n.id, { key: n.id, id: null, jumpId: null, matchedIn: 'ghost',
        label: n.name, sub: '断链目标：库里没有这篇笔记' });
    } else if (tags.length) {
      add(n.id, { key: n.id, id: n.id, jumpId: n.id, matchedIn: 'tag',
        label: n.name, sub: '标签 · ' + tags.join(' / ') });
    } else if (String(n.name).toLowerCase().includes(lower)) {
      add(n.id, { key: n.id, id: n.id, jumpId: n.id, matchedIn: 'name', label: n.name, sub: '' });
    }
  }
}

function matchedTags(list, lower) {
  return (list || []).filter((t) => String(t).toLowerCase().includes(lower));
}

function inGraph() {
  return !!(G.graphview && G.graphview.isOpen && G.graphview.isOpen());
}

function clearInput() {
  if (input) input.value = '';
  seq += 1;                                   // 让还没回来的旧请求作废
  if (fire && fire.cancel) fire.cancel();
}

/* 切 tab / 关图后把列表按新场景重画一遍：图谱里补「未显示」徽标，笔记页去掉；
   列表原本收起就保持收起，只更新内容（下次聚焦 reopen 摊回来的是新的）。 */
function refresh() {
  if (!dd || !last || !input) return;
  if (input.value.trim() !== last.query) return;
  const wasOpen = dd.style.display === 'block';
  render(last.items);
  if (!wasOpen) G.gslist.hide(dd);
  if (inGraph() && G.graphhud && G.graphhud.hits) G.graphhud.hits(last.items);
  else if (!inGraph() && G.graphhud && G.graphhud.reset) G.graphhud.reset();
}

/* 库变了（编辑 / 删除 / 重载）就把命中缓存清掉，别拿旧结果糊人 */
function reset() {
  hitCache.clear();
}

G.gssearch = { init, reset, refresh };
})(window.Garden);