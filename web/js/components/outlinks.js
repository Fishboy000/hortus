window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右侧栏「引用（出链）」区块：这篇引用了谁。
// 数据源与反链同一个后端索引：正文里的 [[名字]]（via=link）与 referenced_node_ids
// （via=ref）都算。via=ref 是显式挂上的引用，能给「移除」入口；via=link 只能去编辑
// 正文，这里只做跳转。state 区分 ok（有目标）/ ambiguous（重名）/ dangling（断链）。
// 从 rightpanel.js 拆出——那个文件已顶在 300 红线上。

const { api } = G.api;
const store = G.store;
const { el, clear, failCard, toast } = G.ui;

let onJump = null;
let onBodyVisibility = null;
let olSeq = 0;

function init(refs) {
  onJump = refs.onJump;
  onBodyVisibility = refs.onBodyVisibility;
  G.ui.on('outlinkList', 'click', onRowClick);
}

async function render(node) {
  const sec = document.getElementById('olSection');
  const box = document.getElementById('outlinkList');
  const cnt = document.getElementById('olCount');
  const seq = ++olSeq;
  if (G.inlineanim) G.inlineanim.cancel(box);   // 收起动画在途时重画：别让残留的内联高度裁掉新行
  clear(box);
  if (!node) {
    sec.style.display = 'none';
    onBodyVisibility();
    return;
  }
  const data = await api.refOutlinks(node.id).catch(() => null);
  if (seq !== olSeq) return;
  if (!data) { showFailure(sec, cnt, box, node); return; }
  const items = data.items || [];
  if (!items.length) {
    sec.style.display = 'none';
    onBodyVisibility();
    return;
  }
  sec.style.display = '';
  cnt.textContent = String((data && data.total) || items.length);
  cnt.style.display = 'inline-block';
  for (const item of items) box.appendChild(row(item));
  onBodyVisibility();
}

function showFailure(sec, cnt, box, node) {
  sec.style.display = '';
  cnt.style.display = 'none';
  box.appendChild(failCard({ className: 'rp-empty', text: '引用没有取到',
    hint: '',
    onRetry: () => render(node) }));
  onBodyVisibility();
}

function row(item) {
  const box = el('div', 'bl-item');
  // 出链 items 的 ids 是目标节点 id；断链/代码块没有可跳目标
  const targetId = (item.ids && item.ids.length === 1) ? item.ids[0] : null;
  if (targetId !== null) box.dataset.id = String(targetId);
  box.title = item.snippet || item.text || '';
  const head = el('div', 'bl-name');
  head.appendChild(el('span', '', item.text || '(未命名)'));
  if (item.state === 'ambiguous') head.appendChild(el('span', 'bl-via', '重名'));
  else if (item.state === 'dangling') head.appendChild(el('span', 'bl-via', '断链'));
  if (item.via === 'ref') {
    head.appendChild(el('span', 'bl-via', '关联'));
    // 显式引用（referenced_node_ids）能给「移除」入口；正文 [[链接]] 只能去编辑正文
    const rm = el('button', 'bl-remove', '移除引用');
    rm.title = `从本篇的关联清单里移除「${item.text}」`;
    rm.addEventListener('click', (event) => {
      event.stopPropagation();
      removeRef(item);
    });
    head.appendChild(rm);
  }
  box.appendChild(head);
  if (item.snippet) box.appendChild(el('div', 'bl-snip', item.snippet));
  return box;
}

function onRowClick(event) {
  const row = event.target.closest('.bl-item');
  if (!row || row.dataset.id === undefined || !onJump) return;
  onJump(Number(row.dataset.id));
}

/* 移除一条出链引用：ref_remove(source=清单里的目标节点, target=当前这篇)，随后重拉。
   认编辑器载入的这篇，不认 currentId——单选笔记时 currentId 还停在父文件夹，
   拿它当 target 会把引用从文件夹清单里摘，笔记本身纹丝不动。 */
async function removeRef(item) {
  const current = G.editView && G.editView.openId ? G.editView.openId() : store.get().currentId;
  const targetId = (item.ids && item.ids.length === 1) ? item.ids[0] : null;
  if (current === undefined || current === null || targetId === null) return;
  const res = await api.refRemove(targetId, current).catch(() => null);
  if (!res) return;
  toast(`已移除对「${item.text}」的引用`);
  if (res.changed && G.refinline) G.refinline.remove(current, targetId);   // 左树清单同步摘掉
  if (G.graphview) G.graphview.invalidate();
  const node = store.nodeOf(current);
  if (node) render(node);
}

G.outlinks = { init, render };
})(window.Garden);
