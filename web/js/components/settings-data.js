window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 数据与备份：读数来自后端盘点（只读），写操作交给 settings-data-actions.js。

const { el, clear, toast } = G.ui;
const {
  group, kvRow, paramRow, attachmentTotal, fileBytes, num, chars, bytes, path,
} = G.settingsDataParts;

const KINDS = [
  ['核心文件', '仅核心数据', 'core'],
  ['全量', '含全部附件', 'full'],
  ['增量', '仅变化部分', 'incr'],
];
const KIND_LABEL = { core: '核心', full: '全量', incr: '增量', other: '备份' };

let hostEl = null;
let seq = 0;

function mount(host) {
  hostEl = host;
  paint({});
}

async function refresh(host) {
  if (host) hostEl = host;
  const token = ++seq;
  const data = await load();
  if (token === seq && hostEl) paint(data);
}

async function load() {
  const safe = (promise) => promise.catch(() => null);
  const [nodes, counts, trash, stats, records, hist, settings] = await Promise.all([
    safe(G.api.api.stats()),
    safe(G.api.api.attachmentsCounts()),
    safe(G.api.api.trashList({ attachments: false })),
    safe(G.api.api.backupStats()),
    safe(G.api.api.backupRecords()),
    safe(G.api.api.historyStats()),
    safe(G.api.api.settingsGet()),
  ]);
  return { nodes, counts, trash, stats, records, hist, settings };
}

function paint(data) {
  if (!hostEl) return;
  clear(hostEl);
  hostEl.appendChild(statsGroup(data));
  if (G.settingsSync) hostEl.appendChild(G.settingsSync.group());
  if (G.settingsCloudSync) hostEl.appendChild(G.settingsCloudSync.group());
  hostEl.appendChild(cardsGroup(data.stats));
  hostEl.appendChild(recordsGroup(data.records));
  hostEl.appendChild(historyGroup(data.hist, data.settings));
  hostEl.appendChild(snapshotGroup(data.stats));
  hostEl.appendChild(storageGroup(data.stats));
  hostEl.appendChild(attachGroup());
}

function statsGroup(data) {
  const wrap = group('知识库', '');
  const nodes = data.nodes || {};
  const trash = data.trash || {};
  const cards = [
    [num(nodes.nodes), '节点'],
    [num(attachmentTotal(data.counts)), '附件'],
    [chars(nodes.chars), '正文字数'],
    [num(trash.total), '回收站'],
  ];
  const grid = el('div', 'stat-grid');
  for (const [value, name] of cards) {
    const card = el('div', 'stat-card');
    const v = el('div', 'v');
    // 「万」是量纲单位，单独缩小；数字本身不变（展示层拆分，不改 chars 的计算）
    const match = /^(.*?)(万)$/.exec(String(value));
    if (match) {
      v.appendChild(document.createTextNode(match[1]));
      v.appendChild(el('span', 'unit', match[2]));
    } else {
      v.textContent = value;
    }
    card.appendChild(v);
    card.appendChild(el('div', 'k', name));
    grid.appendChild(card);
  }
  wrap.appendChild(grid);
  return wrap;
}

function cardsGroup(stats) {
  const wrap = group('备份', '');
  const grid = el('div', 'bk-actions');
  const coreBytes = fileBytes(stats, ['garden.json', 'node_contents.json', 'ui_state.json']);
  for (const [title, desc, kind] of KINDS) {
    const card = el('div', 'bk-card');
    card.appendChild(el('div', 'bk-card-h', title));
    card.appendChild(el('div', 'bk-card-s', desc));
    card.appendChild(el('div', 'bk-card-m', metaOf(kind, coreBytes)));
    const btn = el('button', 'btn fill-up-btn');
    btn.appendChild(el('span', '', '立即备份'));
    btn.type = 'button';
    btn.dataset.mk = kind;
    btn.addEventListener('click', () =>
      G.settingsDataActions.create(btn, kind, (res) => backupDone(res, kind)));
    card.appendChild(btn);
    grid.appendChild(card);
  }
  wrap.appendChild(grid);
  return wrap;
}

function metaOf(kind, coreBytes) {
  if (kind === 'core') return coreBytes === null ? '约 1.5 MB' : bytes(coreBytes);
  if (kind === 'full') return '数分钟';
  return '通常 < 10 MB';
}

