// 标签条 DOM 冒烟：不起浏览器，给一套够用的假 DOM，载入 ui.js / icons.js /
// browser-tabs.js / browser.js，调 render() 看它画出来的节点对不对。
// 只验前端渲染与点击意图，真 WebView2 那层由 tools/_tabs_probe.py 说话。
// 用法：node tools/_tabs_ui.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');

/* ---------------- 够用的假 DOM ---------------- */
function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', textContent: '', innerHTML: '', value: '', title: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    disabled: false, tabIndex: 0, hidden: false, scrollLeft: 0, clientWidth: 600,
    listeners: {},
    get firstChild() { return node.children[0] || null; },
    get classList() {
      const self = node;
      return {
        add(...n) { const s = new Set(self.className.split(/\s+/).filter(Boolean)); n.forEach((x) => s.add(x)); self.className = [...s].join(' '); },
        remove(...n) { const s = new Set(self.className.split(/\s+/).filter(Boolean)); n.forEach((x) => s.delete(x)); self.className = [...s].join(' '); },
        toggle(n, on) { const has = self.className.split(/\s+/).includes(n); const want = on === undefined ? !has : on; this[want ? 'add' : 'remove'](n); },
        contains(n) { return self.className.split(/\s+/).includes(n); },
      };
    },
    appendChild(c) { c.parentNode = node; node.children.push(c); return c; },
    append(...cs) { cs.forEach((c) => node.appendChild(c)); },
    removeChild(c) { const i = node.children.indexOf(c); if (i >= 0) node.children.splice(i, 1); c.parentNode = null; return c; },
    remove() { if (node.parentNode) node.parentNode.removeChild(node); },
    setAttribute(k, v) { node.attrs[k] = String(v); },
    getAttribute(k) { return node.attrs[k] === undefined ? null : node.attrs[k]; },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    dispatch(type, ev) {
      // 模拟冒泡：真实页面里 click 挂在列表容器上，从 target 往上 closest
      const event = Object.assign({ target: node, preventDefault() {}, stopPropagation() {} }, ev);
      let cur = node;
      while (cur) {
        (cur.listeners[type] || []).forEach((fn) => fn(event));
        cur = cur.parentNode;
      }
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest(sel) {
      let cur = node;
      const cls = sel.replace(/^\./, '');
      while (cur) { if ((cur.className || '').split(/\s+/).includes(cls)) return cur; cur = cur.parentNode; }
      return null;
    },
    scrollIntoView() {},
    getBoundingClientRect() { return { top: 0, left: 0, bottom: 40, width: 600, height: 40 }; },
    focus() { doc.activeElement = node; },
    blur() { doc.activeElement = doc.body; },
  };
  return node;
}

const ids = {};
function reg(id, tag) { const n = makeEl(tag); ids[id] = n; return n; }
reg('browserTabs', 'div'); reg('bTabList', 'div'); reg('bNew', 'button');
reg('view-browser', 'div'); reg('browserBar', 'div'); reg('bAddr', 'input');
reg('browserHint', 'p'); reg('bGo', 'button'); reg('bBack', 'button');
reg('bFwd', 'button'); reg('bReload', 'button'); reg('bBm', 'button'); reg('toast', 'div');
ids['view-browser'].style.display = 'none';

const docListeners = {};
const doc = {
  readyState: 'complete', activeElement: null,
  body: makeEl('body'), head: makeEl('head'), documentElement: makeEl('html'),
  createElement: (t) => makeEl(t),
  createElementNS: (ns, t) => makeEl(t),
  createTextNode: (t) => ({ textContent: t }),
  getElementById: (id) => ids[id] || null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
  removeEventListener() {},
};
ids['browserTabs'].parentNode = ids['view-browser'];

const sent = [];
const win = {
  Garden: {}, document: doc,
  hostTabs: (act, id) => sent.push([act, id]),
  hostGo: (t) => sent.push(['go', t]),
  hostNav: (c) => sent.push(['nav', c]),
  hostLayout: (t) => sent.push(['layout', t]),
  hostTab: (t) => sent.push(['tab', t]),
  hostOpen: (u) => sent.push(['openurl', u]),
  // 真页面是 http 起的：同源判断与协议相对链接都要有个真 base
  location: { href: 'http://127.0.0.1:8765/index.html', host: '127.0.0.1:8765' },
  navigator: { userAgent: 'node' },
  addEventListener() {}, removeEventListener() {},
  setTimeout, clearTimeout,
  requestAnimationFrame: (fn) => setTimeout(fn, 0),
  getComputedStyle: () => ({ display: 'none' }),
  MutationObserver: class { observe() {} },
  ResizeObserver: class { observe() {} },
};
win.window = win;

