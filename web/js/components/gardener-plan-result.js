/* 园丁抽屉：已执行计划的只读卡、结果卡、计划级撤销入口。
   撤销是「整批事务」：先预检，任一条冲突就整批中止，不强行覆盖手工改动。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, esc, toast } = G.ui;
const K = G.gardenerKit;
const SKIP_WHY = '执行后目标已不在原状态（已被删除 / 标签已不在 / 引用已摘），没有反向动作';

function readonlyCard(plan) {
  const card = el('div', 'gd-plan ro');
  const all = plan.ops || [];
  const ops = all.filter((op) => ['executed', 'failed', 'undone', 'skipped'].includes(op.status));
  const skipped = ops.filter((op) => op.status === 'skipped').length;
  const notRun = all.length - ops.length;
  const badge = K.plan.badgeText(plan);
  card.innerHTML = ''
    + '<div class="gd-plan-head">'
    +   `<div class="gd-plan-title">${G.icons.html('clipboard', 14)} ${esc(plan.title || '变更计划')} `
    +     `<span class="badge">${esc(badge)}</span></div>`
    +   `<div class="gd-plan-meta">${esc(K.plan.planMeta(plan))}</div>`
    + '</div>'
    + `<div class="gd-plan-foot"><span class="gd-count">${esc(badge)}`
    +   `${skipped ? ` · ${skipped} 项跳过` : ''}${notRun ? ` · ${notRun} 项未执行` : ''}</span>`
    +   '<span class="gd-ro-note">历史计划只读</span></div>';
  const list = el('div', 'gd-ops');
  for (const op of ops) {
    list.appendChild(K.plan.opRow(op, {
      readonly: true, planId: plan.id,
      done: op.status === 'executed', failed: op.status === 'failed',
      canceled: op.status === 'undone', skipped: op.status === 'skipped',
    }));
  }
  card.insertBefore(list, card.querySelector('.gd-plan-foot'));
  const rejected = K.plan.rejectsBlock(plan);
  if (rejected) card.insertBefore(rejected, card.querySelector('.gd-plan-foot'));
  return card;
}

function resultHead(plan, done) {
  const ops = plan.ops || [];
  const skipped = ops.filter((op) => op.status === 'skipped').length;
  const failed = ops.filter((op) => op.status === 'failed').length;
  if (plan.status === 'undone' || plan.status === 'partially_undone') {
    const rolled = ops.filter((op) => op.status === 'undone').length;
    return `${plan.status === 'undone' ? '↩ 已撤销' : '↩ 部分撤销'}：${rolled} 项已回滚`
      + `${skipped ? ` · ${skipped} 项跳过` : ''}`;
  }
  const notRun = ops.length - done.length - skipped - failed;
  const tails = [
    skipped ? `${skipped} 项跳过` : '',
    failed ? `${failed} 项失败` : '',
    notRun ? `${notRun} 项未执行` : '',
  ].filter(Boolean).join(' · ');
  return `<span class="ok">✅</span>${done.length} 项变更已执行${tails ? `（${tails}）` : ''}`;
}

function resultBody(plan, done, failed) {
  const skipped = (plan.ops || []).filter((op) => op.status === 'skipped').length;
  const skipNote = skipped ? `<br>${skipped} 项跳过：${SKIP_WHY}。` : '';
  if (plan.status === 'undone' || plan.status === 'partially_undone') {
    return '现场已按相反顺序回到执行前。<br>'
      + '只回滚本计划内实际执行过的条目，你当时取消的条目本来就没动。' + skipNote;
  }
  const counts = { move_node: 0, move_attachment: 0, add_tag: 0, remove_tag: 0 };
  for (const op of done) counts[op.kind] = (counts[op.kind] || 0) + 1;
  const parts = [];
  if (counts.move_node) parts.push(`移动笔记 / 文件夹 ${counts.move_node} 项`);
  if (counts.move_attachment) parts.push(`移动附件 ${counts.move_attachment} 项`);
  if (counts.add_tag) parts.push(`新增标签 ${counts.add_tag} 项`);
  if (counts.remove_tag) parts.push(`摘除标签 ${counts.remove_tag} 项`);
  let html = `${parts.join(' · ') || '没有可回滚的条目'}<br>`
    + `已记录 ${done.length} 条反向操作（计划级快照）· 计划与快照都留在磁盘，不会自动清理`;
  if (failed.length) {
    html += `<div class="gd-err">${failed.length} 项失败：`
      + `${esc(failed.map((op) => op.error || op.label).join('；'))}</div>`;
  }
  if (skipped) html += `<div class="gd-skip-note">${skipped} 项跳过：${SKIP_WHY}。</div>`;
  return html;
}

function resultCard(wrap, plan) {
  const ops = plan.ops || [];
  const done = ops.filter((op) => op.status === 'executed');
  const failed = ops.filter((op) => op.status === 'failed');
  const undone = plan.status === 'undone' || plan.status === 'partially_undone';
  const box = el('div', 'gd-result');
  box.innerHTML = '<div class="gd-result-head">' + resultHead(plan, done) + '</div>'
    + '<div class="gd-result-body"></div>';
  const body = box.querySelector('.gd-result-body');
  body.innerHTML = resultBody(plan, done, failed);
  if (!undone && done.length) {
    const actions = el('div', 'gd-result-actions');
    const undo = el('button', 'gd-btn gd-undo');
    undo.innerHTML = `${G.icons.html('undo', 12)} 撤销本次计划`;
    undo.type = 'button';
    const hint = el('span', 'gd-undo-hint', '');
    hint.style.fontSize = '10.5px';
    hint.style.color = 'var(--faint)';
    actions.appendChild(undo);
    actions.appendChild(hint);
    box.appendChild(actions);
    wireUndo(undo, hint, wrap, plan, done.length);
  }
  if (!undone) box.appendChild(explainUndo());
  return box;
}

function wireUndo(undo, hint, wrap, plan, count) {
  let armed = false;
  let timer = 0;
  undo.addEventListener('click', async () => {
    if (!armed) {
      armed = true;
      undo.textContent = `再点一次确认撤销 ${count} 项`;
      hint.textContent = '3 秒内再次点击才生效';
      timer = setTimeout(() => {
        armed = false;
        undo.innerHTML = `${G.icons.html('undo', 12)} 撤销本次计划`;
        hint.textContent = '撤销前会先预检现场';
      }, 3000);
      return;
    }
    clearTimeout(timer);
    armed = false;
    undo.disabled = true;
    undo.textContent = '撤销中…';
    let res = null;
    try {
      res = await call('ai_plan_undo', { plan_id: plan.id });
    } catch (err) {
      undo.disabled = false;
      undo.innerHTML = `${G.icons.html('undo', 12)} 撤销本次计划`;
      hint.textContent = err.message || '撤销失败';
      return;
    }
    if (res.aborted) {
      undo.disabled = false;
      undo.innerHTML = `${G.icons.html('undo', 12)} 撤销本次计划`;
      hint.textContent = '现场已被改动，整批中止';
      showAbort(wrap, res, plan);
      return;
    }
    K.agents.state(K.plan.ownerId(res.plan)).plans.set(res.plan.id, res.plan);
    K.plan.drawBlock(wrap, res.plan);
    await K.plan.afterDataChange(res.plan);
    const tail = res.skipped ? ` · ${res.skipped} 项跳过（目标已不在原状态）` : '';
    toast(`已撤销 ${res.undone} 项变更${tail}`);
    K.plan.sayFor(res.plan, `↩ 已撤销 ${res.undone} 项变更${tail}，现场已回到执行前。`);
  });
}

/* 撤销预检被中止：原样列出冲突，并说明不会覆盖手工改动 */
function showAbort(wrap, res, plan) {
  /* 用户可能反复点撤销：只保留最新一份中止说明，对话里也不重复追加 */
  const old = wrap.querySelector('.gd-abort');
  if (old) old.remove();
  const note = el('div', 'gd-result gd-abort');
  note.innerHTML = '<div class="gd-result-head"><span class="warn">⚠</span>撤销中止，什么都没动</div>'
    + '<div class="gd-result-body">'
    + res.conflicts.map((c) => `· ${esc(c.message)}`).join('<br>')
    + '<br>只改了你后来动过的地方，不会强行覆盖。</div>';
  wrap.appendChild(note);
  if (!old) K.plan.sayFor(plan, `⚠ 撤销中止：${res.conflicts.map((c) => c.message).join('；')}`);
}

