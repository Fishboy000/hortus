window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 顶栏 tab 与「返回图谱」按钮：tab 决定哪个 .view 可见，图谱 tab 还负责开/关图。

const shell = G.shell;

/* ---------------- 顶栏 tab ----------------
   高亮块的滑动整套在 css/layout.css（:has() 盯 .active 选位移），这里只翻 class。
   切换入口不止 switchTab：app.js 的 syncTabs、views/browser.js 的 claimView、
   views/graph.js 的 close 都自己 classList.toggle('.active')。样式盯的是状态本身
   而不是某一次调用的回调，所以这些路径不用各自补一次动画，也不会出现
   「换了 tab 高亮块留在原地」。 */
function switchTab(tab) {
  const active = document.querySelector('.tab.active');     // 切走前记下来源：图谱靠它判要不要自动聚焦当前节点
  const from = active ? active.dataset.tab : '';
  document.querySelectorAll('.tab').forEach((t) => {
    t.classList.toggle('active', t.dataset.tab === tab);
  });
  document.querySelectorAll('.view').forEach((v) => {
    v.style.display = v.id === `view-${tab}` ? '' : 'none';
  });
  G.hovercard.hide();
  syncGraphView(tab, from);
  // 列表不随切 tab 收起：搜完切去别的页面仍能直接点（点一条时按「那一刻」的场景跳转）。
  // 这里只让 gssearch 按新场景把徽标重画一遍（图谱补「未显示」、笔记页去掉）。
  if (G.gssearch && G.gssearch.refresh) G.gssearch.refresh();
}

/* 顶栏「知识图谱」tab 与轨道按钮走同一条路：切到 graph 就开图，切走就关图。
   不开图的话 #view-graph 只有骨架没有画布，点了会看见空白页。 */
function syncGraphView(tab, from) {
  if (!G.graphview) return;
  if (tab === 'graph') {
    setBackGraphVisible(false);          // 已经回到图谱了，返回按钮收起来
    G.graphview.open(from);              // from 给自动聚焦判来源（只有从笔记编辑切来才聚焦当前节点）
    return;
  }
  if (G.graphview.isOpen()) G.graphview.close();
}

/* 图谱里的「返回」按钮：只有从图谱跳过来时才出现，点它回图谱。
   笔记与白板共用这个入口——图谱是全屏覆盖层，open() 会置顶 tab 并收起本按钮。 */
function setBackGraphVisible(on) {
  if (shell.dom.backGraph) shell.dom.backGraph.hidden = !on;
}

function openGraphFromNote() {
  if (!G.graphview) {
    G.ui.toast('图谱功能还没加载');
    return;
  }
  G.graphview.open();          // 不带 from = 从笔记/白板回来（会聚焦当前节点）；内部会置顶栏 tab 并收起本按钮
}

/* 顶栏 tab 顺序循环（快捷键 Ctrl+Tab）：定位到下一个 tab 按钮再点它，
   图谱开关、浏览器 claimView 都挂在点击链路上，直接 switchTab 会漏掉这些。
   连发要挡一层：长按 / 键盘自动重复会在几十毫秒里连点好几次，每次都要
   开图、收图、铺浏览器层——2026-12-11 连按 alt+tab 卡死就是这条链被拉爆的
   形状。120ms 比人手连点快，但比系统重复键慢。 */
const CYCLE_MIN_MS = 120;
/* 用单调时钟：Date.now() 会被校时 / 手动改时间往回拨，拨回后 `now - lastCycle`
   变负，切标签会被静默冻住直到墙上时间追上来。 */
const nowMs = () => (typeof performance !== 'undefined' && performance.now
  ? performance.now() : Date.now());
let lastCycle = 0;

function cycleTab() {
  const now = nowMs();
  if (now - lastCycle < CYCLE_MIN_MS) return;
  lastCycle = now;
  const tabs = Array.from(document.querySelectorAll('.tb-tabs .tab[data-tab]'));
  if (!tabs.length) return;
  const index = tabs.findIndex((t) => t.classList.contains('active'));
  tabs[(index + 1) % tabs.length].click();
}

G.apptab = { switchTab, syncGraphView, setBackGraphVisible, openGraphFromNote, cycleTab };
})(window.Garden);
