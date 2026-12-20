window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 正文预览态的三态渲染（从 views/edit.js 拆出，原文件 >300 行）：
//   有正文 → 正文（末尾留一条「· N 个子项」入口）
//   无正文但有子项 → 子项概览 + 「写点什么 →」
//   都没有 → 空态 + 「写点什么 →」
// 正文优先是 2026-10-28 与用户拍板的规则：写完正文，子项概览自动让位。

const { esc } = G.ui;

function render(bodyEl, node, text, onWrite, onTask) {
  const kids = node && node.children ? node.children.length : 0;
  if (text) {
    bodyEl.innerHTML = `<div class="md">${G.markdown.renderMarkdown(text)}</div>`
      + (kids ? kidsStrip(node) : '');
    bindKidsStrip(bodyEl);
    bindTasks(bodyEl, onTask);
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
  for (const kid of shown) chips += `<span class="chip" role="button" tabindex="0" data-id="${kid.id}">${esc(kid.name)}</span>`;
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

/* 任务项的勾选框：预览态里点一下就能改正文源码（[ ] ↔ [x]），再走编辑器同一条防抖保存。
   行号来自 markdown.js 写下的 data-line（原文行号，代码块已补齐），docview 不自己数行。

   role / tabindex 只在这一层加：同一份 markdown HTML 在文件预览页、AI 气泡里都是只读的，
   那些地方不该冒出能 Tab 停住的假复选框。事件挂在本次新生成的 .md 上，重画即换新，不累积。 */
function bindTasks(host, onTask) {
  if (typeof onTask !== 'function') return;
  const md = host.querySelector('.md');
  if (!md) return;
  md.querySelectorAll('.tbox[data-line]').forEach((box) => {
    box.classList.add('live');
    box.tabIndex = 0;
    box.setAttribute('role', 'checkbox');
    box.setAttribute('aria-checked', box.classList.contains('on') ? 'true' : 'false');
  });
  md.addEventListener('click', (event) => {
    const box = event.target.closest('.tbox[data-line]');
    if (!box) return;
    event.preventDefault();
    event.stopPropagation();           // 别让正文的取消选择 / 双击进下一层顺手接走
    flip(box, onTask);
  });
  md.addEventListener('keydown', (event) => {
    if (event.key !== ' ' && event.key !== 'Enter') return;
    const box = event.target.closest('.tbox[data-line]');
    if (!box) return;
    event.preventDefault();
    flip(box, onTask);
  });
}

function flip(box, onTask) {
  const line = Number(box.dataset.line);
  if (!Number.isInteger(line)) return;
  const done = onTask(line);
  if (typeof done !== 'boolean') return;   // 源码对不上：这次点不动，别假装勾上了
  box.classList.toggle('on', done);
  box.setAttribute('aria-checked', done ? 'true' : 'false');
}

G.docview = { render };
})(window.Garden);
