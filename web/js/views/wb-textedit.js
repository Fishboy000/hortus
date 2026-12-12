/* 白板文本编辑窗：改卡片上的那段文字（不是标题）。
   ⚠ 这个弹层挂在 .wb-stage 外面（ctxmenuDialog 直接挂 body），
   所以 whiteboard.css 里 .wb-text 那条是唯一一个不作用在 .wb-stage 内的规则。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};

/* node.text 就是卡片上显示的那段文字；多行靠 textarea，别用 prompt（单行，长文没法看）。
   回调给的是原始字符串，裁剪长度与压撤销栈交给调用方——那里才知道要不要算一次改动。 */
function open(node, onSave, opts) {
  const o = opts || {};
  const ta = document.createElement('textarea');
  ta.className = 'wb-text';
  ta.value = node.text || '';
  ta.placeholder = '写点什么…';
  ta.spellcheck = false;

  const ui = G.ctxmenuDialog.open({
    title: o.title || '编辑文本',
    hint: o.hint || '这张卡上显示的就是这段文字',
    okText: '保存',
    body: ta,
    onOk: (close) => { close(); onSave(ta.value); },
  });
  ta.focus();
  ta.setSelectionRange(ta.value.length, ta.value.length);   // 光标落尾，接着写
  // Esc 自己收：弹层那套 Esc 逻辑一旦发现焦点在 TEXTAREA 就主动放手（怕改名时误关），
  // 放在这里的代价最小——不关就是「按 Esc 毫无反应」，比误关更难受。
  // ★ 必须 stopPropagation：这一下关完弹层，事件再冒泡到 window 时 ctxmenuDialog 已经
  // isOpen()=false，全局「Esc 退出白板」就会接手，收起来的变成整块画布。
  ta.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    ev.preventDefault();
    ev.stopPropagation();
    ui.close();                                             // 关＝取消，不写回
  });
  return ui;
}

/* 已选文本卡的快捷编辑：直接替换卡片正文为文本框，不弹窗。
   失焦写回，Esc 取消；撤销快照在第一次真正写回前压，避免光点开编辑也占一格。 */
function inline(card, node, opts) {
  const o = opts || {};
  const copy = card.querySelector('.wb-card-copy');
  if (!copy || card.querySelector('.wb-inline-text')) return false;
  const ta = document.createElement('textarea');
  ta.className = 'wb-inline-text';
  ta.value = node.text || '';
  ta.placeholder = '空白卡片';
  ta.spellcheck = false;
  ta.maxLength = 2000;
  copy.classList.remove('md', 'ph');
  copy.replaceChildren(ta);
  const original = node.text || '';
  let done = false;
  function finish(save) {
    if (done) return;
    done = true;
    const next = ta.value.slice(0, 2000);
    if (save && next !== original) {
      if (o.snapshot) o.snapshot();
      node.text = next;
      if (o.commit) o.commit();
      else if (o.rebuild) o.rebuild();
    } else {
      node.text = original;
      if (o.rebuild) o.rebuild();
    }
  }
  ta.addEventListener('blur', () => finish(true));
  ta.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    ev.preventDefault();
    ev.stopPropagation();
    finish(false);
    card.focus({ preventScroll: true });
  });
  ta.focus({ preventScroll: true });
  const pos = document.caretPositionFromPoint
    ? document.caretPositionFromPoint(o.x, o.y) : null;
  if (pos && (pos.offsetNode === ta || ta.contains(pos.offsetNode))) {
    ta.setSelectionRange(pos.offset, pos.offset);
  } else {
    ta.setSelectionRange(ta.value.length, ta.value.length);
  }
  return true;
}

/* 只读查看：引用卡的正文是打开白板时读到的笔记快照，白板里改不了，所以只给看。
   复用同一个弹层——textarea 只读（仍能选中复制），按钮只留「关闭」。
   与编辑窗的区别只在 readonly 和文案，键盘收口逻辑保持一致。 */
function view(title, text) {
  const ta = document.createElement('textarea');
  ta.className = 'wb-text';
  ta.value = text || '';
  ta.readOnly = true;
  ta.spellcheck = false;

  const ui = G.ctxmenuDialog.open({
    title: title || '查看引用',
    hint: '引用内容来自原文件，白板里只读',
    okText: '关闭',
    body: ta,
    onOk: (close) => close(),
  });
  // 只读窗只需要「关闭」：留一个「取消」并排两个都在关，看着像还没决定
  const cancel = ui.mask.querySelector('[data-cancel]');
  if (cancel) cancel.hidden = true;
  ta.focus();
  ta.setSelectionRange(0, 0);
  ta.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    ev.preventDefault();
    ev.stopPropagation();
    ui.close();
  });
  return ui;
}

B.textEdit = { open, view, inline };
})(window.Garden);
