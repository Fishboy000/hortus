/* 多对话分页：一个标签页 = data/ai_conversations/<session>.jsonl。
   标签的增删与切换只动这一份；消息渲染仍交给 gardener-chat，计划卡仍归 gardener-plan。
   归档 = 把文件移进 archive/（列表里可恢复），删除 = 真删文件，不保留数据。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, esc, toast } = G.ui;
const K = G.gardenerKit;
const st = K.st;

st.sessions = st.sessions || [];       // 活动标签（后端按更新时间倒序）
st.archived = st.archived || [];       // 归档标签
st.sessionId = st.sessionId || '';     // 当前活动标签

function current() { return st.sessionId; }

function active() {
  return !!(st.sessions.length && st.sessionId);
}

function busy() {
  return !!st.busy;
}

/* ---------------- 标签栏骨架 ---------------- */
function barHtml() {
  return '<div class="gd-sessions" id="gdSessions">'
    + '<div class="gd-sess-tabs" id="gdSessTabs" role="tablist" aria-label="对话标签"></div>'
    + `<button class="gd-sess-add" id="gdSessAdd" type="button" title="新开一段对话">${G.icons.html('plus', 14)}</button>`
    + `<button class="gd-sess-list" id="gdSessListBtn" type="button" title="全部对话：搜索 / 改名 / 归档">${G.icons.html('list', 14)}<span class="gd-sess-badge" id="gdSessArchBadge" hidden>0</span></button>`
    + '</div>';
}

/* 标签上不再挂 ×：抽屉只有 404px，× 占掉 16px 且每个标签都带一套确认，
   实测三个标签就把标题压到十几个字。整理动作统一收进右键菜单，
   菜单本体直接复用「全部对话」面板的那份（K.sessionPanel.menuFor），
   两处口径只写一遍——面板里加一项，标签上自动也有。 */
function tabHtml(item) {
  const on = item.id === st.sessionId;
  return `<div class="gd-sess-tab${on ? ' on' : ''}" role="tab" aria-selected="${on ? 'true' : 'false'}" data-session="${esc(item.id)}">`
    + `<span class="t" title="${esc(item.title)}">${esc(item.title)}</span>`
    + '</div>';
}

function render() {
  const box = K.$('gdSessTabs');
  if (!box) return;
  box.innerHTML = st.sessions.map(tabHtml).join('')
    || '<span class="gd-sess-empty">还没有对话</span>';
  const badge = K.$('gdSessArchBadge');
  if (badge) {
    badge.textContent = String(st.archived.length);
    badge.hidden = !st.archived.length;
  }
  const add = K.$('gdSessAdd');
  if (add) add.disabled = busy();
  const listBtn = K.$('gdSessListBtn');
  if (listBtn) listBtn.disabled = busy();
}

function wire() {
  const tabs = K.$('gdSessTabs');
  if (!tabs) return;
  tabs.addEventListener('click', (event) => {
    const tab = event.target.closest('[data-session]');
    if (tab) switchTo(tab.dataset.session);
  });
  /* 右键一个标签 = 打开「这段对话」的整理菜单。菜单内容与「全部对话」面板同一个
     menuFor，只是两个回调换成标签栏版本：改名没有就地输入框可用（面板没开），
     改用一个只有输入框的弹层；动作完成后当前标签可能已被换掉，正文要跟着重载。 */
  if (G.ctxmenu && G.ctxmenu.bind) {
    G.ctxmenu.bind(tabs, (event) => {
      const tab = event.target.closest('[data-session]');
      if (!tab) return null;
      const item = st.sessions.find((entry) => entry.id === tab.dataset.session);
      if (!item || !K.sessionPanel || !K.sessionPanel.menuFor) return null;
      return { items: K.sessionPanel.menuFor(item, false, tabOpts(item)), mark: tab };
    });
  }
  const add = K.$('gdSessAdd');
  if (add) add.addEventListener('click', () => create());
  const listBtn = K.$('gdSessListBtn');
  if (listBtn) listBtn.addEventListener('click', () => openPanel());
}

/* 标签栏版本的菜单回调：归档 / 删除可能把当前这段清掉，清完必须重载正文，
   否则对话区还挂着已删那段的消息。删的是别的标签就只重画标签条，避免白闪。 */
