// 正文附件卡的视频封面回归：真跑 attachcover.js + attachview.js，断言
// 「卡片取的是哪张图、拿不到图怎么收场、离线/照片不受影响」。
//
// 背景：正文卡片原先自己挂 <video> 借浏览器解码器取首帧。AVI / MKV / HEVC 浏览器
// 根本解不出来，卡片就永久停在一块「▶ AVI」文字上——左栏列表却已经有缩略图了。
// 现在统一走 components/attachcover.js：GET /attachment/<id>/cover?w=320 命中就直接用，
// 没命中才现场抽帧回传。三条容易被改坏的分支：
//   1. 卡片的图必须带 /cover 后缀（走原视频地址只会白拉一次几百 MB）
//   2. 图挂了要退回「▶ AVI」文字块，不能留空白卡
//   3. 离线的视频不取图、照片仍走 ?w=320
//
// 用法：node tools/_av_video.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

/* ---------------- 最小 DOM stub ---------------- */
function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '',
    dataset: {},
    attrs: {},
    children: [],
    isConnected: true,
    _listeners: {},
    _parent: null,
    appendChild(child) {
      child._parent = node;
      node.children.push(child);
      node.isConnected = true;
      return child;
    },
    remove() {
      if (node._parent) {
        node._parent.children = node._parent.children.filter((x) => x !== node);
      }
      node.isConnected = false;
    },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    setAttribute(name, val) { node.attrs[name] = String(val); },
    removeAttribute(name) { delete node.attrs[name]; },
    load() {},                                  // attachcover 收摊时松解码器用
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  // attachcover 用 classList 做「等图占位 / 图到了」；真 DOM 里它读写的是 className
  const has = (cls) => node.className.split(/\s+/).includes(cls);
  node.classList = {
    add: (...cls) => { node.className = [...new Set([...node.className.split(/\s+/), ...cls])].join(' ').trim(); },
    remove: (...cls) => { node.className = node.className.split(/\s+/).filter((x) => x && !cls.includes(x)).join(' '); },
    contains: has,
    toggle: (cls, on) => (on === false ? node.classList.remove(cls) : node.classList.add(cls)),
  };
  // 真 DOM 里 textContent = '' 会连子节点一起清，目标选择器每次重画都靠这一下
  let text = '';
  Object.defineProperty(node, 'textContent', {
    get() {
      if (text) return text;
      return node.children.map((c) => c.textContent).join('');
    },
    set(val) {
      text = val === undefined || val === null ? '' : String(val);
      if (text === '') node.children.length = 0;
    },
  });
  return node;
}

/* 记录所有创建出来的元素：attachcover 抽帧时那个离屏 <video> 只能在 document 上找 */
const created = [];
const doc = {
  createElement: (tag) => {
    const node = makeEl(tag);
    created.push(node);
    return node;
  },
  body: makeEl('body'),
  documentElement: makeEl('html'),
};

const host = makeEl('div');
const win = { Garden: {}, document: doc, console, setTimeout, clearTimeout };
// 图片/封面都排到下一帧再取 src；测试里同步执行，省掉 await 时序
win.requestAnimationFrame = (fn) => { fn(); return 1; };

const G = win.Garden;
G.icons = { html: () => '', fill: () => {} };   // 图标模块只出 SVG，测试不关心
G.ui = {
  el: (tag, cls, text) => {
    const node = makeEl(tag);
    created.push(node);          // attachcover 的离屏 <video> 也走这里，抽帧断言要能找到它
    node.className = cls || '';
    if (text !== undefined) node.textContent = text;
    return node;
  },
  toast: () => {},
};
G.persist = { readSession: (k, def) => def, writeSession() {} };
G.store = { get: () => ({ tree: [] }), nodeOf: () => null };
G.api = {
  api: {
    attachmentsOf: () => Promise.resolve({ items: ITEMS }),
    attachmentsOpen: () => Promise.resolve({}),
  },
};
G.attachpanel = { cardThumbWidth: 320, isVideo: () => true };

const ITEMS = [
  { id: 'att_v1', name: '车场平地.avi', suffix: 'avi', exists: true, rel: '车场平地.avi' },
  { id: 'att_i1', name: '辣椒.jpg', suffix: 'jpg', exists: true, rel: '辣椒.jpg' },
  { id: 'att_v2', name: '不想露脸.avi', suffix: 'avi', exists: false, rel: '不想露脸.avi' },
];

