﻿﻿﻿/* 园丁抽屉：计划卡（待确认）——逐条勾选、取消/恢复、批量执行、丢弃。
   界面永远先展示计划，勾选后才调 ai_plan_exec；执行结果的重画与只读卡在
   gardener-plan-result.js。「丢弃」是「这份根本不要了」：不执行任何条目，
   直接调 ai_plan_drop 把它从计划列表移除，两步确认与清单在 gardener-pending.js。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, clear, toast } = G.ui;
const K = G.gardenerKit;
const P = G.planParts;

/* 计划归属生成它的档案。执行 / 撤销是异步的，期间用户可能切到别的档案：
   状态必须写回计划所属档案，提示也只发给仍停在该档案的对话流。 */
function ownerId(plan) {
  return (plan && plan.agent_id) || K.st.agent;
}

function sayFor(plan, text) {
  if (K.chat && K.chat.addMsg && K.st.agent === ownerId(plan)) {
    K.chat.addMsg('ai', text);
  }
}

/* 一块计划 = 卡片 +（执行/撤销后的）结果卡。状态变化时整块重画，避免半新半旧。 */
function planBlock(plan) {
  const wrap = el('div', 'gd-block');
  wrap.dataset.planId = plan.id;
  drawBlock(wrap, plan);
  return wrap;
}

function drawBlock(wrap, plan) {
  clear(wrap);
  const pending = plan.status === 'pending';
  wrap.appendChild(pending ? editableCard(wrap, plan) : K.planResult.readonlyCard(plan));
  if (!pending) wrap.appendChild(K.planResult.resultCard(wrap, plan));
}

function rowUi(op, ui) {
  const row = P.opRow(op, { planId: ui.plan.id, failed: op.status === 'failed' });
  const item = { op, ui, checked: true, canceled: false, row };
  item.input = row.querySelector('input');
  item.cancel = row.querySelector('.gd-op-cancel');
  item.input.addEventListener('change', () => {
    item.checked = item.input.checked;
    syncPlan(ui.card, ui);
  });
  item.cancel.addEventListener('click', () => {
    toggleCancel(item);
    syncPlan(ui.card, ui);
  });
  return item;
}

function toggleCancel(item) {
  item.canceled = !item.canceled;
  item.checked = !item.canceled;
  item.row.classList.toggle('canceled', item.canceled);
  item.input.checked = item.checked;
  item.input.disabled = item.canceled;
  G.icons.fill(item.cancel, item.canceled ? 'refresh' : 'close', 12);
  item.cancel.title = item.canceled ? '恢复这一条' : '这一条不执行';
}

function cancelAll(ui) {
  for (const item of ui.rows) {
    if (!item.canceled) toggleCancel(item);
  }
  syncPlan(ui.card, ui);
}

function wireBulk(wrap, card, ui) {
  card.querySelector('.gd-all').addEventListener('change', (event) => {
    const on = event.target.checked;
    for (const item of ui.rows) {
      if (item.canceled || item.checked === on) continue;
      item.checked = on;
      item.input.checked = on;
    }
    syncPlan(card, ui);
  });
  card.querySelector('.gd-cancelall').addEventListener('click', () => cancelAll(ui));
  card.querySelector('.gd-discard').addEventListener('click', (event) => {
    K.pending.arm(event.currentTarget, () => K.pending.drop(ui.plan));
  });
  card.querySelector('.gd-exec').addEventListener('click', () => execPlan(wrap, card, ui));
}

const OPS_SHOW = 10;

function expandOps(list, total) {
  if (total <= OPS_SHOW) return null;
  const btn = el('button', 'gd-btn ghost gd-more', `展开全部 ${total} 条`);
  btn.type = 'button';
  btn.addEventListener('click', () => {
    const on = list.classList.toggle('show-extra');
    btn.textContent = on ? `收起（只看前 ${OPS_SHOW} 条）` : `展开全部 ${total} 条`;
  });
  return btn;
}