function tabOpts(item) {
  const after = async () => {
    const wasCurrent = item.id === st.sessionId;
    await refresh();
    if (!st.sessions.length) { await create(); return; }
    if (wasCurrent) await loadHistory();
  };
  return { after, rename: (target) => K.sessionPanel.renameDialog(target, after) };
}

/* ---------------- 拉取与切换 ---------------- */
async function pull() {
  try {
    const data = await call('ai_session_list', {});
    st.sessions = data.sessions || [];
    st.archived = data.archived || [];
  } catch (err) {
    st.sessions = [];
    st.archived = [];
  }
  if (st.sessionId && !st.sessions.some((item) => item.id === st.sessionId)) {
    st.sessionId = '';
  }
  if (!st.sessionId && st.sessions.length) st.sessionId = st.sessions[0].id;
  render();
}

async function loadHistory() {
  const id = current();
  let rows = [];
  if (id) {
    try {
      rows = await call('ai_history', { agent_id: st.agent, session_id: id });
    } catch (err) {
      rows = [];
    }
  }
  if (st.sessionId !== id) return;         // 拉取期间切了标签，别写进别人的日志
  K.agents.state(st.agent).history = rows || [];
  K.chat.renderHistory();
}

async function load() {
  await pull();
  if (!st.sessions.length) { await create(); return; }
  await loadHistory();
}

async function refresh() {
  await pull();                            // 任务收尾：标题/时间可能变了，选中态保留
}

async function switchTo(id) {
  if (!id || id === st.sessionId) return;
  if (busy()) { toast('还有对话在回复，完成后再切换'); return; }
  if (!st.sessions.some((item) => item.id === id)) return;
  st.sessionId = id;
  render();
  await loadHistory();
  K.scrollLog(true);
}

async function create() {
  if (busy()) { toast('还有对话在回复，完成后再新开'); return; }
  try {
    const made = await call('ai_session_new', { agent_id: st.agent });
    st.sessionId = made.session;
    if (made.entry) st.sessions.unshift(made.entry);
    else await pull();
    render();
    await loadHistory();
    K.scope.resetScope();                  // 新话题：工作范围回到默认档
    G.ui.toast('已新开一段对话');
  } catch (err) {
    // call() 已经提示失败原因
  }
}

/* ---------------- 清理：归档 / 删除 / 取消 ---------------- */
function cleanup(id) {
  const item = st.sessions.find((entry) => entry.id === id) || { title: '这段对话' };
  if (G.ctxmenuDialog) {
    G.ctxmenuDialog.open({
      title: `清理「${item.title}」`,
      okText: '归档',
      altText: '彻底删除',
      altDanger: true,
      hint: '删除不可找回',
      body: el('div', 'ctxdlg-text', '归档后这个标签会收起，聊天记录仍在磁盘；彻底删除会把文件删掉，无法找回。'),
      onOk: async (close) => { await runAction('ai_session_archive', id, close); },
      onAlt: async (close) => { await runAction('ai_session_delete', id, close, { archived: false }); },
    });
  }
}

async function runAction(name, id, close, extra) {
  if (busy()) { toast('还有对话在回复，完成后再清理'); return; }
  const wasCurrent = id === st.sessionId;
  try {
    await call(name, Object.assign({ session_id: id }, extra || {}));
  } catch (err) {
    return;                                  // call() 已经提示失败原因
  }
  if (close) close();
  if (wasCurrent) st.sessionId = '';
  await pull();
  /* 清掉的是别的标签时别重画当前日志，不然会白闪一下 */
  if (!st.sessions.length) await create();
  else if (wasCurrent) await loadHistory();
  toast(name === 'ai_session_archive' ? '已归档，可从归档列表恢复' : '已彻底删除这段对话');
}

/* ---------------- 全部对话面板：搜索 / 改名 / 归档 / 删除 ---------------- */
/* 面板本身在 gardener-session-panel.js：它要管搜索防抖、分组、就地改名，
   塞在这个文件里会把标签栏逻辑淹掉。这里只留一个入口，两处都能唤出。 */
function openPanel(which) {
  if (!K.sessionPanel) { toast('对话列表暂不可用'); return; }
  K.sessionPanel.open(which);
}

K.sessions = {
  barHtml, render, wire, pull, load, loadHistory, refresh, switchTo, create,
  cleanup, openPanel, current, active,
};
})(window.Garden);
