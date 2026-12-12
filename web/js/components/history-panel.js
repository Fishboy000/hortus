window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 节点内容历史面板：三个入口共用（树节点右键 / 编辑器内右键 / 全局浏览）。
// 三栏 = 节点列表 / 版本列表 / 差异预览。恢复前后端会先把当前正文留成一版，
// 这里只补一次「再点一次」的 inline 确认，不用系统弹窗。
//
// 66% 的近似版本是 v1 列表难用的主因，所以预览按行标出与「当前正文」的差异，
// 而不是并排两篇几乎一样的全文。加密版本后端不落盘，前端也一律不展示密文。

const { el, clear, toast } = G.ui;
const { api } = G.api;

const MAX_LINES = 400;
const ARM_MS = 3000;

const refs = {};
const state = { nodes: [], nodeId: null, versions: [], seq: null,
                currentText: '', focusId: null, global: false };
const armed = new WeakMap();

function init() {
  refs.mask = document.getElementById('historyMask');
  if (!refs.mask) return false;
  refs.nodeList = refs.mask.querySelector('#hpNodeList');
  refs.verList = refs.mask.querySelector('#hpVerList');
  refs.preview = refs.mask.querySelector('#hpPreview');
  refs.diff = refs.mask.querySelector('#hpDiff');
  refs.sub = refs.mask.querySelector('#hpSub');
  refs.nodeCount = refs.mask.querySelector('#hpNodeCount');
  refs.verCount = refs.mask.querySelector('#hpVerCount');
  refs.prevMeta = refs.mask.querySelector('#hpPrevMeta');
  refs.restore = refs.mask.querySelector('[data-hp="restore"]');
  refs.remove = refs.mask.querySelector('[data-hp="delete"]');
  refs.clear = refs.mask.querySelector('[data-hp="clear"]');
  refs.mask.addEventListener('click', onMaskClick);
  refs.mask.querySelector('[data-hp="close"]').addEventListener('click', close);
  refs.restore.addEventListener('click', () => arm(refs.restore, '确认覆盖？', onRestore));
  refs.remove.addEventListener('click', () => arm(refs.remove, '确认删除？', onDelete));
  refs.clear.addEventListener('click', () => arm(refs.clear, '确认清空？', onClear));
  document.addEventListener('keydown', onKey);
  return true;
}

function open(opts) {
  const conf = opts || {};
  if (!refs.mask && !init()) return toast('历史面板未加载');
  state.focusId = conf.nodeId === undefined ? null : conf.nodeId;
  state.global = !!conf.global;
  refs.mask.hidden = false;
  refs.sub.textContent = state.global ? '全部节点' : '当前节点';
  return reload();
}

function close() {
  if (refs.mask) refs.mask.hidden = true;
}

function isOpen() {
  return !!(refs.mask && !refs.mask.hidden);
}

function onKey(event) {
  if (event.key === 'Escape' && isOpen()) {
    event.preventDefault();
    event.stopPropagation();
    close();
  }
}

function onMaskClick(event) {
  if (event.target === refs.mask) return close();
  const node = event.target.closest('[data-node]');
  if (node) return selectNode(Number(node.dataset.node));
  const ver = event.target.closest('[data-seq]');
  if (ver) return selectVersion(Number(ver.dataset.seq));
}

async function reload() {
  const [list, stats] = await Promise.all([
    api.historyNodes().catch(() => ({ items: [] })),
    api.historyStats().catch(() => null),
  ]);
  state.nodes = list.items || [];
  renderNodes(stats);
  const wanted = state.focusId || (state.nodes[0] && state.nodes[0].id);
  state.seq = null;
  if (wanted) await selectNode(wanted);
  else renderEmpty();
}

function renderNodes(stats) {
  clear(refs.nodeList);
  refs.nodeCount.textContent = String(state.nodes.length);
  if (!state.nodes.length) {
    refs.nodeList.appendChild(el('div', 'hp-empty', '还没有历史版本'));
  }
  for (const item of state.nodes) {
    const row = el('div', 'hp-row');
    row.dataset.node = item.id;
    row.appendChild(el('div', 'hp-row-t', item.name));
    row.appendChild(el('div', 'hp-row-s',
      `${item.versions} 版 · ${bytes(item.bytes)} · ${item.latest || '—'}`));
    refs.nodeList.appendChild(row);
  }
  if (stats) {
    const scope = state.global ? '全部节点' : '当前节点';
    refs.sub.textContent = `${scope} · 全库 ${stats.versions} 版 / ${bytes(stats.bytes)}`;
  }
}