function load(src) {
  const code = fs.readFileSync(path.join(ROOT, 'web', src), 'utf8');
  new Function('window', 'document', 'navigator', 'location', 'console',
    'setTimeout', 'clearTimeout', 'requestAnimationFrame', code)(
    win, doc, win.navigator, win.location, console, setTimeout, clearTimeout,
    win.requestAnimationFrame);
}
['js/ui.js', 'js/components/feedback-toast.js', 'js/icons.js', 'js/views/browser-tabs.js', 'js/views/browser.js'].forEach(load);

/* ---------------- 断言 ---------------- */
let pass = 0; let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`[PASS] ${name}`); }
  else { fail += 1; console.log(`[FAIL] ${name} ${detail || ''}`); }
}
const G = win.Garden;
const list = ids.bTabList;
const tabsOf = () => list.children.filter((c) => c.className.split(/\s+/).includes('btab'));

G.browsertabs.init();
G.browsertab.init();

// 三标签，选中第二个
G.browsertabs.render({ tabs: [
  { id: 1, name: '起始页', url: '' },
  { id: 2, name: 'Example Domain', url: 'https://example.com/' },
  { id: 3, name: '第三页', url: 'https://c.d/' },
], active: 2, full: false, notice: '' });
let nodes = tabsOf();
check('画出三个标签', nodes.length === 3, `got ${nodes.length}`);
check('选中态落在 active', nodes[1].className.includes('active') && !nodes[0].className.includes('active'));
check('aria-selected 跟着', nodes[1].getAttribute('aria-selected') === 'true');
check('标签名写进文本', nodes[1].children[0].textContent === 'Example Domain');
check('每个标签带关闭按钮', nodes.every((n) => n.children[1] && n.children[1].className.includes('btab-close')));
check('地址栏回写当前标签', ids.bAddr.value === 'https://example.com/');
check('未满时新建按钮可用', ids.bNew.disabled === false);

// 点第一个标签 → 交回 pick 意图
sent.length = 0;
nodes[0].dispatch('click', { target: nodes[0], preventDefault() {} });
check('点标签发 pick', sent.some((s) => s[0] === 'pick' && String(s[1]) === '1'), JSON.stringify(sent));

// 点关闭按钮 → 交回 close 意图（不冒泡成 pick）
sent.length = 0;
const closeBtn = nodes[2].children[1];
closeBtn.dispatch('click', { target: closeBtn, preventDefault() {} });
check('点关闭发 close', sent.some((s) => s[0] === 'close' && String(s[1]) === '3'), JSON.stringify(sent));
check('关闭不误发 pick', !sent.some((s) => s[0] === 'pick'), JSON.stringify(sent));

// 新建按钮
sent.length = 0;
ids.bNew.dispatch('click', { target: ids.bNew, preventDefault() {} });
check('新建按钮发 new', sent.some((s) => s[0] === 'new'), JSON.stringify(sent));

// 满员 → 新建禁用 + notice 弹 toast
G.browsertabs.render({ tabs: [{ id: 1, name: 'a', url: 'https://a.b/' }], active: 1, full: true, notice: '标签页已满（12 个）' });
check('满员禁用新建', ids.bNew.disabled === true);
check('notice 进 toast', ids.toast.textContent.includes('已满'), ids.toast.textContent);

// 切标签强制写地址栏；正在输入时不被页面跳转抢走
ids.bAddr.value = 'https://example.com/';
ids.bAddr.focus();
G.browsertab.onUrl('https://redirect.example/', false);
check('输入中不被地址回写抢走', ids.bAddr.value === 'https://example.com/');
G.browsertab.onUrl('https://other.example/', true);
check('切标签强制回写', ids.bAddr.value === 'https://other.example/');

/* 工具栏收藏夹：起始页走页内面板（哈希），不 hold 浏览器层——那一 hold 会把
   WebView 连壁纸一起收走，只剩应用页的占位。普通网页照旧开小窗。 */
const bmCalls = [];
G.browserbm = { toggle() { bmCalls.push('toggle'); } };

sent.length = 0;
G.browsertabs.render({ tabs: [{ id: 1, name: '起始页', url: '' }], active: 1, full: false, notice: '' });
ids.bBm.dispatch('click', { target: ids.bBm, preventDefault() {} });
const startGo = sent.filter((s) => s[0] === 'go')[0];
check('起始页收藏夹开页内面板', startGo && startGo[1] === 'http://127.0.0.1:8765/start.html#bookmarks-1',
  JSON.stringify(sent));
