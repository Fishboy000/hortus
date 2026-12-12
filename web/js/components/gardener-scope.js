/* 园丁抽屉：工作范围、能力面板、模型状态与设置。
   范围只决定「发给后端的 allowed 集合」，真正的越界校验永远在后端再做一次。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { el, esc, toast } = G.ui;
const K = G.gardenerKit;
const st = K.st;

/* 与 app/config.py 的 ai_scope_max_ids 对齐（见 titlebar.js 里 MIN_W 的同款口径）。
   后端把每个根展开成子树并集时不做数量校验，上限由选择器这边挡住。 */
const SCOPE_MAX_IDS = 200;

/* 用户选过的范围跟着面板走：localStorage 先行、ui_state 重启兜底（同 persist 的
   其他偏好）。只有「新开对话」或手动切档案才回到档案默认档，状态刷新不碰它。 */
const SCOPE_KEY = 'dg-gd-scope';

function saveScope() {
  if (G.persist) {
    G.persist.set(SCOPE_KEY, { mode: st.scope, prev: st.prevScope, custom: st.custom });
  }
}

function restoreScope() {
  const saved = G.persist ? G.persist.readJSON(SCOPE_KEY, null) : null;
  if (!saved || ['current', 'all', 'custom'].indexOf(saved.mode) < 0) return;
  st.scope = saved.mode;
  st.prevScope = saved.prev === 'all' ? 'all' : 'current';
  st.custom = Array.isArray(saved.custom) ? saved.custom.slice() : [];
}

/* 回到当前档案的默认档：新开对话、手动切档案时调用 */
function resetScope() {
  const rec = K.agents.state();
  const def = (rec.status && rec.status.agent && rec.status.agent.scope_default) || 'current';
  st.scope = def;
  st.prevScope = def === 'all' ? 'all' : 'current';
  st.custom = [];
  saveScope();
  refreshScope();
}

/* ---------------- 工作范围 ---------------- */
function scopePayload() {
  if (st.scope === 'all') return { mode: 'all', ids: [] };
  if (st.scope === 'custom') return { mode: 'custom', ids: st.custom.slice() };
  const folder = K.currentNode();
  return { mode: 'current', ids: folder === null ? [] : [folder] };
}

function scopeTitle() {
  if (st.scope === 'all') return '全库';
  if (st.scope === 'custom') {
    return st.custom.length
      ? `自定义范围 · ${st.custom.length} 个节点`
      : '自定义范围 · 未选择';
  }
  const folder = K.currentNode();
  return folder === null ? '当前节点 · 根目录' : `当前节点 · ${K.nodeName(folder)}`;
}

function scopeLabel() {
  if (st.scope === 'all') {
    const nodes = (G.store.get().stats || {}).nodes || 0;
    return `全库 · ${nodes} 个节点`;
  }
  if (st.scope === 'custom') {
    if (!st.custom.length) return '自定义 · 请选择节点';
    return `自定义 · ${st.custom.length} 个节点（含子树）`
      + (st.custom.length > SCOPE_MAX_IDS ? ` · 超出 ${SCOPE_MAX_IDS} 个上限` : '');
  }
  return scopeTitle();
}

function refreshScope() {
  const dom = st.dom;
  if (!dom) return;
  dom.scopeLabel.textContent = scopeLabel();
  const plus = K.$('gdPlusBtn');
  if (plus) plus.title = `工作范围：${scopeLabel()}（点击切换）`;
  const folder = K.currentNode();
  dom.scopeCurrentDesc.textContent = folder === null
    ? '根目录 · 全库都在范围内'
    : `${K.trail(folder)}（含全部子节点）`;
  const nodes = (G.store.get().stats || {}).nodes || 0;
  dom.scopeAllDesc.textContent = `所有节点 · ${nodes} 个`;
  dom.scopePop.querySelectorAll('.gd-scope-opt').forEach((opt) => {
    const on = opt.dataset.scope === st.scope;
    opt.classList.toggle('on', on);
    opt.querySelector('.mark').textContent = on ? '●' : '○';
  });
  dom.customDesc.textContent = st.custom.length
    ? `已选 ${st.custom.length} 个节点（各含子树）· 点此管理`
      + (st.custom.length > SCOPE_MAX_IDS ? ` · 超出 ${SCOPE_MAX_IDS} 个上限，请整理` : '')
    : '点此搜索并选择若干个节点作为范围';
}

function popOpen() {
  return st.dom && st.dom.scopePop.classList.contains('show');
}

function openPop() {
  if (K.composer) K.composer.closeMenus();
  st.dom.scopePop.classList.add('show');
  refreshScope();
}

function closePop() {
  if (!st.dom) return;
  st.dom.scopePop.classList.remove('show');
}

