window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 快捷记录草稿：只存在 sessionStorage，关程序即失效。
// 只有用户真的改过（标题有字，或正文不是模板骨架）才写，空骨架不占草稿位。

const KEY = 'dg-quicknote';
const DELAY = 260;
const RESTORE_MS = 3200;

let saveEl = null;
let saveTimer = 0;
let flashTimer = 0;

function attach(node) {
  saveEl = node;
}

function setText(text) {
  if (saveEl) saveEl.textContent = text;
}

function flash(text, ms) {
  setText(text);
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => setText('草稿自动保存'), ms);
}

function isDirty(state) {
  return !!(state.title.trim() || (state.body.trim() && state.body !== state.skeleton));
}

function schedule(state) {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => save(state), DELAY);
}

function save(state) {
  try {
    if (!isDirty(state)) {
      sessionStorage.removeItem(KEY);
      setText('草稿自动保存');
      return;
    }
    sessionStorage.setItem(KEY, JSON.stringify({
      v: 1,
      tplId: state.tplId,
      destId: state.destId,
      body: state.body,
      title: state.title,
    }));
    flash('草稿已保存', 1400);
  } catch (err) {
    setText('草稿仅本次有效');
  }
}

function clear() {
  try {
    sessionStorage.removeItem(KEY);
  } catch (err) {
    /* 存储不可用时忽略 */
  }
}

function restore(templates, state) {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return false;
    const draft = JSON.parse(raw);
    if (!draft || (!String(draft.body || '').trim() && !String(draft.title || '').trim())) {
      return false;
    }
    const tpl = templates.find((item) => item.id === draft.tplId) || templates[0];
    state.tplId = tpl.id;
    state.skeleton = tpl.skeleton;
    state.destId = draft.destId;
    state.body = String(draft.body || '');
    state.title = String(draft.title || '');
    flash('已恢复上次草稿', RESTORE_MS);
    return true;
  } catch (err) {
    return false;
  }
}

function isRestored() {
  return !!saveEl && saveEl.textContent === '已恢复上次草稿';
}

G.qnDraft = { attach, setText, flash, isDirty, schedule, save, clear, restore, isRestored };
})(window.Garden);
