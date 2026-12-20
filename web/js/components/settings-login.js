window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 登录页：只负责登录背景图。
// 登录密码与门禁已经搬到「安全与加密」，这里不再挂第二份凭据表单。

const { el, toast } = G.ui;
const api = G.api.api;

let refs = {};
let busy = false;

function mount(host) {
  refs = {};
  host.appendChild(backgroundGroup());
  refresh();
}

function previewBox() {
  const preview = el('div', 'set-login-preview');
  refs.thumb = el('img', 'set-login-thumb');
  refs.thumb.alt = '登录背景预览';
  refs.thumb.hidden = true;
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
    // api.js 已统一提示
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

async function refresh() {
  const st = await api.authStatus();
  if (!st || !refs.bgState) return;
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

G.settings.register({ id: 'login', label: '登录页', mount, refresh });
})(window.Garden);