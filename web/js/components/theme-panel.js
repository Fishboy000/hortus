window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 主题管理弹层：明暗开关 + 色调选项。改动立即写 data-theme / data-accent，
// 并沿用 app-shell 的持久化（localStorage 先渲染，settings 换设备跟随）。

const { el } = G.ui;

const TONES = [
  ['purple', '紫色'],
  ['cyan', '青色'],
  ['gold', '金色'],
];

let openCount = 0;

function currentTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

function currentAccent() {
  const value = document.documentElement.dataset.accent;
  return TONES.some(([id]) => id === value) ? value : 'purple';
}

function open(onClose) {
  if (document.querySelector('.thp-mask')) return;

  const mask = el('div', 'ctxdlg-mask thp-mask');
  mask.innerHTML = maskHtml();
  const theme = buildThemeSection();
  const tone = buildToneSection(() => render());

  function render() {
    paintTheme(theme, tone);
  }

  theme.switchEl.addEventListener('click', () => {
    G.shell.applyTheme(currentTheme() === 'dark' ? 'light' : 'dark', true);
    render();
  });

  let closed = false;
  function close() {
    if (closed) return;
    closed = true;
    openCount -= 1;
    mask.remove();
    document.removeEventListener('keydown', onEsc, true);
    if (typeof onClose === 'function') onClose();
  }

  function onEsc(event) {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    close();
  }

  mask.addEventListener('click', (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector('.ctxdlg-x').addEventListener('click', close);
  mask.querySelector('[data-close]').addEventListener('click', close);
  document.addEventListener('keydown', onEsc, true);
  const body = mask.querySelector('.ctxdlg-body');
  body.appendChild(theme.sec);
  body.appendChild(tone.sec);
  document.body.appendChild(mask);
  openCount += 1;
  render();
}

function maskHtml() {
  return ''
    + '<div class="ctxdlg thp" role="dialog" aria-modal="true" aria-label="主题管理">'
    + '<div class="ctxdlg-head"><span>主题管理</span>'
    + `<button class="ctxdlg-x" title="关闭（Esc）">${G.icons.html('close', 14)}</button></div>`
    + '<div class="ctxdlg-body"></div>'
    + '<div class="ctxdlg-foot">'
    + '<button class="btn" data-close>关闭</button></div>'
    + '</div>';
}

function buildThemeSection() {
  const switchEl = el('button', 'switch');
  switchEl.type = 'button';
  switchEl.appendChild(el('span'));
  const hint = el('div', 'thp-hint');
  const sec = el('div', 'thp-sec');
  const row = el('div', 'thp-row');
  const text = el('div');
  text.appendChild(el('div', 'thp-label', '深色模式'));
  text.appendChild(hint);
  row.appendChild(text);
  row.appendChild(switchEl);
  sec.appendChild(row);
  return { sec, switchEl, hint };
}

function buildToneSection(onPick) {
  const sec = el('div', 'thp-sec');
  sec.appendChild(el('div', 'thp-label', '界面色调'));
    const tones = el('div', 'thp-tones');
  for (const [id, label] of TONES) {
    const btn = el('button', 'thp-tone');
    btn.type = 'button';
    btn.dataset.accent = id;
    btn.appendChild(el('span', 'thp-dot'));
    btn.appendChild(el('span', '', label));
    btn.addEventListener('click', () => {
      G.shell.applyAccent(id, true);
      onPick();
    });
    tones.appendChild(btn);
  }
  sec.appendChild(tones);
  return { sec, tones };
}

function paintTheme(theme, tone) {
  const dark = currentTheme() === 'dark';
  theme.switchEl.classList.toggle('on', dark);
  theme.switchEl.setAttribute('aria-checked', dark ? 'true' : 'false');
  theme.switchEl.title = dark ? '切换到浅色' : '切换到深色';
  theme.hint.textContent = dark ? '当前：深色' : '当前：浅色';
  const accent = currentAccent();
  for (const btn of tone.tones.querySelectorAll('.thp-tone')) {
    btn.classList.toggle('on', btn.dataset.accent === accent);
  }
}

G.themepanel = { open, isOpen: () => openCount > 0 };
})(window.Garden);
