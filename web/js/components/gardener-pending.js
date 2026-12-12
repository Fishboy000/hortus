/* 园丁抽屉：待执行计划清单。
   计划是跨会话的（老计划没有 session 字段），只在开场卡挂一个「继续上一段」时，
   点了只揭示最新那条，更早的 pending 根本摸不到——既执行不了也删不掉。
   这里把「她嘴上说过、代码里一直没有」的计划列表补上：每份都能查看或丢弃。

   丢弃 = 从计划列表移除，不执行任何动作（后端只放行 pending 且未执行过的计划）。
   两步确认复用标签页右键菜单那套：先换文案，2.2 秒内再点一次才真丢。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, clear, esc, toast } = G.ui;
const K = G.gardenerKit;
const st = K.st;

const ARM_MS = 2200;
const ARMED = '再点一次丢弃';

/* ---------------- 数据 ---------------- */
function pendingPlans() {
  const rec = K.agents.state();
  const rows = (rec.status && rec.status.plans) || [];
  return rows.filter((p) => p.status === 'pending');
}

/* ---------------- 两步确认 ---------------- */
function arm(btn, run) {
  if (btn._armed) {
    disarm(btn);
    run();
    return;
  }
  btn._armed = true;
  btn._label = btn.textContent;
  btn.classList.add('armed');
  btn.textContent = ARMED;
  btn.title = '再点一次就丢弃（不做任何改动）';
  btn._timer = setTimeout(() => disarm(btn), ARM_MS);
}

function disarm(btn) {
  clearTimeout(btn._timer);
  btn._armed = false;
  btn.classList.remove('armed');
  if (btn._label) btn.textContent = btn._label;
}

/* ---------------- 丢弃 ---------------- */
async function drop(plan) {
  try {
    await call('ai_plan_drop', { plan_id: plan.id });
  } catch (err) {
    toast(`丢弃失败：${err.message || '未知错误'}`);
    return false;
  }
  forget(plan);
  toast('已丢弃这份计划（没有执行任何改动）');
  drawAll();
  return true;
}

/* 状态里摘掉，并把已经画出来的卡换成一行「已丢弃」，避免它看起来还能点 */
function forget(plan) {
  const rec = K.agents.state(plan.agent_id);
  rec.plans.delete(plan.id);
  if (rec.status && rec.status.plans) {
    rec.status.plans = rec.status.plans.filter((p) => p.id !== plan.id);
  }
  markGone(plan);
}

function markGone(plan) {
  if (!st.dom) return;
  st.dom.log.querySelectorAll(`.gd-block[data-plan-id="${plan.id}"]`)
    .forEach((wrap) => fillGone(wrap, `已丢弃这份计划 · ${plan.title || '未命名计划'}`));
}

function fillGone(wrap, text) {
  clear(wrap);
  wrap.appendChild(el('div', 'gd-quiet gd-dropped', text));
}

/* ---------------- 查看 ---------------- */
let opening = false;

async function reveal(plan) {
  const target = st.dom && st.dom.log.querySelector(`[data-plan-id="${plan.id}"]`);
  if (target) {
    target.scrollIntoView({ block: 'center' });
    return;
  }
  if (opening) return;
  opening = true;
  try {
    st.dom.log.querySelectorAll('.gd-oldbox').forEach((box) => box.classList.add('show'));
    const block = await K.chat.showPendingPlan(plan, plan.agent_id || st.agent);
    if (block) block.scrollIntoView({ block: 'center' });
  } finally {
    opening = false;
  }
}

/* ---------------- 清单 ---------------- */
function entry() {
  const box = el('div', 'gd-pending');
  draw(box);
  return box.children.length ? box : null;
}

function draw(box) {
  /* 重画要保住展开态：丢完一份后清单突然收起来，等于把用户正在看的东西抽走 */
  const wasOpen = box.classList.contains('open');
  clear(box);
  box.classList.remove('open');
  const rows = pendingPlans();
  if (!rows.length) return;
  const btn = el('button', 'gd-mini gd-pending-btn');
  btn.type = 'button';
  if (rows.length === 1) {
    btn.textContent = '↩ 继续上一段未执行的计划（1）';
    btn.addEventListener('click', () => reveal(rows[0]));
    box.appendChild(btn);
    return;
  }
  const label = `↩ 待执行计划 ${rows.length} 份 · 查看 / 丢弃`;
  const labelOf = (on) => (on ? `▴ 收起待执行计划（${rows.length}）` : label);
  btn.textContent = label;
  const list = el('div', 'gd-pending-list');
  for (const plan of rows) list.appendChild(row(plan));
  btn.addEventListener('click', () => {
    const on = box.classList.toggle('open');
    btn.textContent = labelOf(on);
  });
  box.appendChild(btn);
  box.appendChild(list);
  if (wasOpen) {
    box.classList.add('open');
    btn.textContent = labelOf(true);
  }
}

function row(plan) {
  const line = el('div', 'gd-pending-row');
  const open = el('button', 'gd-pending-open');
  open.type = 'button';
  open.title = '展开这份计划（未执行）';
  open.innerHTML = `<span class="t">${esc(K.clockText(plan.created_at))}</span>`
    + `<span class="n">${esc(plan.title || '未命名计划')}</span>`
    + `<span class="c">${(plan.ops || []).length} 条</span>`;
  open.addEventListener('click', () => reveal(plan));
  const dropBtn = el('button', 'gd-pending-drop', '丢弃');
  dropBtn.type = 'button';
  dropBtn.addEventListener('click', () => arm(dropBtn, () => drop(plan)));
  line.appendChild(open);
  line.appendChild(dropBtn);
  return line;
}

function drawAll() {
  if (!st.dom) return;
  st.dom.log.querySelectorAll('.gd-pending').forEach(draw);
}

/* 状态刷新后对齐：园丁自己用 discard_plan 丢掉一份时，已经画出来的待执行卡
   会失去依据（点了执行也只会报「计划不存在」），这里统一换成一行说明。 */
function sync() {
  if (!st.dom) return;
  const rec = K.agents.state();
  if (!rec.status) return;                 // 还没拉到状态，别把卡判成失效
  const live = new Set((rec.status.plans || []).map((p) => p.id));
  st.dom.log.querySelectorAll('.gd-block[data-plan-id]').forEach((wrap) => {
    if (!wrap.querySelector('.gd-plan')) return;     // 只对待执行卡生效
    if (live.has(wrap.dataset.planId)) return;
    fillGone(wrap, '这份待执行计划已不在列表里（已丢弃或被清理）');
  });
  drawAll();
}

K.pending = { entry, drop, arm, sync, reveal };
})(window.Garden);
