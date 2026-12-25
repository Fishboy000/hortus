window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 互联同步自动触发：LAN 直连优先（配对成功后回前台 / 本地改动停顿 3 秒 / 每 45 秒轻量比对）；
// 云端（WebDAV 加密中转）：LAN 优先，不跟 LAN 抢跑；从最后一次本地改动起静默等待用户设定的延迟
// （默认 15 分钟，期间有新改动重新计时）再上传；启动/回前台只做一次轻量云端修订号检查，
// 有对端新修订才下载解密合并，无变化直接跳过（不做常驻云端轮询）。关闭软件时的兜底由后端
// lifecycle 调用 cloud.flush_on_exit 完成（有 pending 才传，最多等 4 秒）。手动「立即同步」
// 走设置页，不受延迟限制。发起前先 flush 未保存编辑，同步后只刷新数据与当前正文；失败静默，
// 只有配对码/云端口令失效才提示。
const EDIT_DELAY = 3000;
const POLL_MS = 45000;
const MOBILE_POLL_MS = 8000;
const CLOUD_DELAY_MIN = 15;
const CLOUD_DELAY_MAX = 1440;
const CLOUD_BUSY_RETRY_MS = 5000;
let started = false;
let busy = false;
let state = { enabled: false, paired: false, auto_sync: false };
let cloud = { configured: false, auto_sync: false, pending: false, delay_minutes: CLOUD_DELAY_MIN };
let cloudToast = false;
let editTimer = 0;
let cloudTimer = 0;
let cloudDueAt = 0;
let pollTimer = 0;
let bootTimer = 0;
let bootFired = false;
let badToast = false;