function recordsGroup(records) {
  const wrap = group('备份记录', '恢复会覆盖当前库');
  const items = (records && records.items) || [];
  if (!items.length) {
    wrap.appendChild(el('div', 'set-data-empty', '暂无备份记录'));
    return wrap;
  }
  const list = el('div', 'bk-list');
  for (const rec of items) list.appendChild(recordRow(rec));
  wrap.appendChild(list);
  return wrap;
}

function recordRow(rec) {
  const row = el('div', 'bk-row');
  const head = el('div', 'bk-row-h');
  head.appendChild(el('span', 'bk-badge', rec.label || KIND_LABEL[rec.kind] || '备份'));
  head.appendChild(el('span', 'bk-title', rec.name));
  head.appendChild(el('span', 'bk-meta', `${rec.at} · ${bytes(rec.bytes)}`));
  const state = G.settingsDataActions.recordState(rec);   // 体检标：不可恢复 / 缺附件
  if (state) head.appendChild(state.chip);
  head.appendChild(el('span', 'bk-caret', '▸'));
  head.addEventListener('click', () => row.classList.toggle('open'));
  row.appendChild(head);

  const detail = el('div', 'bk-detail');
  const kv = el('div', 'kv-list');
  for (const [k, v] of [['备份文件', rec.name], ['类型', rec.label || '备份'],
    ['时间', rec.at], ['体积', bytes(rec.bytes)]]) kv.appendChild(kvRow(k, v));
  if (rec.base) kv.appendChild(kvRow('基点', rec.base));
  if (rec.dependents) kv.appendChild(kvRow('依赖它的增量', `${rec.dependents} 份`));
  detail.appendChild(kv);
  if (state) detail.appendChild(state.note);

  const act = el('div', 'bk-act');
  if (rec.kind !== 'core') act.appendChild(G.settingsDataActions.importButton(rec, () => refresh(hostEl)));
  const restore = el('button', 'btn btn-danger', rec.kind === 'core' ? '恢复到此备份' : '还原到文件夹');
  restore.type = 'button';
  restore.dataset.idle = restore.textContent;
  if (rec.problem) { restore.disabled = true; restore.title = rec.problem; }   // 硬伤：点了必失败
  restore.addEventListener('click', () =>
    G.settingsDataActions.restore(restore, rec, backupRestored));
  act.appendChild(restore);
  const fold = G.settingsDataFold.button(rec, backupFolded);
  if (fold) act.appendChild(fold);
  const del = el('button', 'btn', '删除备份');
  del.type = 'button';
  del.addEventListener('click', () => G.settingsDataActions.remove(del, rec, backupRemoved));
  act.appendChild(del);
  detail.appendChild(act);
  row.appendChild(detail);
  return row;
}

async function backupDone(res, kind) {
  const parts = [bytes(res && res.bytes)];
  if (kind === 'incr' && res && res.deleted) parts.push(`删除 ${res.deleted} 个`);
  toast(`${KIND_LABEL[kind] || ''}备份完成 · ${parts.join(' · ')}`);
  await refresh(hostEl);
}

async function backupRemoved(rec, res) {
  const n = ((res && res.removed) || []).length;
  toast(n > 1 ? `已删除 ${n} 份备份（含 ${rec.name}）` : `已删除 ${rec.name}`);
  await refresh(hostEl);
}

async function backupFolded(res, rec) {
  const { name = '', removed = [], kept = [] } = res || {};
  const tail = [removed.length && `删掉 ${removed.length} 份旧包`,
    kept.length && `${kept.length} 份旧包删不掉，已留着`].filter(Boolean);
  toast([`已合并为 ${name}`, ...tail].join(' · '));
  await refresh(hostEl);
}

async function backupRestored(res, rec) {
  const core = rec.kind === 'core';
  toast(core ? `已恢复 ${rec.name}${res.safety_backup ? `，恢复前已备份 ${res.safety_backup}` : ''}`
    : `已还原 ${rec.name} 到 restore\\${(res && res.folder) || ''}`);
  if (core && G.app && G.app.reloadLibrary) await G.app.reloadLibrary();
  await refresh(hostEl);
}

/* 两个设置入口同页不同组：这一组是「节点内容历史」（按节点溯源/回滚），
   下一组是整库 .bak（意外情况预防，按时点覆盖整个节点库）；风险等级不同，不混用按钮。 */
