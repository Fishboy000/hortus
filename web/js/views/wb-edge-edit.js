/* 白板连线编辑层：删除/改色/方向/文字，全部落在 JSON Canvas 的 edge 字段上。
   方向内部口径 none / forward / both，落盘换成规范的 fromEnd / toEnd：
   规范里只有 toEnd 默认 arrow，无方向必须显式写 toEnd:none，双向要补 fromEnd:arrow。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};

function edgeOf(ctx) {
  if (!ctx || !ctx.state) return null;
  return ctx.state.edges.find((e) => e.id === ctx.state.selEdge) || null;
}

function directionOf(edge) {
  if (!edge) return 'forward';
  if (edge.fromEnd === 'arrow') return 'both';
  return edge.toEnd === 'none' ? 'none' : 'forward';
}

function finish(ctx, msg) {
  ctx.state.dirty = true;
  ctx.rebuild();
  ctx.applyView(ctx.state.view);
  if (msg) G.ui.toast(msg);
  return true;
}

/* 撤销快照押在改动前；没选中连线、只读态、值没变都不占撤销格。 */
function change(ctx, mutate, msg) {
  if (!ctx || ctx.state.readonly) return false;
  const edge = edgeOf(ctx);
  if (!edge) return false;
  B.actions.snapshot();
  mutate(edge);
  return finish(ctx, msg);
}

function remove(ctx) {
  if (!ctx || ctx.state.readonly) return false;
  const edge = edgeOf(ctx);
  if (!edge) return false;
  B.actions.snapshot();
  ctx.state.edges = ctx.state.edges.filter((e) => e.id !== edge.id);
  ctx.state.selEdge = null;
  return finish(ctx, '已删除连线');
}

function direction(ctx, next) {
  if (!['none', 'forward', 'both'].includes(next)) return false;
  const edge = edgeOf(ctx);
  if (edge && directionOf(edge) === next) return false;
  return change(ctx, (e) => {
    e.fromEnd = next === 'both' ? 'arrow' : 'none';
    e.toEnd = next === 'none' ? 'none' : 'arrow';
  }, '已更改连线方向');
}

/* 复用卡片那套多行编辑窗，只是标题/提示换成连线的说法；空串＝清掉标签。 */
function label(ctx) {
  if (!ctx || ctx.state.readonly || !B.textEdit) return false;
  const edge = edgeOf(ctx);
  if (!edge) return false;
  B.textEdit.open({ text: edge.label || '' }, (text) => {
    const next = text.trim().slice(0, 120);
    if (next === (edge.label || '')) return;
    change(ctx, (e) => { e.label = next; }, '已更新连线文字');
  }, { title: '连线文字', hint: '这段文字显示在连线中点' });
  return true;
}

function run(act, arg, ctx) {
  if (act === 'edge-delete') return remove(ctx);
  if (act === 'edge-color') return change(ctx, (e) => { e.color = arg || ''; });
  if (act === 'edge-direction') return direction(ctx, arg);
  if (act === 'edge-label') return label(ctx);
  return false;
}

B.edgeEdit = { directionOf, run };
})(window.Garden);
