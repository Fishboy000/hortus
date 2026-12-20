window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 手机端外壳（安卓 WebView 薄壳）：html[data-host="mobile"] 由 boot-theme.js 在首帧按
// ?host=mobile 挂上。本文件只管桌面没有的事：
//   1) 底部导航（目录 / ＋新建 / 图谱；M7 去掉了点了没反应的「笔记」，M8 去掉「设置」——右上角齿轮已有）
//   2) 侧栏变左侧抽屉：点左上花朵或底部「目录」开合；从屏幕左缘向右划跟手拉出、抽屉面上左划收起
//   3) 报给设置页与功能区哪些入口在手机端藏掉（pet / keys / login；ai / attachments / agent-access）
//      AI 助手入口只留右上角叶子按钮（M8：不再放进树状栏）
//   4) 把页面底色同步给原生壳（状态栏 / 系统导航栏区域的底色与图标明暗，见 MainActivity.kt::setChromeColor）
// 桌面端 isMobile() 为 false，init() 直接返回，DOM 与行为一点不改。

const HIDE_SETTINGS = ['pet', 'keys', 'login'];
// M8：AI 助手入口移到顶栏叶子按钮，轨道不再重复放「AI 助手」；附件与外部接入仍藏
const HIDE_FEATURES = ['ai', 'attachments', 'agent-access'];
const EDGE = 24;                 // 左缘热区（CSS px）：手指从这一条里往右划拉出抽屉
let wired = false;
let drag = null;                 // 跟手拖动状态（见「侧栏抽屉跟手滑出」段）

function isMobile() {
  return document.documentElement.dataset.host === 'mobile';
}

function settingsAllowed(id) {
  return HIDE_SETTINGS.indexOf(id) < 0;
}

function featureAllowed(id) {
  return HIDE_FEATURES.indexOf(id) < 0;
}

/* ---------------- 抽屉 ---------------- */
function drawerOpen() {
  return document.documentElement.classList.contains('mdrawer-open');
}

function setDrawer(open) {
  if (open && G.mobileRpanel && G.mobileRpanel.isOpen && G.mobileRpanel.isOpen()) {
    G.mobileRpanel.close();                 // 左右抽屉互斥：开左树先收右侧反链抽屉
  }
  document.documentElement.classList.toggle('mdrawer-open', !!open);
  if (open && G.hovercard) G.hovercard.hide();
  syncNav();
}

function closeDrawer() {
  if (drawerOpen()) setDrawer(false);
}

function toggleDrawer() {
  if (drawerOpen()) {
    setDrawer(false);
    return;
  }
  // 图谱 tab 下 #view-edit 是 display:none，抽屉藏在里面；先切回笔记页再开
  const active = document.querySelector('.tab.active');
  if (active && active.dataset.tab !== 'edit' && G.apptab) G.apptab.switchTab('edit');
  setDrawer(true);
}

/* ---------------- 底部导航 ---------------- */
/* 能走 data-act 的一律交给 app-bind.js 的全局委托（switchTab / new），
   只有「目录」是手机端独有的抽屉开关，用 data-mact 自己接。
   M7：去掉「笔记」——它只是切回笔记页这个 tab，人本来就在这页上，点了没反应；
   图谱页里要回笔记用图谱自己的「返回笔记」按钮（#gvClose）或顶栏返回。
   M8：去掉「设置」——顶栏右上角齿轮一直可见，底部不再重复放一个入口。 */
function navBtn(opts) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'mnav-btn' + (opts.cls ? ' ' + opts.cls : '');
  if (opts.id) btn.id = opts.id;
  if (opts.mact) btn.dataset.mact = opts.mact;
  if (opts.act) btn.dataset.act = opts.act;
  if (opts.tab) {
    btn.dataset.act = 'switchTab';
    btn.dataset.tab = opts.tab;
  }
  btn.innerHTML = (G.icons ? G.icons.html(opts.icon, opts.size || 22) : '')
    + '<span class="mnav-lb">' + opts.label + '</span>';
  return btn;
}

