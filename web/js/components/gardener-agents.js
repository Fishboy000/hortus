/* 助手标签条：档案目录、活动档案切换、单档案隐藏。
   只有 ai_status 回传的 agents >= 2 时才渲染；只有一个档案时 tabHtml 返回空串，
   抽屉结构与现状完全一致，不产生任何视觉变化。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, esc, toast } = G.ui;
const K = G.gardenerKit;
const st = K.st;

st.agent = st.agent || K.AGENT;
st.catalog = st.catalog || [];
st.byAgent = st.byAgent || {};

/* 按档案的状态容器：welcomed / history / status / plans 各档案独立；
   工作范围、草稿、busy、dom、polls 仍留在共享 st 上。 */
function record(id) {
  const key = id || st.agent || K.AGENT;
  if (!st.byAgent[key]) {
    st.byAgent[key] = { welcomed: false, history: [], status: null, plans: new Map() };
  }
  return st.byAgent[key];
}

function meta(id) {
  const hit = (st.catalog || []).find((item) => item.id === id);
  return hit || { id: id || K.AGENT, name: '园丁', icon: '🌿', can_write: true };
}

function activeMeta() {
  return meta(st.agent);
}

function state(id) {
  return record(id);
}

/* 档案图标统一走线条图标表；表里没有的（比如以后新档案用了别的 emoji）
   原样按文字显示，不吞掉身份标识。 */
function iconHtml(icon, size) {
  return G.icons.html(icon, size) || esc(icon || '');
}

/* 对话头像：用户固定「我」，助手用档案图标。 */
function avatar(who, icon) {
  const box = el('div', 'gd-ava');
  if (who === 'user') box.textContent = '我';
  else G.icons.fill(box, icon, 15);
  return box;
}

/* 头部/范围/输入框的身份文案随活动档案走；单档案时取到的值与初始 HTML 一致。 */
function refreshIdentity() {
  if (!st.dom) return;
  const m = activeMeta();
  const logo = K.$('gdLogo');
  const name = K.$('gdTitleName');
  const kind = K.$('gdKind');
  if (logo) G.icons.fill(logo, m.icon, 19);
  if (name) name.textContent = m.name;
  if (kind) kind.textContent = m.can_write ? '维护型 AI' : '只读 AI';
  const cap = K.$('gdCapBtn');
  if (cap) cap.title = `${m.name}能做什么（默认收起，点开看）`;
  const scope = K.$('gdPlusBtn');
  if (scope) scope.title = `工作范围：选择${m.name}可以查看和改动的范围`;
  // 自定义档的描述是「已选 N 个节点」的动态摘要，交给 refreshScope 重算，别写死旧文案
  if (K.scope) K.scope.refreshScope();
  // M13：手机端抽屉窄，长示例占位符会折行截断，与 gardener-composer.js 同口径换短句
  if (st.dom.input) st.dom.input.placeholder = document.documentElement.getAttribute('data-host') === 'mobile' ? `让${m.name}做点什么…` : `让${m.name}做点什么，例如：把 2026 年 6 月的日记按主题归到对应文件夹`;
  st.dom.drawer.setAttribute('aria-label', `${m.name} AI 助手`);
}

function tabItemsHtml() {
  return st.catalog.map((item) => {
    const on = item.id === st.agent;
    return `<button class="gd-tab${on ? ' on' : ''}" type="button" role="tab"`
      + ` aria-selected="${on ? 'true' : 'false'}" data-agent="${esc(item.id)}">`
      + `<span class="ico">${iconHtml(item.icon, 14)}</span><span>${esc(item.name)}</span></button>`;
  }).join('');
}

function tabHtml() {
  if (!st.catalog || st.catalog.length < 2) return '';
  return '<div class="gd-tabs" id="gdTabs" role="tablist" aria-label="切换 AI 助手">'
    + tabItemsHtml() + '</div>';
}

function ensureBar() {
  if (!st.dom) return null;
  const bar = el('div', 'gd-tabs');
  bar.id = 'gdTabs';
  bar.setAttribute('role', 'tablist');
  bar.setAttribute('aria-label', '切换 AI 助手');
  const anchor = K.$('gdSessions') || (st.dom.log ? st.dom.log.parentNode : null);
  st.dom.drawer.insertBefore(bar, anchor);
  bar.addEventListener('click', (event) => {
    const btn = event.target.closest('.gd-tab');
    if (btn) switchTo(btn.dataset.agent);
  });
  return bar;
}

function render() {
  if (!st.dom) return;
  const bar = K.$('gdTabs');
  if (!st.catalog || st.catalog.length < 2) {
    if (bar) bar.remove();
    return;
  }
  const box = bar || ensureBar();
  if (box) box.innerHTML = tabItemsHtml();
}

function syncCatalog(list) {
  st.catalog = Array.isArray(list) ? list : [];
  render();
  refreshIdentity();
}

/* 提案式档案的 op 清单：前端只负责显示，真正的白名单由后端执行层拦。
   ico 是 icons.js 的图标名（能力面板用 G.icons.html 画成线条图标），
   会话开场卡只取 label，不渲染 ico。 */
const OP_INFO = {
  create_node: ['plus', '新建笔记'],
  append_content: ['write', '在已有笔记里追加正文'],
  patch_content: ['pencil', '在已有笔记里定点改正文'],
};

function opList(agent) {
  return (agent.ops || []).map((id) => OP_INFO[id] || ['•', id]);
}

/* 切换档案：busy 时拒绝（任务不取消），切换后按该档案重拉状态与历史。 */
async function switchTo(id) {
  if (!id || id === st.agent) return;
  if (st.busy) {
    toast('当前助手还在回复，完成后再切换');
    return;
  }
  st.agent = id;
  render();
  refreshIdentity();
  await load(id);
  if (st.agent === id) K.scope.resetScope();   // 手动切档案：范围回到新档案的默认档
}

async function load(id) {
  let status = null;
  let rows = [];
  try {
    status = await call('ai_status', { agent_id: id });
  } catch (err) {
    // 状态失败不挡对话：header 会保留旧值
  }
  /* 标签页模式下不带 session_id 只会拿到空列表；切档案要按当前标签重拉，
     否则档案一切换就把这段对话的日志清空了。 */
  const sid = K.sessions ? K.sessions.current() : '';
  try {
    rows = await call('ai_history', sid
      ? { agent_id: id, session_id: sid } : { agent_id: id });
  } catch (err) {
    rows = [];
  }
  if (st.agent !== id) return;
  if (status) K.scope.applyStatus(status);
  const s = record(id);
  s.welcomed = true;
  s.history = rows || [];
  K.chat.renderHistory();
}

K.agents = {
  meta, activeMeta, state, tabHtml, render, syncCatalog, refreshIdentity, switchTo, load, opList,
  iconHtml, avatar,
};
})(window.Garden);
