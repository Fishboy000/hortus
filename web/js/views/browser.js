window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 内置浏览器标签页：地址栏 + 宿主桥。
   网页本体不在这个文档里——Chromium 不允许把第三方页面塞进 iframe
   （X-Frame-Options / CSP frame-ancestors），所以由原生宿主
   （app/platform/native_host.py）在同一窗口里叠 WebView2，一个浏览器标签一块，
   位置就在 .browser-stage 的矩形上。这里只做四件事：
     1. 把地址栏输入 / 前进后退刷新交给宿主（window.hostGo / window.hostNav）；
     2. 把工具栏下沿的 CSS 高度报给宿主（window.hostLayout），覆盖层据此对齐；
     3. 监听 #view-browser 的显隐，告诉宿主收起或铺开浏览器层（window.hostTab）；
     4. 把笔记 / 聊天里的外链交给宿主另开标签（window.hostOpen），见下面「外链接管」。
   标签条本身在 browser-tabs.js，它和地址栏共用宿主推来的同一份状态。
   宿主不在（Edge 应用窗口 / 普通浏览器）时这几个全局函数不存在，整块降级成提示。

   约定：地址回写走 G.browsertab.onUrl（由 browser-tabs.js::render 调，宿主用
   eval 推状态），about:blank 不进地址栏，免得看着像停在空白页。 */

let els = null;
let lastTop = -1;
let started = false;
let currentUrl = '';             // 宿主推来的显示地址；起始页 / 空白页为空串
let bmSeq = 0;                   // 页内收藏面板的哈希序号，重复点也能触发 hashchange

const hostLive = () => typeof window.hostGo === 'function';

function $(id) {
  return document.getElementById(id);
}

function cache() {
  els = {
    view: $('view-browser'),
    bar: $('browserBar'),
    addr: $('bAddr'),
    hint: $('browserHint'),
  };
}

function visible() {
  if (!els || !els.view) return false;
  return getComputedStyle(els.view).display !== 'none';
}

/* 工具栏下沿 = 覆盖层顶边。getBoundingClientRect 已经是视口坐标（CSS px），
   后端只做 DPI 换算，不再加减顶栏高度。 */
function syncLayout() {
  if (!els || !els.bar || !visible() || !hostLive()) return;
  const top = Math.round(els.bar.getBoundingClientRect().bottom);
  if (top === lastTop) return;
  lastTop = top;
  window.hostLayout(top);
}

/* 图谱关掉时会把 #view-edit 放回来、tab 也拨回「笔记编辑」（它要给跳回笔记用），
   从图谱直接切到浏览器就会两块视图并排：浏览器把剩下宽度全占了，编辑区被挤成
   左边一条「« 欢迎回来 »」。顶栏 tab 的切换是同步的，MutationObserver 回调一定
   晚于它，所以在这里把其它视图收干净、tab 钉回浏览器即可。 */
function claimView() {
  document.querySelectorAll('.view').forEach((v) => {
    if (v !== els.view) v.style.display = 'none';
  });
  document.querySelectorAll('.tab').forEach((t) => {
    t.classList.toggle('active', t.dataset.tab === 'browser');
  });
}

/* 顶层 switchTab 只改 display，不认识宿主；所以这里盯属性变化。
   切换窗口大小时 syncLayout 由 resize 兜住。 */
function notifyTab() {
  const on = visible();
  if (on) claimView();
  if (!hostLive()) return;
  if (!on) lastTop = -1;                 // 下次显示重新报一遍，尺寸可能变了
  window.hostTab(on ? 'browser' : 'edit');
  if (on) syncLayout();
}

function submit() {
  if (!els || !els.addr) return;
  const text = els.addr.value.trim();
  if (!text) {
    els.addr.focus();
    return;
  }
  if (!hostLive()) {
    G.ui.toast('内置浏览器只在原生窗口里可用（python main.py --window）');
    return;
  }
  /* 上报「用户敲了什么」：历史靠它判断这次落地是不是手敲的，也靠它记搜索词。
     必须在 hostGo 之前——搜索要立刻记，页面的记录要等加载完成。 */
  if (G.browserhistory) G.browserhistory.noteInput(text);
  window.hostGo(text);
}

function navDir(cmd) {
  if (hostLive()) window.hostNav(cmd);
}

/* 收藏夹入口：起始页上开页内面板（壁纸不被收走），其余页面 toggle 工具栏小窗。 */
function openManager() {
  if (!G.browserbm) return;
  /* 起始页自带同一套收藏面板，壁纸就在那块 WebView 里。走哈希让页内面板开合，
     不 hold 浏览器层——hold 会把 WebView 连壁纸一起收走，只剩应用页的占位。 */
  if (hostLive() && !currentUrl) {
    window.hostGo(`${new URL('start.html', location.href).href}#bookmarks-${++bmSeq}`);
    return;
  }
  G.browserbm.toggle();
}

