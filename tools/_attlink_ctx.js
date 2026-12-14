/* 正文附件链接的右键菜单（attlinks.menu）冒烟。
 *
 * 为什么单独一条：这是「正文里一行看不见后果的链接」去调附件的写接口，
 * 最容易出的错不是报错，而是**悄悄多做一件事**——比如菜单里多出一个
 * 「删除原件」、或复制链接拿到的是别名而不是真实文件名。这些都不会崩，
 * 只会让人某天发现笔记里的图没了。
 *
 * 验的六件事：
 *   1. 只在命中 .md-attlink 时拦原生菜单；正文空白处 / 别的链接一律放行；
 *   2. 三项文案与顺序 = 附件栏那三项（打开 / 在资源管理器里定位 / 复制附件链接）；
 *   3. 「打开」走 attlinks.open 同一套分流（图片进 lightbox、其余走 attopen）；
 *   4. 「定位」带的是解析出来的 id；
 *   5. 「复制」拿真实文件名（data-attname），不是正文里的别名；
 *   6. missing / 未解析时不装能用——只给一条写清原因的禁用项。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
let failed = 0;

function ok(name, cond, extra) {
  if (cond) {
    console.log('ok   ' + name);
  } else {
    failed += 1;
    console.log('FAIL ' + name + (extra ? '  → ' + extra : ''));
  }
}

/* 最小元素：closest 只认自己声明的那一类，别的一律 null */
function el(tag, ds, kind) {
  const node = {
    tagName: tag,
    dataset: Object.assign({}, ds || {}),
    textContent: '',
    classList: {
      _s: new Set(),
      add(c) { this._s.add(c); },
      remove(c) { this._s.delete(c); },
      contains(c) { return this._s.has(c); },
    },
    closest(sel) { return kind && sel === kind ? this : null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  return node;
}

const revealCalls = [];
const copyCalls = [];
const opened = [];
const menuCalls = [];
const exportCalls = [];
const IMAGES = ['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'svg'];

const sandbox = {
  window: {},
  console,
  setTimeout,
};
sandbox.window.Garden = {
  api: {
    api: {
      attachmentsReveal: async (id) => { revealCalls.push(id); return {}; },
      attachmentsOpen: async (ref, inApp) => { opened.push({ ref, inApp }); return {}; },
    },
  },
  ui: { el() {}, toast() {} },
  lightbox: { open(items, at) { sandbox.opened = { items, at }; } },
  markdownMedia: {
    isImage: (s) => IMAGES.includes(String(s || '').toLowerCase()),
    linkText: (name, id) => `[${name}](${id})`,
  },
  ctxActions: { copy(text) { copyCalls.push(text); } },
  ctxmenu: { open(items, x, y) { menuCalls.push({ items, x, y }); } },
  ctxmenuExport: { openAttachments(list) { exportCalls.push(list); return true; } },
};
sandbox.Garden = sandbox.window.Garden;

vm.createContext(sandbox);
// 真 attachmenu：要验的就是「两处共用同一份文案」，用 stub 等于自己验自己
for (const f of ['web/js/components/attachmenu.js', 'web/js/components/attopen.js',
  'web/js/components/attlinks.js']) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, f), 'utf8'), sandbox, { filename: path.basename(f) });
}

const G = sandbox.window.Garden;
const links = G.attlinks;
const tick = () => new Promise((r) => setTimeout(r, 0));

function makeHost() {
  const handlers = {};
  return {
    handlers,
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelectorAll() { return []; },
  };
}

function ctxEvent(target) {
  const state = { prevented: false, stopped: false };
  return {
    state,
    target,
    clientX: 120,
    clientY: 240,
    preventDefault() { state.prevented = true; },
    stopPropagation() { state.stopped = true; },
  };
}