/* 自定义范围：复用「移动到…」的节点选择器——吸顶搜索 + 可折叠树。
   点一行就把那一个节点纳入范围，弹层不关，可以连续点多个；已选范围在弹层里的
   管理器中逐条列出，可单个移除或一次清空。确定才落 st.custom，取消一律不改状态。 */
function openPicker() {
  const picker = G.ctxmenuMove;
  if (!picker || !picker.openScopePicker) {
    toast('节点选择器还没就绪');
    return;
  }
  closePop();
  picker.openScopePicker({
    title: `选择${K.agents.activeMeta().name}的工作范围`,
    hint: '',
    okText: '应用范围',
    maxIds: SCOPE_MAX_IDS,
    selectedIds: st.custom,
    onPick: (ids, close) => {
      st.custom = ids.slice();
      // 全清空 = 不再用自定义档，回到上一次的非自定义档
      st.scope = ids.length ? 'custom' : st.prevScope;
      saveScope();
      refreshScope();
      close();
      toast(`${K.agents.activeMeta().name}范围：${scopeTitle()}`);
    },
  });
}

function setScope(mode) {
  if (mode === 'custom') { openPicker(); return; }
  st.scope = mode;
  st.prevScope = mode;              // 非自定义档就是「清空范围」后的回退目标
  saveScope();
  closePop();
  refreshScope();
  toast(`${K.agents.activeMeta().name}范围：${scopeTitle()}`);
}

/* ---------------- 能力面板 ---------------- */
function capOpen() {
  return st.dom && st.dom.capPop.classList.contains('show');
}

function openCap() {
  closePop();
  if (K.composer) K.composer.closeMenus();
  st.dom.capPop.classList.add('show');
}

function closeCap() {
  if (st.dom) st.dom.capPop.classList.remove('show');
}

function capReadRows(caps) {
  const parts = ['<div class="gd-cap-sec"><h4><span class="pill read">只读</span>能查</h4>'];
  for (const item of caps.read || []) {
    const ico = G.icons.html(K.CAP_ICON[item.id], 14) || '•';
    parts.push(`<div class="gd-cap-row"><span class="ico">${ico}</span>`
      + `<span>${esc(item.label)}</span></div>`);
  }
  parts.push('</div>');
  return parts;
}

function capWriteRows(agent) {
  const ops = K.agents.opList(agent);
  if (ops.length) {
    const rows = ops.map(([ico, label]) =>
      `<div class="gd-cap-row"><span class="ico">${G.icons.html(ico, 14) || esc(ico)}</span><span>${esc(label)}</span></div>`).join('');
    return ['<div class="gd-cap-sec"><h4><span class="pill write">写操作</span>能做</h4>'
      + rows + '</div>'];
  }
  if (!agent.can_write) return [];
  return ['<div class="gd-cap-sec"><h4><span class="pill write">写操作</span>能做</h4>'
    + `<div class="gd-cap-row"><span class="ico">${G.icons.html('plus', 14)}</span><span>新建节点 / 删除节点（进回收站，计划可撤销）</span></div>`
    + `<div class="gd-cap-row"><span class="ico">${G.icons.html('truck', 14)}</span><span>移动节点 / 附件，都可批量；父子同时选中只搬最上层</span></div>`
    + `<div class="gd-cap-row"><span class="ico">${G.icons.html('tag', 14)}</span><span>加标签 / 摘标签，可批量</span></div>`
    + `<div class="gd-cap-row"><span class="ico">${G.icons.html('pencil', 14)}</span><span>改名节点 / 附件，可批量加前后缀或逐条指定</span></div>`
    + `<div class="gd-cap-row"><span class="ico">${G.icons.html('write', 14)}</span><span>追加正文 / 整段改写</span></div>`
    + `<div class="gd-cap-row"><span class="ico">${G.icons.html('link', 14)}</span><span>引用节点或附件到指定位置，可整组批量引用 / 多目标引用</span></div>`
    + '</div>'];
}

function capRefuseRows(agent) {
  const items = (agent.refuse || []).map((item) => esc(item)).join(' · ');
  if (!items) return [];                   // 清单为空就整段不渲染，别留空壳
  return ['<div class="gd-cap-sec"><h4><span class="pill">暂不开放</span>暂时不能</h4>'
    + `<div class="gd-cap-row"><span class="ico">${G.icons.html('ban', 14)}</span><span>${items}</span></div>`
    + '</div>'];
}

/* 能力清单从后端档案生成：只读工具、写工具、拒绝清单都在 agent 档案里，
   这里不许硬编码第二份，否则面板会跟真实能力对不上。 */
