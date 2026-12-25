/* 园丁抽屉：后台任务的轮询与收尾。
   ai_chat_start 立刻返回 job_id，这里按 700ms 轮询 ai_job；连续失败多次就停下报错，
   避免模型卡住时前端一直转圈。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { callQuiet } = G.api;
const { el } = G.ui;
const K = G.gardenerKit;
const st = K.st;

/* 与后端 ai_service._PLAN_CLAIM 同一套句式：正文宣称本轮已提交、并带计划码。
   不要求冒号，「计划已提交（3 项）计划码 gp-x」也要识别。 */
const PLAN_CLAIM = /(?:计划已(?:重新)?提交|本轮提交|新计划码|计划码)[^。\n]{0,40}gp-/;
const PLAN_MISSING = '这轮回复里写着计划已提交，但系统没有收到计划：本轮没有真正生成计划，也没有写入列表。';
function looksSubmitted(text) { return PLAN_CLAIM.test(text || ''); }

/* 忙闲对外广播：桌宠据此切「工作态 → 末帧收口 / 出错」（pet-work.js）。
   用 G.gardener 上的回调而不是互相 import（同 G.pet.menu.onAct 的模式）：
   园丁不需要知道桌宠存在，桌宠也不需要读到这里面的 job / poll 结构。
   reason：'work' 忙起来了 / 'done' 正常收工 / 'error' 整轮失败。 */
function setBusy(busy, reason) {
  const was = st.busy;
  st.busy = busy;
  if (st.dom) st.dom.send.disabled = busy;
  /* 回复期间不能新建/清理标签：render() 会按 st.busy 禁用标签栏上的按钮 */
  if (K.sessions) K.sessions.render();
  if (was !== busy && G.gardener && G.gardener.onBusy) {
    G.gardener.onBusy(busy, reason || (busy ? 'work' : 'done'));
  }
}

/* 步骤整包交给思考行（gardener-think）：内容没变它就不重画，
   跑着那步的扩散光圈不会跟着 700ms 的轮询每拍从零闪一次。 */
function renderSteps(ctx, steps, running) {
  if (!ctx.think) return;
  const rows = (steps || []).map((s) => ({ label: s.label, detail: s.detail }));
  ctx.think.setSteps(rows, running);
  K.scrollLog();
}

async function pollJob(ctx) {
  const info = await callQuiet('ai_job', { job_id: ctx.jobId }, null);
  if (!info) {
    ctx.fails += 1;
    if (ctx.fails >= K.POLL_FAIL_MAX) {
      finishJob(ctx, null, 'error');
      if (ctx.think) ctx.think.settle();
      ctx.bubble.appendChild(el('div', 'gd-err', '拿不到任务状态，请稍后重试'));
      return;
    }
  } else {
    ctx.fails = 0;
    if (info.agent_id) ctx.agentId = info.agent_id;
    renderSteps(ctx, info.steps, info.status === 'running');
    if (info.status === 'done' || info.status === 'error') {
      finishJob(ctx, info);
      return;
    }
  }
  setTimeout(() => pollJob(ctx), K.POLL_MS);
}

/* 回复文字延后多久落地：桌宠挂上来的（`G.gardener.replyDelay`，见 pet-work.js::bind），
   值等于它的收口窗口（300ms）。收口从 setBusy(false) 那一刻开始跑，文字晚同样时长出现，
   于是「她收完手 → 字出来」，而不是「字出来了她还在敲」（交付单 §十三）。
   没有桌宠、或没人挂这个钩子 → 0，文字立即出现（原行为）。 */
function replyWait() {
  const g = G.gardener;
  return (g && g.replyDelay && g.replyDelay()) || 0;
}

function finishJob(ctx, info, reason) {
  st.polls.delete(ctx.jobId);
  /* 整轮失败才播「垂头叹气冒汗」（手册 §1 #3）；拿不到任务状态也算失败 */
  const failed = reason === 'error' || !!(info && (info.status === 'error' || info.error));
  setBusy(false, failed ? 'error' : 'done');   // 桌宠从这一刻起收口 —— 这一行不能跟着文字延后
  /* 后端先 _save 落盘、再把任务置 done；轮询看到 done 时文件已在，稍等一拍
     只为等标题/归档数的列表刷新，不是为了等写盘 */
  if (K.sessions) setTimeout(() => K.sessions.refresh(), 350);
  const result = (info && info.result) || {};
  const text = (result.text || '').trim();
  /* 结算画面（思考行收口 + 出正文 + 计划块）整块延后：只延文字会先空出 0.3s 白板 */
  const land = () => {
    if (ctx.think) ctx.think.settle();   // 先让思考行折起来，正文再从它下面浮上来
    if (text) {
      const node = K.chat.aiTextNode(text);
      node.classList.add('gd-in');
      ctx.bubble.appendChild(node);
    }
    if (info && info.error) {
      ctx.bubble.appendChild(el('div', 'gd-err', `出错了：${info.error.message || '未知错误'}`));
      return;
    }
    if (result.plan) {
      K.agents.state(ctx.agentId).plans.set(result.plan.id, result.plan);
      ctx.bubble.appendChild(K.plan.planBlock(result.plan));
    } else if (result.plan_missing) {
      ctx.bubble.appendChild(el('div', 'gd-quiet', PLAN_MISSING));
    } else if (result.board_proposal && K.boardProposal) {
      K.boardProposal.mount(ctx.bubble, result.board_proposal);
    }
    K.scrollLog();
    /* 新计划/新会话可能改变开场卡里的计数与「继续上一段」入口，轻量刷新一次状态 */
    K.scope.refreshStatus();
  };
  const wait = replyWait();
  if (wait > 0) setTimeout(land, wait); else land();
}

K.job = { setBusy, renderSteps, pollJob, finishJob, looksSubmitted, PLAN_MISSING };
})(window.Garden);
