window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 正文预览态的三态渲染（从 views/edit.js 拆出，原文件 >300 行）：
//   有正文 → 正文（末尾留一条「· N 个子项」入口）
//   无正文但有子项 → 子项概览 + 「写点什么 →」
//   都没有 → 空态 + 「写点什么 →」
// 正文优先是 2026-10-28 与用户拍板的规则：写完正文，子项概览自动让位。

const { esc } = G.ui;

function render(bodyEl, node, text, onWrite) {
  const kids = node && node.children ? node.children.length : 0;
  if (text) {
    bodyEl.innerHTML = `<div class="md">${G.markdown.renderMarkdown(text)}</div>`
      + (kids ? kidsStrip(node) : '');
    bindKidsStrip(bodyEl);
    return;
  }
  if (node && kids) {
    bodyEl.innerHTML = folderOverview(node);
    bindWrite(bodyEl, onWrite);
    return;
  }
  bodyEl.innerHTML = '<div class="empty">（还没写正文）</div>'
    + '<button class="fo-write" data-write>写点什么 →</button>';
  bindWrite(bodyEl, onWrite);
}

/* 子项胶囊：概览与折叠条共用 */
function chipsHTML(node) {
  const kids = node.children || [];
  const shown = kids.slice(0, 24);
  let chips = '';
  for (const kid of shown) chips += `<span class="chip" data-id="${kid.id}">${esc(kid.name)}</span>`;
  const more = kids.length > shown.length
    ? `<span class="chip-more">… 还有 ${kids.length - shown.length} 项</span>` : '';
  return chips + more;
}

function folderOverview(node) {
  return '<div class="foverview">'
    + `<div class="fo-icon">${G.icons.html('folder', 30)}</div>`
    + `<h2 class="fo-name">${esc(node.name)}</h2>`
    + `<div class="fo-count">${node.children.length} 个子项，还没有正文</div>`
    + `<div class="fo-chips">${chipsHTML(node)}</div>`
    + '<button class="fo-write" data-write>写点什么 →</button>'
    + '</div>';
}

/* 有正文时末尾那条「· N 个子项 ▸」：默认收起、不持久化 */
function kidsStrip(node) {
  return '<div class="fo-kids">'
    + `<button class="fo-kids-head" data-kids-toggle>· ${node.children.length} 个子项 ▸</button>`
    + `<div class="fo-kids-body" hidden><div class="fo-chips">${chipsHTML(node)}</div></div>`
    + '</div>';
}

function bindWrite(host, onWrite) {
  const btn = host.querySelector('[data-write]');
  if (!btn) return;
  btn.addEventListener('click', (event) => {
    event.stopPropagation();
    if (onWrite) onWrite();
  });
}

function bindKidsStrip(host) {
  const head = host.querySelector('[data-kids-toggle]');
  const body = host.querySelector('.fo-kids-body');
  if (!head || !body) return;
  head.addEventListener('click', (event) => {
    event.stopPropagation();
    body.hidden = !body.hidden;
    head.textContent = head.textContent.replace(body.hidden ? '▾' : '▸', body.hidden ? '▸' : '▾');
  });
}

G.docview = { render };
})(window.Garden);