function onUrl(url, force) {
  currentUrl = url && url !== 'about:blank' ? url : '';
  if (!els || !els.addr) return;
  // 正在输入就别抢：页面自己跳一下（重定向、SPA 改地址）不该把打了一半的字擦掉。
  // 切标签是例外——那时候地址栏本来就该换成另一个标签的。
  if (!force && document.activeElement === els.addr) return;
  els.addr.value = currentUrl;
}

/* ---------------- 加载页 ----------------
   加载页本体在 js/components/browser-loading.js（G.browserloading）：宿主建新标签前
   直接 eval 一次 set(true, 目标地址)，状态推送到达后由 browser-tabs 按 loading 列表续上。 */

/* ---------------- 外链接管 ----------------
   笔记与聊天里的 http(s) 链接渲染成 `<a target="_blank">`（见 markdown.js::linkTag）：
   在应用页里点它等于「另开一个窗口」，宿主没拦就交给系统浏览器——笔记还在原地，
   网页跑到窗口外面去了。所以在 document 冒泡阶段接管一次，换成「切到浏览器 tab +
   新开一个标签」。

   同源地址不接管：那是站内资源（附件 / 接口 / 起始页），本来就该在当前页走。
   宿主不在（Edge 应用窗口 / 普通浏览器）时整段静默，保住 `<a>` 的默认行为。 */

