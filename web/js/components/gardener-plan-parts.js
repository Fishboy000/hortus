/* 园丁抽屉：计划卡的展示部件——元信息、条目标题/路径/理由行、正文 diff、
   被拒条目块、待确认卡骨架 HTML，以及被摘要截断条目的「查看全文」就地展开。
   只读 plan / op 数据、不持有计划状态；勾选与执行/撤销编排留在 gardener-plan.js。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, esc } = G.ui;
const K = G.gardenerKit;

function planMeta(plan) {
  const when = K.clockText(plan.created_at);
  const n = (plan.ops || []).length;
  return `${when ? when + ' · ' : ''}范围：${plan.scope_text || '—'} · ${n} 项变更`
    + ' · 每项都记录了反向操作 · 本地已校验';
}

function badgeText(plan) {
  if (plan.status === 'pending') return '待确认';
  if (plan.status === 'executed') return '已执行';
  if (plan.status === 'undone') return '已撤销';
  if (plan.status === 'partially_undone') return '部分撤销';
  return plan.status;
}

/* 正文类动作的 diff：只放进 .gd-op-main，不动 .gd-op 的栅格；单行 80 字截断，
   换行压成 ⏎，全文放 title，显示最多两行。 */
const DIFF_MAX = 80;

function flatText(value) {
  return String(value === undefined || value === null ? '' : value).replace(/\r?\n/g, '⏎');
}

function clipText(value) {
  const line = flatText(value);
  return line.length > DIFF_MAX ? line.slice(0, DIFF_MAX) + '…' : line;
}

function diffParts(op) {
  if (op.kind === 'patch_content') {
    const neu = String(op.new_text === undefined || op.new_text === null ? '' : op.new_text);
    const prefix = op.occurrence === 'all' ? '全部 · ' : '';
    const shown = `${prefix}${clipText(op.old_text || '')} → ${neu ? clipText(neu) : '（删除该片段）'}`;
    const full = `${prefix}${flatText(op.old_text || '')} → ${neu ? flatText(neu) : '（删除该片段）'}`;
    return { shown, full };
  }
  if (op.kind === 'fix_link') {
    const shown = `[[${clipText(op.from_target || '')}→${clipText(op.to_target || '')}]]`;
    const full = `[[${flatText(op.from_target || '')}→${flatText(op.to_target || '')}]]`;
    return { shown, full };
  }
  if (op.kind === 'add_link') {
    const target = `[[${clipText(op.target || '')}]]`;
    const anchor = String(op.anchor_text || '').trim();
    const shown = anchor ? `在「${clipText(anchor)}」后插入 ${target}` : `在正文末尾插入 ${target}`;
    const full = anchor
      ? `在「${flatText(anchor)}」后插入 [[${flatText(op.target || '')}]]`
      : `在正文末尾插入 [[${flatText(op.target || '')}]]`;
    return { shown, full };
  }
  if (op.kind === 'remove_link') {
    const count = Number(op.remove_count || 1);
    const shown = `[[${clipText(op.target || '')}]] → （移除）· 共 ${count} 处`;
    const full = `[[${flatText(op.target || '')}]] → （移除）· 共 ${count} 处`;
    return { shown, full };
  }
  return null;
}

function diffNode(op) {
  const parts = diffParts(op);
  if (!parts) return null;
  const node = el('div', 'gd-op-diff');
  node.textContent = parts.shown;
  node.title = parts.full;
  return node;
}

/* 失败 / 跳过的条目把理由换成结果说明：跳过不是失败，是目标已不在原状态。 */
function rowReason(op, o) {
  if (o.skipped) return '跳过：执行后目标已不在原状态（已被删除 / 标签已不在 / 引用已摘），没有反向动作';
  if (o.failed && op.error) return `失败：${op.error}`;
  return `理由：${op.reason || '未说明'}`;
}

