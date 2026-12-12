window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 快捷记录主控：状态、模板条、两击确认、提交与键盘。
// 模板骨架 / 日期 / 标题占位由后端渲染（app/core/quicknote.py）；
// DOM 在 quicknote-dom.js，目标选择在 quicknote-dest.js，草稿在 quicknote-draft.js。

const { api } = G.api;
const { el, clear, toast, overlayHold } = G.ui;

const ARM_MS = 3800;
const TITLE_LEN = '{title}'.length;

const state = {
  open: false,
  data: null,
  tplId: '',
  destId: null,
  body: '',
  title: '',
  skeleton: '',
  armed: null,
  busy: false,
};

let armTimer = 0;

const handlers = {
  input: onInput,
  submit,
  close,
  manage: openManager,
  chip: pickChip,
  destOpen: openDestPicker,
};

function refs() {
  return G.qnDom.refs;
}

/* ---------------- 打开 / 关闭 ---------------- */
async function open() {
  if (state.open) {
    if (refs().text) refs().text.focus();
    return;
  }
  const data = await api.quickNoteOpen().catch(() => null);
  if (!data) return;
  state.data = data;
  G.qnDom.ensure(handlers);
  G.qnDraft.attach(refs().save);
  refs().mask.hidden = false;
  state.open = true;
  overlayHold('quicknote', true);   // 浮层是页面 DOM，内置浏览器层得先压下去
  const templates = data.templates || [];
  let restored = false;
  if (!templates.length) {
    resetEmpty();
  } else if (!state.tplId || !findTpl(state.tplId)) {
    restored = G.qnDraft.restore(templates, state);
    if (!restored) applyTemplate(templates[0]);
  }
  G.qnDest.normalize(state);
  syncDom();
  updateOk();
  if (restored) focusAt(refs().text.value.length, false);
  else if (state.tplId) refs().text.focus();
}

function close() {
  if (!state.open) return;
  state.open = false;
  clearArm();
  refs().mask.hidden = true;
  overlayHold('quicknote', false);
}

function openManager() {
  close();
  G.featureSettings.open('quicknote');
}

function resetEmpty() {
  state.tplId = '';
  state.body = '';
  state.title = '';
  state.skeleton = '';
  refs().text.value = '';
  refs().title.value = '';
  refs().text.disabled = true;
  G.qnDraft.setText('还没有模板');
}

/* ---------------- 模板 ---------------- */
function findTpl(id) {
  return (state.data.templates || []).find((tpl) => tpl.id === id) || null;
}

function renderChips() {
  const box = refs().chips;
  if (!box || !state.data) return;
  clear(box);
  for (const tpl of state.data.templates || []) {
    const btn = el('button', 'qn-chip');
    btn.type = 'button';
    btn.dataset.tpl = tpl.id;
    if (tpl.id === state.tplId) btn.classList.add('on');
    if (tpl.id === state.armed) {
      btn.classList.add('armed');
      btn.textContent = `再点一次「${tpl.name}」`;
    } else {
      btn.textContent = tpl.name;
    }
    btn.title = tpl.body ? `目标：${tpl.target_name}` : '从零开始写';
    box.appendChild(btn);
  }
  const manage = el('button', 'qn-chip qn-chip-ghost', '管理');
  manage.type = 'button';
  manage.dataset.act = 'manage';
  manage.title = '在独立小窗里管理模板';
  box.appendChild(manage);
}

function pickChip(tplId) {
  const tpl = findTpl(tplId);
  if (!tpl) return;
  if (tpl.id === state.tplId) {
    refs().text.focus();
    return;
  }
  if (state.armed === tpl.id) return applyTemplate(tpl);
  if (G.qnDraft.isDirty(state)) {
    state.armed = tpl.id;
    renderChips();
    renderHint();
    clearTimeout(armTimer);
    armTimer = setTimeout(clearArm, ARM_MS);
    return;
  }
  applyTemplate(tpl);
}

