window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右键菜单两个弹层的公共外壳：标题 / 正文 / 底部提示 + 取消·确定。
// 关闭三条路：×、Esc、点遮罩；打开时把 Esc 监听加上，关掉时摘掉，不留在全局。

const { el } = G.ui;

/* 叠层顺序：末尾是最新打开的那层。弹层里再开弹层（全部对话 → 确认删除）时，
   Esc 只归最上面一层——否则一按就把底下那层也关掉。 */
const stack = [];

function open(opts) {
  const conf = opts || {};
  const parts = build(conf);
  document.body.appendChild(parts.mask);
  stack.push(parts);

  const onEsc = (event) => {
    if (event.key !== 'Escape') return;
    // 右键菜单开在弹层之上时，Esc 先归菜单（菜单自己有关闭键处理）
    if (G.ctxmenu && G.ctxmenu.isOpen && G.ctxmenu.isOpen()) return;
    if (stack[stack.length - 1] !== parts) return;      // 上面还压着一层，轮不到我
    // 焦点在弹层内的输入框里：Esc 归输入框（撤销这次编辑），不关整个弹层。
    // 否则给会话改名时按 Esc 会把面板一起关掉，改到一半的名字直接白输。
    const focus = document.activeElement;
    if (focus && parts.mask.contains(focus)
        && /^(INPUT|TEXTAREA)$/.test(focus.tagName)) return;
    // 弹层在最上层：Esc 归自己，别让设置面板 / 快捷记录面板也顺手关掉
    event.preventDefault();
    event.stopPropagation();
    close();
  };

  let closed = false;
  function close() {
    if (closed) return;
    closed = true;
    const at = stack.indexOf(parts);
    if (at >= 0) stack.splice(at, 1);
    parts.mask.remove();
    document.removeEventListener('keydown', onEsc, true);
    /* 关层回调（可选）：给「开层时压下了别的东西、关层要还回去」的调用方用，
       比如内置浏览器的收藏面板要 overlayHold(false) 把网页掀回来。
       放在最后、且兜住异常——收尾动作出错不该让层关不掉。 */
    if (conf.onClose) {
      try { conf.onClose(); } catch (err) { /* noqa：收尾失败只丢这一声，层已经关了 */ }
    }
  }

  parts.close = close;
  bind(parts, conf, close);
  document.addEventListener('keydown', onEsc, true);
  return parts;
}

function build(conf) {
  const mask = el('div', 'ctxdlg-mask');
  mask.innerHTML = ''
    + '<div class="ctxdlg" role="dialog" aria-modal="true">'
    + `<div class="ctxdlg-head"><span></span><button class="ctxdlg-x" title="关闭（Esc）">${G.icons.html('close', 14)}</button></div>`
    + '<div class="ctxdlg-body"></div>'
    + '<div class="ctxdlg-foot"><span class="ctxdlg-hint"></span>'
    + '<button class="btn" data-cancel>取消</button>'
    + '<button class="btn" data-alt hidden></button>'
    + '<button class="btn primary" data-ok></button></div>'
    + '</div>';

  const parts = {
    mask,
    root: mask.querySelector('.ctxdlg'),
    body: mask.querySelector('.ctxdlg-body'),
    okBtn: mask.querySelector('[data-ok]'),
    altBtn: mask.querySelector('[data-alt]'),
    hintEl: mask.querySelector('.ctxdlg-hint'),
  };
  mask.querySelector('.ctxdlg-head span').textContent = conf.title || '';
  parts.okBtn.textContent = conf.okText || '确定';
  parts.hintEl.textContent = conf.hint || '';
  parts.okBtn.disabled = !!conf.okDisabled;
  // 可选第三按钮：只有传 altText 才出现，老的「取消 / 确定」两键调用零变化
  if (conf.altText) {
    parts.altBtn.hidden = false;
    parts.altBtn.textContent = conf.altText;
    if (conf.altDanger) parts.altBtn.classList.add('danger');
  }
  // 可选正文：传 DOM 节点时挂进去；字符串 / 空值一概忽略，不打断老调用
  if (conf.body && conf.body.nodeType === 1) parts.body.appendChild(conf.body);
  return parts;
}

function bind(parts, conf, close) {
  parts.mask.addEventListener('click', (event) => {
    if (event.target === parts.mask) close();
  });
  parts.mask.querySelector('.ctxdlg-x').addEventListener('click', close);
  parts.mask.querySelector('[data-cancel]').addEventListener('click', close);
  parts.okBtn.addEventListener('click', () => {
    if (conf.onOk) conf.onOk(close);
  });
  parts.altBtn.addEventListener('click', () => {
    if (conf.onAlt) conf.onAlt(close);
  });
}

G.ctxmenuDialog = { open, isOpen: () => stack.length > 0 };
})(window.Garden);
