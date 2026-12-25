/* 白板撤销 / 重做栈（业务动作在 wb-actions；这里只管快照栈与带回退标记的批量撤销）。
   snapshot(tag) 可给这一次快照挂标记：园丁白板提案落板时挂 bp:<attId>:<proposalId>，
   聊天里的提案卡点「撤销本次提案」时用 undoTagged(tag) 核对栈顶仍是这一批才撤回；
   之后用户又改过白板（栈顶换人）就拒绝，让用户用画布撤销键逐步退回。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
let ctx = null;
let undoStack = [];
let redoStack = [];

function init(c) { ctx = c; undoStack = []; redoStack = []; }

function current() { return JSON.stringify({ nodes: ctx.state.nodes, edges: ctx.state.edges }); }

function snapshot(tag) {
  if (!ctx) return;
  undoStack.push({ text: current(), tag: tag || '' });
  if (undoStack.length > 30) undoStack.shift();
  redoStack.length = 0;            // 新改动一进来，「重做」这条链就作废
}

/* 回到快照：只回退 nodes / edges，清掉两种选中态，标 dirty 并重画 + 同步左栏引用。 */
function swap(entry, msg) {
  const snap = JSON.parse(entry.text);
  ctx.state.nodes = snap.nodes;
  ctx.state.edges = snap.edges;
  ctx.state.sel = null;
  ctx.state.selEdge = null;
  ctx.state.dirty = true;
  ctx.rebuild();
  ctx.applyView(ctx.state.view);
  if (msg) G.ui.toast(msg);
  if (B.actions && B.actions.syncLocalRefs) B.actions.syncLocalRefs();
}

function undo() {
  if (!undoStack.length || !ctx || ctx.state.readonly) return;
  const entry = undoStack.pop();
  redoStack.push({ text: current(), tag: entry.tag });
  if (redoStack.length > 30) redoStack.shift();
  swap(entry, '已撤销');
}

function redo() {
  if (!redoStack.length || !ctx || ctx.state.readonly) return;
  const entry = redoStack.pop();
  undoStack.push({ text: current(), tag: entry.tag });
  if (undoStack.length > 30) undoStack.shift();
  swap(entry, '已重做');
}

function canUndo() { return undoStack.length > 0; }
function canRedo() { return redoStack.length > 0; }

function undoTag() {
  const top = undoStack[undoStack.length - 1];
  return top ? (top.tag || '') : '';
}

function undoTagged(tag) {
  if (!tag || undoTag() !== tag) return false;
  undo();
  return true;
}

B.history = { init, snapshot, undo, redo, canUndo, canRedo, undoTag, undoTagged };
})(window.Garden);