function editableCard(wrap, plan) {
  const card = el('div', 'gd-plan');
  card.innerHTML = P.planCardHtml(plan);
  const ui = { plan, rows: [], card };
  const list = el('div', 'gd-ops');
  for (const op of plan.ops || []) {
    const item = rowUi(op, ui);
    ui.rows.push(item);
    // 超过 10 条只先显示前 10 条，避免一次铺满抽屉；展开后仍可逐条勾选
    if (ui.rows.length > OPS_SHOW) item.row.classList.add('extra');
    list.appendChild(item.row);
  }
  card.insertBefore(list, card.querySelector('.gd-plan-foot'));
  const more = expandOps(list, ui.rows.length);
  if (more) card.insertBefore(more, card.querySelector('.gd-plan-foot'));
  const rejected = P.rejectsBlock(plan);
  if (rejected) card.insertBefore(rejected, card.querySelector('.gd-plan-foot'));
  wireBulk(wrap, card, ui);
  syncPlan(card, ui);
  return card;
}

function syncPlan(card, ui) {
  const total = ui.rows.length;
  const picked = ui.rows.filter((r) => r.checked && !r.canceled).length;
  const canceled = ui.rows.filter((r) => r.canceled).length;
  const count = card.querySelector('.gd-count');
  const exec = card.querySelector('.gd-exec');
  const all = card.querySelector('.gd-all');
  if (ui.running) {
    count.textContent = `执行中 ${ui.progress || 0} / ${ui.total || picked}`;
  } else {
    count.textContent = picked === 0
      ? '没有要执行的条目'
      : `已选 ${picked} / ${total} 项${canceled ? ` · ${canceled} 项已取消` : ''}`;
  }
  exec.disabled = !!ui.running || picked === 0;
  exec.textContent = ui.running ? '执行中…' : `执行 ${picked} 项`;
  all.checked = picked > 0 && ui.rows.every((r) => r.canceled || r.checked);
  all.disabled = !!ui.running;
  card.querySelector('.gd-cancelall').disabled = !!ui.running;
  card.querySelector('.gd-discard').disabled = !!ui.running;
}

/* 执行失败说明只留最新一份：用户可能反复点执行，别把每次的 .gd-err 叠一摞 */
function showExecError(wrap, lines) {
  const old = wrap.querySelector('.gd-exec-err');
  if (old) old.remove();
  wrap.appendChild(el('div', 'gd-err gd-exec-err', `执行失败：${lines.join('；')}`));
}

async function execPlan(wrap, card, ui) {
  const picked = ui.rows.filter((r) => r.checked && !r.canceled).map((r) => r.op.id);
  if (!picked.length || ui.running) return;
  ui.running = true;
  ui.progress = 0;
  ui.total = picked.length;
  syncPlan(card, ui);
  let res = null;
  try {
    res = await call('ai_plan_exec', { plan_id: ui.plan.id, op_ids: picked });
  } catch (err) {
    ui.running = false;
    syncPlan(card, ui);
    showExecError(wrap, [err.message || '未知错误']);
    return;
  }
  ui.running = false;
  K.agents.state(ownerId(res.plan)).plans.set(res.plan.id, res.plan);
  drawBlock(wrap, res.plan);
  await afterDataChange(res.plan);
  const failed = res.errors || [];
  if (!res.executed && failed.length) return execFailed(wrap, failed);
  const tail = failed.length ? ` · ${failed.length} 项失败` : '';
  toast(`已执行 ${res.executed} 项变更${tail}`);
  sayFor(res.plan, `✅ 已执行 ${res.executed} 项变更${tail}。要回退可在上面点「撤销本次计划」。`);
  notifyPlanApplied(res.plan, res);
}

/* 计划被同意且改动落地（afterDataChange 已跑完）→ 通知桌宠播「收好啦等夸」。
   只在全部勾选项成功时发；部分失败 / 全失败不庆祝（失败原因已由 toast / 卡内提示说明）。 */
