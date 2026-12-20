window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 快捷记录面板的 DOM 骨架：只建节点、绑事件，回调交给 quicknote.js。
// 拆出来是为了让主控文件留在体量红线内；这里不持业务状态。

const { el } = G.ui;
const refs = {};

function ensure(handlers) {
  if (refs.mask) return refs;
  refs.mask = el('div', 'ctxdlg-mask');
  refs.mask.hidden = true;
  const dlg = el('div', 'ctxdlg qn-dlg');
  dlg.setAttribute('role', 'dialog');
  dlg.setAttribute('aria-modal', 'true');
  dlg.setAttribute('aria-label', '快捷记录');
  dlg.appendChild(head(handlers));
  refs.main = el('div', 'qn-main');
  refs.chips = el('div', 'qn-chips');
  refs.text = textArea(handlers);
  refs.main.append(refs.chips, refs.text, metaRow(handlers), destRow(handlers));
  dlg.appendChild(refs.main);
  dlg.appendChild(foot(handlers));
  refs.mask.appendChild(dlg);
  document.body.appendChild(refs.mask);
  bind(handlers);
  return refs;
}

function head(handlers) {
  const head = el('div', 'ctxdlg-head qn-head');
  const wrap = el('div', 'qn-heading');
  const bolt = el('span', 'qn-bolt');
  G.icons.fill(bolt, 'bolt', 15);
  wrap.append(bolt, el('span', '', '快捷记录'));
  head.append(wrap, closeButton(handlers));
  return head;
}

function closeButton(handlers) {
  const btn = el('button', 'ctxdlg-x');
  G.icons.fill(btn, 'close', 14);
  btn.type = 'button';
  btn.title = '关闭（Esc）';
  btn.addEventListener('click', handlers.close);
  return btn;
}

function textArea(handlers) {
  refs.text = el('textarea', 'qn-text');
  refs.text.placeholder = '写点什么…';
  refs.text.spellcheck = false;
  refs.text.addEventListener('input', handlers.input);
  return refs.text;
}

function metaRow(handlers) {
  const row = el('div', 'qn-meta');
  refs.title = el('input', 'qn-title-in');
  refs.title.type = 'text';
  refs.title.placeholder = '标题（可选，不填会自动取第一行）';
  refs.title.autocomplete = 'off';
  refs.title.addEventListener('input', handlers.input);
  refs.save = el('span', 'qn-save', '草稿自动保存');
  row.append(refs.title, refs.save);
  return row;
}

function destRow(handlers) {
  const row = el('div', 'qn-dest');
  refs.destBtn = el('button', 'qn-dest-btn');
  refs.destBtn.type = 'button';
  refs.destBtn.title = '选择存入哪个文件夹';
  refs.destName = el('span', 'qn-dest-name', '草稿箱');
  refs.destPath = el('span', 'qn-dest-path');
  const destIco = el('span', 'qn-dest-ico');
  G.icons.fill(destIco, 'folder', 13);
  refs.destBtn.append(destIco, refs.destName,
                     refs.destPath, el('span', 'qn-dest-change', '更换'));
  refs.destBtn.addEventListener('click', handlers.destOpen);
  row.append(el('span', 'qn-dest-label', '存入'), refs.destBtn);
  return row;
}

function foot(handlers) {
  const foot = el('div', 'ctxdlg-foot');
  refs.hint = el('span', 'ctxdlg-hint');
  const cancel = el('button', 'btn', '取消');
  cancel.type = 'button';
  cancel.addEventListener('click', handlers.close);
  refs.ok = el('button', 'btn primary', '记录');
  refs.ok.type = 'button';
  refs.ok.addEventListener('click', handlers.submit);
  foot.append(refs.hint, cancel, refs.ok);
  return foot;
}

function bind(handlers) {
  refs.chips.addEventListener('click', (event) => {
    const chip = event.target.closest('[data-tpl]');
    if (chip) return handlers.chip(chip.dataset.tpl);
    if (event.target.closest('[data-act="manage"]')) handlers.manage();
  });
  refs.mask.addEventListener('click', (event) => {
    if (event.target === refs.mask) handlers.close();
  });
}

G.qnDom = { ensure, refs };
})(window.Garden);