check('起始页不 hold 浏览器层', bmCalls.length === 0, JSON.stringify(bmCalls));

sent.length = 0;
G.browsertabs.render({ tabs: [{ id: 2, name: 'Example', url: 'https://example.com/' }], active: 2, full: false, notice: '' });
ids.bBm.dispatch('click', { target: ids.bBm, preventDefault() {} });
check('普通网页仍开收藏小窗', bmCalls.length === 1 && !sent.some((s) => s[0] === 'go'),
  JSON.stringify({ sent, bmCalls }));

// 重画保留滚动位置、清掉旧节点
list.scrollLeft = 120;
G.browsertabs.render({ tabs: [{ id: 9, name: '新', url: 'https://x.y/' }], active: 9, full: false, notice: '' });
check('重画清掉旧标签', tabsOf().length === 1, `got ${tabsOf().length}`);
check('重画保留滚动位置', list.scrollLeft === 120, `got ${list.scrollLeft}`);

/* ---------------- 外链接管（笔记里点网页链接 → 内置浏览器新标签） ---------------- */
function fireDoc(type, href, extra) {
  const a = makeEl('a');
  if (href !== null) a.setAttribute('href', href);
  const ev = { target: a, defaultPrevented: false, preventDefault() { ev.defaultPrevented = true; } };
  Object.assign(ev, extra || {});
  (docListeners[type] || []).forEach((fn) => fn(ev));
  return ev;
}
const handed = () => sent.filter((s) => s[0] === 'openurl');

// 用户截图里那一整页工具链接：全是跨源 http(s)
sent.length = 0;
let ev = fireDoc('click', 'https://www.myfreemp3.com.cn/');
check('跨源外链交给宿主', handed().length === 1 && handed()[0][1] === 'https://www.myfreemp3.com.cn/',
  JSON.stringify(sent));
check('接管后不再让 _blank 生效', ev.defaultPrevented === true);

// 同源是站内资源（附件 / 接口 / 起始页），不该塞进浏览器层
sent.length = 0;
ev = fireDoc('click', '/attachment/ref?p=%E6%99%9A%E9%9C%9E.jpeg');
check('同源附件不当外链', handed().length === 0, JSON.stringify(sent));
check('同源链接不拦默认行为', ev.defaultPrevented === false);
ev = fireDoc('click', 'http://127.0.0.1:8765/api/notes');
check('同源绝对地址也不接管', handed().length === 0, JSON.stringify(sent));

// 锚点 / 相对路径 / 非 http 协议 / 附件文字链接（没有 href）
sent.length = 0;
['#section-1', 'docs/a.md', 'mailto:a@b.c', 'file:///C:/tmp/a.html', null].forEach((href) => {
  const e = fireDoc('click', href);
  check(`不接管 ${JSON.stringify(href)}`, e.defaultPrevented === false, JSON.stringify(sent));
});
check('以上都没发出去', sent.length === 0, JSON.stringify(sent));

// 协议相对链接跟着应用页的协议走（应用页是 http 起的，Chromium 也这么解析）
sent.length = 0;
fireDoc('click', '//example.com/x');
check('协议相对链接补成完整地址', handed().length === 1 && handed()[0][1] === 'http://example.com/x',
  JSON.stringify(sent));

// 组件（附件图 / 图片 lightbox）已经接管过的点击不能抢
sent.length = 0;
ev = fireDoc('click', 'https://a.b/', { defaultPrevented: true });
check('已处理的点击不重复接管', handed().length === 0 && ev.defaultPrevented === true, JSON.stringify(sent));

// 中键算打开网页；右键留给上下文菜单
sent.length = 0;
fireDoc('auxclick', 'https://a.b/mid', { button: 1 });
check('中键也进内置浏览器', handed().length === 1, JSON.stringify(sent));
sent.length = 0;
fireDoc('auxclick', 'https://a.b/right', { button: 2 });
check('右键不接管', handed().length === 0, JSON.stringify(sent));

// 宿主不在（Edge 应用窗口 / 普通浏览器）时保住 <a> 的默认行为
const keep = win.hostOpen;
delete win.hostOpen;
sent.length = 0;
ev = fireDoc('click', 'https://a.b/');
check('没有宿主就不拦', ev.defaultPrevented === false && sent.length === 0, JSON.stringify(sent));
win.hostOpen = keep;

console.log(`\n${pass}/${pass + fail} PASS`);
process.exit(fail === 0 ? 0 : 1);