function build() {
  const app = document.querySelector('.app');
  if (!app || document.getElementById('mnav')) return;
  const mask = document.createElement('div');
  mask.id = 'mdrawerMask';
  mask.className = 'mdrawer-mask';
  app.appendChild(mask);

  const nav = document.createElement('nav');
  nav.id = 'mnav';
  nav.className = 'mnav';
  nav.setAttribute('aria-label', '底部导航');
  nav.appendChild(navBtn({ id: 'mnavDrawer', mact: 'drawer', icon: 'tree', label: '目录' }));
  nav.appendChild(navBtn({ act: 'new', icon: 'plus', label: '新建', cls: 'mnav-new', size: 20 }));
  nav.appendChild(navBtn({ tab: 'graph', icon: 'graph', label: '图谱' }));
  app.appendChild(nav);
}

/* 亮哪一格：看顶栏 .tab.active（顶栏隐藏了，类名仍是唯一事实源）与抽屉开关 */
function syncNav() {
  const nav = document.getElementById('mnav');
  if (!nav) return;
  const active = document.querySelector('.tab.active');
  const tab = active ? active.dataset.tab : 'edit';
  nav.querySelectorAll('.mnav-btn[data-tab]').forEach((btn) => {
    btn.classList.toggle('on', btn.dataset.tab === tab);
  });
  const drawerBtn = document.getElementById('mnavDrawer');
  if (drawerBtn) {
    drawerBtn.classList.toggle('on', drawerOpen());
    drawerBtn.setAttribute('aria-expanded', drawerOpen() ? 'true' : 'false');
  }
}

/* ---------------- 侧栏抽屉跟手滑出（M7） ----------------
   关着：手指落在左缘 EDGE 内向右划 → 抽屉跟手（transform 直接跟手指位移，遮罩透明度同步）；
         松手位移过 1/3 宽或速度够 → 展开，否则回弹。
   开着：手指落在抽屉面上向左划 → 跟手收起；松手过 1/4 宽或速度够 → 收起，否则弹回。
   竖向为主的滑动让给页面滚动；设置 / 园丁浮层开着时不抢手势。拖动期间 html 挂 .mdrawer-drag（css 关过渡）。 */
function overlayOpen() {
  if (G.settings && G.settings.isOpen && G.settings.isOpen()) return true;
  if (G.gardener && G.gardener.isOpen && G.gardener.isOpen()) return true;
  return false;
}

function touchPoint(event) {
  const t = (event.touches && event.touches[0]) || (event.changedTouches && event.changedTouches[0]);
  return t ? { x: t.clientX, y: t.clientY } : null;
}

function onTouchStart(event) {
  if (!isMobile() || drag) return;
  if (!event.touches || event.touches.length !== 1) return;
  if (overlayOpen()) return;
  // 右侧反链抽屉开着/拖动中时，左缘手势让给它（否则会隔着遮罩把左树也拉出来）
  if (document.documentElement.classList.contains('mrpanel-open')
    || document.documentElement.classList.contains('mrpanel-drag')) return;
  const p = touchPoint(event);
  if (!p) return;
  const side = document.getElementById('sidebar');
  if (!side) return;
  const w = side.offsetWidth || 280;
  if (drawerOpen()) {
    const target = event.target;
    const onSide = target && side.contains && side.contains(target);
    if (p.x <= w && onSide) {
      drag = { mode: 'close', sx: p.x, sy: p.y, lastX: p.x, lastT: Date.now(), vx: 0, w, moved: false, dx: 0 };
    }
    return;
  }
  if (p.x > EDGE) return;
  drag = { mode: 'open', sx: p.x, sy: p.y, lastX: p.x, lastT: Date.now(), vx: 0, w, moved: false, dx: 0 };
}