/* 「计划级撤销」说明：默认收起，用户点开才看 */
function explainUndo() {
  const info = el('details', 'gd-info');
  info.innerHTML = '<summary>计划级撤销是什么？点开看机制</summary>'
    + '<b>以「一次执行」为单位</b>'
    + '<div>一次点「执行 N 项」= 一个计划 = 一个事务。撤销是整批回滚，不做零散的单条回滚。</div>'
    + '<b>执行前先记反向动作</b>'
    + '<div>移动笔记 / 文件夹：记原 parent_id + 原 order<br>'
    + '移动附件：记原 node_id（记录里的相对路径）<br>'
    + '加标签：记「原本没有」，撤销时摘掉<br>'
    + '摘标签：记「原本有」，撤销时加回</div>'
    + '<b>按相反顺序回滚</b>'
    + '<div>后做的先撤，避免中间状态互相覆盖。</div>'
    + '<b>撤销前先预检全部反向动作</b>'
    + '<div>只要有一项现场被手动改过（节点被移走、附件被搬走），整批中止并列出冲突，不强行覆盖。</div>'
    + '<b>目标已不在原状态时记「跳过」</b>'
    + '<div>执行后节点被删除、标签已不在、引用已摘，这一条就没有反向动作，记「跳过」而不是失败。</div>'
    + '<b>只回滚本计划内执行过的条目</b>'
    + '<div>被取消的条目不进快照；计划之外的改动一概不碰。</div>'
    + '<b>保留策略</b>'
    + '<div>计划与撤销快照不会自动清理；列表优先保证所有待执行计划，其余只显示最近若干条，'
    + '超出的仍可按编号查看（未执行的仍可执行）。</div>';
  return info;
}

K.planResult = { readonlyCard, resultCard, wireUndo, explainUndo };
})(window.Garden);
