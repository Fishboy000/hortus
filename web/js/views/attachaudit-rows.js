window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 对账面板里「一条提案长什么样」：名字 / 新旧路径 / 候选下拉 / 行尾的「删除记录」。
// 从 views/attachaudit.js 拆出（那个文件顶着 300 行红线）；勾选框与分组留在那边，
// 这里只管把 row 对象画成 DOM 与行上那两个动作，副产品是候选下拉会把人的选择写回 row.proposal。

const { api } = G.api;
const { el, toast } = G.ui;

function labelBlock(row, onJump) {
  const wrap = el('div', 'aa-main');
  const name = el('div', 'aa-name', row.name || '(未命名)');
  if (onJump) {
    name.appendChild(el('span', 'aa-go', '↗'));
    jumpable(wrap, onJump);
  }
  wrap.appendChild(name);
  wrap.appendChild(pathLine(row));
  if (row.state === 'ambiguous' && row.candidates.length) wrap.appendChild(pickNode(row));
  if (row.state === 'new' && row.candidates.length > 1) wrap.appendChild(pickOwner(row));
  return wrap;
}

/* 点了去目录里看：整块（名字 + 路径）都可点，但下拉里挑候选不是「跳转」——
   事件从 select 冒上来时放过，否则挑完一个候选就被弹走去看别处。 */
function jumpable(node, onJump) {
  node.classList.add('aa-jump');
  node.title = '点击跳到这条文件所在的目录';
  node.addEventListener('click', (event) => {
    if (event.target.closest('select, option, input')) return;
    onJump();
  });
}

/* 行尾的「删除记录」：丢失记录和「定不了案的同名记录」都套不进 apply
   （apply 只改能落到文件上的映射），没有它这两类就永远挂在每一轮对账里。

   删记录走 attachments_delete：后端对 missing / ambiguous 给不出确定路径，
   只会删记录与各节点的 attachment_ids，不碰磁盘；ambiguous 那些物理文件
   会留成「新文件」，下一轮还能重新认领。onDone 由面板给（通知附件页 + 重扫）。 */
function dropButton(row, onDone) {
  const btn = el('button', 'aa-drop', '删除记录');
  btn.type = 'button';
  btn.title = row.state === 'missing'
    ? '这条记录指向的文件已不在磁盘上：只删记录，不动任何文件'
    : '放弃这条记录，磁盘上的同名文件会留成「新文件」，可以再认领';
  btn.addEventListener('click', (event) => {
    event.stopPropagation();             // 别顺带触发整行的「跳目录」
    confirmDrop(row, onDone);
  });
  return btn;
}

function confirmDrop(row, onDone) {
  const box = el('div', 'aa-dropbody');
  box.appendChild(el('div', 'aa-name', row.name || '(未命名)'));
  box.appendChild(el('div', 'aa-path', row.from || row.to || ''));
  box.appendChild(el('div', 'aa-droptip', row.state === 'missing'
    ? '文件已经不在磁盘上了。这里只删掉这条记录（连同各笔记对它的引用），不动任何文件。'
    : '这条记录和磁盘上的同名文件对不上号。删掉记录后，那些文件会留成「新文件」，可以在下一轮重新认领。'));
  const dlg = G.ctxmenuDialog.open({
    title: '删除这条记录',
    okText: '删除记录',
    onOk: async (close) => {
      close();
      const res = await api.attachmentsDelete(row.id).catch(() => null);
      if (!res) return;
      const refs = (res.refs || []).length;
      toast(`已删掉这条记录${refs ? `，并清理了 ${refs} 个节点的引用` : ''}`);
      if (onDone) onDone(res);
    },
  });
  dlg.mask.classList.add('over-audit');   // 默认 --z-dialog 低于 --z-audit，不抬一层会被对账遮罩盖住
  dlg.body.appendChild(box);
}

function pathLine(row) {
  const line = el('div', 'aa-path');
  if (row.from && row.to && row.from !== row.to) {
    line.appendChild(el('span', 'aa-from', row.from));
    line.appendChild(el('span', 'aa-arrow', ' → '));
    line.appendChild(el('span', 'aa-to', row.to));
    return line;
  }
  line.textContent = row.to || row.from || '';
  return line;
}

/* 磁盘上有、库里没有的文件落在哪个节点，靠目录反解；撞出多个候选就交人认领 */
function pickOwner(row) {
  const sel = el('select', 'aa-pick');
  const placeholder = el('option', '', '（不归属任何节点）');
  placeholder.value = '';
  sel.appendChild(placeholder);
  for (const id of row.candidates) {
    const node = G.store.nodeOf(Number(id));
    const opt = el('option', '', node ? node.name : `节点 ${id}`);
    opt.value = String(id);
    if (Number(id) === row.proposal.node_id) opt.selected = true;
    sel.appendChild(opt);
  }
  sel.addEventListener('change', () => {
    row.proposal.node_id = sel.value === '' ? null : Number(sel.value);
  });
  return sel;
}

/* 同名多个：候选路径里挑一个，选了就地把路径行同步过去，不用等重画 */
function pickNode(row) {
  const sel = el('select', 'aa-pick');
  for (const rel of row.candidates) {
    const opt = el('option', '', rel);
    opt.value = rel;
    if (rel === row.proposal.actual) opt.selected = true;
    sel.appendChild(opt);
  }
  sel.addEventListener('change', () => {
    row.proposal.actual = sel.value;
    row.to = sel.value;
    const to = sel.closest('.aa-main').querySelector('.aa-to');
    if (to) to.textContent = sel.value;
  });
  return sel;
}

G.attachrows = { labelBlock, dropButton };
})(window.Garden);