function notifyPlanApplied(plan, res) {
  if (res.executed > 0 && !(res.errors || []).length && G.gardener.onPlanApplied) {
    G.gardener.onPlanApplied(plan, res);
  }
}

function execFailed(wrap, failed) {
  // 一条都没成功时计划仍是 pending、卡片会重画成可勾选态，失败原因得单独贴出来
  showExecError(wrap, failed.map((item) => item.message || '未知错误'));
  toast(`执行失败：${failed.length} 项都没能执行`);
}

/* 执行/撤销后：树与统计会变，整棵树重拉一次；正文或标题被计划改过的当前笔记
   还要单独重载，否则界面一直停在旧内容（追加正文尤其明显，重启才看得到）。 */
async function afterDataChange(plan) {
  try {
    await G.appdata.reloadTree();
    G.appside.renderTree();
    await G.appdata.loadStats();
    await G.appdata.refreshAttachmentCounts();
    clearAppendedCache(plan);
    await refreshOpenNote(plan);
  } catch (err) {
    console.warn('[gardener] 刷新界面失败', err);
  }
  return plan;
}

/* 一条计划项可能改写多篇正文：自身 node_id + 改名联动 backlinks（元素含 node_id） */
function bodyNodeIds(op) {
  const ids = [];
  if (op.node_id !== null && op.node_id !== undefined) ids.push(Number(op.node_id));
  for (const edit of op.backlinks || []) {
    if (edit && edit.node_id !== null && edit.node_id !== undefined) {
      ids.push(Number(edit.node_id));
    }
  }
  return ids;
}

/* 没打开的笔记也可能在正文缓存里；追加 / 改写 / 改名联动后必须清掉，下次打开才会重新取 */
function clearAppendedCache(plan) {
  for (const op of plan.ops || []) {
    // skipped 原本执行过、可能改过正文，也一并清缓存
    const live = op.status === 'executed' || op.status === 'undone' || op.status === 'skipped';
    const linked = (op.backlinks || []).length > 0;
    if (!live || !(BODY_KINDS.has(op.kind) || linked)) continue;
    for (const id of bodyNodeIds(op)) G.store.clearContent(id);
  }
}

// 正文被改过的动作要清缓存；追加 / 改写 / 定点改写 / 链接改写都要让当前打开的这篇重载
const BODY_KINDS = new Set(['append_content', 'replace_content',
  'patch_content', 'fix_link', 'add_link', 'remove_link']);
const NOTE_KINDS = new Set([...BODY_KINDS, 'rename_node']);

function touchedOpenNote(plan) {
  const editor = G.shell && G.shell.editor;
  if (!editor || editor.nodeId === null || editor.nodeId === undefined) return null;
  const openId = Number(editor.nodeId);
  return (plan.ops || []).find((op) => {
    if (op.status !== 'executed' && op.status !== 'undone' && op.status !== 'skipped') return false;
    if (NOTE_KINDS.has(op.kind) && Number(op.node_id) === openId) return true;
    return (op.backlinks || []).some((edit) => edit && Number(edit.node_id) === openId);
  }) || null;
}

/* 编辑态有未保存草稿时不能重载：openNode 会先 flush，旧草稿会把刚追加的正文盖掉 */
async function refreshOpenNote(plan) {
  if (!touchedOpenNote(plan)) return;
  const editor = G.shell.editor;
  if (editor.dirty) {
    toast('这篇刚被改动，但你的编辑还没保存；先别切走，保存前请手动合并');
    return;
  }
  await G.editView.reload();
}

K.plan = { planBlock, drawBlock, afterDataChange, ownerId, sayFor,
  opRow: P.opRow, badgeText: P.badgeText, planMeta: P.planMeta, rejectsBlock: P.rejectsBlock };
})(window.Garden);
