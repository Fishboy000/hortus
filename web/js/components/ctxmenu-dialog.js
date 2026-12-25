window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右键菜单两个弹层的公共外壳：标题 / 正文 / 底部提示 + 取消·确定。
// 关闭三条路：×、Esc、点遮罩；打开时把 Esc 监听加上，关掉时摘掉，不留在全局。

const { el } = G.ui;

/* 叠层顺序：末尾是最新打开的那层。弹层里再开弹层（全部对话 → 确认删除）时，
   Esc 只归最上面一层——否则一按就把底下那层也关掉。 */
const stack = [];

/* Esc / Enter 两个 capture 监听共用「只归栈顶、右键菜单优先」的路由，但 Enter 是
   可选能力（enterOk）：目前只有附件改名开——改完要看引用清单，敲一下就能走完两段；
   别的确认框维持「必须点按钮」，免得误回车把删除之类的写动作一敲就落盘。
   删除类确认框由 app-keys 的删除快捷键二次按下触发 `acceptTop('delete')`
   （只认栈顶且自己标了 acceptKey 的层，不会误点到别的弹层）。
   抽成独立函数是为了 open 不顶 50 行红线。 */
function escKey(event, parts, close) {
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
}

function enterKey(event, conf, parts, close) {
  if (!conf.enterOk || event.key !== 'Enter' || !conf.onOk) return;
  if (stack[stack.length - 1] !== parts) return;
  if (G.ctxmenu && G.ctxmenu.isOpen && G.ctxmenu.isOpen()) return;
  const focus = document.activeElement;
  // 焦点在按钮上：浏览器自己会把 Enter 翻译成 click，这里再调一次就双提交；
  // textarea 里的 Enter 是换行，不抢。
  if (focus && parts.mask.contains(focus)
      && (/^BUTTON$/.test(focus.tagName) || /^TEXTAREA$/.test(focus.tagName))) return;
  event.preventDefault();
  event.stopPropagation();
  conf.onOk(close);
}

function open(opts) {
  const conf = opts || {};
  const parts = build(conf);
  document.body.appendChild(parts.mask);
  stack.push(parts);

  let closed = false;
  const onEsc = (event) => escKey(event, parts, close);
  const onEnter = (event) => enterKey(event, conf, parts, close);
  function close() {
    if (closed) return;
    closed = true;
    const at = stack.indexOf(parts);
    if (at >= 0) stack.splice(at, 1);
    parts.mask.remove();
    document.removeEventListener('keydown', onEsc, true);
    document.removeEventListener('keydown', onEnter, true);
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
  if (conf.enterOk) document.addEventListener('keydown', onEnter, true);
  return parts;
}

/* 再按同一动作（如删除快捷键）= 点确定：只认栈顶且标了同名 acceptKey 的层，
   别的弹层 / 右键菜单压着时不抢；禁用态按钮照常点不动。 */
function acceptTop(kind) {
  const top = stack[stack.length - 1];
  if (!top || !kind || top.acceptKey !== kind || top.okBtn.disabled) return false;
  top.okBtn.click();
  return true;
}

/* 选择器档（conf.picker）：底栏取消 / 操作换成欢迎页主按钮同款——press.css 的
   .fill-up-btn 自下而上填充 + .sact-btn 按压回弹。标签必须包一层 <span> 才浮在
   填充层上方（.fill-up-btn > *），裸文字会被 ::before 盖住。 */
function fillLabel(btn, text, picker) {
  if (!picker) { btn.textContent = text; return; }
  const span = el('span');
  span.textContent = text;
  btn.replaceChildren(span);
}

function decorate(parts, conf) {
  const picker = !!conf.picker;
  fillLabel(parts.cancelBtn, '取消', picker);
  fillLabel(parts.okBtn, conf.okText || '确定', picker);
  if (!picker) return;
  parts.root.classList.add('ctxdlg-picker');
  for (const btn of [parts.cancelBtn, parts.altBtn, parts.okBtn]) {
    btn.classList.add('sact-btn', 'fill-up-btn');
  }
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
    cancelBtn: mask.querySelector('[data-cancel]'),
    okBtn: mask.querySelector('[data-ok]'),
    altBtn: mask.querySelector('[data-alt]'),
    hintEl: mask.querySelector('.ctxdlg-hint'),
    acceptKey: conf.acceptKey || '',
  };
  mask.querySelector('.ctxdlg-head span').textContent = conf.title || '';
  parts.hintEl.textContent = conf.hint || '';
  parts.okBtn.disabled = !!conf.okDisabled;
  decorate(parts, conf);
  // 可选第三按钮：只有传 altText 才出现，老的「取消 / 确定」两键调用零变化
  if (conf.altText) {
    parts.altBtn.hidden = false;
    fillLabel(parts.altBtn, conf.altText, !!conf.picker);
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

G.ctxmenuDialog = { open, isOpen: () => stack.length > 0, acceptTop };
})(window.Garden);
