window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置面板外壳：左侧导航 + 右侧面板区（按 重构demo/settings-demo.html 的版式）。
// 各页内容分散在 settings-*.js，加载时用 G.settings.register() 登记；
// 本文件只管开/关、导航切换与懒挂载，不碰数据、不碰业务。
// 后端未接入的页，数值一律标「示例数据 / 未接入」，不伪造真实读数。

const { el, clear, overlayHold } = G.ui;

const panes = [];
const hosts = {};
const refs = {};
let ctx = {};
let activeId = '';

function register(pane) {
  if (!pane || !pane.id || findPane(pane.id)) return;
  panes.push(pane);
}

function findPane(id) {
  for (const pane of panes) if (pane.id === id) return pane;
  return null;
}

function init(options) {
  ctx = options || {};
  refs.mask = document.getElementById('settingsMask');
  refs.close = document.getElementById('settingsClose');
  refs.nav = document.getElementById('settingsNav');
  refs.main = document.getElementById('settingsMain');
  if (!refs.mask || !refs.close || !refs.nav || !refs.main) return;
  buildNav();
  refs.close.addEventListener('click', close);
  refs.mask.addEventListener('click', (event) => {
    if (event.target === refs.mask) close();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && isOpen()) {
      event.stopPropagation();     // 面板自己吃掉 Esc，别让 app-keys 的「返回上一级」跟着跳
      close();
    }
  });
}

/* 手机端藏掉桌面专属分页（桌宠 / 快捷键 / 登录页）：口径在 js/mobile.js::settingsAllowed；
   桌面端没有 G.mobile 或 isMobile() 为 false 时全量放行。 */
function allowed(pane) {
  if (!pane) return false;
  if (!G.mobile || !G.mobile.isMobile()) return true;
  return G.mobile.settingsAllowed(pane.id);
}

function buildNav() {
  clear(refs.nav);
  for (const pane of panes) {
    // 子页（如 快捷记录 / 漫游）挂在功能区下，不单独占导航
    if (pane.parent || !allowed(pane)) continue;
    const btn = el('button', 'set-nav-item', pane.label);
    btn.type = 'button';
    btn.dataset.pane = pane.id;
    btn.addEventListener('click', () => show(pane.id));
    refs.nav.appendChild(btn);
  }
}

/* 懒挂载：第一次切到某页才建 DOM，避免开面板就渲染全部内容 */
function hostOf(pane) {
  if (hosts[pane.id]) return hosts[pane.id];
  const section = el('section', 'set-pane');
  section.dataset.pane = pane.id;
  refs.main.appendChild(section);
  hosts[pane.id] = section;
  if (pane.parent) section.appendChild(backBar(pane.parent));
  pane.mount(section, ctx);
  return section;
}

function backBar(parentId) {
  const parent = findPane(parentId);
  const back = el('button', 'set-back', `‹ ${parent ? parent.label : '返回'}`);
  back.type = 'button';
  back.addEventListener('click', () => show(parentId));
  return back;
}

function show(id) {
  const pane = findPane(id);
  if (!allowed(pane)) return;
  activeId = id;
  const host = hostOf(pane);
  const navId = pane.parent || id;
  for (const btn of refs.nav.querySelectorAll('.set-nav-item')) {
    btn.classList.toggle('on', btn.dataset.pane === navId);
  }
  for (const node of refs.main.querySelectorAll('.set-pane')) {
    node.classList.toggle('on', node === host);
  }
  refs.main.scrollTop = 0;
  if (typeof pane.refresh === 'function') pane.refresh(host);
}

function isOpen() {
  return !!(refs.mask && !refs.mask.hidden);
}

/* paneId：从别处（快捷记录面板的「管理」）直接切到指定页；非法 id 回落到上次/第一页 */
function open(paneId) {
  if (!refs.mask) return;
  refs.mask.hidden = false;
  overlayHold('settings', true);      // 浮层一起，先把内置浏览器层压回页面下面
  const first = panes.find((p) => !p.parent && allowed(p));
  const wanted = findPane(paneId);
  const prev = findPane(activeId);
  const target = allowed(wanted) ? paneId : (allowed(prev) ? activeId : (first && first.id));
  if (!target) return;
  show(target);
}

function close() {
  if (refs.mask) refs.mask.hidden = true;
  overlayHold('settings', false);
}

function toggle() {
  if (isOpen()) close();
  else open();
}

G.settings = { init, open, close, toggle, isOpen, register };
})(window.Garden);
