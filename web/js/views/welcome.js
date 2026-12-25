window.Garden = window.Garden || {};
(function (G) {
'use strict';

const store = G.store;
const { el, fmt } = G.ui;

let unsubStats = null;      // 欢迎页在屏时订阅统计；离开时解掉，避免越积越多
const hoverBound = new WeakSet();   // 已经绑过悬停滑块的列表容器

function dateLine() {
  const now = new Date();
  const week = '日一二三四五六'[now.getDay()];
  return `${now.getMonth() + 1}月${now.getDate()}日 · 星期${week}`;
}

function recentEntries(limit) {
  const state = store.get();
  const lib = state.recentLib || [];
  const libIds = new Set(lib.map((item) => item.id));
  const out = [];
  const seen = new Set();
  for (const item of state.recent) {
    if (seen.has(item.id) || libIds.has(item.id) || !store.nodeOf(item.id)) continue;
    seen.add(item.id);
    out.push({ node: store.nodeOf(item.id), path: store.pathNames(item.id) });
  }
  for (const item of lib) {
    if (seen.has(item.id) || !store.nodeOf(item.id)) continue;
    seen.add(item.id);
    out.push({ node: store.nodeOf(item.id), path: item.path || store.pathNames(item.id) });
  }
  return out.slice(0, limit);
}

function recentRow(item) {
  const row = el('button', 'welcome-recent-row');
  row.type = 'button';
  row.dataset.welcomeNote = String(item.node.id);
  const icon = el('span', 'welcome-recent-icon');
  icon.innerHTML = G.icons.html(item.node.type === 'folder' ? 'folder' : 'doc', 15);
  const main = el('span', 'welcome-recent-main');
  main.appendChild(el('span', 'welcome-recent-name', item.node.name));
  const path = Array.isArray(item.path) ? item.path.slice(0, -1).join(' / ') : '';
  main.appendChild(el('span', 'welcome-recent-path', path || '根目录'));
  const arrow = el('span', 'welcome-recent-arrow');
  arrow.innerHTML = G.icons.html('arrow-right', 15);
  row.append(icon, main, arrow);
  return row;
}

function paintRecent(host) {
  if (!hoverBound.has(host)) { hoverBound.add(host); bindRecentHover(host); }
  host.appendChild(el('div', 'welcome-recent-hover'));
  const limit = Math.min(10, G.shell.prefs.recentLimit || 10);
  const entries = recentEntries(limit);
  if (!entries.length) {
    host.appendChild(el('div', 'welcome-recent-empty', '打开一篇笔记后，会出现在这里。'));
    return;
  }
  for (const item of entries) host.appendChild(recentRow(item));
}

/* 历史条目的悬停高亮改成一块绝对定位的滑块：移动时只写 transform / height，
   过渡走合成层，不再逐行切 background 反复重绘整行；触屏不启用悬停高亮。 */
function bindRecentHover(host) {
  let active = null;
  const hide = () => {
    active = null;
    const bar = host.querySelector('.welcome-recent-hover');
    if (bar) bar.classList.remove('on');
  };
  host.addEventListener('pointerover', (event) => {
    if (event.pointerType && event.pointerType !== 'mouse') return;
    const row = event.target.closest('.welcome-recent-row');
    if (!row || row === active) return;
    const bar = host.querySelector('.welcome-recent-hover');
    if (!bar) return;
    active = row;
    bar.style.height = `${row.offsetHeight}px`;
    bar.style.transform = `translate3d(0, ${row.offsetTop}px, 0)`;
    bar.classList.add('on');
  });
  host.addEventListener('pointerleave', hide);
  host.addEventListener('scroll', hide, { passive: true });
}

function paintStats(host, stats) {
  const items = [
    [stats.nodes, '个节点'],
    [stats.content_nodes, '篇有正文'],
    [fmt(stats.chars), '字'],
  ];
  for (const [value, label] of items) {
    const item = el('span', 'welcome-stat');
    item.appendChild(el('b', '', String(value)));
    item.appendChild(document.createTextNode(` ${label}`));
    host.appendChild(item);
  }
}

/* store.setStats 只改数据；欢迎页还在屏上时要把三格数字就地重画。
   不在屏上就什么也不做，下一次 paint() 会直接读最新值。 */
function repaintStats() {
  const host = document.querySelector('.welcome-stats');
  if (!host) return;
  host.textContent = '';
  paintStats(host, store.get().stats || { nodes: 0, content_nodes: 0, chars: 0 });
}

function bindPanelSwitch(root, musicHost) {
  const panel = root.querySelector('.welcome-switch');
  const recent = root.querySelector('.welcome-recent-block');
  let frame = 0;
  function setOpen(open, animate) {
    // 初始装配不播高度过渡，也不读 offsetHeight，避免整页强制同步布局
    const from = animate === false ? 0 : panel.offsetHeight;
    panel.style.height = '';
    panel.classList.toggle('is-music', open);
    recent.inert = open;
    recent.setAttribute('aria-hidden', String(open));
    musicHost.inert = !open;
    musicHost.setAttribute('aria-hidden', String(!open));
    if (animate === false) return;
    const to = panel.offsetHeight;
    panel.style.height = from + 'px';
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => { panel.style.height = to + 'px'; });
  }
  panel.addEventListener('transitionend', (event) => {
    if (event.propertyName === 'height') panel.style.height = '';
  });
  return setOpen;
}

/* 进入欢迎页的正文态：清编辑态、挂固定一屏类，并回到顶部，免得沿用上一篇的滚动位置。 */
function beginWelcome(body) {
  body.classList.remove('editing', 'wb-active');
  body.classList.add('welcome-body');
  body.scrollTop = 0;
}

function paint(ctx) {
  if (unsubStats) { unsubStats(); unsubStats = null; }
  store.setSelected(null);
  ctx.editor.load(null, '');
  ctx.editor.mode = 'preview';
  ctx.editor.clear();
  if (G.navhistory) G.navhistory.noteOpened(null);   // 回到欢迎页：旧笔记返回链就此作废
  ctx.modeToggleEl.style.display = 'none';
  ctx.titleEl.textContent = '欢迎回来';
  ctx.metaEl.textContent = '';
  const head = document.getElementById('chead');
  const panel = document.getElementById('rightPanel');
  if (head) head.style.display = 'none';
  if (panel) panel.style.display = 'none';
  beginWelcome(ctx.bodyEl);
  ctx.bodyEl.innerHTML = '<section class="welcome welcome-workbench" aria-labelledby="welcomeTitle">'
    + '<div class="welcome-hero"><div>'
    + '<div class="welcome-eyebrow"></div>'
    + '<h2 class="welcome-title" id="welcomeTitle">欢迎回来</h2>'
    + '<p class="welcome-subtitle">接着上次的思路，写点什么吧。</p>'
    + '<div class="welcome-actions">'
    + `<button type="button" class="welcome-primary sact-btn fill-up-btn" data-act="new">${G.icons.html('plus', 16)}<span>新建笔记</span></button>`
    + `<button type="button" class="welcome-secondary sact-btn fill-up-btn" data-act="wander">${G.icons.html('compass', 16)}<span>随机漫游</span></button>`
    + '</div></div></div>'
    + '<div class="welcome-switch">'
    + '<div class="welcome-recent-block">'
    + '<div class="welcome-section-title">最近打开<span>从这里继续</span></div>'
    + '<div class="welcome-recent"></div></div>'
    + '<div id="musicCardHost" class="welcome-music" aria-hidden="true" inert></div></div>'
    + '<div class="welcome-stats"></div></section>';
  ctx.bodyEl.querySelector('.welcome-eyebrow').textContent = dateLine();
  paintRecent(ctx.bodyEl.querySelector('.welcome-recent'));
  paintStats(ctx.bodyEl.querySelector('.welcome-stats'),
    store.get().stats || { nodes: 0, content_nodes: 0, chars: 0 });
  unsubStats = store.subscribe(repaintStats);
  ctx.bodyEl.querySelector('.welcome-recent').addEventListener('click', (event) => {
    const row = event.target.closest('[data-welcome-note]');
    if (row) G.appnav.jumpNote(Number(row.dataset.welcomeNote));
  });
  const musicHost = document.getElementById('musicCardHost');
  const setMusicOpen = bindPanelSwitch(ctx.bodyEl, musicHost);
  if (musicHost && G.musicCard) {
    G.musicCard.mount(musicHost, setMusicOpen);
    setMusicOpen(!G.musicCard.isClosed(), false);
  } else {
    setMusicOpen(false, false);
  }
  G.rightpanel.renderToc('');
  if (G.welcomeLight) G.welcomeLight.mount(ctx.bodyEl.closest('.content'));
}

/* 同步/启动预加载把 recentLib 换掉后，欢迎页已在屏上时只重画「最近打开」，
   不重建整页、不重挂音乐卡与欢迎光效。 */
function repaintRecent() {
  const host = document.querySelector('.welcome-recent');
  if (!host) return;
  host.textContent = '';
  paintRecent(host);
}

function restoreChrome() {
  if (unsubStats) { unsubStats(); unsubStats = null; }
  if (G.welcomeLight) G.welcomeLight.unmount();
  const head = document.getElementById('chead');
  const panel = document.getElementById('rightPanel');
  const body = document.getElementById('body');
  if (head) head.style.display = '';
  if (panel) panel.style.display = '';
  if (body) body.classList.remove('welcome-body');
}

G.welcome = { paint, restoreChrome, repaintRecent };
})(window.Garden);