function toast(msg) {
  if (G.ui && G.ui.toast) G.ui.toast(msg);
}
function isActive() {
  return state.enabled && state.paired && state.auto_sync;
}
function cloudConfigured() {
  return !!cloud.configured;
}
function cloudActive() {
  return !!cloud.configured && !!cloud.auto_sync;
}
function anyActive() {
  return isActive() || cloudActive();
}
function cloudDelayMinutes() {
  const n = Number(cloud.delay_minutes);
  return Number.isFinite(n) && n >= 0 && n <= CLOUD_DELAY_MAX ? n : CLOUD_DELAY_MIN;
}
function isVisible() {
  return !document.visibilityState || document.visibilityState === 'visible';
}
function isMobileHost() {
  return !!(document.documentElement
    && document.documentElement.getAttribute('data-host') === 'mobile');
}
function applyState(st) {
  if (!st) return;
  state = { enabled: !!st.enabled, paired: !!st.paired, auto_sync: !!st.auto_sync };
  if (isActive()) badToast = false;
}
async function loadState() {
  const cloudP = (G.api.api && typeof G.api.api.cloudStatus === 'function')
    ? G.api.api.cloudStatus().catch(() => null) : Promise.resolve(null);
  try {
    const [st, cs] = await Promise.all([G.api.api.syncStatus(), cloudP]);
    applyState(st);
    if (cs) {
      const oldDelay = cloudDelayMinutes();
      const d = Number(cs.delay_minutes);
      cloud = {
        configured: !!cs.configured,
        auto_sync: !!cs.auto_sync,
        pending: !!cs.pending,
        delay_minutes: Number.isFinite(d) && d >= 0 && d <= CLOUD_DELAY_MAX ? d : CLOUD_DELAY_MIN,
      };
      if (cloudActive()) cloudToast = false;
      if (cloudTimer && cloudDelayMinutes() !== oldDelay) scheduleCloud();
      if (cloudTimer && (!cloud.pending || !cloudActive())) clearCloudTimer();
    }
    return st;
  } catch (e) {
    return null;
  }
}
function panelRefresh() {
  try {
    const panel = document.querySelector('.settings');
    if (panel && G.settingsSync && G.settingsSync.refresh) G.settingsSync.refresh(panel);
    if (panel && G.settingsCloudSync && G.settingsCloudSync.refresh) G.settingsCloudSync.refresh(panel);
  } catch (e) { /* 设置面板未打开 */ }
}
async function flushLocal() {
  try {
    if (G.whiteboard && G.whiteboard.isActive && G.whiteboard.isActive() && G.whiteboard.save) {
      await G.whiteboard.save();
    }
  } catch (e) { /* 白板未打开 */ }
  try {
    if (G.app && G.app.flushEditor) await G.app.flushEditor();
  } catch (e) { /* 编辑器未就绪 */ }
}
function clearCloudTimer() {
  if (cloudTimer) { clearTimeout(cloudTimer); cloudTimer = 0; }
  cloudDueAt = 0;
}
function armCloudTimer(ms) {
  clearCloudTimer();
  if (!started || !cloudActive()) return;
  cloudDueAt = Date.now() + ms;
  cloudTimer = setTimeout(() => { cloudTimer = 0; cloudDueAt = 0; runScheduledCloud(); }, ms);
}
function scheduleCloud() {
  armCloudTimer(cloudDelayMinutes() * 60000);
}
function retryCloudLater() {
  armCloudTimer(CLOUD_BUSY_RETRY_MS);
}
function ensureCloudTimer() {
  if (!cloudTimer && cloudActive() && cloud.pending) scheduleCloud();
}
function scheduleEdit() {
  if (!started) return;
  if (cloudConfigured()) {
    cloud = { ...cloud, pending: true };
    scheduleCloud();
  }
  if (editTimer) return;
  editTimer = setTimeout(() => { editTimer = 0; trigger('edit'); }, EDIT_DELAY);
}
async function refreshAfter() {
  if (G.app && G.app.refreshAfterSync) return G.app.refreshAfterSync();
  if (G.app && G.app.reloadLibrary) return G.app.reloadLibrary();
  return null;
}
function editingNow() {
  const el = document.activeElement;
  const tag = el && el.tagName ? String(el.tagName) : '';
  return /^(INPUT|TEXTAREA)$/.test(tag) || !!(el && el.isContentEditable);
}
async function runLan(opts) {
  const syncAuto = G.api.api.syncAutoHttp || G.api.api.syncAuto;
  const res = await syncAuto(!!opts.force);
  if (!res || res.attempted === false) return res;
  if (res.skipped === 'unchanged') return res;   // 轻量修订号比对：两端都没变，不刷新不读状态
  if (res.ok === false) {
    if (res.error === 'SYNC_BAD_CODE') {
      state = { ...state, auto_sync: false };
      if (!badToast) {
        badToast = true;
        toast('配对码已失效，请重新扫码配对');
      }
    } else if (opts.notify) {
      toast(res.message || '同步失败');
    }
    panelRefresh();
    return res;
  }
  await loadState();
  if (res.changed) await refreshAfter();
  if (opts.notify) {
    const s = res.stats || {};
    toast(`同步完成 · 新增 ${s.added || 0} · 更新 ${s.updated || 0} · 删除 ${s.deleted || 0}`);
  }
  panelRefresh();
  return res;
}

async function runCloud(opts) {
  const call = G.api.api.cloudAutoHttp || G.api.api.cloudAuto;
  if (typeof call !== 'function') return null;
  let res;
  try {
    res = await call(!!opts.force);
  } catch (e) {
    if (opts.notify) toast((e && e.message) || '云端同步失败');
    panelRefresh();
    return null;
  }
  if (!res || res.attempted === false) return res;
  if (res.ok === false) {
    cloudFailed(res, opts.notify);
    return res;
  }
  await loadState();
  if (res.changed) await refreshAfter();
  if (opts.notify) {
    const s = res.stats || {};
    toast(`云端同步完成 · 新增 ${s.added || 0} · 更新 ${s.updated || 0} · 删除 ${s.deleted || 0}`);
  }
  panelRefresh();
  return res;
}

function cloudFailed(res, notify) {
  const pause = ['CLOUD_BAD_PASS', 'CLOUD_BAD_META', 'CLOUD_AUTH_FAILED'].indexOf(res.error) >= 0;
  if (pause) {
    cloud = { ...cloud, auto_sync: false };
    if (!cloudToast) {
      cloudToast = true;
      toast(res.message || '云端同步口令或网盘密码不对，已暂停自动同步');
    }
  } else if (notify) {
    toast(res.message || '云端同步失败');
  }
  panelRefresh();
}

