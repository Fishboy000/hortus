window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 对账面板：磁盘是真相、记录是投影，这里把两边的差异摆出来让人勾选后应用。
// 应用只改记录映射（relocated/ambiguous 改路径、new 补记录），绝不搬文件。
// 入口在附件左栏头部的「对账」按钮，见 views/attachments.js。

const { api } = G.api;
const { el, toast } = G.ui;
const { attachscan, attachrows } = G;

const GROUPS = [
  { key: 'relocated', label: '路径已变', hint: '' },
  { key: 'ambiguous', label: '同名多个', hint: '挑一个候选认领；对不上号就「删除记录」放弃这条，磁盘上的文件会留成新文件' },
  { key: 'new', label: '新文件', hint: '' },
  { key: 'missing', label: '文件丢失', hint: '文件已不在磁盘上：点条目去目录看看，确认不要了就「删除记录」（只删记录，不动文件）' },
];

let mask = null;
let dim = null;
let body = null;
let sumEl = null;
let applyBtn = null;
let scanning = false;
let rows = [];
let onApplied = null;
let busy = false;
let report = null;

function isOpen() {
  return !!mask;
}

function open(opts) {
  if (mask) close();
  onApplied = (opts && opts.onApplied) || null;
  rows = [];
  report = null;
  build();
  refresh();
}

function close() {
  document.removeEventListener('keydown', onKey);
  if (dim) dim.remove();
  if (mask) mask.remove();
  attachscan.release();
  dim = null;
  mask = null;
  body = null;
  sumEl = null;
  applyBtn = null;
  scanning = false;
  rows = [];
  report = null;
  busy = false;
}

function onKey(event) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  close();
}

/* ---------------- DOM ---------------- */
function build() {
  /* 压暗层独立于面板容器，z 在桌宠之下（见 attachaudit.css .aa-dim）；点它 = 点面板外关闭 */
  dim = el('div', 'aa-dim');
  dim.addEventListener('click', close);
  document.body.appendChild(dim);
  mask = el('div', 'aa-mask');
  const box = el('div', 'aa');
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  box.setAttribute('aria-label', '附件对账');

  const head = el('div', 'aa-head');
  head.appendChild(el('span', 'aa-title', '附件对账'));
  sumEl = el('span', 'aa-sum');
  head.appendChild(sumEl);
  const x = el('button', 'aa-x');
  G.icons.fill(x, 'close', 16);
  x.title = '关闭（Esc）';
  x.addEventListener('click', close);
  head.appendChild(x);

  body = el('div', 'aa-body');

  const foot = el('div', 'aa-foot');
  foot.appendChild(el('span', 'aa-hint', '只改记录不动文件'));
  const lib = el('button', 'btn', '打开附件页');
  lib.addEventListener('click', openLibrary);
  const rescanBtn = el('button', 'btn fill-up-btn');
  const scanText = el('span');
  rescanBtn.append(el('span', 'aa-spin'), scanText);
  rescanBtn.addEventListener('click', rescan);
  applyBtn = el('button', 'btn primary', '应用');
  applyBtn.addEventListener('click', apply);
  foot.append(lib, rescanBtn, applyBtn);

  box.append(head, body, foot);
  mask.appendChild(box);
  document.body.appendChild(mask);
  document.addEventListener('keydown', onKey);
  attachscan.bind({ btn: rescanBtn, label: scanText, sum: sumEl });
}

/* 拉一次对账结果并重画。返回是否拿到数据——重扫靠它决定显示「✓ 已完成」还是「扫描失败」。 */
async function refresh() {
  if (!mask) return false;
  busy = true;
  if (!rows.length) attachscan.showLoading(body);   // 首次是空框，得说一句「正在扫」；重扫保留旧列表不闪
  syncApply();
  const data = await api.attachmentsAudit().catch(() => null);
  busy = false;
  if (!mask) return false;
  if (!data) {
    body.textContent = '对账失败，请看控制台';
    syncApply();
    return false;
  }
  report = data;
  rows = collect(data);
  paint();
  return true;
}

/* 重扫：三态（扫描中 / 已完成 / 失败）交给 attachaudit-scan.js，这里只管扫描本身与后置提示 */
async function rescan() {
  if (!mask || busy || scanning) return;
  scanning = true;
  syncApply();
  const ok = await attachscan.hold(refresh);
  scanning = false;
  if (!mask) return;
  if (!ok) toast('对账失败，请看控制台');
  syncApply();
}

/* ---------------- 数据 → 行 ---------------- */
function collect(data) {
  const out = [];
  for (const item of data.items || []) {
    if (!item.id) continue;
    out.push(recordRow(item));
  }
  for (const file of data.new_files || []) {
    out.push(newRow(file));
  }
  return out;
}

function recordRow(item) {
  const row = {
    key: 'r:' + item.id,
    id: item.id,
    state: item.state,
    name: item.name,
    from: item.recorded || '',
    to: item.actual || '',
    candidates: item.candidates || [],
    candidateDirs: item.candidate_dirs || {},
    dir: item.dir_node === undefined ? null : item.dir_node,
    proposal: { id: item.id, state: item.state, actual: item.actual },
    checked: item.state === 'relocated',
  };
  return row;
}

function newRow(file) {
  return {
    key: 'n:' + (file.rel || file.name),
    state: 'new',
    name: file.name,
    from: '',
    to: file.rel || '',
    candidates: file.candidates || [],
    candidateDirs: {},
    dir: file.suggested_node === undefined ? null : file.suggested_node,
    proposal: {
      state: 'new', rel: file.rel, actual: file.rel,
      node_id: file.suggested_node === undefined ? null : file.suggested_node,
    },
    checked: true,
  };
}