/* 这次点击该交给浏览器的地址；不该接管就返回空串。 */
function externalTarget(a) {
  const raw = a && a.getAttribute ? a.getAttribute('href') : '';
  // 相对路径、#锚点、mailto:/file: 都不碰——只有完整 http(s) 才算「网页链接」
  if (!raw || !/^(https?:)?\/\//i.test(raw)) return '';
  let url;
  try {
    url = new URL(raw, location.href);
  } catch (err) {
    return '';
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return '';
  if (url.host === location.host) return '';
  return url.href;
}

function linkOf(node) {
  if (!node) return null;
  if (node.tagName === 'A') return node;
  return node.closest ? node.closest('a') : null;
}

/* 交回宿主：openurl 会切 tab 并新建标签。返回 false = 没接管，调用方别 preventDefault。 */
function handoff(url) {
  if (!url || typeof window.hostOpen !== 'function') return false;
  window.hostOpen(url);
  return true;
}

function onClick(event) {
  // 附件链接与正文图片自己接管了这次点击（attlinks.js），别抢
  if (event.defaultPrevented) return;
  if (!handoff(externalTarget(linkOf(event.target)))) return;
  event.preventDefault();
}

/* 中键也算一次「打开网页」：不接住的话 WebView2 照样把它交给系统浏览器。 */
function onAux(event) {
  if (event.button !== 1) return;      // 右键留给上下文菜单
  onClick(event);
}

/* 绑事件前先确认元素在。缺一个按钮不该让整段 wire 报废：后面还有 document 上的
   外链接管（点笔记里的链接要在内置浏览器打开）和 ResizeObserver（工具栏高度上报），
   那是浏览器视图的命门——曾经因为 `$('bBm')` 为 null 抛出 TypeError，导航按钮之外
   的功能全部静默不装，表现成「点链接没反应」而控制台只有一行 null 报错。 */
function on(id, ev, fn) {
  const node = $(id);
  if (node) node.addEventListener(ev, fn);
  return node;
}

/* ---------------- 翻译控件 ----------------
   页面控制器在标签页那块 WebView2（app/platform/translators.py），这里只收集语种、
   经宿主桥下发并接收状态。运行态与语种在这一层，经 G.browsertab 暴露；跨重启的
   真相在库 settings.browser_plugins.translate（auto=enabled、lang），localStorage
   ['garden.translate'] 只当首屏缓存——http 端口每次启动都变，换 origin 等于没存。 */

/* 语种清单只在这里维护，值是 translate.js 的 v2 标识；默认把外文页翻成简体中文。
   plugin-mgr 与网页插件面板都拿这份（经宿主下发），不在别处另抄一份。 */
const TRANSLATE_LANGS = [
  ['chinese_simplified', '简体中文'], ['chinese_traditional', '繁體中文'],
  ['english', '英语'], ['japanese', '日语'], ['korean', '韩语'],
  ['french', '法语'], ['german', '德语'], ['spanish', '西班牙语'],
  ['russian', '俄语'], ['portuguese', '葡萄牙语'], ['italian', '意大利语'],
  ['dutch', '荷兰语'], ['turkish', '土耳其语'], ['vietnamese', '越南语'],
  ['thai', '泰语'], ['indonesian', '印尼语'], ['arabic', '阿拉伯语'],
  ['hindi', '印地语'],
];
const TRANSLATE_PREF = 'garden.translate';

let _targetLang = TRANSLATE_LANGS[0][0];
let _translateActive = false;
let _translateBusy = false;

/* 激活态与忙碌态打到插件图标上（旧的 .translate-area 已拆）。图标由 plugin-mgr
   建，这里只按 data-plugin 找；它还没建好时安静返回，建好后 plugin-mgr 会调
   refreshTranslateDecor 补一次。 */
function refreshTranslateDecor() {
  const btn = document.querySelector('#pluginShortcuts [data-plugin="translate"]');
  if (!btn) return;
  btn.classList.toggle('active', _translateActive);
  btn.classList.toggle('busy', _translateBusy);
  btn.title = _translateActive ? '关闭翻译并还原原文（右键换语种）' : '整页翻译（右键换语种）';
}

function setTranslateActive(on) {
  _translateActive = !!on;
  refreshTranslateDecor();
  saveTranslatePref();
  // 让插件面板的翻译行 pill / 菜单跟着翻，且只推送、不再下发宿主（避免回环）
  if (G.pluginmgr && typeof G.pluginmgr.onTranslateChanged === 'function') {
    G.pluginmgr.onTranslateChanged(_translateActive);
  }
}

/* 长页面要等请求回来才算翻完，期间给图标一个忙碌态，避免「点了没反应」。 */
function setTranslateBusy(on) {
  _translateBusy = !!on;
  refreshTranslateDecor();
}

/* 首屏缓存，真相在库。 */
function saveTranslatePref() {
  try { localStorage.setItem(TRANSLATE_PREF, JSON.stringify({ lang: _targetLang, auto: _translateActive })); } catch (e) {}
}

/* 返回上次是否开着自动翻译；语种顺手恢复。 */
function loadTranslatePref() {
  try {
    const saved = JSON.parse(localStorage.getItem(TRANSLATE_PREF) || '{}');
    if (saved && TRANSLATE_LANGS.some(([code]) => code === saved.lang)) _targetLang = saved.lang;
    return !!saved.auto;
  } catch (e) { return false; }
}

/* 发起翻译：激活态立刻置为「用户想开」，再下发宿主。
   之前要等页面回报 translated 才置位，翻译失败/等待期间 _translateActive 仍是
   false：开关按不下去，再点一次又只会重新下发「开」，用户看到的就是开关坏了。
   失败由 onTranslateStatus 的 error/unavailable 分支回滚。 */
function startTranslate() {
  setTranslateActive(true);
  setTranslateBusy(true);
  window.hostTranslate(_targetLang);
}

/* 图标是开关：第一次点开启（当前页立刻翻，之后新页面自动翻），再点关闭并还原。
   顶栏插件图标与插件管理列表的翻译条目共用这一个入口。 */
function onTranslateClick() {
  if (!els || !els.view || !visible()) return;
  if (!hostLive() || typeof window.hostTranslate !== 'function') {
    G.ui.toast('内置浏览器只在原生窗口里可用（python main.py --window）');
    return;
  }
  if (_translateActive) {
    setTranslateActive(false);
    setTranslateBusy(false);
    if (typeof window.hostTranslateOff === 'function') window.hostTranslateOff();
    return;
  }
  startTranslate();
}

/* 语种选择：右键菜单（顶栏插件图标 / 插件管理列表）两条路都落到这里。
   已经翻过才立即重翻；没翻时只记住选择，等用户点图标。 */
function setLang(code) {
  if (!TRANSLATE_LANGS.some(([c]) => c === code)) return;
  _targetLang = code;
  saveTranslatePref();                 // localStorage 只当首屏缓存
  if (G.pluginmgr && typeof G.pluginmgr.onLangChanged === 'function') {
    G.pluginmgr.onLangChanged(code);   // 真相落库：settings.browser_plugins.translate.lang
  }
  if (_translateActive && hostLive() && typeof window.hostTranslate === 'function') {
    window.hostTranslate(_targetLang);
  }
  // 菜单打勾要跟着动：顶栏右键菜单与网页面板各画各的，都从这里读当前语种
  if (G.pluginmgr && typeof G.pluginmgr.publish === 'function') {
    G.pluginmgr.publish();
  }
}

/* 库值到达时补一次（plugin-mgr::hydrate）：新 origin 下 init 读不到 localStorage。
   auto 为 undefined 表示本次会话已动过翻译，保持现状。 */
function restoreTranslatePref(lang, auto) {
  if (TRANSLATE_LANGS.some(([code]) => code === lang)) {
    _targetLang = lang;
    saveTranslatePref();
  }
  if (typeof auto === 'boolean') {
    if (auto && !_translateActive && hostLive()
        && typeof window.hostTranslate === 'function') {
      startTranslate();
    } else if (!auto && _translateActive
               && typeof window.hostTranslateOff === 'function') {
      window.hostTranslateOff();
    }
  }
  refreshTranslateDecor();
}

/* 标签页的翻译状态经宿主 eval 转发回来：刷新激活态，失败给可见反馈。 */
function onTranslateStatus(raw) {
  let d = raw;
  if (typeof raw === 'string') {
    try { d = JSON.parse(raw || '{}'); } catch (e) { return; }
  }
  if (!d) return;
  if (d.status === 'translating') setTranslateBusy(true);
  else if (d.status === 'translated') { setTranslateBusy(false); setTranslateActive(true); }
  else if (d.status === 'reset') { setTranslateBusy(false); setTranslateActive(false); }
  else if (d.status === 'error') {
    setTranslateBusy(false);
    setTranslateActive(false);           // 失败回滚，别让开关停在「开着却翻不了」
    G.ui.toast('翻译失败：' + (d.payload || '未知错误'));
  } else if (d.status === 'unavailable') {
    setTranslateBusy(false);
    setTranslateActive(false);
    G.ui.toast('翻译脚本未就绪，刷新页面后再试');
  }
}

function wire() {
  /* ---------------- 工具栏按钮绑定 ---------------- */
  on('bBack', 'click', () => navDir('back'));
  on('bFwd', 'click', () => navDir('forward'));
  on('bReload', 'click', () => navDir('reload'));
  on('bBm', 'click', openManager);
  on('bHistory', 'click', () => { if (G.browserhistory) G.browserhistory.toggle(); });
  if (els.addr) {
    els.addr.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); submit(); }
      if (e.key === 'Escape') els.addr.blur();
    });
  }
  window.addEventListener('resize', syncLayout);
  // 外链：document 阶段听（冒泡）。组件自己的监听挂在正文容器上，先跑；
  // 它们接管过的点击带着 defaultPrevented，到这里就跳过。
  document.addEventListener('click', onClick);
  document.addEventListener('auxclick', onAux);
  // 标签条 / 工具栏自己变高也要重报（字号设置改了、标签条被藏起来）：
  // window.resize 只盯窗口，盯不到文档内部的尺寸变化。
  if (typeof ResizeObserver === 'function') {
    const watch = new ResizeObserver(syncLayout);
    watch.observe(els.bar);
    const strip = $('browserTabs');
    if (strip) watch.observe(strip);
  }
  /* 翻译图标与语种菜单都由 plugin-mgr.js 装配（它拥有插件快捷栏）。
     这里只暴露动作与数据，见下面的 G.browsertab 导出；不再有 bTranslate/langSelect。 */
}

