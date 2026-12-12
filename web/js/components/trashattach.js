window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 回收站里的附件：文件躺在**系统**回收站，这里只是它的一个视图。
//
// 刻意不落库：条目表就是系统回收站本身，用户在资源管理器里还原或清空，
// 下次打开这里就跟着变——不需要清理逻辑，也不会出现「软件里还有、实际已不在」。
//
// 条目身份用 key（系统回收站里 $I 的文件名），不用列表下标：两次点击之间
// 回收站可能被资源管理器改动过，下标会指到另一个文件上。
//
// 恢复不是危险操作，点了就还原；彻底删除不可撤销，沿用「按钮原地变红 + 再点一次」。

const { el, toast, busyScope } = G.ui;
const { api } = G.api;

const ARM_MS = 3000;
const timers = new WeakMap();
let root = null;
let busy = false;

function section(data) {
  root = el('div', 'trash-attsec');
  const items = (data && data.items) || [];
  if (!items.length || (data && data.supported === false)) return root;
  root.appendChild(el('div', 'trash-atthd', `附件（${items.length}）· 来自系统回收站`));
  for (const item of items) root.appendChild(buildRow(item));
  root.addEventListener('click', onClick);
  return root;
}

function buildRow(item) {
  const row = el('div', 'trash-row trash-att');
  row.dataset.key = item.key;

  const ico = el('div', 'trash-ico');
  ico.innerHTML = '<svg width="14" height="14" viewBox="0 0 14 14" fill="none"'
    + ' stroke="currentColor" stroke-width="1" stroke-linejoin="round">'
    + '<path d="M3 1.5h5l3 3v8H3z"/><path d="M8 1.5v3h3"/></svg>';
  row.appendChild(ico);

  const main = el('div', 'trash-main');
  const line = el('div', 'trash-line');
  line.appendChild(el('span', 'trash-name', item.name));
  line.appendChild(el('span', 'trash-time', shortTime(item.deleted_at)));
  main.appendChild(line);
  main.appendChild(el('div', 'trash-snippet', metaText(item)));
  row.appendChild(main);
  row.appendChild(actionsNode());
  return row;
}

function metaText(item) {
  const parts = [sizeText(item.size), '原位置：' + (item.path || '未知')];
  if (item.node_name) parts.push('归到「' + item.node_name + '」');
  else if (item.reason) parts.push(item.reason);
  return parts.join(' · ');
}

function actionsNode() {
  const box = el('div', 'trash-acts');
  const restore = el('button', 'trash-btn ok', '恢复');
  restore.type = 'button';
  restore.dataset.op = 'restore';
  const purge = el('button', 'trash-btn danger', '删除');
  purge.type = 'button';
  purge.dataset.op = 'purge';
  box.appendChild(restore);
  box.appendChild(purge);
  return box;
}

/* ---------------- 操作 ---------------- */
async function onClick(event) {
  const btn = event.target.closest('button[data-op]');
  if (!btn) return;
  // 附件按钮和节点行按钮是同一个类名：不拦住冒泡的话，#trashList 上的
  // 节点操作会接管这一下——附件行没有 data-index，算出来是 NaN 再发出去。
  event.stopPropagation();
  if (busy) return;
  const row = btn.closest('.trash-att');
  if (!row) return;
  const key = row.dataset.key;
  const name = (row.querySelector('.trash-name') || {}).textContent || '';
  if (btn.dataset.op === 'restore') return restore(key, name, row, btn);
  if (btn.dataset.op === 'purge') {
    return armThen(btn, '确认删除？', () => purge(key, name, row, btn));
  }
}

async function restore(key, name, row, btn) {
  if (busy) return;
  busy = true;
  // 真的动系统回收站，卡巴斯基下能走十几秒：先把这行锁住、按钮换成进度文案，
  // 否则点完什么都没变，看起来就是卡死（成功会整块重画，撤销函数只对失败有意义）
  const done = busyScope(row, btn, '恢复中…');
  try {
    // 后端会顺带补一条附件记录：文件回来但节点里看不到，等于没恢复
    await api.trashAttachmentRestore(key);
    toast(`已恢复「${name}」`);
    await refreshPeers();
  } catch (err) {
    toast((err && err.message) || '恢复失败');
  } finally {
    done();
    busy = false;
  }
}

async function purge(key, name, row, btn) {
  if (busy) return;
  busy = true;
  const done = busyScope(row, btn, '删除中…');
  try {
    await api.trashAttachmentPurge(key);
    toast(`已彻底删除「${name}」`);
    await refreshPeers();
  } catch (err) {
    toast((err && err.message) || '删除失败');
  } finally {
    done();
    busy = false;
  }
}

/* 面板整体重画（节点 + 附件一起）：附件数变了，计数也得跟着变 */
async function refreshPeers() {
  if (G.trashpanel && G.trashpanel.reload) await G.trashpanel.reload();
  if (G.appdata) G.appdata.refreshAttachmentCounts();
  if (G.attachview) G.attachview.reload();
  if (G.editView && G.editView.renderPreview) G.editView.renderPreview();
}

function armThen(btn, label, run) {
  if (btn.dataset.armed === '1') {
    disarm(btn);
    run();
    return;
  }
  btn.dataset.armed = '1';
  btn.dataset.old = btn.textContent;
  btn.textContent = label;
  btn.classList.add('armed');
  const row = btn.closest('.trash-row');
  if (row) row.classList.add('armed');
  timers.set(btn, setTimeout(() => disarm(btn), ARM_MS));
}

function disarm(btn) {
  const timer = timers.get(btn);
  if (timer) clearTimeout(timer);
  timers.delete(btn);
  if (btn.dataset.armed !== '1') return;
  btn.dataset.armed = '';
  btn.textContent = btn.dataset.old || '删除';
  btn.classList.remove('armed');
  const row = btn.closest('.trash-row');
  if (row) row.classList.remove('armed');
}

/* ---------------- 小工具 ---------------- */
function sizeText(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function shortTime(stamp) {
  const text = String(stamp || '');
  return text.length >= 16 ? text.slice(5, 16) : text;
}

G.trashattach = { section };
})(window.Garden);
