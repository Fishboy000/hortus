// 一次性 DOM 级回归：真实执行 titlebar.js 的 init()，验证拖动/缩放链路是否真的贯通。
// 上次的教训：静态 grep 没抓到 `G.api.winXxx`（方法表在 G.api.api 下）与 `d` vs `data-d`
// 两个前端 bug。所以这次必须真跑 init，断言 DOM 结构。
// 用法：node tools/_rz_dom.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

// ---------- 最小 DOM stub ----------
function classListStub() {
  const set = new Set();
  return {
    add: (...names) => names.forEach((n) => set.add(n)),
    remove: (...names) => names.forEach((n) => set.delete(n)),
    contains: (n) => set.has(n),
    _all: () => [...set],
  };
}
function makeEl(tag) {
  return {
    tagName: String(tag || 'div').toUpperCase(),
    className: '',
    id: '',
    children: [],
    _attrs: {},
    _listeners: {},
    classList: classListStub(),
    dataset: {},
    textContent: '',
    title: '',
    setAttribute(k, v) { this._attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null; },
    appendChild(c) { this.children.push(c); return c; },
    addEventListener(type, fn) { (this._listeners[type] ||= []).push(fn); },
    closest(sel) { return (sel === '.rz-h' && this.className === 'rz-h') ? this : null; },
  };
}

// ---------- 可配置的 win* 桩 ----------
let rectResult = { x: 10, y: 20, w: 1280, h: 820 };
const winCalls = [];
const api = {
  winGetRect: async () => rectResult,
  winMove: async (x, y) => { winCalls.push(['move', x, y]); },
  winSetRect: async (x, y, w, h) => { winCalls.push(['set_rect', x, y, w, h]); },
  winMinimize: async () => { winCalls.push(['minimize']); },
  winToggleMax: async () => { winCalls.push(['toggle_max']); },
  winClose: async () => { winCalls.push(['close']); },
};

const body = makeEl('body');
const topbar = makeEl('div');
const docListeners = {};   // document 级事件，别和 window 级混进同一个 listeners（下面断言按 window 级数）
const documentStub = {
  body,
  hidden: false,
  createElement: (tag) => makeEl(tag),
  querySelector: (sel) => (sel === '.topbar' ? topbar : null),
  // titlebar.js::init 末尾要监听 visibilitychange 做 scheduleSync，缺了会在 init 里直接崩
  addEventListener: (t, fn) => { (docListeners[t] ||= []).push(fn); },
};

const listeners = {}; // window 级事件
const windowStub = {
  Garden: {
    api: { api },   // 关键：G.api.api 才是方法表
    bridge: { ready: (cb) => cb(true) },
  },
  addEventListener: (t, fn) => { (listeners[t] ||= []).push(fn); },
  console,
};

global.window = windowStub;
global.document = documentStub;
global.requestAnimationFrame = (fn) => { fn(); return 0; };
// 不 override setTimeout：titlebar 的 probeWindow 只在失败时用它（这里 winGetRect 成功，不会走），
// 测试里用真实 setTimeout 等待微任务链完成。

// ---------- 执行 titlebar.js ----------
const code = fs.readFileSync(path.join(__dirname, '..', 'web', 'js', 'components', 'titlebar.js'), 'utf-8');
eval(code);

const G = windowStub.Garden;
let failed = 0;
function check(name, ok, detail) {
  console.log('  [' + (ok ? 'PASS' : 'FAIL') + '] ' + name + (detail ? ' — ' + detail : ''));
  if (!ok) failed++;
}

// 同步断言（init 尚未 await，先跑，再等微任务）
check('titlebar 导出 init/available', typeof G.titlebar.init === 'function' && typeof G.titlebar.available === 'function');

(async () => {
  await G.titlebar.init();

  check('document 绑定了 visibilitychange（回前台要重同步窗口状态）',
    (docListeners['visibilitychange'] || []).length === 1,
    'count=' + (docListeners['visibilitychange'] || []).length);

  check('壳模式判定成功（body.frameless 已加）', body.classList.contains('frameless'),
    'classList=' + JSON.stringify(body.classList._all()));

  // 找到 #rz
  const rz = body.children.find((c) => c.id === 'rz');
  check('#rz 容器已创建', !!rz);
  if (rz) {
    const hs = rz.children.filter((c) => c.className === 'rz-h');
    check('#rz 下 8 个缩放热区（含顶边 n）', hs.length === 8, '实际 ' + hs.length);
    const got = hs.map((h) => h.getAttribute('data-d'));
    const want = ['n', 's', 'e', 'w', 'nw', 'ne', 'sw', 'se'];
    check('热区 data-d 与 DIRS 一致', JSON.stringify(got) === JSON.stringify(want),
      'got=' + JSON.stringify(got));
    check('热区 data-d 非空（否则 CSS [data-d=xx] 不命中、热区 0 尺寸）',
      got.every((d) => d && d.length > 0));
  }

  // 顶栏按钮
  const btns = topbar.children.find((c) => c.className === 'win-btns');
  check('.win-btns 已建（含 3 个按钮）', !!btns && btns.children.length === 3,
    btns ? 'buttons=' + btns.children.length : 'missing');

  // 拖动绑定
  check('topbar 绑定了 mousedown', !!(topbar._listeners['mousedown'] && topbar._listeners['mousedown'].length));
  // titlebar.js 三处 window mousemove：105 缩放 / 138 拖动 / 298 init 里捕获阶段记 lastScreen
  // （最后一条是后来加的，旧断言写死 2 会误报）
  check('window 绑定了 mousemove（缩放 / 拖动 / 屏幕坐标记录各 1）', (listeners['mousemove'] || []).length === 3,
    'count=' + (listeners['mousemove'] || []).length);
  check('window 绑定了 mouseup', (listeners['mouseup'] || []).length >= 1);

  // 模拟拖动：触发 topbar mousedown，然后 window mousemove，验证 winMove 被调用
  const md = topbar._listeners['mousedown'][0];
  md({ button: 0, screenX: 100, screenY: 50, target: makeEl('div'), preventDefault() {}, closest: () => null });
  await new Promise((r) => setTimeout(r, 10));  // 等 winGetRect 微任务
  const mm = listeners['mousemove'].find((fn) => fn);  // 第一个是拖动或缩放
  // 触发一次 mousemove
  for (const fn of listeners['mousemove']) fn({ screenX: 140, screenY: 90, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 10));
  const moveCall = winCalls.find((c) => c[0] === 'move');
  check('拖动触发 winMove(50,60)', !!moveCall && moveCall[1] === 50 && moveCall[2] === 60,
    JSON.stringify(winCalls));

  // 模拟缩放：触发 #rz mousedown（se 角）
  const rzMd = rz._listeners['mousedown'][0];
  const se = rz.children.find((c) => c.className === 'rz-h' && c.getAttribute('data-d') === 'se');
  rzMd({ button: 0, screenX: 100, screenY: 50, preventDefault() {}, target: se });
  await new Promise((r) => setTimeout(r, 10));
  for (const fn of listeners['mousemove']) fn({ screenX: 160, screenY: 110, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 10));
  const setCall = winCalls.find((c) => c[0] === 'set_rect');
  check('缩放触发 winSetRect', !!setCall, JSON.stringify(winCalls));

  console.log(failed === 0 ? '\n结论：PASS（DOM 级回归全过）' : '\n结论：FAIL ' + failed + ' 项');
  process.exit(failed === 0 ? 0 : 1);
})();
