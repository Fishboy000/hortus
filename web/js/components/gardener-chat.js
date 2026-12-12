/* 园丁抽屉：消息、会话分段、开场卡、发送与任务轮询。
   一次对话 = 后台任务 + 轮询（ai_chat_start → ai_job），模型调用不受 WS 15 秒超时影响。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, clear, esc } = G.ui;
const K = G.gardenerKit;
const st = K.st;

/* ---------------- 消息 ---------------- */
/* 助手正文按 Markdown 渲染：[[名称]] 跳节点、[名称](att_id) 开附件，
   都复用正文那套链接逻辑；渲染完再把附件引用批量解析成可点击状态。 */
function aiTextNode(text) {
  const box = el('div', 'md gd-text');
  box.innerHTML = G.markdown.renderMarkdown(text);
  K.links.linkifyNodes(box);
  K.listbox.enhance(box);
  if (G.attlinks) G.attlinks.hydrate(box, G.store.get().selectedId);
  return box;
}

function plainTextNode(text) {
  const box = el('div', 'gd-text');
  box.textContent = text;
  return box;
}

function addMsg(who, content) {
  const wrap = el('div', `gd-msg ${who === 'user' ? 'user' : 'ai'}`);
  const ava = K.agents.avatar(who, K.agents.activeMeta().icon);
  const bubble = el('div', 'gd-bubble');
  if (typeof content === 'string' && content) {
    bubble.appendChild(who === 'user' ? plainTextNode(content) : aiTextNode(content));
  } else if (content && typeof content !== 'string') {
    bubble.appendChild(content);
  }
  wrap.appendChild(ava);
  wrap.appendChild(bubble);
  st.dom.log.appendChild(wrap);
  /* 自己发的话必须回到底部；助手消息只在还贴着底的时候才跟 */
  K.scrollLog(who === 'user');
  return bubble;
}

function sepBar(label, linkText, onLink) {
  const bar = el('div', 'gd-sep');
  bar.appendChild(el('span', 't', label));
  if (linkText) {
    const btn = el('button', 'lnk', linkText);
    btn.type = 'button';
    btn.addEventListener('click', () => onLink(btn));
    bar.appendChild(btn);
  }
  return bar;
}

/* ---------------- 会话分段 ---------------- */
function isFreshSession(rows) {
  if (!rows.length) return true;
  const last = rows[rows.length - 1];
  if (last.agent_id && last.agent_id !== st.agent) return true;
  const ts = K.stampMs(last.ts);
  return !ts || Date.now() - ts > K.SESSION_GAP;
}

function groupSessions(rows) {
  const out = [];
  for (const row of rows) {
    if (!row || (row.role !== 'user' && row.role !== 'assistant')) continue;
    const id = row.session || '';
    let group = out[out.length - 1];
    if (!group || group.id !== id) {
      group = { id, rows: [] };
      out.push(group);
    }
    group.rows.push(row);
  }
  return out;
}

function rangeText(rows) {
  const first = K.clockText(rows[0] && rows[0].ts);
  const last = K.clockText(rows[rows.length - 1] && rows[rows.length - 1].ts);
  return first && last && first !== last ? `${first} – ${last}` : first;
}

function oldBox(sess, isLast) {
  const box = el('div', 'gd-oldbox');
  const bar = sepBar(
    (isLast ? '上一段 · ' : '更早 · ') + rangeText(sess.rows),
    '查看更早',
    (btn) => {
      const on = box.classList.toggle('show');
      btn.textContent = on ? '收起' : '查看更早';
    });
  st.dom.log.appendChild(bar);
  for (const row of sess.rows) box.appendChild(messageNode(row));
  st.dom.log.appendChild(box);
}

function renderHistory() {
  const dom = st.dom;
  if (!dom) return;
  clear(dom.log);
  const rows = K.agents.state().history || [];

  /* 标签页模式：一次只回一个会话，所有行本就同属一段，不能再按 session 折叠成
     「上一段」。空标签给开场卡，有记录就从头到尾平铺，顶部只留一条时间分隔。 */
  if (K.sessions && K.sessions.active()) {
    const shown = rows.filter((row) => row
      && (row.role === 'user' || row.role === 'assistant'));
    if (!shown.length) {
      dom.log.appendChild(introCard());
    } else {
      dom.log.appendChild(sepBar(`这段对话 · ${rangeText(shown)}`));
      for (const row of shown) dom.log.appendChild(messageNode(row));
    }
    K.scrollLog(true);
    return;
  }

  const sessions = groupSessions(rows);
  const fresh = isFreshSession(rows);
  sessions.forEach((sess, index) => {
    const isLast = index === sessions.length - 1;
    if (fresh || !isLast) {
      oldBox(sess, isLast);
    } else {
      for (const row of sess.rows) dom.log.appendChild(messageNode(row));
    }
  });

  if (fresh) {
    if (sessions.length) {
      const last = sessions[sessions.length - 1].rows;
      dom.log.appendChild(sepBar(`上一段 · ${K.clockText(last[last.length - 1].ts)} 结束 → 现在 · 新会话`));
    }
    dom.log.appendChild(introCard());
  }
  K.scrollLog(true);      // 整段重画，位置回到最新
}

