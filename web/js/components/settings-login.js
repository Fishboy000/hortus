window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 登录：改密码、换登录壁纸。写入都留在 auth 域（garden.json 顶层键），
// 不混进 settings 白名单；两项统一「下次启动生效」，当前会话不打断。

const { el, toast } = G.ui;
const api = G.api.api;

let refs = {};
let minPassword = 6;
let busy = false;
let gateDisabled = false;
let armed = false;
let armTimer = null;

function mount(host) {
  host.appendChild(passwordGroup());
  host.appendChild(gateGroup());
  host.appendChild(backgroundGroup());
  refresh();
}

/* ---------------- 密码 ---------------- */
function passwordGroup() {
  const wrap = el('div', 'set-group');
  wrap.appendChild(el('div', 'set-label', '登录密码'));
  refs.pwdState = el('div', 'set-hint', '正在读取…');
  wrap.appendChild(refs.pwdState);

  const form = el('div', 'set-login-form');
  refs.old = field(form, '原密码');
  refs.next = field(form, '新密码');
  refs.confirm = field(form, '确认新密码');
  wrap.appendChild(form);

  const bar = el('div', 'set-login-actions');
  const save = el('button', 'btn fill-up-btn');
  save.appendChild(el('span', '', '修改密码'));
  save.type = 'button';
  save.addEventListener('click', change);
  refs.pwdNote = el('span', 'set-hint', '');
  bar.appendChild(save);
  bar.appendChild(refs.pwdNote);
  wrap.appendChild(bar);
  return wrap;
}

function field(parent, label) {
  const row = el('label', 'set-login-row');
  row.appendChild(el('span', 'set-login-key', label));
  const input = el('input', 'set-login-input');
  input.type = 'password';
  input.autocomplete = 'off';
  input.spellcheck = false;
  row.appendChild(input);
  parent.appendChild(row);
  return input;
}

async function change() {
  if (busy) return;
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
  busy = true;
  try {
    await api.authChangePassword(oldPassword, next);
    refs.old.value = '';
    refs.next.value = '';
    refs.confirm.value = '';
    toast('密码已修改，下次启动生效');
    refresh();
  } catch (err) {
    // api.js 已经 toast 过错误，这里不重复弹
  } finally {
    busy = false;
  }
}

/* ---------------- 登录门禁开关 ----------------
   关密码是安全设置的反向动作，误触代价高：第一次点只「上膛」，2.2 秒内再点才写库。
   口令本体留在库里（password_hash / 旧 password 都不动），启用后还是原来那把锁。 */
function gateGroup() {
  const wrap = el('div', 'set-group');
  wrap.appendChild(el('div', 'set-label', '登录门禁'));
  refs.gateState = el('div', 'set-hint', '正在读取…');
  wrap.appendChild(refs.gateState);
  const bar = el('div', 'set-login-actions');
  refs.gateBtn = el('button', 'btn', '关闭密码');
  refs.gateBtn.type = 'button';
  refs.gateBtn.addEventListener('click', toggleGate);
  bar.appendChild(refs.gateBtn);
  wrap.appendChild(bar);
  return wrap;
}

function disarm() {
  armed = false;
  if (armTimer) { clearTimeout(armTimer); armTimer = null; }
  if (refs.gateBtn) refs.gateBtn.textContent = gateDisabled ? '启用密码' : '关闭密码';
}

async function toggleGate() {
  if (busy) return;
  if (gateDisabled) { await writeGate(false); return; }
  if (!armed) {
    armed = true;
    refs.gateBtn.textContent = '再点一次确认关闭';
    armTimer = setTimeout(disarm, 2200);
    return;
  }
  disarm();
  await writeGate(true);
}

async function writeGate(disabled) {
  busy = true;
  try {
    await api.authSetDisabled(disabled);
    toast(disabled ? '密码已关闭，下次启动直接进入' : '密码已启用，下次启动需要输入');
    refresh();
  } catch (err) {
    // api.js 已统一提示
  } finally {
    busy = false;
  }
}

/* ---------------- 登录背景图 ---------------- */
function previewBox() {
  const preview = el('div', 'set-login-preview');
  refs.thumb = el('img', 'set-login-thumb');
  refs.thumb.alt = '登录背景预览';
  refs.empty = el('span', 'set-login-empty', '未设置，使用默认渐变');
  preview.appendChild(refs.thumb);
  preview.appendChild(refs.empty);
  return preview;
}

function backgroundGroup() {
  const wrap = el('div', 'set-group');
  wrap.appendChild(el('div', 'set-label', '登录背景图'));
  refs.bgState = el('div', 'set-hint', '正在读取…');
  wrap.appendChild(refs.bgState);
  wrap.appendChild(previewBox());
  wrap.appendChild(bgActions());
  return wrap;
}

function bgActions() {
  const bar = el('div', 'set-login-actions');
  const pick = el('button', 'btn', '更换');
  pick.type = 'button';
  refs.file = el('input');
  refs.file.type = 'file';
  refs.file.accept = 'image/*';
  refs.file.hidden = true;
  pick.addEventListener('click', () => refs.file.click());
  refs.file.addEventListener('change', upload);
  const clear = el('button', 'btn', '恢复默认');
  clear.type = 'button';
  clear.addEventListener('click', clearBg);
  bar.appendChild(pick);
  bar.appendChild(clear);
  bar.appendChild(refs.file);
  return bar;
}

async function upload() {
  const file = refs.file.files && refs.file.files[0];
  if (!file || busy) return;
  busy = true;
  try {
    toast('上传中…');
    const data = await api.uploadLoginBackground(file);
    await api.authSetBackground({ path: data.path });
    toast('登录背景已更新，下次启动生效');
    refresh();
  } catch (err) {
    // 同上：api.js 统一提示
  } finally {
    refs.file.value = '';
    busy = false;
  }
}

async function clearBg() {
  if (busy) return;
  busy = true;
  try {
    await api.authSetBackground({ path: '' });
    toast('已恢复默认背景，下次启动生效');
    refresh();
  } catch (err) {
    // 同上
  } finally {
    busy = false;
  }
}

/* ---------------- 状态同步 ---------------- */
async function refresh() {
  const st = await api.authStatus();
  if (!st) return;
  minPassword = Number(st.min_password) || 6;
  gateDisabled = st.disabled === true;
  disarm();
  refs.gateState.textContent = gateDisabled
    ? '已关闭：下次启动直接进入。密码仍保留，随时可启用。'
    : '已启用：下次启动需要输入密码。';
  refs.pwdState.textContent = st.password_configured
    ? '已设置自定义密码。改完当前会话照常用，下次启动用新密码。'
    : '当前是初始密码。设置后下次启动生效。';
  refs.pwdNote.textContent = `至少 ${minPassword} 位`;
  refs.bgState.textContent = st.has_background
    ? '已设置。更换后下次启动生效。'
    : '未设置，登录页使用默认渐变。';
  if (!st.has_background) { noThumb(); return; }
  const data = await api.authBackground();
  const uri = data && data.uri;
  if (!uri) { noThumb(); return; }
  refs.empty.hidden = true;
  refs.thumb.hidden = false;
  if (refs.thumb.getAttribute('src') !== uri) refs.thumb.src = uri;
}

function noThumb() {
  refs.thumb.removeAttribute('src');
  refs.thumb.hidden = true;
  refs.empty.hidden = false;
}

G.settings.register({ id: 'login', label: '登录', mount, refresh });
})(window.Garden);