async function selectNode(id) {
  state.nodeId = id;
  state.currentText = '';
  for (const row of refs.nodeList.querySelectorAll('.hp-row')) {
    row.classList.toggle('on', Number(row.dataset.node) === id);
  }
  const [vers, detail] = await Promise.all([
    api.historyVersions(id).catch(() => ({ items: [] })),
    api.detail(id).catch(() => null),
  ]);
  state.versions = vers.items || [];
  state.currentText = detail && typeof detail.content === 'string' ? detail.content : '';
  renderVersions();
  const first = state.versions[0];
  if (first) await selectVersion(first.seq);
  else renderEmpty();
}

function renderVersions() {
  clear(refs.verList);
  refs.verCount.textContent = String(state.versions.length);
  for (const v of state.versions) {
    const row = el('div', 'hp-row');
    row.dataset.seq = v.seq;
    row.appendChild(el('div', 'hp-row-t', `#${v.seq}  ${v.ts}`));
    row.appendChild(el('div', 'hp-row-s',
      `${v.chars} 字 · ${v.reason}${v.e ? ' · 密文' : ''}`));
    refs.verList.appendChild(row);
  }
}

async function selectVersion(seq) {
  state.seq = seq;
  for (const row of refs.verList.querySelectorAll('.hp-row')) {
    row.classList.toggle('on', Number(row.dataset.seq) === seq);
  }
  const data = await api.historyContent(state.nodeId, seq).catch(() => null);
  if (!data) return renderEmpty('这个版本读不出来');
  refs.prevMeta.textContent = `#${seq} · ${data.ts} · ${data.chars} 字`;
  renderPreview(String(data.c || ''));
}

function renderEmpty(text) {
  clear(refs.preview);
  refs.diff.textContent = '';
  refs.prevMeta.textContent = '';
  refs.preview.appendChild(el('div', 'hp-empty', text || '还没有历史版本'));
}

/* 按行与当前正文比对：新增/改过的行标底色，删掉的行只报数量。
   用行频数而不是 LCS——22 万字的长文不能做 O(n*m) 的矩阵。 */
function renderPreview(text) {
  const base = new Map();
  for (const line of state.currentText.split('\n')) {
    base.set(line, (base.get(line) || 0) + 1);
  }
  const lines = text.split('\n');
  let added = 0;
  clear(refs.preview);
  const limit = Math.min(lines.length, MAX_LINES);
  for (let i = 0; i < limit; i += 1) {
    const line = lines[i];
    const left = base.get(line) || 0;
    if (left) base.set(line, left - 1);
    else added += 1;
    const row = el('div', left ? 'hp-line' : 'hp-line add');
    row.appendChild(el('span', 'hp-ln', String(i + 1)));
    row.appendChild(el('span', 'hp-lt', line || ' '));
    refs.preview.appendChild(row);
  }
  if (lines.length > limit) {
    refs.preview.appendChild(el('div', 'hp-more', `仅显示前 ${limit} 行，共 ${lines.length} 行`));
  }
  const removed = [...base.values()].reduce((a, b) => a + b, 0);
  refs.diff.textContent = `相对当前正文：改动/新增 ${added} 行 · 缺少 ${removed} 行`;
}

/* 危险操作：按钮原地变文案 + 3 秒内再点一次，超时自动复原。 */
function arm(btn, label, action) {
  if (!state.seq && action !== onClear) return toast('先选一个版本');
  if (armed.has(btn)) return action();
  const idle = btn.textContent;
  btn.textContent = label;
  btn.classList.add('danger');
  const timer = setTimeout(() => {
    btn.textContent = idle;
    btn.classList.remove('danger');
    armed.delete(btn);
  }, ARM_MS);
  armed.set(btn, timer);
}

function disarm(btn) {
  clearTimeout(armed.get(btn));
  armed.delete(btn);
  btn.classList.remove('danger');
}

async function onRestore() {
  const seq = state.seq;
  const id = state.nodeId;
  disarm(refs.restore);
  refs.restore.textContent = '恢复到此版本';
  const res = await api.historyRestore(id, seq).catch(() => null);
  if (!res) return;
  if (G.store && G.store.clearContent) G.store.clearContent(id);
  close();
  const node = G.store && G.store.nodeOf ? G.store.nodeOf(id) : null;
  if (node && G.shell && G.shell.view && G.shell.view.select) await G.shell.view.select(node);
  toast(`已恢复到 #${seq}，恢复前的正文已存为 #${res.backup_seq}`);
}

async function onDelete() {
  const seq = state.seq;
  disarm(refs.remove);
  refs.remove.textContent = '删除此版本';
  const res = await api.historyDelete(state.nodeId, seq).catch(() => null);
  if (!res) return;
  toast(`已删除 #${seq}`);
  await reload();
}

async function onClear() {
  disarm(refs.clear);
  refs.clear.textContent = '清空全部';
  const res = await api.historyClear().catch(() => null);
  if (!res) return;
  toast(`已清空 ${res.removed_nodes} 个节点的历史`);
  await reload();
}

function bytes(value) {
  const n = Number(value) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

G.historyPanel = { open, close, isOpen, reload };
})(window.Garden);