function onTouchMove(event) {
  if (!drag) return;
  if (!event.touches || event.touches.length !== 1) return;
  const p = touchPoint(event);
  if (!p) return;
  const dx = p.x - drag.sx;
  const dy = p.y - drag.sy;
  if (drag.mode === 'open') {
    if (dx <= 0) return;
    if (!drag.moved && Math.abs(dy) > Math.abs(dx)) { drag = null; return; }   // 竖划：让给滚动
    dragMove(event, p, Math.min(drag.w, dx));
  } else {
    if (dx >= 0) return;
    if (!drag.moved && Math.abs(dy) > Math.abs(dx)) { drag = null; return; }
    dragMove(event, p, Math.max(-drag.w, dx));
  }
}

function dragMove(event, p, offset) {
  const now = Date.now();
  const dt = now - drag.lastT;
  if (dt > 0) drag.vx = drag.vx * 0.5 + ((p.x - drag.lastX) / dt) * 0.5;
  drag.lastX = p.x;
  drag.lastT = now;
  drag.moved = true;
  drag.dx = offset;
  if (event.cancelable !== false && event.preventDefault) event.preventDefault();
  const side = document.getElementById('sidebar');
  const mask = document.getElementById('mdrawerMask');
  const html = document.documentElement;
  html.classList.add('mdrawer-drag');
  if (side) side.style.transform = 'translateX(' + Math.round(drag.mode === 'open' ? offset - drag.w : offset) + 'px)';
  if (mask) {
    const progress = drag.mode === 'open' ? offset / drag.w : (drag.w + offset) / drag.w;
    mask.style.opacity = String(Math.max(0, Math.min(1, progress)));
  }
}

function onTouchEnd(event) {
  if (!drag) return;
  if (drag.moved && event.cancelable && event.preventDefault) event.preventDefault();
  endDrag(false, event);
}

function onTouchCancel() {
  if (!drag) return;
  endDrag(true, null);
}

function endDrag(cancelled, event) {
  const st = drag;
  drag = null;
  if (!st || !st.moved) return;
  const side = document.getElementById('sidebar');
  const mask = document.getElementById('mdrawerMask');
  const html = document.documentElement;
  if (!cancelled && event) {
    const p = touchPoint(event);
    if (p) {
      const dt = Date.now() - st.lastT;
      if (dt > 0) st.vx = st.vx * 0.5 + ((p.x - st.lastX) / dt) * 0.5;
    }
  }
  // 先摘拖动期类与行内样式：过渡恢复后从当前手指位置滑到落点
  html.classList.remove('mdrawer-drag');
  if (side) side.style.transform = '';
  if (mask) mask.style.opacity = '';
  if (cancelled) { syncNav(); return; }
  if (st.mode === 'open') {
    setDrawer(st.dx > st.w * 0.32 || st.vx > 0.35);
  } else {
    setDrawer(!(st.dx < -st.w * 0.28 || st.vx < -0.35));
  }
}

/* 页面底色同步给原生壳：状态栏 / 系统导航栏区域的底色跟页面一致，图标明暗跟主题走。
   壳里 MainActivity.kt::NativeBridge.setChromeColor(cssColor, dark)。老壳没有这个方法就跳过。 */
function syncChrome() {
  const br = window.HortusNative;
  if (!br || typeof br.setChromeColor !== 'function') return;
  try {
    const bg = window.getComputedStyle(document.body).backgroundColor || '';
    br.setChromeColor(bg, document.documentElement.dataset.theme === 'dark');
  } catch (e) { /* 环境不支持：忽略 */ }
}

/* ---------------- 事件 ---------------- */
function onClick(event) {
  const target = event.target && event.target.closest ? event.target : null;
  if (!target) return;
  if (target.closest('#mdrawerMask')) {
    closeDrawer();
    return;
  }
  if (target.closest('.tb-brand')) {      // 顶栏左上花朵 = 目录开关（手机端）
    toggleDrawer();
    return;
  }
  const btn = target.closest('.mnav-btn');
  if (btn) {
    if (btn.dataset.mact === 'drawer') toggleDrawer();
    else {
      // switchTab / new 由 app-bind.js 的委托执行；这里只收抽屉与刷新高亮
      closeDrawer();
      setTimeout(syncNav, 0);
    }
    return;
  }
  if (!drawerOpen()) return;
  // 抽屉里点了节点 / 底栏动作 / 命令类轨道按钮：收起抽屉把主区让出来；
  // 轨道里的 view 类（树 / 最近 / 收藏）是切左栏视图，抽屉保持打开。
  if (target.closest('.sidebar .node, .sidebar .side-row, .sidebar .sact-btn,'
    + ' .sidebar .more-item, .sidebar .rbtn[data-kind="command"]')) {
    closeDrawer();
  }
}

