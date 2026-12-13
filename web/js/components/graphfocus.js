window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 「只看这一圈」的模式状态（2026-12-03 用户定）：罗盘是**开关**，不是「跟当前选中项 toggle」。
   打开 → 图标点亮；之后单击圈外节点切成它两跳内的邻域（圈内再点任何一颗只高亮、不动视图）；Esc 或顶部「返回全图」
   回全图但**不动开关**（开关还亮着，下一次单击节点照样聚焦）。再点一次罗盘才关，关时连画面一起退。

   本文件只管 state + 浮标显隐，不碰 d3、不碰节点数据：进出聚焦是换坐标空间，
   要「重绘 → 补选中 → refit」，这些属于画布，由 views/graph.js 通过 init() 注入。
   单独成文件是因为 views/graph.js 已顶 400 行业务红线，这套开关值 45 行。 */

let mode = false;
let hooks = null;
let pill = null;        // #gvFocusBack 由本模块自己取、自己绑，视图那边不必知道它叫什么

function init(opts) {
  hooks = opts || null;
  pill = document.getElementById('gvFocusBack');
  if (pill && !pill.dataset.wired) {
    pill.dataset.wired = '1';
    pill.addEventListener('click', () => exit());
  }
  return !!hooks;
}

function on() {
  return mode;
}

/* 浮标只在「开关开着 + 真在聚焦」时露脸：开关亮着却站在全图时，没什么可返回的 */
function sync() {
  if (!pill) return;
  pill.hidden = !(mode && G.graphexpand.focus() != null);
}

/* 进聚焦：换坐标空间，必须整轮重绘（keep 会把全图的点塞进聚焦视口）。
   但「已经在这张聚焦图里换中心」不再是"重新来过"：保住当前缩放，只把新中心挪到眼前，
   否则每点一个节点都被 fit 重置一次比例（2026-12-03 用户报的「查看节点时视图被重置」）。 */
function enter(id) {
  if (!hooks || id == null) return false;
  const switching = G.graphexpand.focus() != null;
  const prevK = switching && hooks.scale ? hooks.scale() : 0;
  G.graphexpand.setFocus(id);
  hooks.redraw();
  hooks.light(id);                    // redraw 是「重新来过」，中心的高亮要补回来
  if (prevK && hooks.centerOn) hooks.centerOn(id, prevK);
  else hooks.refit();
  sync();
  return true;
}

function exit() {
  if (!hooks || G.graphexpand.focus() == null) return false;
  G.graphexpand.setFocus(null);
  hooks.unlight();
  hooks.hidePanel();                  // 回全图＝这一圈的看板也一并收掉
  hooks.redraw();
  hooks.refit();
  sync();
  return true;
}

function set(next) {
  mode = !!next;
  /* 画布不一定在：这份文件可能先加载，或 graphrender 没载进来。日志里见过
     「Cannot read properties of undefined (reading 'lit')」——没画布就当没有点亮项，
     开关照开，等画布在了下一次单击自然会进圈，不该在这里把整条链掐断。 */
  const litIds = (G.graphrender && G.graphrender.lit) ? G.graphrender.lit() : [];
  if (!mode) exit();                  // 关开关要连画面一起退回全图，否则开关说的和看到的不一致
  else if (litIds.length) enter(litIds[0]);
  if (hooks) {
    hooks.syncBar();                  // 点亮态不归 show，主动推一次
    sync();
  }
  return mode;
}

/* 单击节点：开关开着就只留它这一圈。true 表示已经接管，调用方跳过普通「只高亮」那条。
   **圈内点节点不再换中心**（2026-12-04 用户要求）：换中心要整轮重绘、平移视口，
   而用户此刻只是想点开这一颗看它的连线（详情走右键「节点详情」）。
   返回 false 让调用方走「高亮一跳邻居」，画面、缩放、位置全部不动。
   圈外的节点照旧接管 —— 那是「改看另一个圈子」。 */
function click(id) {
  if (!mode) return false;
  if (G.graphexpand.focus() != null && G.graphexpand.focusHas(id)) return false;
  return enter(id);
}

G.graphfocus = { init, on, enter, exit, set, click, sync };
})(window.Garden);
