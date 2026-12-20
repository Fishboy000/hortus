window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 关于 → 检查更新（只在安卓壳里生效：window.HortusNative 是 MainActivity.kt::NativeBridge 注入的）。
// 流程：读更新地址（壳里 SharedPreferences，默认取构建参数 hortusUpdateUrl）→ 原生后台拉 latest.json →
// 和本机 versionCode 比 → 回传 Garden.update.onResult(json)。有新版时「立即更新」走原生
// downloadAndInstall：App 内后台下载 APK（进度 onProgress）→ 校验包名/版本 → 调系统安装器覆盖安装
// （状态 onInstallState：permission / installer / need_permission / error），装完由系统重启 App。
// 仍保留「用浏览器下载」兜底（openDownload）。

const { el } = G.ui;
let refs = null;
let busy = false;
let installing = false;
let progRefs = null;   // 当前结果卡片里的进度条 / 文案节点
let dlBtn = null;      // 主按钮（立即更新）
let altBtn = null;     // 兜底按钮（用浏览器下载）

function native() {
  return (typeof window !== 'undefined' && window.HortusNative) ? window.HortusNative : null;
}

/* 桌面浏览器 / 没有原生桥：不挂任何东西 */
function mount(host) {
  const br = native();
  if (!br || refs || !host) return;
  const wrap = el('div', 'set-group upd-group');
  wrap.appendChild(el('div', 'set-label', '更新'));

  const row = el('div', 'upd-row');
  const input = el('input', 'upd-url');
  input.type = 'url';
  input.setAttribute('inputmode', 'url');
  input.setAttribute('spellcheck', 'false');
  input.setAttribute('autocomplete', 'off');
  input.placeholder = 'https://…/latest.json';
  input.value = br.updateUrl() || '';
  input.addEventListener('change', () => saveUrl(input.value));
  row.appendChild(input);
  wrap.appendChild(row);
  wrap.appendChild(el('div', 'set-hint',
    '填一份 latest.json 的地址（http/https），改完自动记住。清单字段：versionCode、versionName、url（必填），'
    + 'notes、size（可选）。'));

  const actions = el('div', 'upd-actions');
  const btn = el('button', 'btn btn-primary upd-check', '检查更新');
  btn.type = 'button';
  btn.addEventListener('click', () => check(input));
  actions.appendChild(btn);
  wrap.appendChild(actions);

  const result = el('div', 'upd-result');
  result.hidden = true;
  wrap.appendChild(result);

  host.appendChild(wrap);
  refs = { br, input, btn, result };
}

function saveUrl(value) {
  const url = String(value || '').trim();
  if (refs) refs.br.setUpdateUrl(url);
  return url;
}

function check(input) {
  if (!refs || busy) return;
  const url = saveUrl(input ? input.value : refs.input.value);
  if (!url) {
    showResult('error', '先填更新地址（指向 latest.json 的链接）。');
    if (refs.input.focus) refs.input.focus();
    return;
  }
  if (!/^https?:\/\//i.test(url)) {
    showResult('error', '更新地址要以 http:// 或 https:// 开头。');
    return;
  }
  busy = true;
  refs.btn.disabled = true;
  refs.btn.textContent = '检查中…';
  showResult('info', '正在请求更新清单…');
  try {
    refs.br.checkUpdate();
  } catch (e) {
    finish();
    showResult('error', '调不起原生检查：' + (e && e.message ? e.message : e));
  }
}

function finish() {
  busy = false;
  if (!refs) return;
  refs.btn.disabled = false;
  refs.btn.textContent = '检查更新';
}

function resetInstall() {
  installing = false;
  progRefs = null;
  dlBtn = null;
  altBtn = null;
}

function showResult(kind, text) {
  if (!refs) return;
  resetInstall();
  const box = refs.result;
  box.className = 'upd-result is-' + kind;
  box.hidden = false;
  box.innerHTML = '';
  box.appendChild(el('div', 'upd-msg', text));
}

/* 壳里回调：raw 是 JSON 字符串（status: new / latest / error） */
function onResult(raw) {
  if (!refs) return;
  finish();
  let data = null;
  try { data = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e) { data = null; }
  if (!data || typeof data !== 'object') {
    showResult('error', '更新检查返回了看不懂的内容。');
    return;
  }
  if (data.status === 'error') {
    showResult('error', data.message || '检查更新失败');
    return;
  }
  if (data.status === 'latest') {
    showResult('ok', '已是最新版本：' + verLabel(data.current, data.currentCode) + '。');
    return;
  }
  if (data.status === 'new') renderNew(data);
  else showResult('error', '更新检查返回了未知状态。');
}

