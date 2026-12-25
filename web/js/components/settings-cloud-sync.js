window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 数据与备份 → 云端同步（WebDAV 加密中转）：两台设备各连各的网也能同步。
// 快照在本机用同步口令派生的密钥加密后放进自己的 WebDAV 目录；网盘只看到密文。
// 状态区可随时刷新；表单不随状态刷新重建，密码与口令只提交不回落。
const { el, toast } = G.ui;
const { group, kvRow } = G.settingsDataParts;
const URL_KEY = 'hortus-cloud-url';
const USER_KEY = 'hortus-cloud-user';
let seq = 0;
let busy = false;

const cloudApi = () => G.api.api;
const load = () => (cloudApi().cloudStatus ? cloudApi().cloudStatus().catch(() => null) : Promise.resolve(null));

function group_() {
  const wrap = group('云端同步（WebDAV 加密中转）', '');
  const box = el('div', 'cloud-box');
  const status = el('div', 'cloud-status');
  status.appendChild(el('div', 'sync-note', '正在读取云端同步状态…'));
  box.appendChild(status);
  const cols = buildForm(box, wrap);
  box.appendChild(el('div', 'sync-note',
    '只同步节点与正文；同步口令两台设备一致，遗忘无法找回。'));
  wrap.appendChild(box);
  load().then((st) => { if (status.isConnected) paintStatus(status, st, box); });
  return wrap;
}

function buildForm(box, wrap) {
  const form = el('div', 'sync-form cloud-form');
  const url = makeInput('text', 'WebDAV 地址，例如 https://dav.jianguoyun.com/dav/我的坚果云/');
  const user = makeInput('text', '网盘账号（登录邮箱）');
  const pass = makeInput('password', '应用密码（不是登录密码）');
  const phrase = makeInput('password', '同步口令（至少 6 位，两台设备必须一致）');
  url.value = localStorage.getItem(URL_KEY) || '';
  user.value = localStorage.getItem(USER_KEY) || '';
  [url, user, pass, phrase].forEach((input) => form.appendChild(input));
  const delayRow = el('div', 'sync-delay-row');
  const delay = makeInput('number', '默认 15');
  delay.className += ' cloud-delay-input';
  delay.min = '0';
  delay.max = '1440';
  delay.step = '1';
  delay.title = '最后一次改动后静默等待多少分钟再上传云端；默认 15，0 表示改后立即上传，范围 0–1440';
  const delaySave = button('btn cloud-delay-save', '保存延迟');
  delayRow.appendChild(el('span', 'sync-delay-label', '自动同步延迟（分钟，0 = 立即）'));
  delayRow.appendChild(delay);
  delayRow.appendChild(delaySave);
  form.appendChild(delayRow);
  const actions = el('div', 'sync-actions');
  const save = button('btn', '保存配置');
  const saveSync = button('btn fill-up-btn', '保存并同步');
  const now = button('btn cloud-now', '立即同步');
  const cols = { url, user, pass, phrase, delay, delaySave, now, wrap };
  save.addEventListener('click', () => saveConfig(cols, false));
  saveSync.addEventListener('click', () => saveConfig(cols, true));
  delaySave.addEventListener('click', () => saveDelay(cols));
  now.addEventListener('click', () => syncNow(cols));
  actions.appendChild(save);
  actions.appendChild(saveSync);
  actions.appendChild(now);
  box.appendChild(form);
  box.appendChild(actions);
  return cols;
}

function makeInput(type, placeholder) {
  const input = el('input', 'sync-input');
  input.type = type;
  input.placeholder = placeholder;
  input.autocomplete = 'off';
  input.spellcheck = false;
  return input;
}

function button(cls, text) {
  const btn = el('button', cls, text);
  btn.type = 'button';
  return btn;
}

function refresh(host) {
  const box = host && host.querySelector ? host.querySelector('.cloud-box') : null;
  const status = box && box.querySelector('.cloud-status');
  if (!status) return;
  const token = ++seq;
  load().then((st) => { if (token === seq && status.isConnected) paintStatus(status, st, box); });
}

