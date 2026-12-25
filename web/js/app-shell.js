window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 应用外壳：装配层共用的可变状态（DOM 引用、编辑器、正文视图）+ 主题 + 编辑模式。
// app-*.js 与 app.js 都从这里取 dom / editor / view，谁都不再自己存一份。
// 主题：本地缓存负责"立刻渲染"，库里的 settings.theme 负责"换设备也跟随"。

const { api } = G.api;
const { toast } = G.ui;
const $ = (id) => document.getElementById(id);

const shell = G.shell = {
  dom: {},                        // cacheDom() 原地填充，各处按 shell.dom.xxx 取
  editor: null,                   // app-wire.js::createEditor 建好后由 bootstrap 挂上
  view: null,                     // app-wire.js::createView 同上
  tagHits: [],                    // 标签筛选命中的节点 id，renderTree 传给树
  hoverTimer: 0,                  // 悬停卡延迟
  pendingDelete: null,            // 连按两次 Delete 的闸门：{ key, at }，key 是「这一组」的签名
};

function cacheDom() {
  for (const id of ['gsearch', 'gsearchDd', 'tagBtn', 'tagPanel', 'settingsBtn', 'navBack', 'backGraph',
    'sidebar', 'railToggle', 'railItems', 'crumbs', 'search', 'tree',
    'sideTree', 'sideRecent', 'sideFav', 'sideAttach', 'recentList', 'recentCount', 'favList', 'favCount',
    'starBtn', 'moreBtn', 'moreMenu',
    'title', 'meta', 'modeToggle', 'body', 'tocList', 'toast']) {
    shell.dom[id] = $(id);
  }
}

/* ---------------- 主题 ---------------- */
/* persist=true 时才回写库——初始化阶段不能写，否则每次启动都多一次落盘。 */
function applyTheme(theme, persist) {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem('dg-theme', theme);
  } catch (err) {
    console.warn('[theme] 无法记忆', err);
  }
  if (persist) api.settingsSet({ theme }).catch(() => {});
}

/* 主题包白名单（历史名 ACCENTS / data-accent 保留：观察者、起始页、预览页都按这个
   属性名联动）。包 id 变了整套色板，历史 tone 值（purple / cyan / gold）回落默认峡湾。 */
const ACCENTS = ['fjord', 'paper', 'broadsheet'];
const DEFAULT_PACK = 'fjord';

function applyAccent(accent, persist) {
  const value = ACCENTS.indexOf(accent) >= 0 ? accent : DEFAULT_PACK;
  document.documentElement.dataset.accent = value;
  try {
    localStorage.setItem('dg-accent', value);
  } catch (err) {
    console.warn('[accent] 无法记忆', err);
  }
  if (persist) api.settingsSet({ accent: value }).catch(() => {});
}

/* ---------------- 设置：主题 / 字号 / 最近条数 ---------------- */
/* 三项共用一次 settings_get：本地缓存先渲染（不等网络），库里的值到了再覆盖。
   appdata.loadRecentLib 与设置面板都等 loadSettings()，避免各拉一次、也避免
   最近列表在设置到达前先按默认条数取一次。 */
const prefs = shell.prefs = { fontSize: 16, recentLimit: 20 };
let prefsRequest = null;

function initTheme() {
  let cached = { theme: 'light', accent: DEFAULT_PACK, font: 16, recent: 20 };
  try {
    cached = {
      theme: localStorage.getItem('dg-theme') || 'light',
      accent: localStorage.getItem('dg-accent') || DEFAULT_PACK,
      font: Number(localStorage.getItem('dg-font')) || 16,
      recent: Number(localStorage.getItem('dg-recent-limit')) || 20,
    };
  } catch (err) {
    console.warn('[theme] 读取失败', err);
  }
  applyTheme(cached.theme, false);
  applyAccent(cached.accent, false);
  applyFontSize(cached.font, false);
  applyRecentLimit(cached.recent, false);
  return loadSettings();
}

function loadSettings() {
  if (!prefsRequest) {
    prefsRequest = api.settingsGet().catch(() => null).then((data) => {
      const stored = (data && data.settings) || {};
      if (stored.theme) applyTheme(stored.theme, false);          // 库里更准（换设备时）
      if (stored.accent) applyAccent(stored.accent, false);
      if (stored.font_size !== undefined) applyFontSize(stored.font_size, false);
      if (stored.max_recent_nodes !== undefined) applyRecentLimit(stored.max_recent_nodes, false);
      return stored;
    });
  }
  return prefsRequest;
}

function applyFontSize(size, persist) {
  const value = Math.min(32, Math.max(10, Number(size) || 16));
  prefs.fontSize = value;
  document.documentElement.style.setProperty('--doc-font', `${value}px`);
  try {
    localStorage.setItem('dg-font', String(value));
  } catch (err) {
    console.warn('[font] 无法记忆', err);
  }
  if (persist) api.settingsSet({ font_size: value }).catch(() => {});
}

function applyRecentLimit(limit, persist) {
  const value = Math.min(100, Math.max(1, Number(limit) || 20));
  prefs.recentLimit = value;
  try {
    localStorage.setItem('dg-recent-limit', String(value));
  } catch (err) {
    console.warn('[recent] 无法记忆', err);
  }
  if (persist) api.settingsSet({ max_recent_nodes: value }).catch(() => {});
}

/* 设置面板改完值：字号靠 CSS 变量即时生效；最近条数要重拉一次列表才有新长度 */
function setFontSize(size) {
  applyFontSize(size, true);
}

function setRecentLimit(limit) {
  applyRecentLimit(limit, true);
  if (G.leftviews) G.leftviews.resetOrder();
  const pending = G.appdata ? G.appdata.loadRecentLib() : Promise.resolve();
  pending.then(() => {
    if (G.store && G.store.get().sideView === 'recent' && G.appside) G.appside.renderRecentView();
  });
}

/* ---------------- 编辑 / 预览模式 ---------------- */
function setMode(mode) {
  const editor = shell.editor;
  if (editor.locked && mode === 'edit') {
    toast('该笔记已加密，解锁后才能编辑');
    return;
  }
  editor.setMode(mode);
  document.getElementById('modeEdit').classList.toggle('on', editor.editing);
  document.getElementById('modePreview').classList.toggle('on', !editor.editing);
  G.rightpanel.renderToc(editor.text);
  // 切回预览 / 编辑时把标题下的字数校正一遍：草稿可能刚被捡回或还没落盘
  if (G.editView) G.editView.refreshHead();
  try {
    localStorage.setItem('dg-editmode', editor.editing ? 'edit' : 'preview');
  } catch (err) {
    console.warn('[mode] 无法记忆', err);
  }
}

shell.cacheDom = cacheDom;
shell.applyTheme = applyTheme;
shell.applyAccent = applyAccent;
shell.initTheme = initTheme;
shell.loadSettings = loadSettings;
shell.setFontSize = setFontSize;
shell.setRecentLimit = setRecentLimit;
shell.setMode = setMode;
})(window.Garden);
