window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 安全与加密：登录门禁、笔记加密、恢复码。
// 原则：状态先行，动作紧随；表单默认收起，点「修改」才展开；不堆卡片。

const { el, clear, toast } = G.ui;
const api = G.api.api;

let refs = {};
let minPassword = 6;
let gateDisabled = false;
let gateArmed = false;
let gateTimer = null;
let pwdOpen = false;
let authBusy = false;
let secState = null;
let secBusy = false;
let recoveryArmed = false;
let recoveryTimer = null;
let discardBtn = null;
let discardArmed = false;
let discardTimer = null;
let subscribed = false;

function mount(host) {
  refs = {};
  host.appendChild(loginGroup());
  host.appendChild(encryptionGroup());
  if (!subscribed && G.bus && G.bus.bus) {
    G.bus.bus.on('encryption:changed', () => {
      if (refs.encState) refreshEncryption();
    });
    subscribed = true;
  }
  refresh();
}

function action(text, handler, cls) {
  const btn = el('button', 'btn sm' + (cls ? ' ' + cls : ''));
  btn.type = 'button';
  btn.textContent = text;
  btn.addEventListener('click', handler);
  return btn;
}

/* ---------------- 登录门禁 ---------------- */
function loginGroup() {
  const wrap = el('div', 'set-group');
  const head = el('div', 'set-row');
  const info = el('div', 'sec-info');
  info.appendChild(el('div', 'set-label', '登录门禁'));
  refs.gateState = el('div', 'set-hint', '正在读取…');
  info.appendChild(refs.gateState);
  refs.gateBadge = el('span', 'badge', '…');
  head.appendChild(info);
  head.appendChild(refs.gateBadge);
  wrap.appendChild(head);

  const bar = el('div', 'sec-actions');
  refs.pwdBtn = action('修改登录密码', togglePassword);
  refs.gateBtn = action('关闭密码', toggleGate);
  bar.appendChild(refs.pwdBtn);
  bar.appendChild(refs.gateBtn);
  wrap.appendChild(bar);

  refs.pwdForm = passwordForm();
  wrap.appendChild(refs.pwdForm);
  return wrap;
}

function passwordForm() {
  const form = el('div', 'sec-form');
  form.hidden = true;
  refs.old = field(form, '原密码', 'current-password');
  refs.next = field(form, '新密码', 'new-password');
  refs.confirm = field(form, '确认新密码', 'new-password');
  const foot = el('div', 'sec-form-foot');
  refs.pwdNote = el('span', 'set-hint', '');
  const save = action('保存新密码', changePassword, 'btn-primary');
  const cancel = action('取消', closePassword);
  foot.appendChild(refs.pwdNote);
  foot.appendChild(cancel);
  foot.appendChild(save);
  form.appendChild(foot);
  form.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && event.target.tagName === 'INPUT') {
      event.preventDefault();
      changePassword();
    }
  });
  return form;
}

function field(parent, label, autocomplete) {
  const row = el('label', 'sec-field');
  row.appendChild(el('span', 'sec-key', label));
  const input = el('input', 'sec-input');
  input.type = 'password';
  input.autocomplete = autocomplete || 'off';
  input.spellcheck = false;
  row.appendChild(input);
  parent.appendChild(row);
  return input;
}

function togglePassword() {
  if (pwdOpen) { closePassword(); return; }
  pwdOpen = true;
  refs.pwdForm.hidden = false;
  refs.pwdBtn.hidden = true;
  refs.pwdNote.textContent = `至少 ${minPassword} 位，修改后下次启动生效`;
  refs.old.focus();
}

function closePassword() {
  pwdOpen = false;
  refs.pwdForm.hidden = true;
  refs.pwdBtn.hidden = false;
  refs.old.value = '';
  refs.next.value = '';
  refs.confirm.value = '';
}

async function changePassword() {
  if (authBusy) return;
  const oldPassword = refs.old.value;
  const next = refs.next.value;
  if (!oldPassword.trim()) { toast('请输入原密码'); refs.old.focus(); return; }
  if (!next.trim()) { toast('请输入新密码'); refs.next.focus(); return; }
  if (next !== refs.confirm.value) { toast('两次输入的新密码不一致'); refs.confirm.focus(); return; }
  if (next.trim().length < minPassword) {
    toast(`新密码至少 ${minPassword} 位`);
    refs.next.focus();
    return;
  }
  authBusy = true;
  try {
    await api.authChangePassword(oldPassword, next);
    closePassword();
    toast('密码已修改，下次启动生效');
    refreshAuth();
  } catch (err) {
    // api.js 已统一提示
  } finally {
    authBusy = false;
  }
}

