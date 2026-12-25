/* 园丁抽屉：白板提案卡（待确认预览）——对应后端 board_proposal。
   发提案时白板画布上先出现幽灵卡片/虚线连线与待删除占位（wb-ai.js），这里只负责说明与两个按钮：
   「应用到白板」＝确认落板（新增 / 修改 / 删除一起写进当前白板、压一格撤销）；
   「取消」＝拆掉幽灵层，不改白板。切板 / 关板 / 新提案替换时卡片同步标状态。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el } = G.ui;
const K = G.gardenerKit;
const SHOW_ROWS = 8;
const LABEL_MAX = 26;

function clip(s, n) {
  const text = String(s || '').replace(/\s+/g, ' ').trim();
  return text.length <= n ? text : text.slice(0, n - 1) + '…';
}

function cardKind(c) {
  if (c.type === 'text') return '文本';
  if (c.type === 'note') return '笔记';
  return '附件';
}

function cardLabel(c) {
  if (c.type === 'text') return clip(c.text, LABEL_MAX) || '文本卡';
  return clip(c.name || (c.ref || '').split('/').pop() || '引用卡', LABEL_MAX);
}

function changeHint(u) {
  const bits = [];
  if (u.center) bits.push('移动');
  if (u.w !== undefined || u.h !== undefined) bits.push('调尺寸');
  if (u.text !== undefined) bits.push('改文字');
  if (u.color !== undefined) bits.push('改色');
  return bits.join('、');
}

function edgeHint(e) {
  const bits = [];
  if (e.from !== undefined || e.to !== undefined) bits.push('换端点');
  if (e.dir !== undefined) bits.push('改方向');
  if (e.label !== undefined) bits.push('改文字');
  if (e.color !== undefined) bits.push('改色');
  return bits.join('、');
}

function rowsOf(p) {
  const rows = [];
  for (const c of p.cards || []) rows.push({ kind: cardKind(c), label: cardLabel(c) });
  for (const u of p.updates || []) {
    rows.push({ kind: '修改', label: clip(u.label || u.id, LABEL_MAX) + ' · ' + changeHint(u) });
  }
  for (const d of p.deletes || []) rows.push({ kind: '删除', label: clip(d.label || d.id, LABEL_MAX) });
  for (const e of p.edge_updates || []) {
    rows.push({ kind: '改线', label: clip(e.name || e.id, LABEL_MAX) + ' · ' + edgeHint(e) });
  }
  for (const d of p.edge_deletes || []) rows.push({ kind: '删线', label: clip(d.name || d.id, LABEL_MAX) });
  return rows;
}

function summaryOf(p) {
  const bits = [];
  const add = (n, text) => { if (n > 0) bits.push(text + ' ' + n); };
  add((p.cards || []).length, '新增卡');
  add((p.updates || []).length, '修改卡');
  add((p.deletes || []).length, '删除卡');
  add((p.edges || []).length, '新增线');
  add((p.edge_updates || []).length, '修改线');
  add((p.edge_deletes || []).length, '删除线');
  return bits.join(' · ') || '没有变动';
}

function listBlock(proposal) {
  const box = el('div', 'gd-board-list');
  const rows = rowsOf(proposal);
  const show = rows.slice(0, SHOW_ROWS);
  for (const rowData of show) {
    const row = el('div', 'gd-board-row');
    row.appendChild(el('span', 'kind', rowData.kind));
    row.appendChild(el('span', 'label', rowData.label));
    box.appendChild(row);
  }
  if (rows.length > show.length) {
    box.appendChild(el('div', 'gd-board-more', `另有 ${rows.length - show.length} 项变更（应用时一并生效）`));
  }
  const cards = proposal.cards || [], edges = proposal.edges || [];
  if (edges.length) {
    const labels = new Map(cards.map((c) => [c.key, cardLabel(c)]));
    const lines = edges.map((e) => {
      const from = labels.get(e.from) || '已有卡';
      const to = labels.get(e.to) || '已有卡';
      const arrow = e.dir === 'both' ? ' ↔ ' : e.dir === 'none' ? ' – ' : ' → ';
      return from + arrow + to + (e.label ? '（' + clip(e.label, 14) + '）' : '');
    });
    box.appendChild(el('div', 'gd-board-edge', `新增连线 ${edges.length} 条：` + lines.slice(0, 3).join('；')
      + (lines.length > 3 ? ` 等 ${lines.length} 条` : '')));
  }
  return box;
}

function buildUi(proposal) {
  const summary = summaryOf(proposal);
  const wrap = el('div', 'gd-plan gd-board');
  wrap.dataset.bpId = proposal.id || '';
  const head = el('div', 'gd-plan-head');
  const title = el('div', 'gd-plan-title', '白板提案');
  const badge = el('span', 'badge', '待确认');
  title.appendChild(badge);
  head.appendChild(title);
  const meta = el('div', 'gd-plan-meta');
  meta.textContent = `${clip(proposal.title || '白板变更', 30)} · ${summary}`
    + ' · 画布上是预览，可拖动 / 修改幽灵卡再应用';
  head.appendChild(meta);
  wrap.appendChild(head);
  wrap.appendChild(listBlock(proposal));
  const foot = el('div', 'gd-plan-foot');
  const count = el('span', 'gd-count', summary);
  const cancel = el('button', 'gd-btn ghost', '取消');
  cancel.type = 'button';
  const apply = el('button', 'gd-btn primary', '应用到白板');
  apply.type = 'button';
  const undo = el('button', 'gd-btn gd-undo');
  undo.type = 'button';
  undo.hidden = true;
  const hint = el('div', 'gd-board-hint');
  hint.hidden = true;
  foot.appendChild(count);
  foot.appendChild(undo);
  foot.appendChild(cancel);
  foot.appendChild(apply);
  wrap.appendChild(foot);
  wrap.appendChild(hint);
  return { wrap, badge, meta, cancel, apply, undo, hint, summary, done: false };
}

const UNDO_LABEL = '撤销本次提案';

function paintUndo(ui) {
  const icon = G.icons && G.icons.html ? G.icons.html('undo', 12) + ' ' : '';
  ui.undo.innerHTML = icon + UNDO_LABEL;
}

/* 「撤销本次提案」两步确认（与计划结果卡的撤销同一手感）：3 秒内再点一次才真正回退。 */
function wireUndo(ui, proposal) {
  let armed = false, timer = 0;
  ui.undo.addEventListener('click', () => {
    if (ui.undo.disabled) return;
    if (!armed) {
      armed = true;
      ui.undo.textContent = '再点一次确认撤销';
      ui.hint.textContent = '3 秒内再次点击才生效';
      timer = setTimeout(() => {
        armed = false;
        paintUndo(ui);
        ui.hint.textContent = '按批次撤回本次提案的全部改动';
      }, 3000);
      return;
    }
    clearTimeout(timer);
    armed = false;
    const ai = G.whiteboard && G.whiteboard.ai;
    const res = ai && ai.undoApplied
      ? ai.undoApplied(proposal.attId || '', ai.tagOf(proposal))
      : { error: '白板撤销模块不可用' };
    if (res && res.error) {
      paintUndo(ui);
      ui.hint.textContent = res.error;
      return;
    }
    ui.undo.disabled = true;
    ui.undo.textContent = '已撤销';
    ui.hint.hidden = true;
    ui.badge.textContent = '已撤销';
    ui.meta.textContent = `已撤销本次白板提案：${ui.summary} 已全部回退`;
    ui.wrap.classList.remove('gd-board-ok');
    ui.wrap.classList.add('gd-board-muted');
  });
}

