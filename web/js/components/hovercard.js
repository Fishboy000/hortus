window.Garden = window.Garden || {};
(function (G) {
'use strict';
const { api } = G.api;
const store = G.store;
const { esc, bodyChars } = G.ui;

// 悬停预览浮层：位置与 demo 一致（右侧优先，超出视口则翻到左侧）。
// demo 的正文是内嵌的，这里要按需向 api 取一次并缓存，所以有「先占位、后填充」。

let seq = 0;

function card() {
  return document.getElementById('hovercard');
}

function hide() {
  seq += 1;
  const node = card();
  if (node) node.style.display = 'none';
}

function previewText(node, text) {
  if (text) {
    const flat = text.replace(/\s+/g, ' ').trim();
    return flat.length > 90 ? `${flat.slice(0, 90)}…` : flat;
  }
  const count = (node.children || []).length;
  return count ? `${count} 个子项` : '无正文';
}

function fill(node, text) {
  const box = card();
  // 不分类型：只报事实（几个子项、多少字）
  const count = (node.children || []).length;
  const meta = [count ? `${count} 个子项` : '无子项', text ? `${bodyChars(text)} 字` : '未写正文'].join(' · ');
  box.innerHTML =
    `<div class="hc-title">${esc(node.name)}</div>`
    + `<div class="hc-meta">${meta}</div>`
    + tagsHTML(node)
    + `<div class="hc-preview">${esc(previewText(node, text))}</div>`;
}

/* 标签随树节点一起下发，不用额外请求；没有标签就整行不出现 */
function tagsHTML(node) {
  const tags = Array.isArray(node.tags) ? node.tags.filter(Boolean) : [];
  if (!tags.length) return '';
  return `<div class="hc-tags">${tags.map((tag) => `<span class="hc-tag">#${esc(tag)}</span>`).join('')}</div>`;
}

function place(row) {
  const box = card();
  const rect = row.getBoundingClientRect();
  box.style.display = 'block';
  const w = box.offsetWidth;
  const h = box.offsetHeight;
  let left = rect.right + 8;
  if (left + w > window.innerWidth - 8) left = rect.left - w - 8;
  box.style.left = `${Math.max(4, left)}px`;
  box.style.top = `${Math.max(4, Math.min(rect.top, window.innerHeight - h - 8))}px`;
}

function fillLocked(node) {
  const box = card();
  box.innerHTML =
    `<div class="hc-title">${esc(node.name)}</div>`
    + '<div class="hc-meta">已加密</div>'
    + tagsHTML(node)
    + '<div class="hc-preview">🔒 已加密，解锁后可见</div>';
}

async function show(node, row) {
  // 手机端没有真悬停：点一下树行就会触发 mouseenter 挂出一张浮层，盖住刚打开的正文
  if (G.mobile && G.mobile.isMobile()) return;
  const token = ++seq;
  if (node.is_encrypted && G.encryption && !G.encryption.state().unlocked) {
    fillLocked(node);                              // 锁定态不信缓存，也不发请求
    place(row);
    return;
  }
  const cached = store.contentOf(node.id);
  fill(node, cached);
  place(row);
  if (cached !== undefined) return;

  const detail = await api.detail(node.id).catch(() => null);
  if (token !== seq) return;                       // 期间鼠标已移开
  if (!detail) {
    fill(node, '');
    place(row);
    return;
  }
  store.setContent(node.id, detail.content || '');
  fill(node, detail.content || '');
  place(row);
}

G.hovercard = { show, hide };
})(window.Garden);
