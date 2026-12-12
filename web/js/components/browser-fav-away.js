window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 点应用页的任何地方，把网页里的「收藏至」面板收掉。

   面板画在网页内部（bm/save-panel.js）：那个文档只看得到自己页面里的点击，工具栏、
   标签条、侧栏这些应用页的空白，它一概收不到——不补这一条，用户点哪都关不掉，只能
   回去找那个 × 或者记得按 Esc。

   星标自己跳过：点星是开 / 关，这一手交给网页里的面板判（它同步知道自己是开着还是
   关着，不受桥消息的延迟影响）；这里再插一句，会把「开」误判成「关」。

   闸门用 browser-fav 的 isOpen()：没开着就别往宿主发消息——应用页每点一下都过一趟桥
   很没必要，而且宿主那边还要跑一次 eval。 */

function away(e) {
  const api = G.browserfav;
  if (!api || !api.isOpen || !api.isOpen()) return;
  const btn = document.getElementById('bFav');
  const t = e && e.target;
  if (btn && t && btn.contains && btn.contains(t)) return;
  api.closePanel();
}

function init() {
  /* pointerdown 覆盖鼠标以外的指针（触控 / 触控笔）；mousedown 是老引擎的兜底。
     两条都挂不会关两次：第一下把 dlg 清掉，第二条进来时 isOpen() 已经是 false。 */
  ['pointerdown', 'mousedown'].forEach((type) => {
    document.addEventListener(type, away, true);
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
})(window.Garden);
