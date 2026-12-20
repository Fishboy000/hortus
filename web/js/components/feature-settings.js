window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 功能区功能的独立设置小窗：由功能条 / 设置列表的右键菜单打开。
// 各功能用 register(id, { title, mount, unmount }) 提供内容；不再走设置窗口的 parent:'feat' 子页。
// 外壳复用 ctxmenu-dialogs.css 的 ctxdlg，Esc / 遮罩 / × / 关闭键都能退，且只归最上面一层。

const { el, overlayHold } = G.ui;

const panels = new Map();
let current = null;

function register(id, conf) {
  if (!id || !conf || typeof conf.mount !== 'function') return;
  panels.set(id, conf);
}

function has(id) {
  return panels.has(id);
}

function open(id) {
  if (current) close();
  const conf = panels.get(id);
  if (!conf) return;
  const mask = el('div', 'ctxdlg-mask fset-mask');
  mask.innerHTML = shell(conf.title || '功能设置', conf.cls || '');
  current = { mask, conf };
  mask.addEventListener('click', (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector('.ctxdlg-x').addEventListener('click', close);
  mask.querySelector('[data-close]').addEventListener('click', close);
  document.addEventListener('keydown', onEsc, true);
  document.body.appendChild(mask);
  overlayHold('featureSettings', true);
  conf.mount(mask.querySelector('.ctxdlg-body'));
}

function shell(title, cls) {
  return ''
    + `<div class="ctxdlg fset ${cls}" role="dialog" aria-modal="true">`
    + '<div class="ctxdlg-head">'
    + `<span>${G.ui.esc(title)}</span>`
    + `<button class="ctxdlg-x" title="关闭（Esc）">${G.icons.html('close', 14)}</button>`
    + '</div>'
    + '<div class="ctxdlg-body"></div>'
    + '<div class="ctxdlg-foot"><button class="btn" data-close>关闭</button></div>'
    + '</div>';
}

function onEsc(event) {
  if (event.key !== 'Escape' || !current) return;
  // 小窗里的右键菜单 / 目标选择窗先归它们自己，别一按 Esc 三层一起收
  if (G.ctxmenu && G.ctxmenu.isOpen && G.ctxmenu.isOpen()) return;
  if (G.ctxmenuDialog && G.ctxmenuDialog.isOpen && G.ctxmenuDialog.isOpen()) return;
  event.preventDefault();
  event.stopPropagation();       // 设置面板 / 快捷面板都在下面，这一下不能被它们接走
  close();
}

function close() {
  if (!current) return;
  const { mask, conf } = current;
  current = null;
  mask.remove();
  document.removeEventListener('keydown', onEsc, true);
  overlayHold('featureSettings', false);
  if (conf.unmount) conf.unmount();
}

G.featureSettings = { register, has, open, close, isOpen: () => !!current };
})(window.Garden);
