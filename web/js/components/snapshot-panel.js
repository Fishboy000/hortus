window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 整库快照恢复面板：设置页「意外情况预防」的入口。
// 左栏列可恢复时点，右栏是选中时点的整包校验读数。恢复会覆盖整个节点库，
// 所以按钮要点两次；成功后先报出安全备份名，刷新界面交给用户自己按。

const { el, clear, toast } = G.ui;
const { api } = G.api;

const refs = {};
const state = { points: [], stamp: null, armed: false, busy: false, done: null };

function init() {
  refs.mask = document.getElementById('snapshotMask');
  if (!refs.mask) return false;
  refs.list = refs.mask.querySelector('#snapList');
  refs.detail = refs.mask.querySelector('#snapDetail');
  refs.count = refs.mask.querySelector('#snapCount');
  refs.sub = refs.mask.querySelector('#snapSub');
  refs.restore = refs.mask.querySelector('[data-snap="restore"]');
  refs.refresh = refs.mask.querySelector('[data-snap="refresh"]');
  refs.mask.addEventListener('click', onMaskClick);
  refs.mask.querySelector('[data-snap="close"]').addEventListener('click', close);
  refs.refresh.addEventListener('click', reload);
  refs.restore.addEventListener('click', onRestore);
  document.addEventListener('keydown', onKey);
  return true;
}

function open() {
  if (!refs.mask && !init()) return toast('快照面板未加载');
  state.done = null;
  state.armed = false;
  refs.mask.hidden = false;
  refs.restore.textContent = '恢复到此状态';
  refs.restore.disabled = true;
  return reload();
}

function close() {
  if (state.busy) return;
  if (refs.mask) refs.mask.hidden = true;
}

function isOpen() {
  return !!(refs.mask && !refs.mask.hidden);
}

async function reload() {
  state.done = null;
  state.armed = false;
  const data = await api.backupSnapshots().catch(() => null);
  if (!data) return;
  state.points = data.items || [];
  refs.count.textContent = `${state.points.length} 个`;
  refs.sub.textContent = `恢复范围：${(data.restore_names || []).join(' / ')}`;
  renderList();
  const first = state.points.find((p) => p.core);
  if (first) await select(first.stamp);
  else renderEmpty();
}

function renderList() {
  clear(refs.list);
  if (!state.points.length) {
    refs.list.appendChild(el('div', 'snap-empty', '还没有自动快照，写盘后才会生成 .bak'));
    return;
  }
  for (const point of state.points) {
    const row = el('div', 'snap-row');
    row.dataset.stamp = point.stamp;
    if (point.stamp === state.stamp) row.classList.add('on');
    row.appendChild(el('div', 'snap-row-t', point.at));
    row.appendChild(el('div', 'snap-row-s',
      `${point.files} 个文件 · ${bytes(point.bytes)} · 同秒 ${point.in_sec} 份`));
    row.appendChild(el('div', `snap-badge ${point.core ? 'ok' : 'no'}`,
      point.core ? '可恢复' : '缺核心'));
    row.addEventListener('click', () => select(point.stamp));
    refs.list.appendChild(row);
  }
}

function renderEmpty() {
  clear(refs.detail);
  refs.detail.appendChild(el('div', 'snap-empty', '没有同时含节点与正文的时点'));
  refs.restore.disabled = true;
}

async function select(stamp) {
  if (state.busy || state.done) return;
  state.stamp = stamp;
  state.armed = false;
  disarm();
  refs.restore.disabled = true;      // 校验完成前不许沿用上一个时点的可用状态
  for (const row of refs.list.querySelectorAll('.snap-row')) {
    row.classList.toggle('on', row.dataset.stamp === stamp);
  }
  clear(refs.detail);
  refs.detail.appendChild(el('div', 'snap-empty', '正在校验快照…'));
  const info = await api.backupSnapshotInspect(stamp).catch(() => null);
  if (state.stamp !== stamp) return;
  clear(refs.detail);
  if (!info) {
    refs.detail.appendChild(el('div', 'snap-fail', '这个时点校验未通过，可能缺少核心文件或快照已损坏'));
    refs.restore.disabled = true;
    return;
  }
  renderDetail(info);
  refs.restore.disabled = false;
}

function renderDetail(info) {
  refs.detail.appendChild(el('div', 'snap-detail-h', info.at));
  const kv = el('div', 'snap-kv');
  const rows = [
    ['覆盖文件', info.files.map((f) => `${f.name} ${bytes(f.bytes)}`).join('\n')],
    ['节点 / 正文', `${info.nodes} 个节点 · ${info.contents} 条正文`],
    ['正文字数', `${info.chars} 字`],
    ['加密正文', `${info.encrypted} 条（密文原样恢复）`],
    ['整包校验', '通过 · 结构与加密标记一致'],
  ];
  for (const [k, v] of rows) {
    const line = el('div', 'snap-kv-row');
    line.appendChild(el('span', 'k', k));
    line.appendChild(el('span', 'v', String(v)));
    kv.appendChild(line);
  }
  refs.detail.appendChild(kv);
  refs.detail.appendChild(el('div', 'snap-note', '恢复前自动备份'));
}

function disarm() {
  state.armed = false;
  if (!state.done) refs.restore.textContent = '恢复到此状态';
  refs.restore.classList.remove('danger');
}

async function onRestore() {
  if (state.done) return reloadPage();
  if (!state.stamp || refs.restore.disabled) return;
  if (!state.armed) {
    state.armed = true;
    refs.restore.textContent = '再点一次确认覆盖';
    refs.restore.classList.add('danger');
    setTimeout(() => { if (!state.busy && !state.done) disarm(); }, 4000);
    return;
  }
  state.armed = false;
  state.busy = true;
  refs.restore.disabled = true;
  refs.restore.textContent = '正在恢复…';
  refs.restore.classList.remove('danger');
  const res = await api.backupSnapshotRestore(state.stamp).catch(() => null);
  state.busy = false;
  if (!res) {
    refs.restore.disabled = false;
    refs.restore.textContent = '恢复到此状态';
    toast('恢复失败，现有数据未改动');
    return;
  }
  showDone(res);
}

function showDone(res) {
  state.done = res;
  clear(refs.detail);
  refs.detail.appendChild(el('div', 'snap-ok-h', '已恢复到 ' + res.at));
  const kv = el('div', 'snap-kv');
  for (const [k, v] of [['覆盖文件', res.files.join(' / ')],
    ['恢复前备份', res.safety_backup || '（无）'],
    ['完成时间', res.restored_at]]) {
    const line = el('div', 'snap-kv-row');
    line.appendChild(el('span', 'k', k));
    line.appendChild(el('span', 'v', String(v)));
    kv.appendChild(line);
  }
  refs.detail.appendChild(kv);
  refs.detail.appendChild(el('div', 'snap-note', '请刷新界面'));
  refs.restore.textContent = '刷新界面';
  refs.restore.disabled = false;
}

function reloadPage() {
  window.location.reload();
}

function onMaskClick(e) {
  if (e.target === refs.mask) close();
}

function onKey(e) {
  if (e.key === 'Escape' && isOpen()) close();
}

function bytes(value) {
  const n = Number(value) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

G.snapshotPanel = { open, close, isOpen, reload };
})(window.Garden);