function populateCapabilities() {
  const pop = st.dom && st.dom.capPop;
  if (!pop) return;
  const rec = K.agents.state();
  const agent = (rec.status && rec.status.agent) || {};
  const title = `${esc(K.agents.activeMeta().name)}能做什么`;
  const parts = [`<div class="gd-cap-head"><div class="gd-cap-title">${title}</div></div>`]
    .concat(capReadRows(agent.capabilities || {}), capWriteRows(agent),
      capRefuseRows(agent));
  pop.innerHTML = parts.join('');
}

/* ---------------- 状态 / 模型配置 ---------------- */
function applyStatus(status) {
  if (!status) return;
  const rec = K.agents.state();
  rec.status = status;
  rec.plans = new Map((status.plans || []).map((p) => [p.id, p]));
  // 状态刷新不再把范围打回默认档，保留用户当前的选择
  if (status.agents) K.agents.syncCatalog(status.agents);
  updateHeader();
  refreshScope();
  populateCapabilities();
  /* 园丁自己丢掉一份计划后，已经画在流水里的待执行卡会失去依据（点执行只会报
     不存在），状态一到就把它换成一行说明，与清单计数一并对齐 */
  if (K.pending) K.pending.sync();
}

function updateHeader() {
  const dom = st.dom;
  if (!dom) return;
  const rec = K.agents.state();
  const model = (rec.status && rec.status.model) || {};
  const configured = !!model.configured;
  dom.status.innerHTML = `<span class="gd-dot${configured ? '' : ' warn'}"></span>`
    + `${esc(model.model || 'deepseek-chat')} · ${configured ? '云端已配置' : '未配置密钥'}`;
  dom.status.title = configured
    ? `${esc(model.base_url || '')} · 密钥 ${esc(model.key_hint || '')}`
    : '点右上 ⚙ 填入 API Key 才能对话';
}

/* 屏蔽名单的暂存草稿：选择器里点确定先落这里，不直接写盘。
   取消 / 关设置面板都不改后端；只有点「保存」才随模型配置一起提交。 */
let blockedDraft = [];

function blockedText(ids) {
  return ids.length ? `已屏蔽 ${ids.length} 个节点（含子树）` : '未设置';
}

function paintBlocked() {
  if (st.dom) st.dom.blockedCount.textContent = blockedText(blockedDraft);
}

function openBlockedPicker() {
  const picker = G.ctxmenuMove;
  if (!picker || !picker.openScopePicker) {
    toast('节点选择器还没就绪');
    return;
  }
  picker.openScopePicker({
    title: '选择禁止园丁查看的节点',
    hint: '',
    okText: '应用屏蔽',
    maxIds: SCOPE_MAX_IDS,
    selectedIds: blockedDraft,
    onPick: (ids, close) => {
      blockedDraft = ids.slice();
      paintBlocked();
      close();
    },
  });
}

function openConfig() {
  const dom = st.dom;
  const rec = K.agents.state();
  const model = (rec.status && rec.status.model) || {};
  dom.base.value = model.base_url || '';
  dom.model.value = model.model || '';
  dom.key.value = '';
  dom.key.placeholder = model.configured
    ? `已保存 ${model.key_hint || ''}（留空不改）`
    : 'sk-…';
  blockedDraft = Array.isArray(model.blocked_node_ids)
    ? model.blocked_node_ids.slice() : [];
  paintBlocked();
  dom.config.hidden = false;
  closeCap();
  closePop();
  if (K.composer) K.composer.closeMenus();
  dom.key.focus();
}

function closeConfig() {
  if (st.dom) st.dom.config.hidden = true;
}

async function saveConfig() {
  const dom = st.dom;
  const patch = { base_url: dom.base.value.trim(), model: dom.model.value.trim(),
                  blocked_node_ids: blockedDraft.slice() };
  const key = dom.key.value.trim();
  if (key) patch.api_key = key;
  try {
    await call('ai_config_set', patch);
  } catch (err) {
    return;                                  // api.call 已经提示过
  }
  await refreshStatus();                     // 回包只有模型字段，状态要整份重拉
  closeConfig();
  toast('模型配置已保存');
}

/* 清空历史的入口已改为标签栏 × 的「归档 / 删除」；旧 ai_history_clear 在
   标签页模式下按约定只作留档，不再有 UI 调用方，函数随入口一起撤掉。 */
async function refreshStatus() {
  const id = st.agent;
  let status = null;
  try {
    status = await call('ai_status', { agent_id: id });
  } catch (err) {
    return;
  }
  if (st.agent !== id) return;        // 拉取期间切了档案，别把旧档案的状态写进新档案
  applyStatus(status);
}

K.scope = {
  scopePayload, scopeTitle, scopeLabel, refreshScope, popOpen, openPop, closePop,
  openPicker, setScope, resetScope, restoreScope, capOpen, openCap, closeCap, populateCapabilities,
  applyStatus, updateHeader, openConfig, closeConfig, openBlockedPicker,
  saveConfig, refreshStatus,
};
})(window.Garden);