const CLOSED_STATE = {
  canceled: ['已取消', '已取消这份白板提案，白板没有改动', 'muted'],
  superseded: ['已替代', '已被新的白板提案替代，以最新那份预览为准', 'muted'],
  unmounted: ['已收起', '白板已关闭或切换，预览已收起（未写入白板）', 'muted'],
  stale: ['已失效', '这块白板已经切换或内容变了，这份提案失效，请让助手重新生成', 'warn'],
  closed: ['已关闭', '预览已关闭', 'muted'],
};

function applyClosed(ui, reason) {
  const row = reason === 'applied'
    ? ['已应用', `已写入当前白板：${ui.summary}（Ctrl+Z 可整批撤销）`, 'ok']
    : (CLOSED_STATE[reason] || CLOSED_STATE.closed);
  ui.done = true;
  ui.badge.textContent = row[0];
  ui.meta.textContent = row[1];
  ui.cancel.disabled = true;
  ui.apply.disabled = true;
  ui.wrap.classList.add('gd-board-' + row[2]);
  if (reason === 'applied') {
    ui.cancel.hidden = true;                 // 换成提案卡自己的「撤销本次提案」
    ui.apply.hidden = true;
    ui.undo.hidden = false;
    ui.hint.hidden = false;
    ui.hint.textContent = '按批次撤回本次提案的全部改动';
  }
}

function inspectProblem(ui, text) {
  ui.done = true;
  ui.meta.textContent = text;
  ui.cancel.disabled = true;
  ui.apply.disabled = true;
  ui.wrap.classList.add('gd-board-warn');
}

function wireButtons(ui, ai, proposal, onClosed) {
  ui.cancel.addEventListener('click', () => {
    if (ui.done) return;
    if (ai && ai.active() && ai.previewId() === (proposal.id || '')) { ai.cancel(); return; }
    onClosed('canceled');
  });
  ui.apply.addEventListener('click', () => {
    if (ui.done || !ai) return;
    const res = ai.confirm();
    if (res && res.error) { inspectProblem(ui, res.error); return; }
    if (res && res.ok && !ui.done) onClosed('applied');
  });
}

function mount(bubble, proposal) {
  const ui = buildUi(proposal);
  const block = el('div', 'gd-block');
  block.appendChild(ui.wrap);
  bubble.appendChild(block);
  if (K.scrollLog) K.scrollLog();
  paintUndo(ui);
  wireUndo(ui, proposal);
  const onClosed = (reason) => {
    if (!ui.done) applyClosed(ui, reason);
  };
  const ai = G.whiteboard && G.whiteboard.ai;
  const opened = ai ? ai.openPreview(proposal, { onClosed }) : { error: '白板预览模块还没加载' };
  if (opened && opened.error) {
    inspectProblem(ui, opened.error + '（打开一块白板后再让助手重试）');
    return;
  }
  wireButtons(ui, ai, proposal, onClosed);
}

K.boardProposal = { mount, summaryOf };
})(window.Garden);