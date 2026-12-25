window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 外观：主题 / 正文字号 / 最近访问条数已接通后端。
// 登录背景图归设置 → 登录页（与密码同属 garden.json 顶层配置）。
// 字号与条数只管步进显示，写库由 app-shell 的 setFontSize / setRecentLimit 负责。

const { el } = G.ui;

const FONT = {
  min: 10, max: 32,
  get: () => G.shell.prefs.fontSize,
  set: (value) => G.shell.setFontSize(value),
};
const RECENT = {
  min: 1, max: 100,
  get: () => G.shell.prefs.recentLimit,
  set: (value) => G.shell.setRecentLimit(value),
};
/* 主题包名称（data-accent 存的是包 id；历史 tone 值回落默认包峡湾） */
const ACCENT_LABEL = { fjord: '峡湾', paper: '墨与纸', broadsheet: '报刊' };

let summary = null;
let backgroundSummary = null;
let fontValue = null;
let recentValue = null;
let ctx = {};

function mount(host, options) {
  ctx = options || {};
  host.appendChild(themeGroup());
  host.appendChild(backgroundGroup());
  const font = stepperGroup('正文字号', '', FONT);
  const recent = stepperGroup('最近访问条数', '', RECENT);
  fontValue = font.value;
  recentValue = recent.value;
  host.appendChild(font.wrap);
  host.appendChild(recent.wrap);
  G.shell.loadSettings().then(refresh);       // 面板开得早时，库里的值到了再对一次
}

/* 四组统一结构：左侧标题 + 一行说明，右侧控件。样式见 settings.css 的 .set-look-item */
function group(label, hint) {
  const wrap = el('div', 'set-group set-look-item');
  const info = el('div', 'set-look-info');
  const head = el('div', 'set-label', label);
  info.appendChild(head);
  if (hint) info.appendChild(el('div', 'set-hint', hint));
  const ctl = el('div', 'set-look-ctl');
  wrap.appendChild(info);
  wrap.appendChild(ctl);
  return { wrap, head, ctl };
}

function themeGroup() {
  const g = group('界面主题', '');
  summary = el('span', 'set-look-state', themeText());
  const btn = el('button', 'btn', '打开');
  btn.type = 'button';
  btn.addEventListener('click', () => G.themepanel.open(refresh));
  g.ctl.appendChild(summary);
  g.ctl.appendChild(btn);
  return g.wrap;
}

function backgroundGroup() {
  const g = group('欢迎页背景', '');
  backgroundSummary = el('span', 'set-look-state', G.welcomeLightPrefs.summary(G.welcomeLightPrefs.get()));
  const btn = el('button', 'btn', '设置');
  btn.type = 'button';
  btn.addEventListener('click', () => G.welcomeLightPanel.open(refresh));
  g.ctl.appendChild(backgroundSummary);
  g.ctl.appendChild(btn);
  return g.wrap;
}

function current() {
  return ctx.getTheme ? ctx.getTheme() : 'light';
}

function currentAccent() {
  const value = document.documentElement.dataset.accent;
  return ACCENT_LABEL[value] ? value : 'fjord';
}

function themeText() {
  return `${current() === 'dark' ? '深色' : '浅色'} · ${ACCENT_LABEL[currentAccent()]}`;
}

/* 加减步进器：范围夹取；值经 conf.set 交给 app-shell 写库并立即生效 */
function stepperGroup(label, hint, conf) {
  const g = group(label, hint);
  const box = el('div', 'stepper');
  const minus = el('button', '', '−');
  const value = el('span', '', String(conf.get()));
  const plus = el('button', '', '+');
  minus.type = 'button';
  plus.type = 'button';
  const step = (delta) => {
    const next = Math.min(conf.max, Math.max(conf.min, conf.get() + delta));
    value.textContent = String(next);
    conf.set(next);
  };
  minus.addEventListener('click', () => step(-1));
  plus.addEventListener('click', () => step(1));
  box.appendChild(minus);
  box.appendChild(value);
  box.appendChild(plus);
  g.ctl.appendChild(box);
  return { wrap: g.wrap, value };
}

/* 打开面板时同步一次当前值（主题管理弹层里改完回来、或库里的设置晚到时） */
function refresh() {
  if (summary) summary.textContent = themeText();
  if (backgroundSummary) backgroundSummary.textContent = G.welcomeLightPrefs.summary(G.welcomeLightPrefs.get());
  if (fontValue) fontValue.textContent = String(FONT.get());
  if (recentValue) recentValue.textContent = String(RECENT.get());
}

G.settings.register({ id: 'look', label: '外观', mount, refresh });
})(window.Garden);