/* 启动/回前台轻量检查：后端只读 meta 与对端修订号，无新修订直接返回 unchanged（不下载不刷新）。 */
async function runCloudPull() {
  const call = G.api.api.cloudCheckHttp || G.api.api.cloudCheck;
  if (typeof call !== 'function') return null;
  let res;
  try {
    res = await call();
  } catch (e) {
    return null;
  }
  if (!res || res.attempted === false) return res;
  if (res.ok === false) {
    cloudFailed(res, false);
    return res;
  }
  if (res.skipped === 'unchanged' || res.skipped === 'empty') return res;
  await loadState();
  if (res.changed) await refreshAfter();
  panelRefresh();
  return res;
}

/* 延迟到点的云端自动同步：先确认后端真的还有待上传改动；忙碌时 5 秒后再试。
   不检查页面可见性——窗口最小化/切后台后到点也应上传。 */
async function runScheduledCloud() {
  if (!started) return null;
  if (busy) { retryCloudLater(); return null; }
  await loadState();
  if (busy) { retryCloudLater(); return null; }   // loadState 期间可能有 LAN 触发抢到 busy
  if (!cloudActive() || !cloud.pending) return null;
  busy = true;
  try {
    await flushLocal();
    const res = await runCloud({});
    if (res && res.attempted === false && res.reason === 'busy') retryCloudLater();
    return res;
  } catch (e) {
    return null;
  } finally {
    busy = false;
  }
}

async function trigger(reason, opts) {
  opts = opts || {};
  if (!started || busy) return null;
  if (!isVisible()) return null;
  if (reason === 'poll' && editingNow()) return null;
  const wantCloudCheck = reason === 'boot' || reason === 'foreground';
  if (!isActive()) {
    if (!wantCloudCheck) {
      if (!opts.force) return null;
      await loadState();
      if (!isActive()) return null;
    } else {
      await loadState();
      if (!isActive() && !cloudActive()) return null;
    }
  }
  busy = true;
  try {
    let result = null;
    if (isActive() || opts.force) {
      await flushLocal();
      try {
        result = await runLan(opts);
      } catch (e) {
        if (opts.notify) toast('同步失败，请稍后再试');
      }
    }
    if (wantCloudCheck && cloudActive()) await runCloudPull();
    return result;
  } catch (e) {
    if (opts.notify) toast('同步失败，请稍后再试');
    return null;
  } finally {
    busy = false;
  }
}
async function resume() {
  if (!isVisible()) return null;
  await loadState();
  if (!anyActive()) return null;
  ensureCloudTimer();
  return trigger('foreground');
}
/* 首屏数据与视图就绪后由 app.js 调用：比固定 2 秒定时更早，且不会在树还没画好时抢先刷新 */
async function onReady() {
  if (bootFired) return null;
  bootFired = true;
  if (bootTimer) { clearTimeout(bootTimer); bootTimer = 0; }
  await loadState();
  if (!anyActive()) return null;
  ensureCloudTimer();
  return trigger('boot');
}
async function cloudDelayChanged() {
  await loadState();
  if (cloudActive() && cloud.pending) scheduleCloud();
  return cloudDelayMinutes();
}
function init() {
  if (started) return;
  started = true;
  if (G.bus && G.bus.bus) {
    ['node:created', 'node:updated', 'node:deleted', 'tree:reloaded'].forEach((ev) => {
      G.bus.bus.on(ev, (payload) => {
        if (ev === 'tree:reloaded' && payload && payload.source === 'sync') return;
        scheduleEdit();
      });
    });
    G.bus.bus.on('sync:applied', (payload) => {
      if (payload && payload.source === 'remote') {
        loadState().then(() => ensureCloudTimer());
      }
    });
  }
  document.addEventListener('visibilitychange', resume);
  if (window.addEventListener) window.addEventListener('focus', resume);
  pollTimer = setInterval(() => { trigger('poll'); }, isMobileHost() ? MOBILE_POLL_MS : POLL_MS);
  loadState().then(() => {
    if (anyActive()) bootTimer = setTimeout(() => { bootTimer = 0; onReady(); }, 2000);
  });
}

G.settingsSyncAuto = {
  init,
  trigger,
  refreshState: loadState,
  cloudDelayChanged,
  resume,
  onReady,
  onPaired: async () => {
    badToast = false;
    await loadState();
    ensureCloudTimer();
  },
  nextUploadAt: () => cloudDueAt,
  state: () => ({ ...state, cloud: { ...cloud } }),
};
if (G.settingsSyncAuto && !started) init();
})(window.Garden);