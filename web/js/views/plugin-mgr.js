window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 内置浏览器右上角「插件管理」入口 + 工具栏插件图标。

   面板**画在网页内部**（`web/js/bm/plugin-panel.js`，宿主 `browser_bm_page.py` 注入）：
   应用页弹层必须先 overlayHold 把原生 WebView2 压下去才看得见，用户看到的是
   「打开插件管理，浏览器页面整块消失」（2026-11-24 反馈）。所以应用页只做四件事：

   1. 点 puzzle 按钮：`hostPlugins(prefs)` → 宿主把状态与偏好推进当前网页；
   2. 执行网页三点菜单发来的动作：`reportPlugin({act:'toggle'|'show', id, on})`；
   3. 按「在工具栏显示」偏好在地址栏右侧画/藏插件小图标，点图标＝快速开关；
      偏好落库 `settings.browser_plugins`（localStorage `garden.plugins.v1` 只当
      首屏缓存——http 端口每次启动随机分配，换 origin 后 localStorage 就丢了）；
   4. 把应用主题同步给网页里的 NDM 气泡（`hostPageTheme`）——与面板位置无关。

   真实生效仍走宿主：`hostPluginGate` 管 NDM 内容脚本与后台的运行时闸门；
   关闭时停止嗅探和发送，普通下载回 WebView2 原生。
*/

const PREF = 'garden.plugins.v1';
const SETTINGS_KEY = 'browser_plugins';
/* 翻译已收成插件条目：开关复用 G.browsertab.toggleTranslate，语种进右键菜单。
   shown 默认 true —— 旧版翻译按钮一直挂在顶栏，升级后不该突然消失。 */
const ORDER = ['translate', 'ndm'];
const META = {
  translate: { icon: 'swap', label: '网页翻译' },
  ndm: { icon: 'bolt', label: 'Neat Download Manager' },
};
const DEFAULTS = {
  translate: { enabled: false, shown: true, lang: 'chinese_simplified' },
  ndm: { enabled: true, shown: false },
};

let state = load();
let shortcutHost = null;
let ndmTouched = false;        // 库还没回来时用户已经动过 NDM，就别拿旧值盖回去
let translateTouched = false;  // 翻译状态本次会话已落库，旧库回包别再盖回去

function $(id) { return document.getElementById(id); }

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

/* 缺字段逐项回落，不让一份脏 JSON 把两个插件都变成「已停用」。 */
function load() {
  const out = clone(DEFAULTS);
  try {
    const raw = JSON.parse(localStorage.getItem(PREF) || '{}') || {};
    ORDER.forEach((id) => {
      const one = raw[id];
      if (!one || typeof one !== 'object') return;
      if (typeof one.enabled === 'boolean') out[id].enabled = one.enabled;
      out[id].shown = !!one.shown;
      if (id === 'translate' && typeof one.lang === 'string' && one.lang) {
        out.translate.lang = one.lang;
      }
    });
  } catch (e) {}
  return out;
}

/* 语种清单只在 browser.js 维护，这里不抄一份；没有 browsertab 时只挡空串。 */
function validLang(code) {
  if (typeof code !== 'string' || !code) return false;
  const bt = G.browsertab;
  if (!bt || typeof bt.translateLangs !== 'function') return true;
  return bt.translateLangs().some(([c]) => c === code);
}

function cache() {
  try {
    localStorage.setItem(PREF, JSON.stringify(state));
  } catch (e) {}
}

function save() {
  cache();
  if (G.api && G.api.api && typeof G.api.api.settingsSet === 'function') {
    G.api.api.settingsSet({ [SETTINGS_KEY]: clone(state) }).catch(() => {});
  }
}

/* 库里的偏好才是跨重启的真相。localStorage 先给个快画面，库到了再覆盖——
   服务端口每次启动都换，旧 origin 的那份缓存等于不存在（用户反馈：关掉 NDM
   重启又开）。翻译的 auto / lang 也在库里：新 origin 下 localStorage 是空的，
   browsertab.init 不会再自动翻译，必须在这里把库值补回去。touched 保护确保
   用户本次会话刚动过的状态不被慢回包的旧值盖掉。 */
let hydrated = false;
let shellTries = 0;