function watchView() {
  if (!els || !els.view || typeof MutationObserver !== 'function') return;
  new MutationObserver(notifyTab).observe(els.view, {
    attributes: true, attributeFilter: ['style', 'hidden'],
  });
}

function hint() {
  if (!els || !els.hint) return;
  els.hint.textContent = hostLive()
    ? '输入网址或搜索词，回车打开'
    : '未启用内置浏览器（需 --window 启动）';
}

function init() {
  if (started) return;
  started = true;
  cache();
  if (!els || !els.view) return;
  wire();
  watchView();
  hint();
  const auto = loadTranslatePref();      // 上次开着自动翻译就继续
  if (auto && hostLive() && typeof window.hostTranslate === 'function') {
    startTranslate();
  }
  refreshTranslateDecor();               // 图标可能已被 plugin-mgr 建好，补一次妆
}

/* 自装配：app.js 是并行窗口的共享串行文件，这里不依赖它调 init。
   以后合流时把它挪进 bootstrap 也无害（started 挡住重复装配）。 */
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}

G.browsertab = { init, onUrl, submit, syncLayout, available: hostLive,
                 handoff, externalTarget, openManager, onTranslateStatus,
                 /* 翻译插件共用接口：顶栏图标与插件面板的右键菜单都走这一套 */
                 translateLangs: () => TRANSLATE_LANGS.slice(),
                 currentLang: () => _targetLang,
                 setLang,
                 restoreTranslatePref,
                 toggleTranslate: onTranslateClick,
                 translateActive: () => _translateActive,
                 refreshTranslateDecor };
})(window.Garden);