(async () => {
  const host = makeHost();
  links.bind(host);
  ok('bind 装了 contextmenu 监听', typeof host.handlers.contextmenu === 'function');

  /* ---------- 1. 普通附件链接：三项菜单 ---------- */
  const html = el('A', { att: 'att_7', attid: 'att_7', attname: '径由菜单.html', suffix: 'html' }, '.md-attlink');
  html.textContent = '点这里看';                    // 正文里写的是别名，复制链接必须用真实文件名
  menuCalls.length = 0;
  let ev = ctxEvent(html);
  host.handlers.contextmenu(ev);

  ok('命中链接时拦掉原生菜单', ev.state.prevented === true);
  ok('只弹一个菜单', menuCalls.length === 1, 'calls=' + menuCalls.length);
  const items = menuCalls.length ? menuCalls[0].items : [];
  ok('恰好四项（打开 / 定位 / 复制 / 导出）', items.length === 4, 'len=' + items.length);
  ok('文案与附件栏一致',
    items.map((i) => i.label).join('|') === '打开|在资源管理器里定位|复制附件链接|导出…',
    items.map((i) => i.label).join('|'));
  ok('图标与附件栏一致',
    items.map((i) => i.icon).join('|') === '↗|📂|🔗|⇩', items.map((i) => i.icon).join('|'));
  ok('坐标用鼠标位置',
    menuCalls[0].x === 120 && menuCalls[0].y === 240,
    JSON.stringify([menuCalls[0].x, menuCalls[0].y]));

  /* ---------- 2. 四项都真的做到事 ---------- */
  opened.length = 0;
  items[0].run();
  await tick();
  ok('「打开」走 attopen（html 交给内置浏览器那条链）',
    opened.length === 1 && opened[0].ref === 'att_7', JSON.stringify(opened));

  revealCalls.length = 0;
  items[1].run();
  ok('「定位」带解析出的 id', revealCalls.length === 1 && revealCalls[0] === 'att_7',
    JSON.stringify(revealCalls));

  copyCalls.length = 0;
  items[2].run();
  ok('「复制」用真实文件名而不是正文别名',
    copyCalls.length === 1 && copyCalls[0] === '[径由菜单.html](att_7)', JSON.stringify(copyCalls));

  exportCalls.length = 0;
  items[3].run();
  ok('「导出」把这一条交给导出面板',
    exportCalls.length === 1 && !!exportCalls[0][0] && exportCalls[0][0].id === 'att_7',
    JSON.stringify(exportCalls));

  // 老后端 / 解析回执没带 name：退回正文文字（`att_x` 这种 id 引用取不出文件名）
  const noName = el('A', { att: 'att_11', attid: 'att_11', suffix: 'pdf' }, '.md-attlink');
  noName.textContent = '报告.pdf';
  copyCalls.length = 0;
  links.menu(noName, { clientX: 0, clientY: 0 });
  menuCalls[menuCalls.length - 1].items[2].run();
  ok('没有真实文件名时退回正文文字',
    copyCalls.length === 1 && copyCalls[0] === '[报告.pdf](att_11)', JSON.stringify(copyCalls));

  /* ---------- 3. 图片链接：打开仍进 lightbox ---------- */
  const pic = el('A', { att: 'att_9', attid: 'att_9', attname: '晚霞.jpg', suffix: 'jpg' }, '.md-attlink');  menuCalls.length = 0;
  host.handlers.contextmenu(ctxEvent(pic));
  sandbox.opened = null;
  menuCalls[0].items[0].run();
  ok('图片链接的「打开」进 lightbox（和左键同一条路）',
    !!sandbox.opened && sandbox.opened.items[0].id === 'att_9', JSON.stringify(sandbox.opened));

  /* ---------- 4. missing / 未解析：只给一条说明，不装能用 ---------- */
  const gone = el('A', { att: '早就删了.jpg' }, '.md-attlink');
  gone.classList.add('missing');
  menuCalls.length = 0;
  ev = ctxEvent(gone);
  host.handlers.contextmenu(ev);
  const deadItems = menuCalls.length ? menuCalls[0].items : [];
  ok('missing 时也拦原生菜单（否则会露出「在新标签页打开」）', ev.state.prevented === true);
  ok('missing 只给一条禁用项', deadItems.length === 1 && deadItems[0].disabled === true,
    JSON.stringify(deadItems));
  ok('missing 的说明讲清了原因', deadItems[0].label === '附件不存在' && !!deadItems[0].why,
    JSON.stringify(deadItems[0]));

  const raw = el('A', { att: '示例网页.html' }, '.md-attlink');    // 解析还没回来
  menuCalls.length = 0;
  host.handlers.contextmenu(ctxEvent(raw));
  const rawItems = menuCalls.length ? menuCalls[0].items : [];
  ok('未解析时也只给一条禁用项',
    rawItems.length === 1 && rawItems[0].disabled === true && rawItems[0].label === '附件还没解析出来',
    JSON.stringify(rawItems));

  /* ---------- 5. 不命中就不接管：正文空白、别的链接 ---------- */
  const blank = el('P', {}, null);
  menuCalls.length = 0;
  ev = ctxEvent(blank);
  host.handlers.contextmenu(ev);
  ok('正文空白处不拦原生右键', ev.state.prevented === false && menuCalls.length === 0);

  const filelink = el('A', { file: 'C:/x/页.html', suffix: 'html' }, '.md-filelink');
  menuCalls.length = 0;
  ev = ctxEvent(filelink);
  host.handlers.contextmenu(ev);
  ok('.md-filelink 不出附件菜单', ev.state.prevented === false && menuCalls.length === 0);

  const wiki = el('A', { wiki: '某节点' }, '.wikilink');
  menuCalls.length = 0;
  ev = ctxEvent(wiki);
  host.handlers.contextmenu(ev);
  ok('.wikilink 不出附件菜单', ev.state.prevented === false && menuCalls.length === 0);

  /* ---------- 6. 附件栏那边必须是同一个来源（防止两处文案漂开） ---------- */
  const src = fs.readFileSync(path.join(ROOT, 'web/js/views/attachments.js'), 'utf8');
  ok('附件栏用的是 quickItems，没另写一遍文案',
    src.includes('G.attachmenu.quickItems(item') && !src.includes("label: '在资源管理器里定位'"),
    'attachments.js 里还有手写的三项文案？');

  console.log(failed ? `\n${failed} 条失败` : '\n全部断言通过');
  process.exit(failed ? 1 : 0);
})();