function disarmGate() {
  gateArmed = false;
  if (gateTimer) { clearTimeout(gateTimer); gateTimer = null; }
  if (!refs.gateBtn) return;
  refs.gateBtn.classList.remove('btn-danger');
  refs.gateBtn.textContent = gateDisabled ? '启用密码' : '关闭密码';
}

async function toggleGate() {
  if (authBusy) return;
  if (gateDisabled) { await writeGate(false); return; }
  if (!gateArmed) {
    gateArmed = true;
    refs.gateBtn.textContent = '再点一次确认关闭';
    refs.gateBtn.classList.add('btn-danger');
    gateTimer = setTimeout(disarmGate, 2200);
    return;
  }
  disarmGate();
  await writeGate(true);
}

async function writeGate(disabled) {
  authBusy = true;
  try {
    await api.authSetDisabled(disabled);
    toast(disabled ? '密码已关闭，下次启动直接进入' : '密码已启用，下次启动需要输入');
    refreshAuth();
  } catch (err) {
    // api.js 已统一提示
  } finally {
    authBusy = false;
  }
}

async function refreshAuth() {
  const st = await api.authStatus();
  if (!st || !refs.gateState) return;
  minPassword = Number(st.min_password) || 6;
  gateDisabled = st.disabled === true;
  disarmGate();
  refs.gateState.textContent = gateDisabled
    ? '下次启动直接进入，密码仍保留。'
    : '下次启动需要输入登录密码。';
  refs.gateBadge.textContent = gateDisabled ? '已关闭' : '已开启';
  refs.pwdNote.textContent = `至少 ${minPassword} 位，修改后下次启动生效`;
}

/* ---------------- 笔记加密 ---------------- */
function encryptionGroup() {
  const wrap = el('div', 'set-group');
  const head = el('div', 'set-row');
  const info = el('div', 'sec-info');
  info.appendChild(el('div', 'set-label', '笔记加密'));
  refs.encState = el('div', 'set-hint', '正在读取…');
  info.appendChild(refs.encState);
  refs.encBadge = el('span', 'badge', '…');
  head.appendChild(info);
  head.appendChild(refs.encBadge);
  wrap.appendChild(head);

  refs.encActions = el('div', 'sec-actions');
  wrap.appendChild(refs.encActions);

  refs.recoveryRow = el('div', 'sec-recovery');
  const recoveryInfo = el('div', 'sec-info');
  recoveryInfo.appendChild(el('div', 'sec-recovery-label', '恢复码'));
  refs.recoveryHint = el('div', 'set-hint', '正在读取…');
  recoveryInfo.appendChild(refs.recoveryHint);
  refs.recoveryBtn = action('生成恢复码', toggleRecovery);
  refs.recoveryRow.appendChild(recoveryInfo);
  refs.recoveryRow.appendChild(refs.recoveryBtn);
  wrap.appendChild(refs.recoveryRow);
  return wrap;
}

async function refreshEncryption() {
  if (!G.encryption) return;
  const data = await G.encryption.refresh();
  if (!data) return;
  secState = data;
  paintEncryption();
}

function encryptionStateText(s, count, empty) {
  if (!s.configured) return '尚未设置主密码。设置后才能加密笔记。';
  if (s.recovery_pending) return '已用恢复码解锁。请设置新主密码，旧密码与旧码将失效。';
  if (s.unlocked) {
    return empty
      ? '主密码已设置，当前没有加密笔记。锁定后可清除这段未使用的加密设置。'
      : `已加密 ${count} 篇，当前会话可读；锁定后需重新输入主密码。`;
  }
  return empty
    ? '主密码已设置，当前没有加密笔记。如果这不是你设置的，可以清除这段未使用的加密设置。'
    : `已加密 ${count} 篇，正文不可读。`;
}

function paintEncryptionActions(s, empty) {
  clear(refs.encActions);
  discardBtn = null;
  if (!s.configured) {
    refs.encActions.appendChild(action('设置主密码', doSetup, 'btn-primary'));
  } else if (s.recovery_pending) {
    refs.encActions.appendChild(action('设置新主密码', doReset, 'btn-primary'));
  } else if (!s.unlocked) {
    if (empty) {
      refs.encActions.appendChild(action('修改主密码', doChange));
      discardBtn = action('清除未使用的加密设置', toggleDiscard, 'btn-danger');
      refs.encActions.appendChild(discardBtn);
    } else {
      refs.encActions.appendChild(action('解锁', doUnlock, 'btn-primary'));
      if (s.has_recovery) {
        refs.encActions.appendChild(action('用恢复码解锁', doRecoveryUnlock));
      }
    }
  } else {
    refs.encActions.appendChild(action('修改主密码', doChange));
    refs.encActions.appendChild(action('立即锁定', doLock));
  }
}