/* 历史一行 → 气泡节点（计划卡按 plan_id 找回；找不到就是已过期，只留文字） */
function messageNode(row) {
  const wrap = el('div', `gd-msg ${row.role === 'user' ? 'user' : 'ai'}`);
  /* 历史头像按这一行的档案取，不按当前活动档案 */
  const ava = K.agents.avatar(row.role, K.agents.meta(row.agent_id).icon);
  const bubble = el('div', 'gd-bubble');
  if (row.text) {
    bubble.appendChild(row.role === 'user' ? plainTextNode(row.text) : aiTextNode(row.text));
  }
  const plan = row.plan_id ? K.agents.state().plans.get(row.plan_id) : null;
  if (plan) bubble.appendChild(K.plan.planBlock(plan));
  else if (row.plan_id) bubble.appendChild(el('div', 'gd-quiet', '这份计划不在当前列表里，但仍在磁盘上；可按编号查看（未执行的仍可按编号执行）。'));
  else if (row.plan_missing || K.job.looksSubmitted(row.text)) bubble.appendChild(el('div', 'gd-quiet', K.job.PLAN_MISSING));
  if (row.error) bubble.appendChild(el('div', 'gd-err', `出错了：${row.error}`));
  wrap.appendChild(ava);
  wrap.appendChild(bubble);
  return wrap;
}

function localStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T`
    + `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/* ---------------- 开场卡 ---------------- */
function opsRow(agent) {
  const ops = K.agents.opList(agent);
  if (!ops.length) return '';
  const text = ops.map(([, label]) => label).join('、');
  return `<div class="gd-sess-row"><span class="ico">${G.icons.html('write', 14)}</span><span>能做<span class="d"> · ${esc(text)}（都要先出计划，确认后才执行）</span></span></div>`;
}

function introMore(agent) {
  const caps = agent.capabilities || { read: [], write: [] };
  const refuse = (agent.refuse || []).join('、');
  const more = el('div', 'gd-sess-more');
  more.innerHTML = ''
    + `<div class="gd-sess-row"><span class="ico">${G.icons.html('search', 14)}</span><span>能查<span class="d"> · ${esc((caps.read || []).map((x) => x.label).join('、') || '查看库里的内容')}（只读）</span></span></div>`
    + opsRow(agent)
    + (agent.can_write && !(agent.ops || []).length
      ? `<div class="gd-sess-row"><span class="ico">${G.icons.html('truck', 14)}</span><span>能做<span class="d"> · 新建 / 删除、移动（可批量）、改名（可批量）、追加 / 改写正文、加 / 摘标签、移动附件、引用到指定位置（可多目标）</span></span></div>`
      : '')
    + (refuse
      ? `<div class="gd-sess-row"><span class="ico">${G.icons.html('ban', 14)}</span><span>暂不能<span class="d"> · ${esc(refuse)}</span></span></div>`
        + '<div class="gd-quiet" style="margin-top:5px;font-size:10.5px">要我做这些我会直接说做不到，不会用相近操作凑一个像的结果。</div>'
      : '');
  const toggle = el('button', 'gd-mini', '▸ 展开完整能力清单');
  toggle.type = 'button';
  toggle.style.marginTop = '7px';
  toggle.addEventListener('click', () => {
    const on = more.classList.toggle('show');
    toggle.textContent = on ? '▾ 收起完整能力清单' : '▸ 展开完整能力清单';
  });
  return [toggle, more];
}

function introTools() {
  const tools = el('div', 'gd-sess-tools');
  const rec = K.agents.state();
  const agent = (rec.status && rec.status.agent) || {};
  const pending = K.pending && K.pending.entry();
  if (pending) tools.appendChild(pending);
  /* 「整理当前文件夹」要做移动 + 打标签：按档案的 ops 判断，做不到的档案不渲染这个按钮，
     否则井沿点下去只会得到一个它没法执行的请求。ops 为空表示不限制（园丁）。 */
  const ops = agent.ops || [];
  const tidyKinds = ['move_node', 'add_tags'];
  if (agent.can_write && (!ops.length || tidyKinds.every((kind) => ops.includes(kind)))) {
    const fresh = el('button', 'gd-mini', '整理当前文件夹');
    fresh.type = 'button';
    fresh.addEventListener('click', () => {
      st.dom.input.value = `把这个文件夹（${K.scope.scopeTitle()}）整理一下：按主题归位，并补齐缺失的情绪标签`;
      st.dom.input.focus();
    });
    tools.appendChild(fresh);
  }
  return tools;
}

