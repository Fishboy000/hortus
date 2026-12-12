/* 起始页「动起来的时候把图标玻璃摘掉」。

   37 块图标块的 backdrop-filter 造价不在有没有这条 CSS，而在**它背后的东西每帧
   变不变**：背后静止（图片壁纸、纯色）浏览器缓存一次就够，动起来则每块每帧重跑
   一次高斯。全页带 backdrop-filter 的节点实测 48 个，其中 37 个是图标。三个运动
   窗口都在这条线上（CSS 见 start-apps.css）：

     .shot-busy  聚焦沉浸：`.wall` 整屏 blur + scale 过渡，时长由 --shot-ms 定
     .rise-busy  首屏入场：`.sheet` 的 rise 450ms 带着整盘图标一起位移
     .scrolling  图标盘滚动：窄窗才滚得动，滚动时图标自己在动＝自己的采样源在变

   和抽屉滑出期的 `.slide-busy` 是同一招，区别只在这里由「运动」而不是「开关」驱动。

   为什么不写在 focusfx.js / searchlook.js 里各调一次：`html.focusing` 与
   `html.shot-peek` 拉开的是**同一条** `.wall` 过渡，挂在元素自身上两个入口都覆盖，
   将来再加第三个入口也不用回来改这里。

   ★ 三处都必须有兜底计时器。`transitionend` / `animationend` 不一定发（过渡被中断、
   元素被隐藏、reduced-motion 把 transition 设成 none），只拿一次性事件当兜底会永久
   停在「没有玻璃」上——这类亏仓库里已经吃过（`bounce.onfinish` 走 oncancel 那次）。
   兜底时长按 --shot-ms 算，读不到按默认 340ms。
*/

(function () {
  'use strict';

  var PAD = 140;          // 过渡跑完到戴回之间留一点余量，别在最后一帧把玻璃装回去
  var FALLBACK_MS = 340;  // 与 searchlook.js 的 DEFAULTS.ms 同一口径
  var RISE_MS = 450;      // 与 start.css 的 `rise .45s` 同一口径
  var SCROLL_MS = 150;    // 停手 150ms 就戴回：滚轮一格一格地打，间隙没必要来回摘戴

  var root = document.documentElement;
  var reduce = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  var shotTimer = 0;
  var riseTimer = 0;
  var scrollTimer = 0;

  /* 过渡时长读 --shot-ms（searchlook.js 写在 html 的内联样式上）。读不到、或读到
     0（用户把效果关了，此时压根不会有过渡）都按默认值当代替的看门狗时长。 */
  function shotMs() {
    var raw = '';
    try {
      raw = window.getComputedStyle(root).getPropertyValue('--shot-ms') || '';
    } catch (e) {
      return FALLBACK_MS;
    }
    var value = parseFloat(raw);
    return isFinite(value) && value > 0 ? value : FALLBACK_MS;
  }

  /* ---------------- 聚焦沉浸（.shot-busy） ---------------- */

  function offShot() {
    clearTimeout(shotTimer);
    shotTimer = 0;
    root.classList.remove('shot-busy');
  }

  function onWallMove(e) {
    if (e.propertyName !== 'filter' && e.propertyName !== 'transform') return;
    root.classList.add('shot-busy');
    clearTimeout(shotTimer);
    shotTimer = setTimeout(offShot, shotMs() * 2 + PAD);
  }

  function onWallEnd(e) {
    if (e.propertyName !== 'filter' && e.propertyName !== 'transform') return;
    offShot();
  }

  /* ---------------- 首屏入场（.rise-busy） ---------------- */

  function offRise() {
    clearTimeout(riseTimer);
    riseTimer = 0;
    root.classList.remove('rise-busy');
  }

  function bindRise(sheet) {
    /* 入场是 CSS animation，没有过渡事件可听；而且它在我们这个脚本跑之前就已经
       开始了（脚本挂在 body 末尾），所以先戴上、等 animationend 摘。 */
    root.classList.add('rise-busy');
    riseTimer = setTimeout(offRise, RISE_MS + PAD);
    sheet.addEventListener('animationend', function (e) {
      if (e.animationName === 'rise') offRise();
    });
  }

  /* ---------------- 图标盘滚动（.scrolling） ---------------- */

  function bindScroll(grid) {
    grid.addEventListener('scroll', function () {
      grid.classList.add('scrolling');
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(function () {
        scrollTimer = 0;
        grid.classList.remove('scrolling');
      }, SCROLL_MS);
    }, { passive: true });
  }

  function boot() {
    var wall = document.querySelector('.wall');
    if (wall) {
      wall.addEventListener('transitionrun', onWallMove);
      wall.addEventListener('transitionend', onWallEnd);
    }
    var sheet = document.querySelector('.sheet');
    /* reduced-motion 下 start.css 把 animation 设成 none：没有运动窗口，不戴。 */
    if (sheet && !(reduce && reduce.matches)) bindRise(sheet);
    var grid = document.getElementById('apps');
    if (grid) bindScroll(grid);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
