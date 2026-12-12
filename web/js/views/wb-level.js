/* 白板文件层级：双击白板后左栏按「列表层级」的同一套方式列出引用节点 / 附件。
   两栏数据与普通节点同名（referenced_node_ids / attachment_ids），存在 .canvas 的
   附件记录上；画布里的 file 卡是唯一事实来源，这里只做投影与回收。
   从 whiteboard.js 抽出来：主文件贴着 200 行建议线，层级只是白板的一个子场景。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

let core = null;   // { attId(), state(), save, rebuild, snapshot }

function bind(c) { core = c; }

/* 打开白板时把读回的两栏喂给 store，左栏就按它画组 */
function enter(raw, id) {
  G.store.setWhiteboard({ id, name: raw.name, node_id: raw.node_id,
    referenced_node_ids: raw.referenced_node_ids, attachment_ids: raw.attachment_ids });
  const view = G.shell && G.shell.view;
  if (view && view.enterWhiteboardLevel) {
    view.enterWhiteboardLevel({ attId: id,
      name: String(raw.name || '').replace(/\.canvas$/i, '') || '未命名白板',
      nodeId: raw.node_id });
  }
}

/* 存盘回执带着后端反解出的两栏，左栏跟着刷（没配后端字段就跳过） */
function syncAfterSave(attId, res) {
  if (!res || !res.referenced_node_ids) return;
  G.store.setWhiteboardRefs(attId, res.referenced_node_ids, res.attachment_ids);
  if (G.refinline) G.refinline.refresh();
  if (G.attachinline) G.attachinline.refresh();
}

/* 移除前先问一句：两栏的右键都走这里，别让「右键附件行」在一瞬间就删掉画布卡。 */
function askRemove(kind, targetId, ref, label) {
  G.ctxmenuDialog.open({
    title: '移除引用',
    okText: '移除引用',
    hint: label ? `「${label}」会从这块白板里移除，原文件不动` : '',
    onOk: (close) => { close(); removeRefCard(kind, targetId, ref); },
  });
}

/* 从层级引用行移除：画布上对应的卡片一起删，存盘后两栏同步 */
async function removeRefCard(kind, targetId, ref) {
  const state = core && core.state();
  if (!state || state.readonly) return;
  const cards = state.nodes.filter((n) => n.type === 'file' && (
    n.nodeId === targetId || n.levelNodeId === targetId || n.thumbId === targetId
    || (ref && n.ref === ref)
    || (kind === 'node' && n.ref && n.ref.split('/').pop().replace(/\.md$/i, '') === ref)));
  if (!cards.length) return G.ui.toast('画布上没有这张引用卡');
  core.snapshot();
  const ids = new Set(cards.map((n) => n.id));
  state.nodes = state.nodes.filter((n) => !ids.has(n.id));
  state.edges = state.edges.filter((e) => !ids.has(e.fromNode) && !ids.has(e.toNode));
  state.dirty = true;
  core.rebuild();
  G.store.markWhiteboardRef(core.attId(), kind, targetId, false);
  const ok = await core.save();
  // 存盘失败就不能再说「已移除」：内存里确实删了，但磁盘上还在，
  // 下次打开又会冒出来。save() 自己已经 toast 过失败原因，这里安静退出。
  if (!ok) return;
  if (G.refinline) G.refinline.refresh();
  if (G.attachinline) G.attachinline.refresh();
  // 两栏都空了：组被摘掉后没人再补「还没有引用文件」，左栏会剩一片空白。
  // 整栏重画一次，让空态回来（wbLevel 下没有子项，不存在折叠态要保）。
  const wb = G.store.whiteboardOf(core.attId());
  if (wb && !wb.referenced_node_ids.length && !wb.attachment_ids.length
      && G.appside && G.appside.renderTree) {
    G.appside.renderTree();
  }
  G.ui.toast(kind === 'node' ? '已移除这条笔记引用' : '已移除这条附件引用');
}

G.wbLevel = { bind, enter, syncAfterSave, askRemove, removeRefCard };
})(window.Garden);