/* 被测代码：媒体判定与封面取图用真模块，视图用真文件 */
const run = new Function('window', 'document', 'requestAnimationFrame',
  JS('markdown-media.js') + '\n' + JS('components/attachcover.js') + '\n'
  + JS('views/attachview.js') + '\nreturn window.Garden;');
G.attachview = run(win, doc, win.requestAnimationFrame).attachview;

/* ---------------- 断言 ---------------- */
let passed = 0;
let failed = 0;
function ok(name, cond, detail) {
  if (cond) { passed += 1; console.log(`  ok   ${name}`); return; }
  failed += 1;
  console.log(`  FAIL ${name}${detail ? '  ← ' + detail : ''}`);
}
function eq(actual, expect, name) {
  ok(name, JSON.stringify(actual) === JSON.stringify(expect), `得到 ${JSON.stringify(actual)}`);
}

const cls = (node) => (node.className || '').split(/\s+/);
const kindOf = (box) => box.children.find((c) => cls(c).includes('att-kind'));
const imgOf = (box) => box.children.find((c) => c.tagName === 'IMG');
const badgeOf = (box) => box.children.find((c) => cls(c).includes('att-play'));
/* 离屏抽帧那个 <video> 是 attachcover 现建的：从 created 里挑最后一个有 src 的 */
const shotVideo = () => created.filter((n) => n.tagName === 'VIDEO' && n.src).pop();

async function main() {
  G.attachview.bind(host);
  const draw = async () => {
    await G.attachview.load({ id: 7 });
    // stub 的 querySelector 恒为 null，真实 DOM 里 load() 会先删掉旧区块；这里取最后一个
    const sec = host.children.filter((c) => cls(c).includes('md-attach')).pop();
    ok('正文里挂出了附件区', !!sec);
    const grid = sec && sec.children.find((c) => cls(c).includes('att-grid'));
    eq((grid && grid.children.length) || 0, 3, '三个附件各一张卡');
    return (grid && grid.children) || [];
  };

  let [vBox, iBox, deadBox] = await draw();

  /* 1. 视频卡片取的是封面静图，不再是 <video> */
  ok('视频卡片是 <img>，不是 <video>', imgOf(vBox) && !vBox.children.some((c) => c.tagName === 'VIDEO'),
    `children=${vBox && vBox.children.map((c) => c.tagName).join(',')}`);
  eq(imgOf(vBox) && imgOf(vBox).src, '/attachment/att_v1/cover?w=320',
    '封面走 /cover 后缀：直接拿原视频地址会白拉一次整个文件');
  ok('视频卡片带 ▶ 角标', !!badgeOf(vBox));
  ok('等图时是占位，不是空白洞', cls(vBox).includes('loading'), `class=${vBox.className}`);

  /* 2. 图到了：去掉占位、淡入 */
  imgOf(vBox).dispatch('load', {});
  ok('图到了换成 ready', cls(vBox).includes('ready') && !cls(vBox).includes('loading'),
    `class=${vBox.className}`);

  /* 3. 图挂了 → 现场抽帧；抽帧也解不出 → 退回文字块（AVI 就是这条）
        重画一轮拿一张全新的卡：load / error 在真浏览器里互斥，同一张卡不会既成又败 */
  [vBox] = await draw();
  imgOf(vBox).dispatch('error', {});
  const shot = shotVideo();
  ok('取不到封面才去抽帧，且抽的是原视频', shot && shot.src === '/attachment/att_v1#t=0.1',
    `src=${shot && shot.src}`);
  shot.dispatch('error', {});
  ok('解不出画面时 img 撤掉', !imgOf(vBox));
  ok('解不出画面时角标也撤掉', !badgeOf(vBox));
  ok('解不出画面不留空白：退回「▶ AVI」', kindOf(vBox) && kindOf(vBox).textContent === '▶ AVI',
    `kind=${kindOf(vBox) && kindOf(vBox).textContent}`);
  ok('同一会话记住解不出，不再反复抽帧', G.attachcover.failed.has('att_v1'));

  /* 4. 图片卡片不受影响 */
  ok('图片卡片仍是 <img>', iBox.children[0].tagName === 'IMG');
  eq(iBox.children[0].src, '/attachment/att_i1?w=320', '图片缩略图仍走 ?w=320');

  /* 5. 离线视频不取图 */
  ok('离线的视频不建 img', !imgOf(deadBox));
  eq(kindOf(deadBox) && kindOf(deadBox).textContent, '离线', '离线仍然只说「离线」');

  console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
}

main().catch((err) => { console.error(err); process.exit(1); });