/* 开场卡：每段新会话固定发一次，能力清单默认折叠 */
function introCard() {
  const rec = K.agents.state();
  const agent = (rec.status && rec.status.agent) || {};
  const model = (rec.status && rec.status.model) || {};
  const card = el('div', 'gd-sess');
  card.innerHTML = ''
    + `<div class="gd-sess-top">${K.agents.iconHtml(agent.icon || K.agents.activeMeta().icon, 12)} 新会话开始 · ${K.clockText(localStamp())}</div>`
    + `<div class="gd-sess-line"><b>我可以</b>：${esc(agent.tagline || '检索笔记、整理结构与标签')}。</div>`;
  if (!model.configured) {
    card.appendChild(el('div', 'gd-err', '还没配置模型密钥：点右上 ⚙ 填入 DeepSeek API Key 后就能对话。'));
  }
  for (const node of introMore(agent)) card.appendChild(node);
  card.appendChild(introTools());
  return card;
}

/* 新开对话后旧流水不再显示，旧计划卡也跟着撤下；待执行计划还在服务端，
   这里按 plan_id 重新取回并渲染。清单与「丢弃」在 gardener-pending.js，
   它点「查看」时调回这里——所以这是唯一一处「把老计划插回当前流水」的实现。 */
async function showPendingPlan(plan, id) {
  let full = null;
  try {
    full = await call('ai_plan_detail', { plan_id: plan.id });
  } catch (err) {
    if (st.agent === id) {
      st.dom.log.appendChild(el('div', 'gd-err', `计划读取失败：${err.message || '未知错误'}`));
    }
    return null;
  }
  if (st.agent !== id) return null;          // 读盘期间切了档案，重新渲染的日志不该被旧计划插入
  st.dom.log.appendChild(sepBar(`上一段未执行的计划 · ${K.clockText(full.created_at)}`));
  K.agents.state(id).plans.set(full.id, full);
  const block = K.plan.planBlock(full);
  st.dom.log.appendChild(block);
  return block;
}

/* ---------------- 发送（任务轮询在 gardener-job.js） ---------------- */
/* 新开对话由标签栏的 ＋ 负责（gardener-sessions.create），这里只认当前标签。 */
async function send() {
  if (st.busy || !st.dom) return;
  const text = st.dom.input.value.trim();
  if (!text) return;
  if (st.scope === 'custom' && !st.custom.length) {
    G.ui.toast('先选好自定义范围的文件夹');
    K.scope.openPop();
    return;
  }
  if (!K.sessions.current()) await K.sessions.create();
  const sessionId = K.sessions.current();
  if (!sessionId) {
    G.ui.toast('没能新建对话，请稍后重试');
    return;
  }
  st.dom.input.value = '';
  K.composer.afterSend();          // 深聊提示词随之消费掉，模式标签回到工作模式
  addMsg('user', text);
  K.job.setBusy(true);

  const bubble = addMsg('ai', '');
  /* 思考行自己认领计时与轨迹（gardener-think），这里只把气泡交给它 */
  const think = K.think.mount(bubble);

  let started = null;
  /* 只读白板快照：板子没开时是 null，后端据此整段不注入（不占提示词预算）。 */
  const board = G.whiteboard && G.whiteboard.observePayload
    ? G.whiteboard.observePayload() : null;
  try {
    started = await call('ai_chat_start', {
      agent_id: st.agent, text, scope: K.scope.scopePayload(),
      at: K.currentNode() || 0,          // 他眼下开着哪一页：只告知位置，不当作范围
      session_id: sessionId,
      board,
    });
  } catch (err) {
    think.settle();
    bubble.appendChild(el('div', 'gd-err', `没能发起对话：${err.message || '未知错误'}`));
    K.job.setBusy(false);
    return;
  }
  const ctx = {
    jobId: started.job_id, agentId: (started.agent && started.agent.id) || st.agent,
    bubble, think, fails: 0, rows: [],
  };
  st.polls.set(ctx.jobId, ctx);
  K.job.pollJob(ctx);
}

K.chat = { addMsg, renderHistory, send, aiTextNode, showPendingPlan };
})(window.Garden);
