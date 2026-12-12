window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 拓展工具面板：清单来自 web/ext/index.json（静态文件，加工具只改这份清单 + 放目录）。
// 工具本身是独立文档，点卡片在内置浏览器新标签里打开；没有内置浏览器时退回 window.open。
//
// 为什么入口是 rail 底部那个按钮而不是顶栏：侧栏收起时 .collapsed 只藏 .sidebar-main，
// rail 还在，所以这是任何状态下都点得到的入口（见 app-rail / sidebar.css 的 .rail-ext）。

const LIST_URL = '/ext/index.json';

/* 工具地址一律存相对路径（/ext/xxx/）。端口是 bind_safe 分的，写死绝对地址
   换个端口就废；补 origin 的口径与 attopen 共用一份。 */
function absUrl(url) {
  if (G.attopen && G.attopen.absUrl) return G.attopen.absUrl(url);
  return location.origin + (url.charAt(0) === '/' ? url : '/' + url);
}

/* 打开工具页：有 hostOpen（main.py --window）走内置浏览器新标签，
   否则 window.open —— 与正文外链、附件 html 同一条链路，不新造通道。 */
function launch(tool) {
  const entry = String((tool && tool.entry) || '');
  if (!entry) return;
  const url = absUrl(entry);
  if (typeof window.hostOpen === 'function') window.hostOpen(url);
  else window.open(url, '_blank', 'noopener');
}

function note(text) {
  const d = G.ui.el('div', 'tx-note', text);
  return d;
}

function card(tool, pick) {
  const btn = G.ui.el('button', 'tx-card');
  btn.type = 'button';
  const top = G.ui.el('div', 'tx-card-top');
  const ico = G.ui.el('span', 'tx-ico');
  ico.innerHTML = G.icons.html(tool.icon || 'toolbox', 16);
  top.appendChild(ico);
  top.appendChild(G.ui.el('span', 'tx-name', tool.name || tool.id || '未命名'));
  btn.appendChild(top);
  if (tool.desc) btn.appendChild(G.ui.el('div', 'tx-desc', tool.desc));
  btn.addEventListener('click', () => pick(tool));
  return btn;
}

/* 读清单。no-store 是必须的：改完 index.json 刷新就该看见，不能被 WebView2 缓存住。 */
async function load(grid, pick) {
  grid.textContent = '';
  grid.appendChild(note('正在读取工具清单…'));
  let list = [];
  try {
    const res = await fetch(LIST_URL, { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    list = Array.isArray(data.tools) ? data.tools : [];
  } catch (err) {
    console.warn('[toolbox] 工具清单读取失败', err);
    grid.textContent = '';
    grid.appendChild(note('读不到工具清单（web/ext/index.json）'));
    return;
  }
  grid.textContent = '';
  if (!list.length) {
    grid.appendChild(note('还没有工具。目录放进 web/ext/，在 index.json 里登记一行就会出现在这里'));
    return;
  }
  for (const tool of list) grid.appendChild(card(tool, pick));
}

function shellHtml() {
  return ''
    + '<div class="ctxdlg tx" role="dialog" aria-modal="true" aria-label="拓展工具">'
    + '<div class="ctxdlg-head"><span>拓展工具</span>'
    + `<button class="ctxdlg-x" title="关闭（Esc）">${G.icons.html('close', 14)}</button></div>`
    + '<div class="ctxdlg-body"></div>'
    + '<div class="ctxdlg-foot">'
    + '<button class="btn" data-close>关闭</button></div>'
    + '</div>';
}

function open() {
  if (document.querySelector('.tx-mask')) return;
  const mask = G.ui.el('div', 'ctxdlg-mask tx-mask');
  mask.innerHTML = shellHtml();
  const grid = G.ui.el('div', 'tx-grid');
  mask.querySelector('.ctxdlg-body').appendChild(grid);

  let closed = false;
  function close() {
    if (closed) return;
    closed = true;
    mask.remove();
    document.removeEventListener('keydown', onEsc, true);
  }
  /* 捕获阶段拦 Esc 并 stopPropagation：同屏可能有别的 Esc 处理器
     （ctxmenu 的叠层栈、起始页的 bmmove），不拦会被它们先吃掉。 */
  function onEsc(event) {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    close();
  }
  function pick(tool) {
    launch(tool);
    close();
  }

  mask.addEventListener('click', (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector('.ctxdlg-x').addEventListener('click', close);
  mask.querySelector('[data-close]').addEventListener('click', close);
  document.addEventListener('keydown', onEsc, true);
  document.body.appendChild(mask);
  load(grid, pick);
}

G.toolbox = { open, launch };
})(window.Garden);
