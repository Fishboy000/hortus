window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 标题下那行副标题的实时部分：节点号 / 子项 / 字数 / 选中字数 / 加密。
 *
 * 2026-12-14 从 views/edit.js 拆出来：字数要跟着打字走，选区、150ms 合并、
 * 「白板 / 读失败占位接管标题区时别覆盖」的判断都收在这一处；
 * 视图只在打开节点时画一次，之后由这里按正文变化重画。
 *
 * 口径在 web/js/textstat.js（扫源码，不跑渲染）；这里只管 DOM 与时机。
 */

const store = G.store;

/* 选中文字的字数：编辑态读 textarea 选区，预览态读页面选区。
   Obsidian 的状态栏就是这么报「选中多少字」——写长文时能直接看这一段。 */
function selectedWords(ctx) {
  if (!G.textstat) return 0;
  if (ctx.editor.editing) {
    const ta = ctx.bodyEl.querySelector('.editor');
    if (!ta || ta.selectionStart === ta.selectionEnd) return 0;
    // 焦点已经离开编辑器（去点侧栏、工具栏）就不再报「选中」：选区还留着，
    // 但那是浏览器记的，不是用户此刻在看的那段
    if (document.activeElement && document.activeElement !== ta) return 0;
    return G.textstat.count(ta.value.slice(ta.selectionStart, ta.selectionEnd)).words;
  }
  if (typeof window.getSelection !== 'function') return 0;
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return 0;
  const anchor = sel.anchorNode;
  if (!anchor || !ctx.bodyEl.contains(anchor)) return 0;
  return G.textstat.count(sel.toString()).words;
}

/* 只重画副标题，不动标题与模式按钮，避免整块头部跟着重建 */
function paintMeta(ctx, node, text) {
  const bits = [`节点 ${node.id}`];
  const kids = (node.children || []).length;
  if (kids) bits.push(`${kids} 个子项`);
  const stat = G.textstat.count(text);
  bits.push(stat.blank ? '未写正文' : `${stat.words} 字`);
  const sel = selectedWords(ctx);
  if (sel) bits.push(`选中 ${sel} 字`);
  if (node.is_encrypted) bits.push('🔒 已加密');
  const line = bits.join(' · ');
  if (ctx.metaEl.textContent !== line) ctx.metaEl.textContent = line;
  ctx.metaEl.title = stat.blank ? ''
    : `字符 ${stat.chars}（不计空白）· 约 ${stat.minutes} 分钟读完`;
}

/* 正文变了 → 重算。只认「编辑器当前这篇」：
   白板、读失败占位、加密占位各自接管标题区，别把它们盖成 markdown 字数。 */
function refresh(ctx, nodeId) {
  const id = ctx.editor.nodeId;
  if (id === null || id === undefined || nodeId !== id) return;
  if (ctx.editor.locked || G.loadfailview.isActive()) return;
  if (G.whiteboard && G.whiteboard.isActive()) return;
  const node = store.nodeOf(id);
  if (node) paintMeta(ctx, node, ctx.editor.text);
}

/* 预览态拖选正文也要报「选中 N 字」；只认落在正文区里的选区。
   选区收掉时也得算一拍——否则「选中 12 字」会一直挂在那儿。 */
function bindSelection(ctx, schedule) {
  document.addEventListener('selectionchange', () => {
    const sel = typeof window.getSelection === 'function' ? window.getSelection() : null;
    if (!sel || !sel.rangeCount) return;
    const anchor = sel.anchorNode;
    if ((anchor && ctx.bodyEl.contains(anchor)) || sel.isCollapsed) schedule();
  });
}

function create(ctx) {
  let nodeId = null;            // 这行副标题当前画的是哪一篇
  let timer = 0;

  /* 打字很密：150ms 合并一次；第一次按键也等这一拍，避免每个字都扫全篇。
     十万字级的长文把间隔放宽到 400ms——全量扫描一次十几毫秒，别跟着每个字跑。 */
  function schedule() {
    if (timer) return;
    const delay = ctx.editor.text.length > 50000 ? 400 : 150;
    timer = setTimeout(() => {
      timer = 0;
      refresh(ctx, nodeId);
    }, delay);
  }

  return {
    /* 视图打开节点时调这里：记下这一篇，画一次 */
    paint(node, text) {
      nodeId = node ? node.id : null;
      paintMeta(ctx, node, text);
    },
    refresh() { refresh(ctx, nodeId); },
    schedule,
    bindSelection() { bindSelection(ctx, schedule); },
  };
}

G.headcount = { create };
})(window.Garden);