function historyGroup(hist, settings) {
  const box = el('div');
  const browse = el('button', 'btn', '浏览全部');
  browse.type = 'button';
  browse.addEventListener('click', () => {
    G.settings.close();
    if (G.historyPanel) G.historyPanel.open({ global: true });
  });
  const clear = el('button', 'btn', '清空全部');
  clear.type = 'button';
  clear.addEventListener('click', () => clearHistory(clear));
  box.appendChild(browse);
  box.appendChild(clear);
  const wrap = group('节点内容历史', '', box);
  const kv = el('div', 'kv-list');
  const rows = [
    ['版本', hist ? `${num(hist.versions)} 版 / ${num(hist.nodes)} 个节点` : '—'],
    ['占用', hist ? bytes(hist.bytes) : '—'],
    ['最近一次', (hist && hist.latest) || '—'],
    ['存储位置', (hist && hist.dir) || '—'],
  ];
  for (const [k, v] of rows) kv.appendChild(kvRow(k, v));
  wrap.appendChild(kv);
  const conf = (settings && settings.settings) || {};
  const params = el('div', 'set-data-params');
  params.appendChild(paramRow('改动阈值', '', 'history_min_chars',
                              0, 500, 10, conf));
  params.appendChild(paramRow('每节点保留', '',
                              'history_keep', 5, 100, 5, conf));
  wrap.appendChild(params);
  return wrap;
}

async function clearHistory(btn) {
  const idle = '清空全部';
  if (btn.dataset.armed !== '1') {
    btn.dataset.armed = '1';
    btn.textContent = '再点一次确认';
    btn._hpTimer = setTimeout(() => {
      btn.dataset.armed = '0';
      btn.textContent = idle;
    }, 3000);
    return;
  }
  clearTimeout(btn._hpTimer);
  btn.dataset.armed = '0';
  btn.textContent = idle;
  const res = await G.api.api.historyClear().catch(() => null);
  if (!res) return;
  toast(`已清空 ${res.removed_nodes} 个节点的历史`);
  await refresh(hostEl);
}

function snapshotGroup(stats) {
  const btn = el('button', 'btn', '整库恢复');
  btn.type = 'button';
  btn.addEventListener('click', () => {
    G.settings.close();
    if (G.snapshotPanel) G.snapshotPanel.open();
  });
  const wrap = group('意外情况预防', '', btn);
  const kv = el('div', 'kv-list');
  const count = stats ? `${num(stats.snapshot_count)} 份` : '—';
  const latest = (stats && stats.snapshot_latest) || '—';
  const rows = [['现有', count], ['最近一次', latest],
    ['恢复范围', '节点 / 正文 / 漫游配置']];
  for (const [k, v] of rows) kv.appendChild(kvRow(k, v));
  wrap.appendChild(kv);
  wrap.appendChild(el('div', 'set-data-note',
    '恢复前自动备份'));
  return wrap;
}

function storageGroup(stats) {
  const btn = el('button', 'btn', '打开目录');
  btn.type = 'button';
  btn.addEventListener('click', openDir);
  const wrap = group('存储位置', '', btn);
  const kv = el('div', 'kv-list');
  const rows = [
    ['手动备份', path(stats, 'backups_dir')],
    ['自动快照', path(stats, 'data_dir')],
    ['附件（未迁移）', path(stats, 'attachments_dir')],
    ['最后写入', (stats && stats.last_write) || '—'],
  ];
  for (const [k, v] of rows) kv.appendChild(kvRow(k, v));
  wrap.appendChild(kv);
  return wrap;
}

async function openDir() {
  try {
    const res = await G.api.api.backupOpenDir();
    if (res) toast('已打开备份目录');
  } catch (err) {
    // call() 已经弹过错误提示，这里只避免未处理的 rejection
  }
}

/* 附件页：轨道上的 📎 是主入口，这里保留一个备用入口 */
function attachGroup() {
  const btn = el('button', 'btn', '打开附件页');
  btn.type = 'button';
  btn.addEventListener('click', () => {
    G.settings.close();
    if (G.app && G.app.openAttachmentLibrary) G.app.openAttachmentLibrary();
  });
  return group('附件页', '', btn);
}

G.settings.register({ id: 'data', label: '数据与备份', mount, refresh });
})(window.Garden);
