window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 互联同步自动触发：配对成功后记住状态，在回前台 / 本地改动停顿 3 秒 / 每 45 秒
// 调用 syncAuto（后端用记住的地址+配对码做一次合并）。发起前先 flush 未保存编辑，
// 同步后只刷新数据与当前正文，不整页跳回欢迎页；失败静默，只有配对码失效才提示。
const EDIT_DELAY = 3000;
const POLL_MS = 45000;
const MOBILE_POLL_MS = 8000;
let started = false;
let busy = false;
let state = { enabled: false, paired: false, auto_sync: false };
let editTimer = 0;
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
  try {
    const st = await G.api.api.syncStatus();
    applyState(st);
    return st;
  } catch (e) {
    return null;
  }
}
function panelRefresh() {
  try {
    const panel = document.querySelector('.settings');
    if (panel && G.settingsSync && G.settingsSync.refresh) G.settingsSync.refresh(panel);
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
function scheduleEdit() {
  if (!started || editTimer) return;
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
async function trigger(reason, opts) {
  opts = opts || {};
  if (!started || busy) return null;
  if (!isVisible()) return null;
  if (!isActive()) {
    if (!opts.force) return null;
    await loadState();
    if (!(state.enabled && state.paired)) return null;
  }
  if (reason === 'poll' && editingNow()) return null;
  busy = true;
  try {
    await flushLocal();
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
  if (isActive()) return trigger('foreground');
  return null;
}
/* 首屏数据与视图就绪后由 app.js 调用：比固定 2 秒定时更早，且不会在树还没画好时抢先刷新 */
async function onReady() {
  if (bootFired) return null;
  bootFired = true;
  if (bootTimer) { clearTimeout(bootTimer); bootTimer = 0; }
  await loadState();
  if (isActive()) return trigger('boot');
  return null;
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
      if (payload && payload.source === 'remote') loadState();
    });
  }
  document.addEventListener('visibilitychange', resume);
  if (window.addEventListener) window.addEventListener('focus', resume);
  pollTimer = setInterval(() => { trigger('poll'); }, isMobileHost() ? MOBILE_POLL_MS : POLL_MS);
  loadState().then(() => {
    if (isActive()) bootTimer = setTimeout(() => { bootTimer = 0; onReady(); }, 2000);
  });
}

G.settingsSyncAuto = {
  init,
  trigger,
  refreshState: loadState,
  resume,
  onReady,
  onPaired: async () => {
    badToast = false;
    await loadState();
  },
  state: () => ({ ...state }),
};
if (G.settingsSyncAuto && !started) init();
})(window.Garden);