function onKey(event) {
  if (event.key === 'Escape' && drawerOpen()) {
    event.preventDefault();
    event.stopPropagation();
    closeDrawer();
  }
}

/* 安卓返回键（MainActivity.kt::onBackPressed 通过 evaluateJavascript 问一句）：
   抽屉开着先收抽屉，设置面板、园丁抽屉开着先关浮层；返回 true = 我消化了，别退出 App。 */
function handleBack() {
  if (G.mobileRpanel && G.mobileRpanel.isOpen && G.mobileRpanel.isOpen()) {
    G.mobileRpanel.close();
    return true;
  }
  if (drawerOpen()) {
    closeDrawer();
    return true;
  }
  if (G.gardener && G.gardener.isOpen && G.gardener.isOpen()) {
    G.gardener.close();
    return true;
  }
  if (G.settings && G.settings.isOpen && G.settings.isOpen()) {
    G.settings.close();
    return true;
  }
  return false;
}

/* 切后台 / 系统要回收进程前的「抢救落盘」：编辑器防抖里没发出去的那一笔、白板的脏改动立刻写回去。
   壳里 MainActivity.kt::onPause 会主动调它；页面隐藏（visibilitychange / pagehide）时也调一次。 */
function flush() {
  let pending = 0;
  try {
    if (G.whiteboard && G.whiteboard.isActive && G.whiteboard.isActive() && G.whiteboard.save) {
      G.whiteboard.save();
      pending += 1;
    }
  } catch (e) { /* 白板没打开 / 还没就绪：忽略 */ }
  try {
    const ed = G.shell && G.shell.editor;
    if (ed && ed.dirty && ed.flush) {
      ed.flush();
      pending += 1;
    }
  } catch (e) { /* 编辑器未就绪 */ }
  return pending;
}

function init() {
  if (!isMobile() || wired) return;
  wired = true;
  build();
  document.addEventListener('click', onClick);
  document.addEventListener('keydown', onKey, true);
  document.addEventListener('touchstart', onTouchStart, { passive: true });
  document.addEventListener('touchmove', onTouchMove, { passive: false });
  document.addEventListener('touchend', onTouchEnd, { passive: false });
  document.addEventListener('touchcancel', onTouchCancel, { passive: true });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flush();
  });
  if (window.addEventListener) window.addEventListener('pagehide', flush);
  syncChrome();
  if (typeof MutationObserver === 'function' && document.documentElement) {
    try {
      new MutationObserver(syncChrome).observe(document.documentElement,
        { attributes: true, attributeFilter: ['data-theme'] });
    } catch (e) { /* 观察不了主题变化就只同步启动那一次 */ }
  }
  syncNav();
  if (G.mobileRpanel && G.mobileRpanel.init) G.mobileRpanel.init();   // 右侧反链抽屉：右缘跟手滑出 / 右划收起
  if (G.mobileTree && G.mobileTree.init) G.mobileTree.init();   // 树状栏触控（单击进入 / 长按菜单）
}

/* 长按树节点弹菜单时调用：别让同一次触摸被抽屉拖动接管 */
function cancelDrag() {
  drag = null;
  const html = document.documentElement;
  if (!html || !html.classList) return;
  html.classList.remove('mdrawer-drag');
  const side = document.getElementById('sidebar');
  const mask = document.getElementById('mdrawerMask');
  if (side) side.style.transform = '';
  if (mask) mask.style.opacity = '';
}

G.mobile = { isMobile, settingsAllowed, featureAllowed, init, openDrawer: () => setDrawer(true),
  closeDrawer, toggleDrawer, syncNav, handleBack, flush, syncChrome, cancelDrag };
})(window.Garden);