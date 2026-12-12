window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 加密笔记的锁定态：标题下只报事实，正文区只给一个解锁入口，不渲染密文或空串。
// reopen 是 edit.js 的 openNode：解锁后清掉正文缓存再重新打开，才能读到解密结果。

const store = G.store;
const { el } = G.ui;

function show(ctx, node, reopen) {
  ctx.editor.mode = 'preview';
  ctx.editor.locked = true;
  ctx.bodyEl.classList.remove('editing');
  ctx.modeToggleEl.style.display = 'none';
  const bits = [`节点 ${node.id}`];
  const kids = (node.children || []).length;
  if (kids) bits.push(`${kids} 个子项`);
  bits.push('🔒 已加密');
  ctx.titleEl.textContent = node.name;
  ctx.metaEl.textContent = bits.join(' · ');
  render(ctx, node, reopen);
  G.rightpanel.renderToc('');
  G.rightpanel.renderBacklinks(node);
  G.rightpanel.renderOutlinks(node);
}

function render(ctx, node, reopen) {
  ctx.bodyEl.classList.remove('editing');
  const card = el('div', 'enc-lock');
  card.innerHTML = `<div class="enc-lock-ico">${G.icons.html('lock', 38)}</div>`
    + '<h3>这篇笔记已加密</h3>'
    + '<p>正文已加密，解锁后可查看编辑。</p>';
  const btn = el('button', 'btn primary enc-lock-btn', '解锁');
  btn.addEventListener('click', () => unlock(ctx, node, reopen));
  card.appendChild(btn);
  ctx.bodyEl.replaceChildren(card);
}

async function unlock(ctx, node, reopen) {
  if (!node) return;
  const ok = await G.encryption.ensureUnlocked();
  if (!ok) return;
  store.clearContent(node.id);
  await reopen(node);
}

G.lockedview = { show, render };
})(window.Garden);
