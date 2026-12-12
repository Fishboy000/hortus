window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 随机漫游。候选收集、加密/空正文过滤、"最近走过的不重复"全在 Python 侧
// （app/services/wander_service.py）——正文存在 node_contents.json，前端不持有，
// 也不该为了一次抽签把整库正文拉过来。本文件只管两件事：
//   1. 点一下 → 拿 id → 打开那篇 → 说一声；
//   2. 右键「功能设置」→ 独立小窗：范围管理（看统计、增删起点）。
//
// 与旧软件的两个入口对应关系：轨道 🎲 / 「更多」菜单里的「随机漫游」= 立即漫游；
// 旧版设置里的「漫游范围设置」窗口 = 这里的独立小窗，不再占设置窗口的页面。

const { toast, el, clear, ICONS } = G.ui;

let box = null;        // 设置页挂载点
let latest = null;     // 最近一次 scope 快照；增删范围时在它上面算，不必重新拉一遍
let dropped = [];      // 失效起点：后端只在第一次读取时上报（随后已落盘清掉），
                       // 留在本地才能在再次渲染时还说一遍，不至于刷新就看不见

/* ---------------- 立即漫游 ---------------- */
async function next() {
  const node = await G.api.api.wanderNext().catch(() => null);
  if (!node) return;                     // 失败原因 api 层已 toast（含"没有可漫游的笔记"）
  if (!G.nav || !G.nav.jumpToNode) {
    toast('漫游无法跳转：导航还没就绪');
    return;
  }
  // 后端刚给出 id、节点却已在这一瞬间被删/改：jumpToNode 会自己提示，
  // 这里不能再补一句"漫游到某篇"，否则两句话互相打脸。
  const ok = await G.nav.jumpToNode(node.id);
  if (ok === false) return;
  toast(`漫游到「${node.name || '未命名'}」`);
}

/* ---------------- 独立小窗：漫游范围 ---------------- */
function mount(host) {
  const wrap = el('div', 'set-group');
  wrap.appendChild(el('div', 'set-label', '随机漫游'));

  box = el('div', 'wander-scope');
  wrap.appendChild(box);
  host.appendChild(wrap);
  load();
}

async function load() {
  if (!box) return;
  const data = await G.api.api.wanderScope().catch(() => null);
  if (!box) return;                 // 异步期间小窗已关，别再往摘掉的节点上画
  if (!data) {
    clear(box);
    box.appendChild(el('div', 'set-hint', '读不到漫游配置（后端未连接）'));
    return;
  }
  render(data);
}

function render(data) {
  latest = data;
  if (!box) return;
  clear(box);
  const warn = noticeOf(data);
  if (warn) box.appendChild(warn);
  box.appendChild(summary(data));
  box.appendChild(actions(data));
  const rows = listOf(data.selected, data.selected_total || (data.selected || []).length);
  if (rows) box.appendChild(rows);
}

/* 起点会失效，而且是"看不出来"的那种失效：删掉一篇笔记后，新建的笔记会拿到同一个
   id；从回收站恢复时若撞号，整批会被重新编号。于是配置里那个数字可能已经属于别人。
   后端按 created_at 指纹识别并清掉（app/services/wander_service.py::_verify），
   这里负责把这件事说清楚——否则用户只会发现范围悄悄少了一项。 */
function noticeOf(data) {
  if (data.dropped && data.dropped.length) dropped = data.dropped;
  // 起点全失效时后端故意不清空（清了会静默退回整库漫游），改为保留现场并拒绝漫游
  const stuck = !!data.stale;
  if (!dropped.length && !stuck) return null;

  const wrap = el('div', 'wander-warn');
  const removed = dropped.filter((d) => !d.kept);
  const kept = dropped.filter((d) => d.kept);
  if (removed.length) {
    wrap.appendChild(el('div', '', `已移除 ${removed.length} 个失效起点：${namesOf(removed)}`));
  }
  if (kept.length) {
    // 起点全失效时后端故意不删（删了会静默退回整库漫游），只是认出来了
    wrap.appendChild(el('div', '', `${kept.length} 个起点已失效：${namesOf(kept)}`));
  }
  if (stuck) {
    wrap.appendChild(el('div', '',
      '范围里的起点都已失效：可以点 × 移除后回到整库漫游，或先去回收站确认笔记还在。'));
  }
  return wrap;
}

function namesOf(list) {
  const names = list.slice(0, 3)
    .map((d) => `${d.name}${d.reason === 'reused' ? '（已不是原来那篇笔记）' : '（已删除）'}`)
    .join('、');
  return names + (list.length > 3 ? ' 等' : '');
}