function applyTemplate(tpl) {
  state.tplId = tpl.id;
  state.skeleton = tpl.skeleton;
  state.body = tpl.skeleton;
  state.title = '';
  state.armed = null;
  clearTimeout(armTimer);
  state.destId = tpl.resolved_target_id === undefined
    ? G.qnDest.inboxId(state.data) : tpl.resolved_target_id;
  refs().text.value = state.body;
  refs().title.value = '';
  renderChips();
  G.qnDest.render(state, refs());
  updateOk();
  G.qnDraft.setText(tpl.target_ok ? '草稿自动保存' : '目标已不存在，已改用默认位置');
  G.qnDraft.schedule(state);
  requestAnimationFrame(() => {
    if (!state.open) return;
    focusAt(tpl.title_index >= 0 ? tpl.title_index : tpl.caret, tpl.title_index >= 0);
  });
}

function clearArm() {
  clearTimeout(armTimer);
  if (!state.armed) return;
  state.armed = null;
  renderChips();
  renderHint();
}

function focusAt(pos, selectTitle) {
  const text = refs().text;
  if (!text) return;
  text.focus();
  text.setSelectionRange(pos, selectTitle ? pos + TITLE_LEN : pos);
}

/* ---------------- 目标位置 ---------------- */
function openDestPicker() {
  G.qnDest.pick(state, refs(), () => {
    G.qnDraft.save(state);
    persistDest();
    refs().text.focus();
  });
}

/* 面板里换目标 = 这个模板的长期默认目标；保存失败不挡记录，只提示仅本次有效 */
async function persistDest() {
  const tpl = findTpl(state.tplId);
  if (!tpl) return;
  const res = await api.quickNoteTemplateSetTarget(tpl.id, state.destId).catch(() => null);
  if (!res) {
    G.qnDraft.flash('目标位置未保存，仅本次有效', 1800);
    return;
  }
  tpl.target_node_id = state.destId;
  tpl.resolved_target_id = state.destId;
  tpl.target_ok = true;
  tpl.target_name = G.qnDest.destOf(state.data, state.destId).name;
  renderChips();
  G.qnDraft.flash('已记住目标位置', 1400);
}

/* ---------------- 表单与草稿 ---------------- */
function onInput() {
  state.body = refs().text.value;
  state.title = refs().title.value;
  clearArm();
  G.qnDraft.schedule(state);
  updateOk();
}

function updateOk() {
  refs().ok.disabled = state.busy || !state.tplId || !G.qnDraft.isDirty(state);
  renderHint();
}

function renderHintText() {
  if (state.armed) {
    const tpl = findTpl(state.armed);
    return `正文已有内容，再点一次${tpl ? `「${tpl.name}」` : ''}会替换`;
  }
  return G.qnDraft.isDirty(state) ? 'Ctrl+Enter 记录 · Esc 关闭' : '写点什么就能记录 · Ctrl+Enter';
}

function renderHint() {
  if (refs().hint) refs().hint.textContent = renderHintText();
}

function syncDom() {
  refs().text.disabled = !state.tplId;
  refs().text.value = state.body;
  refs().title.value = state.title;
  renderChips();
  G.qnDest.render(state, refs());
  renderHint();
}

/* ---------------- 提交 ---------------- */
async function submit() {
  if (refs().ok.disabled || state.busy) return;
  state.busy = true;
  updateOk();
  const payload = {
    template_id: state.tplId,
    title: refs().title.value.trim(),
    body: refs().text.value,
    parent_id: state.destId,
  };
  const res = await api.quickNoteSubmit(payload).catch(() => null);
  state.busy = false;
  if (!res) return updateOk();
  const hint = res.fallback ? '（原目标不可用，已自动调整）' : '';
  close();
  G.qnDraft.clear();
  resetState();
  toast(`已记录到「${res.destination}」${hint}`);
  refreshLibrary();
}

function resetState() {
  state.tplId = '';
  state.destId = null;
  state.body = '';
  state.title = '';
  state.skeleton = '';
  state.armed = null;
  if (refs().text) refs().text.value = '';
  if (refs().title) refs().title.value = '';
  G.qnDraft.setText('草稿自动保存');
}

async function refreshLibrary() {
  try {
    await G.appdata.reloadTree();
    G.appside.renderTree();
    G.appdata.loadStats();
  } catch (err) {
    console.warn('[quicknote] 刷新列表失败', err);
  }
}

G.qnKeys.bind({
  isOpen: () => state.open,
  close,
  canSubmit: () => !refs().ok.disabled,
  submit,
});

G.quicknote = { open, close, isOpen: () => state.open };
})(window.Garden);