/* ---------------- 渲染 ---------------- */
function paint() {
  body.textContent = '';
  sumEl.textContent = summaryText(report);
  if (report.fatal || report.root_exists === false) {
    body.appendChild(fatalBox(report));
    syncApply();
    return;
  }
  for (const def of GROUPS) body.appendChild(groupNode(def));
  syncApply();
}

function summaryText(data) {
  const s = data.states || {};
  return `记录 ${data.total || 0} · 磁盘 ${data.disk_files || 0}`
    + ` · 正常 ${s.ok || 0} · 已变 ${s.relocated || 0}`
    + ` · 同名 ${s.ambiguous || 0} · 丢失 ${s.missing || 0} · 新增 ${s.new || 0}`;
}

function fatalBox(data) {
  const box = el('div', 'aa-fatal');
  box.appendChild(el('b', '', '附件根目录不可用'));
  box.appendChild(el('div', '', data.fatal || data.root || ''));
  return box;
}

function groupNode(def) {
  const list = rows.filter((row) => row.state === def.key);
  const box = el('div', 'aa-group');
  const head = el('div', 'aa-ghead');
  head.appendChild(el('span', '', def.label));
  head.appendChild(el('span', 'aa-gcount', String(list.length)));
  box.appendChild(head);
  if (!list.length) {
    box.appendChild(el('div', 'aa-none', '无'));
    return box;
  }
  box.appendChild(el('div', 'aa-ghint', def.hint));
  for (const row of list) box.appendChild(rowNode(row));
  return box;
}

function rowNode(row) {
  const box = el('div', 'aa-row');
  const jump = () => jumpToDir(row);
  if (row.state === 'missing') {
    box.classList.add('aa-dead');
    box.appendChild(attachrows.labelBlock(row, jump));
    box.appendChild(attachrows.dropButton(row, afterDrop));
    return box;
  }
  const chk = el('input');
  chk.type = 'checkbox';
  chk.checked = row.checked;
  chk.addEventListener('change', () => {
    row.checked = chk.checked;
    syncApply();
  });
  box.appendChild(chk);
  box.appendChild(attachrows.labelBlock(row, jump));
  if (row.state === 'ambiguous') box.appendChild(attachrows.dropButton(row, afterDrop));
  return box;
}

/* 删掉一条记录之后：附件页那份列表也少了这条，通知调用方重拉，再重扫这一屏 */
function afterDrop(res) {
  if (onApplied) onApplied(res);
  refresh();
}

/* ---------------- 点条目 → 去看那个目录 ---------------- */
/* 对账里最常接下来要做的事是「去文件夹里看一眼」：文件丢失了看它还该在的目录，
   同名多个看候选里选中的那个在哪。所以两处都落到节点上，再由 jumpToNode 摆树 + 开正文。
   归属节点已不在（孤儿记录）就没有可靠的落点，明说一句，不硬跳到别处。 */
function targetNode(row) {
  if (row.state === 'new') {
    const picked = row.proposal.node_id;
    return picked === null || picked === undefined ? row.dir : picked;   // 「认领给谁」变了，落点跟着变
  }
  if (row.state === 'ambiguous' && row.proposal.actual) {
    const hit = row.candidateDirs[row.proposal.actual];
    if (hit !== undefined) return hit;
  }
  return row.dir;
}

function jumpToDir(row) {
  const id = targetNode(row);
  if (id === null || id === undefined) return toast('这条记录没有可定位的目录（归属节点已不在）');
  close();
  G.appnav.jumpToNode(id);
}

/* 「打开附件页」：对账扫的是整库，落地也落到「全部附件」第一屏。
   只转调 openAttachmentLibrary 的话，人本来就在附件页（对账入口在那儿），
   点了等于原地重画，看起来就像按钮坏了。 */
function openLibrary() {
  const nav = (G.appnav && G.appnav.openAttachmentLibrary)
    || (G.app && G.app.openAttachmentLibrary);
  if (!nav) return toast('附件页还没就绪，可从左侧轨道的 📎 进入');
  close();
  nav();
  if (G.attachscope && G.attachpanel) {
    G.attachscope.pinAll(true);        // enter() 刚把范围归零，这里改回全库
    G.attachpanel.render();
  }
}

function syncApply() {
  if (!applyBtn) return;
  const n = rows.filter((row) => row.checked).length;
  applyBtn.disabled = busy || scanning || n === 0;
  applyBtn.textContent = n ? `应用（${n}）` : '应用';
}

/* ---------------- 应用 ---------------- */
async function apply() {
  const picked = rows.filter((row) => row.checked).map((row) => row.proposal);
  if (!picked.length) return toast('先勾选要应用的提案');
  busy = true;
  syncApply();
  const res = await api.attachmentsApply(picked).catch(() => null);
  busy = false;
  if (!res) { syncApply(); return; }
  const done = (res.updated || 0) + (res.created || 0);
  const clash = res.conflicts ? ` · 跳过 ${res.conflicts} 个（那个文件已属于别的附件）` : '';
  toast(done ? `已应用：更新 ${res.updated || 0} · 新建 ${res.created || 0}${clash}`
    : '这些提案已经失效（磁盘上找不到对应文件），已跳过');
  if (onApplied) onApplied(res);
  await refresh();
}

G.attachaudit = { open, close, isOpen };
})(window.Garden);