function summary(data) {
  const wrap = el('div', 'kv-list');
  wrap.appendChild(kv('范围', data.scope === 'custom'
    ? `${data.selected_total || data.selected_ids.length} 个起点 · 覆盖 ${data.in_scope} 篇`
    : `全库 · ${data.total} 篇`));
  wrap.appendChild(kv('可漫游', `${data.candidates} 篇`));

  const skipped = [];
  if (data.skipped_empty) skipped.push(`空笔记 ${data.skipped_empty}`);
  if (data.skipped_encrypted) skipped.push(`加密 ${data.skipped_encrypted}`);
  wrap.appendChild(kv('已跳过', skipped.length ? skipped.join(' · ') : '无'));

  if (data.history && data.history.length) {
    wrap.appendChild(kv('最近漫游', data.history.map((h) => h.name).join('、')));
  }
  return wrap;
}

function kv(key, value) {
  const row = el('div', 'kv');
  row.appendChild(el('span', 'k', key));
  row.appendChild(el('span', 'v', value));
  return row;
}

function actions(data) {
  const custom = data.scope === 'custom';
  const bar = el('div', 'ft-foot');
  bar.appendChild(el('span', 'set-hint', custom ? '只在这个范围里挑' : '整库范围'));

  const acts = el('div', 'ft-acts');
  const add = el('button', 'ft-btn ft-take', custom ? '＋ 当前节点' : '设为范围');
  add.type = 'button';
  add.title = custom ? '把左栏选中的节点加进漫游范围'
    : '把左栏选中的节点设为漫游范围（从整库切过来）';
  add.addEventListener('click', () => addCurrent());
  acts.appendChild(add);

  if (custom) {
    const reset = el('button', 'ft-reset', '清空');
    reset.type = 'button';
    reset.title = '清空范围，回到整库漫游';
    reset.addEventListener('click', () => save([]));
    acts.appendChild(reset);
  }
  bar.appendChild(acts);
  return bar;
}

function listOf(rows, total) {
  if (!rows || !rows.length) return null;
  const wrap = el('div', 'feature-list');
  for (const row of rows) wrap.appendChild(rangeRow(row));
  // 后端最多回 scope_rows 行；超出的用一句话交代总数，别让用户以为范围里就这么几个
  if (total > rows.length) {
    wrap.appendChild(el('div', 'set-hint', `共 ${total} 个起点，仅显示前 ${rows.length} 个`));
  }
  wrap.appendChild(el('div', 'set-hint', '点 × 移除'));
  return wrap;
}

function rangeRow(row) {
  const line = el('div', `ft-row${row.missing ? '' : ' on'}`);
  const ico = el('span', 'ft-ico');
  ico.innerHTML = ICONS[row.type] || ICONS.note;
  line.appendChild(ico);
  line.appendChild(el('span', 'ft-name', row.missing ? `${row.name}（已删除）` : row.name));

  const del = el('button', 'ft-btn');
  G.icons.fill(del, 'close', 13);
  del.type = 'button';
  del.title = '从漫游范围移除';
  del.addEventListener('click', () => removeId(row.id));
  line.appendChild(del);
  return line;
}

/* 整库 → 单节点的切换是语义突变（范围从 700 篇缩到 1 篇），必须明确说一声，
   否则用户会在"怎么老是同一篇"里困惑很久。 */
async function addCurrent() {
  const id = G.store.get().selectedId;
  if (!id) return toast('先在左栏选中一个节点');
  const ids = latest ? latest.selected_ids.slice() : [];
  if (ids.indexOf(id) >= 0) return toast('这个节点已在漫游范围里');

  const wasAll = !latest || latest.scope !== 'custom';
  ids.push(id);
  const data = await save(ids);
  if (wasAll && data && data.scope === 'custom') {
    toast('范围已从「整库」切到「仅这个节点」，可继续添加');
  }
}

async function removeId(id) {
  const ids = (latest ? latest.selected_ids.slice() : []).filter((x) => x !== id);
  const data = await save(ids);
  if (data && data.scope === 'all') toast('范围已清空，回到整库漫游');
}

async function save(ids) {
  const data = await G.api.api.wanderScopeSet(ids).catch(() => null);
  if (!data) return null;
  dropped = [];                 // 用户已经动手了，旧提示别再挂着
  render(data);
  return data;
}

G.wander = { next, mount };
G.featureSettings.register('wander', { title: '随机漫游', mount, unmount: () => { box = null; } });
})(window.Garden);