/* ⛔ 依赖顺序：`G.shell` 由 `web/js/app-shell.js` 定义，本文件必须排在它之后
   （`index.html` 的资源顺序就是依赖声明，全部 `defer`、按序执行）。
   漏了顺序也不许像以前那样静默早退：2026-12-08 实测过——本文件原排在 app-shell
   之前，这里的早退让库值一次都没读回来，启动永远落在 DEFAULTS（关掉的 NDM 每次
   启动都复活、自动翻译与语种丢失），而落盘链路完全正常，非常能骗人。
   拿不到 G.shell 就短退避重来几次，等它执行完。 */
const SHELL_RETRY_MS = 150;
const SHELL_RETRIES = 10;

function hydrate() {
  if (hydrated) return;
  if (!G.shell || typeof G.shell.loadSettings !== 'function') {
    if (shellTries++ < SHELL_RETRIES) setTimeout(hydrate, SHELL_RETRY_MS);
    return;
  }
  hydrated = true;
  let request;
  try { request = G.shell.loadSettings(); } catch (e) { return; }
  if (!request || typeof request.then !== 'function') return;
  request.then((data) => {
    const stored = data && data[SETTINGS_KEY];
    if (!stored || typeof stored !== 'object') return;
    ORDER.forEach((id) => {
      const one = stored[id];
      if (!one || typeof one !== 'object') return;
      if (typeof one.shown === 'boolean') state[id].shown = one.shown;
      if (id === 'ndm' && typeof one.enabled === 'boolean' && !ndmTouched) {
        state.ndm.enabled = one.enabled;
      }
      if (id === 'translate' && !translateTouched) {
        if (typeof one.enabled === 'boolean') state.translate.enabled = one.enabled;
        if (validLang(one.lang)) state.translate.lang = one.lang;
      }
    });
    cache();                  // 回写缓存，下次首屏就是对的
    renderShortcuts();
    apply();                  // 库里关着就补一道 hostPluginGate(false)
    publish();
    /* 库里的 auto / lang 回到 browsertab：新 origin 下它启动时读不到 localStorage，
       这里补一次。touched 时传 undefined，让 browsertab 保持当前状态。 */
    const bt = G.browsertab;
    if (bt && typeof bt.restoreTranslatePref === 'function') {
      bt.restoreTranslatePref(state.translate.lang,
        translateTouched ? undefined : state.translate.enabled);
    }
  }).catch(() => {});
}

function call(name) {
  const fn = window[name];
  if (typeof fn !== 'function') return;
  const args = Array.prototype.slice.call(arguments, 1);
  try { fn.apply(window, args); } catch (e) {}
}

/* 偏好落盘后立即生效；不传 id = 启动时把两份都重放一遍。
   翻译的「生效」由 browsertab 负责（init 读缓存、hydrate 读库，见 restoreTranslatePref），
   宿主侧的 auto_translate 由 hostTranslate/hostTranslateOff 维护，这里不重放，
   否则一份 false 偏好会把用户刚开的自动翻译关掉。 */
function apply(id) {
  if (!id || id === 'ndm') call('hostPluginGate', 'ndm', state.ndm.enabled);
}

/* 下发给网页插件面板的载荷：偏好 + 翻译语种。网页那边没有 G.ctxmenu（面板画在
   原生网页里），但两份右键菜单都从同一份 langs / currentLang 生成，选完都走
   browsertab.setLang —— 这就是「顶栏图标与插件列表共用一个右键菜单」。 */
function payload() {
  const out = clone(state);
  const bt = G.browsertab;
  if (bt && typeof bt.translateLangs === 'function') out.langs = bt.translateLangs();
  if (bt && typeof bt.currentLang === 'function') out.currentLang = bt.currentLang();
  return out;
}

function publish() {
  call('hostPluginState', JSON.stringify(payload()));
}