function opRow(op, opts) {
  const o = opts || {};
  const row = el('div', 'gd-op');
  row.dataset.op = op.id || '';
  if (o.canceled) row.classList.add('canceled');
  if (o.done) row.classList.add('done');
  if (o.failed) row.classList.add('failed');
  if (o.skipped) row.classList.add('skipped');
  const icon = K.OP_ICON[op.kind] || '•';
  // 计划条目在服务端已带 icon（label 形如「🚚 名字」），只在缺 label 时补
  const title = op.label || `${icon} ${op.node_name || op.kind || ''}`;
  const mark = o.failed ? '✗' : o.skipped ? '↷' : o.canceled ? '↩' : '✓';
  row.innerHTML = ''
    + (o.readonly ? `<span class="gd-ro">${mark}</span>` : '<input type="checkbox">')
    + '<div class="gd-op-main">'
    +   `<div class="gd-op-title">${esc(title)}`
    +     `<span class="risk">${o.done ? '已执行' : o.failed ? '失败' : o.skipped ? '跳过' : o.canceled ? '已撤销' : '可撤销'}</span></div>`
    +   `<div class="gd-op-route"><span>${esc(op.from_text || '—')}</span>`
    +     '<span class="arrow">→</span>'
    +     `<span class="to">${esc(op.to_text || '—')}</span></div>`
    +   `<div class="gd-op-reason">${esc(rowReason(op, o))}</div>`
    + '</div>'
    + (o.readonly ? '' : `<button class="gd-op-cancel" title="这一条不执行">${G.icons.html('close', 12)}</button>`);
  const diff = diffNode(op);
  if (diff) row.querySelector('.gd-op-main').insertBefore(diff, row.querySelector('.gd-op-reason'));
  if (op.truncated === true) attachFull(row, op, o.planId);
  return row;
}

/* ---------------- 查看全文（被摘要截断的条目） ----------------
   ai_status 的计划里，长文本字段被截到 160 字并标 truncated；这里按需拉取
   ai_plan_detail 的完整视图，在该条下面就地把完整前后文展开。只有 truncated
   的条目才挂入口，未截断的条目 DOM 与行为完全不变。 */
const FULL_FIELDS = [
  ['old_text', '原文片段'],
  ['new_text', '新片段'],
  ['text', '正文'],
  ['anchor_text', '插入位置（锚点原文）'],
  ['from_target', '原引用'],
  ['to_target', '新引用'],
  ['target', '引用目标'],
];
const detailCache = new Map();     // plan_id -> Promise<完整计划>

/* 同一计划只请求一次；失败不缓存，避免一次网络抖动把入口钉死。 */
function loadDetail(planId) {
  if (detailCache.has(planId)) return detailCache.get(planId);
  const job = call('ai_plan_detail', { plan_id: planId }).then((plan) => {
    if (!plan || !Array.isArray(plan.ops)) throw new Error('计划详情为空');
    return plan;
  }).catch((err) => {
    detailCache.delete(planId);
    throw err;
  });
  detailCache.set(planId, job);
  return job;
}

async function findFullOp(planId, opId) {
  const plan = await loadDetail(planId);
  const full = (plan.ops || []).find((one) => one.id === opId);
  if (!full) throw new Error('计划里找不到这一条（可能已被清理）');
  return full;
}

function resetBody(body, message) {
  while (body.firstChild) body.removeChild(body.firstChild);
  if (message) body.appendChild(el('div', 'gd-full-err', message));
}

function fullBody(op) {
  const box = el('div', 'gd-op-fullbody');
  for (const [field, label] of FULL_FIELDS) {
    const value = op[field];
    if (value === undefined || value === null || value === '') continue;
    const one = el('div', 'gd-full-field');
    one.appendChild(el('div', 'gd-full-label', label));
    one.appendChild(el('div', 'gd-full-text', String(value)));
    box.appendChild(one);
  }
  if (!box.firstChild) box.appendChild(el('div', 'gd-full-err', '这一条没有可展示的完整文本'));
  return box;
}