function paintEncryption() {
  const s = secState;
  if (!s) return;
  if (discardTimer) { clearTimeout(discardTimer); discardTimer = null; }
  discardArmed = false;
  const count = Number(s.encrypted_nodes) || 0;
  const empty = count === 0;

  refs.encBadge.textContent = !s.configured ? '未设置'
    : (s.recovery_pending ? '待重设' : (s.unlocked ? '已解锁' : '已锁定'));
  refs.encState.textContent = encryptionStateText(s, count, empty);
  paintEncryptionActions(s, empty);

  refs.recoveryRow.hidden = !s.configured;
  if (!s.configured) return;
  disasterRecoveryText(s);
  if (discardBtn) discardBtn.textContent = discardArmed
    ? '再点一次确认清除'
    : '清除未使用的加密设置';
}

function disasterRecoveryText(s) {
  refs.recoveryHint.textContent = s.has_recovery
    ? '已设置。忘记主密码时用它解锁。'
    : '未设置。忘记主密码将无法解密。';
  disarmRecovery();
  refs.recoveryBtn.disabled = !s.unlocked || s.recovery_pending;
  refs.recoveryBtn.title = s.recovery_pending
    ? '先设置新主密码'
    : (s.unlocked ? '' : '解锁后可生成恢复码');
}

function disarmDiscard() {
  discardArmed = false;
  if (discardTimer) { clearTimeout(discardTimer); discardTimer = null; }
  if (!discardBtn || !discardBtn.isConnected) return;
  discardBtn.classList.remove('btn-danger');
  discardBtn.textContent = '清除未使用的加密设置';
}

async function toggleDiscard() {
  if (secBusy || !secState || secState.unlocked || Number(secState.encrypted_nodes) > 0) return;
  if (!discardArmed) {
    discardArmed = true;
    discardBtn.textContent = '再点一次确认清除';
    discardTimer = setTimeout(disarmDiscard, 3000);
    return;
  }
  disarmDiscard();
  await runSec(async () => {
    await api.encryptionDiscardUnused();
    toast('已清除未使用的加密设置');
  });
}

function recoveryLabel() {
  return secState && secState.has_recovery ? '重置恢复码' : '生成恢复码';
}

function disarmRecovery() {
  recoveryArmed = false;
  if (recoveryTimer) { clearTimeout(recoveryTimer); recoveryTimer = null; }
  if (!refs.recoveryBtn) return;
  refs.recoveryBtn.classList.remove('btn-danger');
  refs.recoveryBtn.textContent = recoveryLabel();
}

async function toggleRecovery() {
  if (secBusy || !secState || !secState.unlocked || secState.recovery_pending) return;
  if (secState.has_recovery && !recoveryArmed) {
    recoveryArmed = true;
    refs.recoveryBtn.textContent = '再点一次确认重置';
    refs.recoveryBtn.classList.add('btn-danger');
    recoveryTimer = setTimeout(disarmRecovery, 2500);
    return;
  }
  disarmRecovery();
  await doNewRecovery();
}

async function runSec(task) {
  if (secBusy) return;
  secBusy = true;
  try {
    await task();
  } finally {
    secBusy = false;
    refreshEncryption();
  }
}

function doSetup() { return runSec(() => G.encryption.promptSetup()); }
function doUnlock() { return runSec(() => G.encryption.promptUnlock()); }
function doRecoveryUnlock() { return runSec(() => G.encryption.promptRecoveryUnlock()); }
function doReset() { return runSec(() => G.encryption.promptReset()); }
function doChange() { return runSec(() => G.encryption.promptChange()); }
function doLock() { return runSec(() => G.encryption.lockNow()); }
function doNewRecovery() { return runSec(() => G.encryption.promptNewRecovery()); }

/* ---------------- 入口 ---------------- */
async function refresh() {
  await Promise.allSettled([refreshAuth(), refreshEncryption()]);
}

G.settings.register({ id: 'security', label: '安全与加密', mount, refresh });
})(window.Garden);