/* 翻译插件图标右键：语种清单与插件面板那条共用一份（都来自 browsertab）。 */
function openLangMenu(event) {
  /* Edge 的原生右键菜单会跟着一起弹、还抢焦点——先拦掉，别让两条菜单打架。 */
  if (event && typeof event.preventDefault === 'function') event.preventDefault();
  const bt = G.browsertab;
  if (!bt || typeof bt.translateLangs !== 'function') return;
  /* 真机：应用页 DOM 盖不过原生 WebView2，压层又会让整块网页变空白。
     所以菜单画进网页自己的 shadow DOM（与插件面板同一层），先把语种推过去
     再让网页贴鼠标弹；点选仍走 reportPlugin → browsertab.setLang 那条老链路。 */
  if (typeof window.hostPluginMenu === 'function') {
    publish();
    call('hostPluginMenu', Math.round(event.clientX), Math.round(event.clientY));
    return;
  }
  /* 纯浏览器预览（没有原生宿主）：退回应用页菜单，口径保持一致。 */
  if (!G.ctxmenu || typeof G.ctxmenu.open !== 'function') return;
  const cur = typeof bt.currentLang === 'function' ? bt.currentLang() : '';
  const items = bt.translateLangs().map(([code, label]) => ({
    label,
    icon: code === cur ? 'check' : '',
    run: () => { if (typeof bt.setLang === 'function') bt.setLang(code); },
  }));
  if (items.length) G.ctxmenu.open(items, event.clientX, event.clientY);
}

/* 宿主把翻译状态推回来（onTranslateStatus → browsertab）：改偏好、落库、不回灌宿主。
   一旦本地确定过状态，本次会话就不许旧库回包再盖——touched 就是这道闸门。 */
function onTranslateChanged(on) {
  if (!state.translate) return;
  translateTouched = true;
  state.translate.enabled = !!on;
  save();
  renderShortcuts();
  publish();
}

/* 语种改动也落库。清单在 browsertab，这里只收已校验的 code。 */
function onLangChanged(code) {
  if (!state.translate || !validLang(code)) return;
  translateTouched = true;
  state.translate.lang = code;
  save();
  publish();
}

function setPref(id, key, on) {
  if (!state[id] || (key !== 'enabled' && key !== 'shown')) return;
  /* 翻译开关的真相在 browsertab（_translateActive），这里只表达「想开/想关」：
     和真实状态一致就什么都不做，不一致才 toggle 一次。之前不管 on 的值一律
     toggle，旧状态一错位（比如翻译失败没置位）就会把「关」翻成「开」，开关卡死。 */
  if (id === 'translate' && key === 'enabled') {
    translateTouched = true;
    const bt = G.browsertab;
    const want = !!on;
    if (bt && typeof bt.translateActive === 'function'
        && want !== !!bt.translateActive()) {
      if (typeof bt.toggleTranslate === 'function') bt.toggleTranslate();
      return;                            // 状态由 onTranslateChanged 统一回写
    }
    state.translate.enabled = want;
    save();
    renderShortcuts();
    publish();
    return;
  }
  state[id][key] = !!on;
  if (id === 'ndm' && key === 'enabled') ndmTouched = true;
  save();
  if (key === 'enabled') apply(id);
  renderShortcuts();
  publish();
}

/* 图标节点只建一次：按下/松开之间重写子节点会让 click 丢派发。
   状态变化只切 hidden / class / title，不碰里面的 svg。 */
/* 滑轨辅助：图标多了以后滚轮直接横滑，不必拖那条 5px 的细轨。
   只在真溢出时拦 wheel，没溢出就把事件还给页面；按钮上的 pointer 链路
   一律不碰——按在图标上拖会被当点击，历史教训见 browser.css 的收藏星。 */
function bindRail(host) {
  host.addEventListener('wheel', (e) => {
    if (host.scrollWidth <= host.clientWidth) return;
    if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    e.preventDefault();
    host.scrollLeft += e.deltaY;
  }, { passive: false });
}

let railBound = false;

