window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 侧栏轨道：折叠状态、快捷区条目与「更多」菜单。
// 条目与顺序由 js/features.js 从设置里读，新增功能不用改这里。

const shell = G.shell;

/* ---------------- 整栏抽屉 ---------------- */
// 折叠态以这份变量为准，不看 .collapsed：收起动画播到一半时类还没挂，按类推会把
// 「再点一次」误判成「又要收」，点了没反应（与右栏 rightpanel.js 的 rpCollapsed 同一口径）。
let railCollapsed = false;
let mainW = 0;                          // 主体展开态的自然宽（首次量到后记住）

// 这条抽屉的行程比右栏长（--sidebar-w 默认 280px / --rp-w 默认 152px），沿用共用的 200ms 看不出来「在动」，
// 用户反馈「分不清是瞬变还是滑动」。单独放慢到 300ms，曲线也换成起步缓、尾巴长的一档，
// 让位移能被眼睛跟上；树行与区块仍是 200ms。
const SLIDE_MS = 300;                         // = --dur-slow（左栏长行程抽屉专用）
// 曲线不能再沿用共用的 cubic-bezier(.3,.7,.3,1)：它起步太猛（前 20% 时间就走掉七成行程），
// 落到这种长行程上，眼睛读到的是「一下出来，然后慢慢挪一点」，跟瞬变没区别。
// 换成标准档 (.4,0,.2,1)：起步缓、中段快、尾巴收得平，位移才跟得上。
const SLIDE_EASE = 'cubic-bezier(.4,0,.2,1)';  // = --ease-std

function mainEl() {
  return shell.dom.sidebar ? shell.dom.sidebar.querySelector('.sidebar-main') : null;
}

/* 按钮只认折叠态，不认动画进度：点了立刻换形（三横线 ⇄ 叉号由 .open 驱动，
   见 css/microfx.css），不等 200ms 播完。 */
function railState(collapsed) {
  const t = shell.dom.railToggle;
  if (!t) return;
  t.classList.toggle('open', !collapsed);
  t.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
  t.title = collapsed ? '展开侧栏' : '折叠侧栏';
}

/* 落定：启动时按偏好回放，不播（一进界面自己抽一下是闪）。 */
function settleRail(collapsed) {
  const side = shell.dom.sidebar;
  const body = mainEl();
  railCollapsed = collapsed;
  if (G.inlineanim && body) G.inlineanim.cancel(body);
  if (body) body.style.width = '';
  if (body && !collapsed) {
    side.classList.remove('collapsed');      // 摘掉 display:none 才量得到展开宽
    mainW = body.offsetWidth || mainW;
  }
  if (side) side.classList.toggle('collapsed', collapsed);
  railState(collapsed);
}

/* 整栏抽屉：主体 var(--sidebar-w) ⇄ 0，和右栏 var(--rp-w) 的滑块走同一份 inlineanim.slideX。
   .collapsed 是落定态（display:none，过渡不了），所以动画期主体留在流里只裁宽度，
   播完再挂上去。 */
function foldRail(collapsed, done) {
  const side = shell.dom.sidebar;
  const body = mainEl();
  railCollapsed = collapsed;
  railState(collapsed);
  if (!side || !body) { if (done) done(); return; }
  const was = side.classList.contains('collapsed');
  if (was) side.classList.remove('collapsed');   // 回到流里才量得到宽
  if (was) mainW = body.offsetWidth || mainW;    // 收起态点开这一次，读到的就是自然宽
  if (!G.inlineanim || !G.inlineanim.motionOK()) {
    if (G.inlineanim) G.inlineanim.cancel(body);
    body.style.width = '';
    side.classList.toggle('collapsed', collapsed);
    if (done) done();
    return;
  }
  // 动画在途时 offsetWidth 读到的是插值宽，收一半再点不会跳
  const from = was ? 0 : body.offsetWidth;
  G.inlineanim.slideX(body, from, collapsed ? 0 : mainW, () => {
    side.classList.toggle('collapsed', collapsed);
    if (done) done();
  }, SLIDE_MS, SLIDE_EASE);
}

function setRailCollapsed(collapsed) {
  G.persist.set('dg-rail', collapsed ? '1' : '0');
  return foldRail(collapsed);
}

function toggleRail() {
  return setRailCollapsed(!railCollapsed);
}

function isRailCollapsed() {
  return railCollapsed;
}

function initRail() {
  settleRail(G.persist.readStr('dg-rail') === '1');
}

function expandRail() {
  if (railCollapsed) setRailCollapsed(false);
}

/* 左栏视图（互斥）+ 小功能；图谱走顶栏 tab，不在轨道上。
   附件总览统一走 openAttachmentLibrary()：它顺手把范围打成「全库」，
   否则从轨道点进来会沿用上次的节点范围，看起来像少了一堆文件。 */
const featureActions = {
  tree: () => G.appside.setSideView('tree'),
  attachments: () => G.appnav.openAttachmentLibrary(),
  recent: () => G.appside.setSideView('recent'),
  fav: () => G.appside.setSideView('fav'),
  quicknote: () => G.quicknote.open(),
  theme: () => G.themepanel.open(),
  wander: () => G.wander.next(),
  ai: () => G.gardener.open(),
  'agent-access': () => G.featureSettings.open('agent-access'),
};

function renderRail(opts) {
  if (!shell.dom.railItems) return;
  G.features.render(shell.dom.railItems, opts);
  G.features.wire(shell.dom.railItems, (id) => {
    const run = featureActions[id];
    if (run) return run();
    return G.appbind.placeholder(id);
  });
  bindFeatureCtx(shell.dom.railItems);
}

/* 轨道按钮也走同一套右键菜单：功能设置不必先绕进设置窗口。
   改轨道后重画的是轨道本身；设置列表那边由它自己的回调重画。 */
function bindFeatureCtx(host) {
  if (!G.ctxmenu || !G.ctxmenuFeature) return;
  G.ctxmenu.bind(host, (event) => {
    const btn = event.target.closest('.rbtn[data-feature]');
    if (!btn) return [];
    const f = G.features.get(btn.dataset.feature);
    if (!f) return [];
    return { items: G.ctxmenuFeature.items(f, { onChanged: renderRail }), mark: btn };
  });
}

function toggleMoreMenu() {
  shell.dom.moreMenu.style.display = shell.dom.moreMenu.style.display === 'block' ? 'none' : 'block';
}

G.apprail = { setRailCollapsed, settleRail, toggleRail, isRailCollapsed, initRail, expandRail,
  featureActions, renderRail, toggleMoreMenu };
})(window.Garden);
