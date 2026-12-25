/* From Uiverse.io by RiccardoRapelli - https://uiverse.io/RiccardoRapelli/jolly-chicken-91
   MIT License, Copyright (c) RiccardoRapelli (Riccardo Rapelli)
   明暗开关为日月云星拨动开关，类名统一加 thp- 前缀避免全局相撞，样式见 web/css/theme-panel.css */
window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 主题管理弹层：明暗开关 + 主题包（整套色板）选项。改动立即写 data-theme / data-accent
// （data-accent 现在挂的是主题包 id；属性名沿用历史名，观察者与起始页都靠它联动），
// 并沿用 app-shell 的持久化（localStorage 先渲染，settings 换设备跟随）。

const { el } = G.ui;

/* [id, 名称, 一句气质]。顺序即面板里的展示顺序，id 必须与 app-shell.js::ACCENTS、
   settings_service.py::ACCENTS、css/theme-packs.css 的块一一对应。 */
const PACKS = [
  ['fjord', '峡湾', '冷雾蓝灰 · 克制的蓝'],
  ['paper', '墨与纸', '暖白纸面 · 朱印红'],
  ['broadsheet', '报刊', '暖纸白 · 衬线 · 陶土橙'],
];

let openCount = 0;

function currentTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

function currentAccent() {
  const value = document.documentElement.dataset.accent;
  return PACKS.some(([id]) => id === value) ? value : 'fjord';
}

function open(onClose) {
  if (document.querySelector('.thp-mask')) return;

  const mask = el('div', 'ctxdlg-mask thp-mask');
  mask.innerHTML = maskHtml();
  const theme = buildThemeSection();
  const tone = buildPackSection(() => render());

  function render() {
    paintTheme(theme, tone);
  }

  theme.input.addEventListener('change', () => {
    G.shell.applyTheme(theme.input.checked ? 'dark' : 'light', true);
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

function circleSvg(cls) {
  return `<svg class="${cls}" viewBox="0 0 100 100"><circle cx="50" cy="50" r="50"></circle></svg>`;
}

function switchHtml() {
  const dots = [1, 2, 3].map((n) => circleSvg(`thp-moon-dot thp-md${n}`)).join('');
  const rays = [1, 2, 3].map((n) => circleSvg(`thp-light-ray thp-lr${n}`)).join('');
  const clouds = [1, 2, 3, 4, 5, 6]
    .map((n) => circleSvg(`thp-cloud thp-cloud-${n < 4 ? 'dark' : 'light'} thp-c${n}`)).join('');
  const starPath = 'M 0 10 C 10 10,10 10 ,0 10 C 10 10 , 10 10 , 10 20 C 10 10 , 10 10 , '
    + '20 10 C 10 10 , 10 10 , 10 0 C 10 10,10 10 ,0 10 Z';
  const stars = [1, 2, 3, 4]
    .map((n) => `<svg class="thp-star thp-s${n}" viewBox="0 0 20 20"><path d="${starPath}"></path></svg>`)
    .join('');
  return '<input class="thp-input" type="checkbox" aria-label="深色模式">'
    + '<div class="thp-slider">'
    + `<div class="thp-sunmoon">${dots}${rays}</div>${clouds}`
    + `<div class="thp-stars">${stars}</div>`
    + '</div>';
}

function buildThemeSection() {
  const switchEl = el('label', 'thp-switch');
  switchEl.innerHTML = switchHtml();
  const input = switchEl.querySelector('.thp-input');
  const hint = el('div', 'thp-hint');
  const sec = el('div', 'thp-sec');
  const row = el('div', 'thp-row');
  const text = el('div');
  text.appendChild(el('div', 'thp-label', '深色模式'));
  text.appendChild(hint);
  row.appendChild(text);
  row.appendChild(switchEl);
  sec.appendChild(row);
  return { sec, switchEl, input, hint };
}

function buildPackSection(onPick) {
  const sec = el('div', 'thp-sec');
  sec.appendChild(el('div', 'thp-label', '主题配色'));
  sec.appendChild(el('div', 'thp-hint', '纸面、强调色与正文层整套一起换；明暗由上面的开关决定'));
  const packs = el('div', 'thp-packs');
  for (const [id, name, tag] of PACKS) {
    const btn = el('button', 'thp-pack');
    btn.type = 'button';
    btn.dataset.pack = id;
    btn.innerHTML = '<span class="thp-swatch" aria-hidden="true"><i></i></span>'
      + `<span class="thp-pack-txt"><b>${name}</b><em>${tag}</em></span>`;
    btn.addEventListener('click', () => {
      G.shell.applyAccent(id, true);
      onPick();
    });
    packs.appendChild(btn);
  }
  sec.appendChild(packs);
  return { sec, packs };
}

function paintTheme(theme, tone) {
  const dark = currentTheme() === 'dark';
  theme.input.checked = dark;
  theme.switchEl.title = dark ? '切换到浅色' : '切换到深色';
  theme.hint.textContent = dark ? '当前：深色' : '当前：浅色';
  const accent = currentAccent();
  for (const btn of tone.packs.querySelectorAll('.thp-pack')) {
    btn.classList.toggle('on', btn.dataset.pack === accent);
  }
}

G.themepanel = { open, isOpen: () => openCount > 0 };
})(window.Garden);