function renderShortcuts() {
  const host = $('pluginShortcuts');
  if (!host) return;
  shortcutHost = host;
  if (!railBound) { bindRail(host); railBound = true; }
  ORDER.forEach((id) => {
    let btn = host.querySelector('[data-plugin="' + id + '"]');
    if (!btn) {
      btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'bnav plugin-shortcut';
      btn.setAttribute('data-plugin', id);
      const ico = document.createElement('span');
      btn.appendChild(ico);
      if (id === 'ndm') {
        // NDM 用扩展自带的绿色 N 图标，不走 SVG 图标库
        const img = document.createElement('img');
        img.setAttribute('src', 'assets/ndm.png');
        img.setAttribute('alt', '');
        img.setAttribute('width', '14');
        img.setAttribute('height', '14');
        img.setAttribute('style', 'display:block;width:14px;height:14px;object-fit:contain;border-radius:3px');
        ico.appendChild(img);
      } else if (G.icons && G.icons.fill) {
        G.icons.fill(ico, META[id].icon, 14);
      } else {
        ico.textContent = META[id].icon || '?';
      }
      btn.addEventListener('click', () => setPref(id, 'enabled', !state[id].enabled));
      // 翻译图标右键 = 语种菜单；其它插件留给系统默认菜单
      if (id === 'translate') btn.addEventListener('contextmenu', openLangMenu);
      host.appendChild(btn);
    }
    btn.hidden = !state[id].shown;
    btn.classList.toggle('off', !state[id].enabled);
    btn.title = (state[id].enabled ? '停用' : '启用') + META[id].label
      + (id === 'translate' ? '（点击切换，右键换语种）' : '（点击切换）');
  });
  // 插件栏可能是 browser.js 之后才装配的，这里补刷一次翻译图标的 active/busy
  if (G.browsertab && typeof G.browsertab.refreshTranslateDecor === 'function') {
    G.browsertab.refreshTranslateDecor();
  }
}

/* ---- 主题同步：气泡玻璃配色跟着应用走 ---- */

function alpha(hex, a) {
  const m = /^#([0-9a-f]{6})$/i.exec(String(hex || '').trim());
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

function themeColors() {
  const cs = getComputedStyle(document.documentElement);
  const pick = (name, fallback) => (cs.getPropertyValue(name) || '').trim() || fallback;
  return {
    theme: document.documentElement.getAttribute('data-theme') || 'light',
    panel: alpha(pick('--panel', '#ffffff'), 0.72),
    line: pick('--line', '#e8e7e3'),
    text: pick('--text', '#1f1f1f'),
    muted: pick('--muted', '#787774'),
    hover: pick('--hover', '#eeedeb'),
    accent: pick('--accent', '#6c5ce7'),
  };
}

function syncTheme() {
  if (typeof window.hostPageTheme !== 'function') return;
  window.hostPageTheme(JSON.stringify(themeColors()));
}

function onClick() {
  if (typeof window.hostPlugins !== 'function') {
    G.ui.toast('内置浏览器只在原生窗口里可用');
    return;
  }
  window.hostPlugins(JSON.stringify(payload()));
}

/* 网页里的三点菜单发回来（宿主原样转发）：只认 id + on，label 与动作同源。 */
function onHostAction(payload) {
  let msg = payload;
  if (typeof msg === 'string') {
    try { msg = JSON.parse(msg); } catch (err) { return; }
  }
  if (!msg || typeof msg !== 'object') return;
  if (msg.act === 'toggle') setPref(msg.id, 'enabled', !!msg.on);
  else if (msg.act === 'show') setPref(msg.id, 'shown', !!msg.on);
  else if (msg.act === 'lang') {
    // 插件面板的翻译条目右键菜单选语种，落点与顶栏图标右键菜单同一处
    if (G.browsertab && typeof G.browsertab.setLang === 'function') {
      G.browsertab.setLang(msg.code);
    }
  }
}

function init() {
  const btn = $('bAssets');
  if (btn) btn.addEventListener('click', onClick);
  /* 翻译开关真相在 browsertab，启动时把图标状态对齐；库的 auto/lang 由 hydrate
     异步补回（见 restoreTranslatePref）。⛔ 不能反过来用图标偏好去调 toggleTranslate
     ——会把用户上次开着的自动翻译关掉。 */
  if (G.browsertab && typeof G.browsertab.translateActive === 'function') {
    state.translate.enabled = !!G.browsertab.translateActive();
  }
  renderShortcuts();
  apply();                               // 上次开着的插件在启动时就落回页面
  hydrate();                             // 库里的值到了再覆盖一次（重启后仍生效）
  syncTheme();
  if (typeof MutationObserver === 'function') {
    new MutationObserver(syncTheme).observe(document.documentElement, {
      attributes: true, attributeFilter: ['data-theme', 'data-accent'],
    });
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}

G.pluginmgr = { onHostAction, setPref, state: () => clone(state),
                onTranslateChanged, onLangChanged, publish };
})(window.Garden);
