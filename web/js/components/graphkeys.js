window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱键盘（2026-12-02）：+/− 缩放、Esc 逐层收起。
// 带修饰的组合键仍归 app-keys（Ctrl+F 那条在那边按语境分派），这里只认无修饰的单键。
// 单独一份而不是塞进 graphzoom.js：那条只管图标条，键盘不归它，也别把它的行数撑上去。

/* 主键盘上按 + 实际是 Shift+=，event.key 会给 '+'；小键盘给 '+' 也一样。
   给 '=' 再留一条，是照顾「Shift 没按稳」的手感。 */
const ZOOM_KEYS = { '+': 1.25, '=': 1.25, '-': 0.8 };

/* 只有图谱露脸时键盘才归它 —— 笔记视图里的 + 号该归编辑器 */
function view() {
  const el = document.getElementById('view-graph');
  return el && !el.hidden ? el : null;
}

/* 焦点在输入框 / contenteditable 里就不抢：搜索框要能正常打 + 和 - */
function typing(target) {
  return !!target && (/^(INPUT|TEXTAREA)$/.test(target.tagName) || target.isContentEditable);
}

function onKey(event) {
  if (!view() || event.ctrlKey || event.metaKey || event.altKey) return;
  if (typing(event.target)) return;
  const factor = ZOOM_KEYS[event.key];
  if (!factor) return;
  event.preventDefault();
  if (G.graphrender) G.graphrender.zoomBy(factor);
}

/* Esc 逐层收：先顶栏搜索下拉（图谱里用的是同一个全局搜索框），再「只看这一圈」
   （聚焦叠在筛选之上，先退这一层），最后详情/图例面板；都收干净才把 Esc 让回「返回上一级」。
   退聚焦走 graphview.exitFocus：它连面板与高亮一起收，并保住「只看这一圈」的开关——
   开关开着，回到全图后下一次单击节点还会照旧聚焦。
   最后一层面板只收面板、不动高亮（2026-12-09：单击不再自动弹详情，面板是独立的一层窗户，
   收起它不该把用户正在看的那一圈也擦掉）。
   返回 true 表示这一下 Esc 被图谱吃掉了。 */
function escapeLayer() {
  const el = view();
  if (!el) return false;
  const dd = document.getElementById('gsearchDd');
  if (dd && dd.style.display === 'block') { G.gslist.hide(dd); return true; }
  if (G.graphexpand && G.graphexpand.focus() != null) {
    if (G.graphview && G.graphview.exitFocus) { G.graphview.exitFocus(); return true; }
    // 兜底：exitFocus 没挂上时按老路径退（别因为一个方法缺失把 Esc 变成死键）
    G.graphexpand.setFocus(null);
    if (G.graphview) G.graphview.apply(false);
    if (G.graphrender && G.graphrender.refit) G.graphrender.refit();
    return true;
  }
  const panel = el.querySelector('#graphDetail');
  if (panel && !panel.hidden) {
    if (G.graphpanel) G.graphpanel.hide();
    else panel.hidden = true;
    return true;
  }
  return false;
}

function bind() {
  window.addEventListener('keydown', onKey);
}

G.graphkeys = { bind, escapeLayer };
})(window.Garden);
