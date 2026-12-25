/* 白板 AI 预览对已有卡 / 连线的源态标记：被修改的原卡、待删除的原卡 / 原线在真白板上
   变暗 / 标红，预览层移走或关闭时由这里清掉类名。不直接改 state。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};

function clear() {
  if (!B.render) return;
  if (B.render.cardEls) {
    B.render.cardEls.forEach((el) => el.classList.remove('wb-preview-src', 'wb-preview-del'));
  }
  if (B.render.edgeEls) {
    B.render.edgeEls.forEach((edge) => {
      if (edge && edge.g) edge.g.classList.remove('wb-preview-src', 'wb-preview-del');
    });
  }
}

function markCard(id, del) {
  const el = B.render.cardEls && B.render.cardEls.get(id);
  if (!el) return;
  el.classList.add('wb-preview-src');
  if (del) el.classList.add('wb-preview-del');
}

function markEdge(id, del) {
  const edge = B.render.edgeEls && B.render.edgeEls.get(id);
  if (!edge || !edge.g) return;
  edge.g.classList.add('wb-preview-src');
  if (del) edge.g.classList.add('wb-preview-del');
}

function apply(c) {
  if (!B.render) return;
  clear();
  if (!c) return;
  for (const it of c.items || []) if (it.existingId) markCard(it.existingId, false);
  for (const d of c.deletes || []) markCard(d.id, true);
  for (const e of c.edges || []) if (e.existingId) markEdge(e.existingId, false);
  for (const d of c.edgeDeletes || []) markEdge(d.id, true);
}

B.ghostMarks = { clear, apply };
})(window.Garden);