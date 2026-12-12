window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右键「导出…」：不再弹配置框。直接弹系统选择位置，选中节点就写 `<节点名>.md`，
// 选中附件就复制原件；多选时逐项写进同一个目录。

const { api } = G.api;
const { toast } = G.ui;

function openNode(node) {
  return openNodes([node]);
}

async function openNodes(nodes) {
  const list = (nodes || []).filter((node) => node && node.id !== undefined);
  if (!list.length) return;
  if (!(await flushEditor())) return;
  const title = list.length === 1
    ? `导出「${list[0].name || '节点'}」`
    : `导出 ${list.length} 个节点`;
  const dest = await pickDir(title);
  if (!dest) return;
  const res = await api.exportNodes(list.map((node) => node.id), dest).catch(() => null);
  report(res, list.length === 1 ? `「${list[0].name || '节点'}」` : '节点');
}

async function openAttachments(items) {
  const list = (items || []).filter((item) => item && item.id);
  if (!list.length) return;
  const title = list.length === 1
    ? `导出附件「${list[0].name || ''}」`
    : `导出 ${list.length} 个附件`;
  const dest = await pickDir(title);
  if (!dest) return;
  const res = await api.exportAttachments(list.map((item) => item.id), dest)
    .catch(() => null);
  report(res, list.length === 1 ? `附件「${list[0].name || ''}」` : '附件');
}

async function pickDir(title) {
  const picked = await api.exportPickDir(title, '').catch(() => null);
  return (picked && picked.path) || '';
}

async function flushEditor() {
  const ed = G.shell && G.shell.editor;
  if (!ed || !ed.dirty) return true;
  if (await ed.flush()) return true;
  toast('当前笔记还有改动没保存上，先按 Ctrl+S 再导出');
  return false;
}

function report(res, what) {
  if (!res) return;
  const count = res.count || 0;
  const skipped = (res.skipped || []).length;
  let msg = count
    ? `已导出${what.startsWith('「') ? what : ` ${count} 个${what}`}到 ${res.path}`
    : `没有导出文件`;
  if (skipped) {
    const why = res.skipped[0].reason;
    msg += `；跳过 ${skipped} 个${why ? `（${why}）` : ''}`;
  }
  toast(msg);
}

G.ctxmenuExport = { openNode, openNodes, openAttachments };
})(window.Garden);
