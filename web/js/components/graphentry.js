window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 进入图谱时聚焦当前节点（2026-12-18 用户要求）：正处在节点 a 时切到知识图谱 tab，
// 画布直接聚焦 a —— 复用搜索命中的同一条定位链（web/js/views/graph.js::pickHit：
// 可见就高亮 + 飞过去 + 开详情，被层级收起就先展开沿途祖先），这里不重写画布动作。
// 三处口径：
//   ① 「当前节点」= 编辑器正打开的那一篇（G.editView.openId）；欢迎页才退回左树选中项；
//   ② 从浏览器 tab 切来不算「正处于节点」（from 由 web/js/app-tab.js::switchTab 传入）；
//      「返回图谱」直接 open() 不带 from，按从笔记回来处理；
//   ③ 「只看这一圈」开着且圆心在别的节点时，把圆心换到当前节点——否则当前节点在圈外，
//      pickHit 只会报「当前视图未显示该节点」。

const MISSING = '当前视图未显示该节点';

function currentId() {
  if (G.editView && G.editView.openId) {
    const open = G.editView.openId();
    if (open !== null && open !== undefined) return open;
  }
  const state = G.store ? G.store.get() : null;
  return state ? state.selectedId : null;
}

/* 重拉数据前的预展开（性能）：节点被层级收起时，原本要在第一遍全量渲染完再
   reveal + apply(true) 重绘一遍（实测多花 ≈140ms）。这里在 apply 之前先拿 raw
   建一次 graphexpand 并展开沿途祖先，让紧接着的那一遍全量渲染直接带上目标节点。
   只在 open(from) 的 reload 分支用；「只看这一圈」有圆心时交给 enter 换圆心，不抢。 */
function pre(from) {
  if (from !== undefined && from !== 'edit') return null;
  return (raw, show) => {
    if (G.graphexpand.focus() != null) return;
    const id = currentId();
    if (id === null || id === undefined) return;
    const nodes = raw.nodes || [];
    const d = nodes.find((n) => String(n.id) === String(id));
    if (!d) return;
    const links = (raw.links || []).map((l) => ({ source: l.source, target: l.target, type: l.type }));
    G.graphexpand.build(nodes, links);
    const visible = G.graphexpand.pick(show);
    if (visible.some((n) => String(n.id) === String(id))) return;
    const ctx = { shown: visible.length, dense: G.graphrender.isDenseAt(visible.length),
      denseAt: G.graphrender.isDenseAt };
    G.graphexpand.reveal(id, ctx);
  };
}

/* 开图成功后由 web/js/views/graph.js::open 调一次（画布数据已就位）。
   定位失败只提示、不跳回笔记——自动聚焦没中不能把人从图谱甩走。 */
function enter(from) {
  if (from !== undefined && from !== 'edit') return false;
  const id = currentId();
  if (id === null || id === undefined) return false;
  const d = G.graphview.nodeOf(id);
  if (!d) {
    G.ui.toast(MISSING);
    return false;
  }
  if (G.graphexpand.focus() != null && !G.graphexpand.focusHas(d.id)) {
    G.graphfocus.enter(d.id);            // 只看这一圈换圆心：保缩放、重绘、补高亮
    G.graphpanel.show(d);                // 与搜索命中同口径：定位时顺带开详情
    return true;
  }
  G.graphview.pickHit({ key: d.id, jumpId: null });
  return true;
}

G.graphentry = { enter, currentId, pre };
})(window.Garden);