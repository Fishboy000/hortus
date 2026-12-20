window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右侧栏的折叠机制：区块（大纲 / 反链 / 引用）走高度，整栏抽屉走宽度，都交给
// components/inlineanim.js 那一份过渡与收尾。这里只管「量两端 + 什么时候挂落定态」。
//
// 为什么落定态要推迟：区块的 .closed 与整栏的 .collapsed 都是 display:none，
// 过渡不了，动画期必须让行 / 主体留在流里，播完才挂上去。
//
// 从 rightpanel.js 拆出来的第二个文件（第一个是 outlinks.js）：那边加完区块与抽屉
// 顶到 300 行红线。这里不碰数据与渲染，只认三个 id。

let panelW = 0;                       // 主体展开态的自然宽（首次量到后记住）

function byId(id) { return document.getElementById(id); }

function isMobileHost() {
  const root = document.documentElement;
  return !!(root && root.dataset && root.dataset.host === 'mobile');
}

/* 箭头：折叠 « / 展开 »。两条折线走 CSS 的 scaleX 翻转，中途经过竖直直线态。
   instant 只给首帧与后端偏好重放——那时不该在页面打开时莫名翻一下。
   fold 时与宽度动画同一帧切 .open，两个动画同时起停。
   手机端（M25）右栏改为右缘跟手抽屉：mrpanel-open 同时驱动右栏滑入与遮罩，
   右栏打开时顺手收掉左树抽屉，避免两层遮罩叠着。 */
function paintMobileBtn(collapsed) {
  if (isMobileHost()) {
    document.documentElement.classList.toggle('mrpanel-open', !collapsed);
    if (!collapsed && G.mobile && G.mobile.closeDrawer) G.mobile.closeDrawer();
  }
  const mbtn = byId('rpMobileBtn');
  if (!mbtn) return;
  mbtn.classList.toggle('on', !collapsed);
  mbtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
  mbtn.title = collapsed ? '查看反链与引用' : '收起反链栏';
}

function paintArrow(btn, collapsed, instant) {
  if (!btn) return;
  if (instant) btn.classList.add('no-anim');
  btn.classList.toggle('open', !collapsed);
  if (instant) {
    void btn.offsetWidth;                // 强制重排，让「无过渡」的落定先生效
    btn.classList.remove('no-anim');
  }
  paintMobileBtn(collapsed);
}

/* 区块：初始 / 偏好重放时落定，不播动画（页刚打开就在长会闪）。 */
function settleSection(id, open) {
  const sec = byId(id);
  if (!sec) return;
  const list = sec.querySelector('.rp-list');
  const caret = sec.querySelector('.rp-caret');
  if (G.inlineanim) G.inlineanim.cancel(list);
  sec.classList.toggle('closed', !open);
  if (caret) caret.classList.remove('rot');
}

/* 区块：展开 / 收起。箭头不等高度——动画一开始就挂 .rot，不然点了 200ms 内没反应；
   .closed 要等播完，CSS 的 display:none、箭头旋转、updateBodyVisibility 都还认它。 */
function foldSection(id, open, done) {
  const sec = byId(id);
  if (!sec) return;
  const list = sec.querySelector('.rp-list');
  const caret = sec.querySelector('.rp-caret');
  if (caret) caret.classList.toggle('rot', !open);
  const settle = (on) => sec.classList.toggle('closed', on);
  if (!list || !G.inlineanim) {
    settle(!open);
    if (caret) caret.classList.remove('rot');
    if (done) done();
    return;
  }
  G.inlineanim.fold(list, settle, !open, () => {
    if (caret) caret.classList.remove('rot');   // .closed 已接管旋转，撤掉不跳
    if (done) done();
  });
}

/* 整栏：落定不播。 */
function settlePanel(collapsed) {
  const panel = byId('rightPanel');
  const body = byId('rpBody');
  const btn = byId('rpToggle');
  if (!panel || !body) return;
  if (G.inlineanim) G.inlineanim.cancel(body);
  body.style.width = '';
  panel.style.minWidth = '';
  if (!collapsed) panelW = body.offsetWidth || panelW;
  panel.classList.toggle('collapsed', collapsed);
  paintArrow(btn, collapsed, true);
}

/* 整栏抽屉：var(--rp-w) 宽的主体滑出 / 滑回（.right-panel.collapsed .rp-body 是 display:none，
   同一个道理：动画期主体留在流里只裁宽度，落定再挂 .collapsed）。
   收起时内容按冻结宽滑出去（CSS .w-anim > *），不收窄，避免窄栏文字每帧重排。 */
function foldPanel(collapsed, done) {
  const panel = byId('rightPanel');
  const body = byId('rpBody');
  if (!panel || !body) return;
  const btn = byId('rpToggle');
  if (isMobileHost()) {
    // 手机端（M25）：右栏是 fixed 抽屉，滑入/滑出由 CSS transform + mrpanel-open 驱动，不挤压正文
    if (G.inlineanim) G.inlineanim.cancel(body);
    body.style.width = '';
    panel.style.minWidth = '';
    panel.classList.toggle('collapsed', collapsed);
    paintArrow(btn, collapsed, true);
    if (done) done();
    return;
  }
  const was = panel.classList.contains('collapsed');
  paintArrow(btn, collapsed, false);  // 与宽度动画同时开始，不等 200ms
  if (was) panel.classList.remove('collapsed');     // 让主体回到流里才量得到宽
  if (was) panelW = body.offsetWidth || panelW;     // 收起态点开这一次，读到的就是自然宽
  if (!G.inlineanim || !G.inlineanim.motionOK()) {
    if (G.inlineanim) G.inlineanim.cancel(body);
    body.style.width = '';
    panel.style.minWidth = '';
    panel.classList.toggle('collapsed', collapsed);
    if (done) done();
    return;
  }
  // 面板自身是主区的 flex 子项，min-width:auto 会拿内容 min-content 当下限（实测 109px），
  // 宽度只能收到那儿再瞬跳。动画期放开，落定再交回。
  panel.style.minWidth = '0';
  const from = was ? 0 : body.offsetWidth;          // 动画在途时读到的是插值宽，收一半再点不跳
  const finish = () => {
    panel.style.minWidth = '';
    panel.classList.toggle('collapsed', collapsed); // 落定：收起态交给 CSS 的 display:none
    if (done) done();
  };
  G.inlineanim.slideX(body, from, collapsed ? 0 : panelW, finish);
}

G.rpcollapse = { settleSection, foldSection, settlePanel, foldPanel };
})(window.Garden);