function renderNew(data) {
  resetInstall();
  const box = refs.result;
  box.className = 'upd-result is-new';
  box.hidden = false;
  box.innerHTML = '';
  box.appendChild(el('div', 'upd-result-t', '发现新版本 ' + verLabel(data.versionName, data.versionCode)));
  const meta = ['当前 ' + verLabel(data.current, data.currentCode)];
  if (data.size > 0) meta.push('安装包 ' + fmtSize(data.size));
  box.appendChild(el('div', 'upd-meta', meta.join(' · ')));
  if (data.notes) box.appendChild(el('div', 'upd-notes', String(data.notes)));
  if (!data.url) return;

  const canInApp = typeof refs.br.downloadAndInstall === 'function';
  dlBtn = el('button', 'btn btn-primary upd-dl', canInApp ? '立即更新' : '打开下载链接');
  dlBtn.type = 'button';
  dlBtn.addEventListener('click', () => {
    if (canInApp) startInstall(data);
    else openDownload(data.url);
  });
  box.appendChild(dlBtn);

  if (canInApp) {
    altBtn = el('button', 'btn upd-alt', '用浏览器下载');
    altBtn.type = 'button';
    altBtn.addEventListener('click', () => openDownload(data.url));
    box.appendChild(altBtn);
    box.appendChild(el('div', 'set-hint',
      '点「立即更新」在 App 内下载并调起系统安装页，确认「更新 / 安装」即可覆盖升级（笔记与权限都会保留），装完自动重新打开。'));
  } else {
    box.appendChild(el('div', 'set-hint', '下载完点开 APK 直接覆盖安装，笔记数据与已授的权限都会保留。'));
  }

  const prog = el('div', 'upd-progress');
  prog.hidden = true;
  const track = el('div', 'upd-progress-track');
  const bar = el('div', 'upd-progress-fill');
  const label = el('div', 'upd-progress-text');
  track.appendChild(bar);
  prog.appendChild(track);
  prog.appendChild(label);
  box.appendChild(prog);
  progRefs = { prog, bar, label };
}

/* 点「立即更新」：交给原生下载 + 校验 + 调系统安装器 */
function startInstall(data) {
  if (!refs || installing) return;
  if (!data || !data.url) return;
  if (typeof refs.br.downloadAndInstall !== 'function') {
    openDownload(data.url);
    return;
  }
  installing = true;
  if (dlBtn) { dlBtn.disabled = true; dlBtn.textContent = '准备下载…'; }
  showProgress(0, 0, '正在连接下载…');
  try {
    refs.br.downloadAndInstall(data.url, Number(data.versionCode) || 0);
  } catch (e) {
    failInstall('调不起应用内更新：' + (e && e.message ? e.message : e));
  }
}

function showProgress(done, total, text, kind) {
  if (!progRefs) return;
  progRefs.prog.hidden = false;
  const pct = total > 0 ? Math.min(100, Math.round(done * 100 / total)) : 0;
  progRefs.bar.style.width = total > 0 ? pct + '%' : (done > 0 ? '35%' : '0%');
  progRefs.label.className = 'upd-progress-text' + (kind ? ' is-' + kind : '');
  progRefs.label.textContent = text || '';
}

/* 壳里回调：下载进度（字节） */
function onProgress(done, total) {
  if (!installing) return;
  const cur = Math.max(0, Number(done) || 0);
  const tot = Math.max(0, Number(total) || 0);
  if (tot > 0) {
    const pct = Math.min(100, Math.round(cur * 100 / tot));
    showProgress(cur, tot, '正在下载 ' + fmtSize(cur) + ' / ' + fmtSize(tot) + '（' + pct + '%）');
    if (dlBtn) dlBtn.textContent = '下载中 ' + pct + '%';
  } else {
    showProgress(cur, 0, '正在下载 ' + fmtSize(cur));
    if (dlBtn) dlBtn.textContent = '下载中…';
  }
}

/* 壳里回调：安装阶段（state + 说明） */
function onInstallState(state, message) {
  if (!refs) return;
  const msg = message ? String(message) : '';
  if (state === 'downloading') {
    if (installing) showProgress(0, 0, msg || '正在下载更新包…');
    return;
  }
  if (state === 'ready') {
    showProgress(1, 1, msg || '下载完成，校验通过');
    return;
  }
  if (state === 'permission') {
    showProgress(1, 1, msg || '请在系统设置里允许安装应用，返回后继续。', 'warn');
    if (dlBtn) { dlBtn.disabled = true; dlBtn.textContent = '等待授权…'; }
    return;
  }
  if (state === 'installer') {
    installing = false;
    showProgress(1, 1, msg || '已打开系统安装页，点「更新 / 安装」即可。');
    if (dlBtn) { dlBtn.disabled = false; dlBtn.textContent = '再次更新'; }
    return;
  }
  if (state === 'need_permission') {
    installing = false;
    showProgress(0, 0, msg || '还没开启安装权限，点「立即更新」重试。', 'warn');
    if (dlBtn) { dlBtn.disabled = false; dlBtn.textContent = '立即更新'; }
    return;
  }
  failInstall(msg || '更新失败');
}

function failInstall(text) {
  installing = false;
  if (dlBtn) { dlBtn.disabled = false; dlBtn.textContent = '立即更新'; }
  if (progRefs) showProgress(0, 0, text, 'error');
  else showResult('error', text);
}

function openDownload(url) {
  if (!refs) return false;
  const ok = !!refs.br.openUrl(url);
  if (!ok) showResult('error', '打不开下载链接，请手动复制到浏览器：' + url);
  return ok;
}

function verLabel(name, code) {
  const n = name ? 'v' + name : '';
  const c = (code === undefined || code === null) ? '' : '版本码 ' + code;
  if (n && c) return n + '（' + c + '）';
  return n || c || '未知版本';
}

function fmtSize(n) {
  const bytes = Number(n) || 0;
  if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + ' MB';
  if (bytes >= 1024) return Math.round(bytes / 1024) + ' KB';
  return bytes + ' B';
}

G.update = { mount, check, onResult, openDownload, startInstall, onProgress, onInstallState, verLabel, fmtSize };
})(window.Garden);