function setOpen(state, btn, body, open) {
  state.open = open;
  body.hidden = !open;
  btn.textContent = open ? '收起全文' : '查看全文';
}

async function onFullClick(state, btn, body, op, planId) {
  if (state.busy) return;
  if (state.loaded) return setOpen(state, btn, body, !state.open);
  state.busy = true;
  btn.disabled = true;
  btn.textContent = '读取中…';
  body.hidden = false;
  resetBody(body, '正在读取完整内容…');
  try {
    const full = await findFullOp(planId, op.id);
    resetBody(body);
    body.appendChild(fullBody(full));
    state.loaded = true;
    setOpen(state, btn, body, true);
  } catch (err) {
    resetBody(body, `读取失败：${err.message || '未知错误'}`);
    btn.textContent = '重试全文';
  } finally {
    state.busy = false;
    btn.disabled = false;
  }
}

function attachFull(row, op, planId) {
  const main = row.querySelector('.gd-op-main');
  if (!main) return;
  const btn = el('button', 'gd-op-full', '查看全文');
  btn.type = 'button';
  const body = el('div', 'gd-op-fullbody');
  body.hidden = true;
  main.appendChild(btn);
  main.appendChild(body);
  const state = { busy: false, loaded: false, open: false };
  btn.addEventListener('click', () => onFullClick(state, btn, body, op, planId));
}

/* 被上限 / 体积预算拒掉的条目不静默吞掉：另起一块「另有 N 项未纳入」，
   默认收起、点开看前 8 条的编号 / 类型 / 原因；上限是硬约束，不提供强行加入入口。 */
const REJECT_SHOW = 8;

function rejectsBlock(plan) {
  const rejects = plan.rejects || [];
  if (!rejects.length) return null;
  const box = el('details', 'gd-rejects');
  box.innerHTML = `<summary>另有 ${rejects.length} 项未纳入（点开看原因）</summary>`;
  const list = el('div', 'gd-rejects-list');
  for (const item of rejects.slice(0, REJECT_SHOW)) {
    const index = item.index === undefined || item.index === null ? '?' : item.index;
    const hasSub = item.sub !== undefined && item.sub !== null;
    const locator = hasSub ? `${index}.${item.sub}` : index;
    const row = el('div', 'gd-reject');
    row.innerHTML = `<span class="idx">#${esc(locator)}</span>`
      + `<span class="kind">${esc(item.kind || '未知类型')}</span>`
      + `<span class="why">${esc(item.reason || '未说明')}</span>`;
    list.appendChild(row);
  }
  if (rejects.length > REJECT_SHOW) {
    list.appendChild(el('div', 'more', `… 还有 ${rejects.length - REJECT_SHOW} 项未显示`));
  }
  box.appendChild(list);
  return box;
}

function planCardHtml(plan) {
  return ''
    + '<div class="gd-plan-head">'
    +   `<div class="gd-plan-title">${G.icons.html('clipboard', 14)} ${esc(plan.title || '变更计划')} <span class="badge">待确认</span></div>`
    +   `<div class="gd-plan-meta">${esc(planMeta(plan))}</div>`
    + '</div>'
    + '<div class="gd-plan-tools">'
    +   '<label><input type="checkbox" class="gd-all" checked>全选</label>'
    +   '<span class="sp"></span>'
    +   '<span style="font-size:10.5px;color:var(--faint)">取消勾选 = 不动它</span>'
    + '</div>'
    + '<div class="gd-plan-foot">'
    +   '<span class="gd-count"></span>'
    +   '<button class="gd-btn ghost gd-discard" title="不执行这份计划，直接从列表里移除">丢弃</button>'
    +   '<button class="gd-btn ghost gd-cancelall">全部取消</button>'
    +   '<button class="gd-btn primary gd-exec">执行</button>'
    + '</div>';
}

G.planParts = { planMeta, badgeText, opRow, rejectsBlock, planCardHtml };
})(window.Garden);