function fillRemembered(box, st) {
  const url = box.querySelector('.cloud-form .sync-input:nth-child(1)');
  const user = box.querySelector('.cloud-form .sync-input:nth-child(2)');
  const delay = box.querySelector('.cloud-delay-input');
  if (url && !url.value && st.url) url.value = st.url;
  if (user && !user.value && st.user) user.value = st.user;
  if (delay && document.activeElement !== delay) {
    delay.value = String(st.delay_minutes === undefined ? 15 : st.delay_minutes);
  }
}

function formatDue(ms) {
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function cloudTimingText(st, delay, dueAt) {
  const pendingText = st.pending
    ? (st.auto_sync
      ? (delay === 0 ? '有改动待上传（立即）' : `有改动待上传（约 ${delay} 分钟后）`)
      : '有改动待上传（已暂停）')
    : '无';
  let nextText = '—';
  if (st.pending && !st.auto_sync) nextText = '已暂停';
  else if (st.pending && delay === 0) nextText = '立即';
  else if (st.pending && dueAt > 0) nextText = formatDue(dueAt);
  else if (st.pending) nextText = `约 ${delay} 分钟后`;
  return { pendingText, nextText };
}

function appendCloudError(status, st, box) {
  const err = st.last_error || {};
  if (!err.code) return;
  const row = el('div', 'cloud-error-row');
  row.appendChild(kvRow('最近错误', `${err.message || err.code}${err.at ? '（' + err.at + '）' : ''}`));
  const retry = button('btn cloud-retry', '重试同步');
  retry.addEventListener('click', () => {
    const nowBtn = box && box.querySelector ? box.querySelector('.cloud-now') : null;
    return nowBtn && typeof nowBtn.click === 'function' ? nowBtn.click() : null;
  });
  row.appendChild(retry);
  status.appendChild(row);
}

function paintStatus(status, st, box) {
  status.textContent = '';
  if (!st) {
    status.appendChild(el('div', 'sync-note', '云端同步状态读取失败'));
    return;
  }
  fillRemembered(box, st);
  if (!st.configured) {
    status.appendChild(el('div', 'sync-note', '尚未配置'));
    return;
  }
  const delay = Number.isFinite(Number(st.delay_minutes)) ? Number(st.delay_minutes) : 15;
  const dueAt = (G.settingsSyncAuto && typeof G.settingsSyncAuto.nextUploadAt === 'function')
    ? Number(G.settingsSyncAuto.nextUploadAt()) : 0;
  const timing = cloudTimingText(st, delay, dueAt);
  const kv = el('div', 'kv-list');
  kv.appendChild(kvRow('状态', st.auto_sync
    ? `已配置 · 自动同步开 · 云端延迟 ${delay} 分钟`
    : '已配置 · 自动同步已暂停'));
  kv.appendChild(kvRow('待上传', timing.pendingText));
  kv.appendChild(kvRow('下次上传', timing.nextText));
  kv.appendChild(kvRow('网盘地址', st.url || '—'));
  kv.appendChild(kvRow('账号', st.user || '—'));
  kv.appendChild(kvRow('本机修订', 'r' + (st.rev || 0)));
  const peers = (st.peers || []).join('、');
  kv.appendChild(kvRow('上次同步', st.last_sync ? st.last_sync + (peers ? ' · 对端 ' + peers : '') : '尚未同步'));
  if (st.last_sync) {
    const r = st.last_result || {};
    kv.appendChild(kvRow('上次结果', `新增 ${r.added || 0} · 更新 ${r.updated || 0} · 删除 ${r.deleted || 0}`));
  }
  status.appendChild(kv);
  appendCloudError(status, st, box);
}

function readConfig(cols) {
  return {
    url: (cols.url.value || '').trim(), user: (cols.user.value || '').trim(),
    password: cols.pass.value || '', passphrase: cols.phrase.value || '',
  };
}

function configProblem(cfg, cols) {
  if (!cfg.url) { cols.url.focus(); return '请填写 WebDAV 地址'; }
  if (!cfg.user) { cols.user.focus(); return '请填写网盘账号'; }
  if (!cfg.password) { cols.pass.focus(); return '请填写应用密码'; }
  if (cfg.passphrase.length < 6) { cols.phrase.focus(); return '同步口令至少 6 位'; }
  return '';
}

async function saveDelay(cols) {
  if (busy) return;
  const raw = (cols.delay.value || '').trim();
  const minutes = Number(raw);
  if (raw === '' || !Number.isInteger(minutes) || minutes < 0 || minutes > 1440) {
    toast('延迟请填 0–1440 的整数分钟（默认 15，0 = 立即）');
    cols.delay.focus();
    return;
  }
  if (!cloudApi().cloudSetDelay) { toast('当前版本不支持设置延迟'); return; }
  busy = true;
  cols.delaySave.disabled = true;
  try {
    const st = await cloudApi().cloudSetDelay(minutes);
    cols.delay.value = String((st && st.delay_minutes !== undefined) ? st.delay_minutes : minutes);
    toast(minutes === 0 ? '云端自动同步延迟已设为：改后立即上传' : `云端自动同步延迟已设为 ${minutes} 分钟`);
    if (G.settingsSyncAuto && G.settingsSyncAuto.cloudDelayChanged) {
      await G.settingsSyncAuto.cloudDelayChanged();
    } else if (G.settingsSyncAuto && G.settingsSyncAuto.refreshState) {
      await G.settingsSyncAuto.refreshState();
    }
  } catch (err) {
    // api.call 已 toast 后端原因
  } finally {
    busy = false;
    cols.delaySave.disabled = false;
    refresh(cols.wrap);
  }
}

async function saveConfig(cols, thenSync) {
  if (busy) return;
  const cfg = readConfig(cols);
  const problem = configProblem(cfg, cols);
  if (problem) { toast(problem); return; }
  busy = true;
  try {
    await cloudApi().cloudConfigure(cfg);
  } catch (err) {
    busy = false;
    return;                              // api.call 已 toast 后端给的原因
  }
  localStorage.setItem(URL_KEY, cfg.url);
  localStorage.setItem(USER_KEY, cfg.user);
  cols.pass.value = '';
  cols.phrase.value = '';
  toast('云端同步配置已保存');
  busy = false;
  if (thenSync) await syncNow(cols);
  else refresh(cols.wrap);
}

async function syncNow(cols) {
  if (busy) return;
  if (!cloudApi().cloudSyncHttp) { toast('当前版本不支持云端同步'); return; }
  busy = true;
  cols.now.disabled = true;
  cols.now.textContent = '同步中…';
  try {
    const res = await cloudApi().cloudSyncHttp();
    const s = (res && res.stats) || {};
    toast(`云端同步完成 · 新增 ${s.added || 0} · 更新 ${s.updated || 0} · 删除 ${s.deleted || 0}`
      + (res && res.pushed ? ` · 已上传修订 r${res.rev}` : ' · 无新改动'));
    if (res && res.changed) {
      if (G.app && G.app.flushEditor) await G.app.flushEditor();
      if (G.app && G.app.refreshAfterSync) await G.app.refreshAfterSync();
      else if (G.app && G.app.reloadLibrary) await G.app.reloadLibrary();
    }
  } catch (err) {
    if (err && err.message) toast(err.message);
  } finally {
    busy = false;
    cols.now.disabled = false;
    cols.now.textContent = '立即同步';
    if (G.settingsSyncAuto && G.settingsSyncAuto.refreshState) G.settingsSyncAuto.refreshState();
    refresh(cols.wrap);
  }
}

G.settingsCloudSync = { group: group_, refresh };
})(window.Garden);