// 登录层自动聚焦的 DOM 级回归：真跑 login-gate.js（假计时器 + 最小 DOM stub）。
//
// 为什么不只测「加载后 focus 一次」：启动时那一次几乎必然被窗口激活打回 body，
// 真正的体验靠「补几轮 + 窗口重激活 + 点空白」三条兜底。这三条都在时间轴上，
// 所以这里把 setTimeout 换成可推进的假计时器，脚本一秒内跑完，断言逐轮看得见。
//
// 用法：node tools/_lg_focus.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const SRC = fs.readFileSync(
  path.join(__dirname, '..', 'web', 'js', 'components', 'login-gate.js'), 'utf8');

/* ---------------- 假计时器 ---------------- */
let now = 0;
let seq = 0;
let timers = [];
function fakeTimeout(fn, ms) {
  seq += 1;
  timers.push({ id: seq, fn, at: now + (ms || 0) });
  return seq;
}
function advance(ms) {
  const target = now + ms;
  for (;;) {
    const due = timers.filter((t) => t.at <= target).sort((a, b) => a.at - b.at)[0];
    if (!due) break;
    timers = timers.filter((t) => t !== due);
    now = due.at;
    due.fn();
  }
  now = target;
}

/* ---------------- 最小 DOM ---------------- */
function klass() {
  const set = new Set();
  return {
    add: (...n) => n.forEach((x) => set.add(x)),
    remove: (...n) => n.forEach((x) => set.delete(x)),
    contains: (n) => set.has(n),
    toggle: (n, on) => { if (on) set.add(n); else set.delete(n); },
  };
}

let active = null;
let focusCalls = 0;
let selected = 0;
let prevented = 0;
const els = {};

function makeEl(id, tagName) {
  const node = {
    id, tagName,
    disabled: false, value: '', type: 'password',
    offsetWidth: 0, offsetParent: {}, textContent: '', innerHTML: '',
    classList: klass(), dataset: {}, listeners: {}, parentNode: null,
    attrs: new Set(),
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
      node.listeners[type] = (node.listeners[type] || []).filter((f) => f !== fn);
    },
    dispatch(type, ev) { (node.listeners[type] || []).forEach((fn) => fn(ev)); },
    focus() { focusCalls += 1; active = node; },
    select() { selected += 1; },
    hasAttribute(name) { return node.attrs.has(name); },
    setAttribute(name) { node.attrs.add(name); },
    removeAttribute(name) { node.attrs.delete(name); },
    querySelector() { return { innerHTML: '' }; },
    closest() { return null; },
  };
  return node;
}

['lgHead', 'lgCard', 'lgField', 'lgErr', 'lgGo', 'lgEye', 'lgState', 'lgPhoto']
  .forEach((id) => { els[id] = makeEl(id, 'DIV'); });
els.lgPwd = makeEl('lgPwd', 'INPUT');
els.lgEye.tagName = 'BUTTON';
els.lgGo.tagName = 'BUTTON';
els.loginGate = makeEl('loginGate', 'DIV');
els.loginGate.attrs.add('data-checking');   // 真实 index.html 的启动态
els.loginGate.parentNode = { removeChild(node) { node.parentNode = null; } };

const doc = {
  get activeElement() { return active; },
  set activeElement(v) { active = v; },
  documentElement: { removeAttribute() {} },
  body: { tagName: 'BODY', classList: klass(), closest: () => null, addEventListener() {} },
  getElementById: (id) => els[id] || null,
};

const winHandlers = {};
const G = {};
let bridgeReady = false;
let onReady = null;

const win = {
  Garden: G,
  addEventListener(type, fn) { (winHandlers[type] = winHandlers[type] || []).push(fn); },
  removeEventListener(type, fn) {
    winHandlers[type] = (winHandlers[type] || []).filter((f) => f !== fn);
  },
};
function fireWin(type, ev) { (winHandlers[type] || []).forEach((fn) => fn(ev || {})); }

G.bridge = {
  isReady: () => bridgeReady,
  call: () => Promise.resolve({ ok: true, data: { accepted: true } }),
  ready: (cb) => { onReady = cb; },
};

new Function('window', 'document', 'console', 'setTimeout', SRC)(win, doc, console, fakeTimeout);

/* ---------------- 断言器 ---------------- */
let passed = 0;
let failed = 0;
function eq(actual, expected, label) {
  if (JSON.stringify(actual) === JSON.stringify(expected)) {
    passed += 1;
    console.log(`  ok   ${label}`);
  } else {
    failed += 1;
    console.log(`  FAIL ${label}\n       期望 ${JSON.stringify(expected)}\n       实际 ${JSON.stringify(actual)}`);
  }
}

const pwd = els.lgPwd;
const eye = els.lgEye;
const gate = els.loginGate;
const blank = { target: { closest: () => null }, preventDefault() { prevented += 1; } };
const onPwd = { target: { closest: () => pwd }, preventDefault() { prevented += 1; } };
const onEye = { target: { closest: () => eye }, preventDefault() { prevented += 1; } };
const tick = () => new Promise((r) => setImmediate(r));

(async function run() {
  console.log('启动探测期不抢焦点');
  eq(active === pwd, false, '启动页还在查门禁时不把焦点塞进隐藏的密码框');
  eq(focusCalls, 0, '一次都不 focus');

  console.log('确认需要密码 → 揭密码卡');
  gate.removeAttribute('data-checking');
  advance(130);
  eq(active === pwd, true, '揭开密码卡后下一轮补上焦点');
  eq(focusCalls, 1, '只 focus 一次');

  console.log('窗口激活把焦点打回 body');
  active = doc.body;
  advance(130);
  eq(active === pwd, true, '下一轮补回密码框 —— 这正是「打开软件」时丢焦点的那一下');
  eq(focusCalls, 2, '补轮真的调了 focus');

  console.log('已经在框里就别动');
  advance(600);
  eq(active === pwd, true, '剩余轮次不再重复 focus（否则光标被顶到末尾）');
  eq(focusCalls, 2, 'focus 次数没涨');

  console.log('窗口重新激活');
  active = doc.body;
  fireWin('focus');
  eq(active === pwd, true, '切回窗口时焦点回到密码框');

  console.log('点卡片空白');
  active = doc.body;
  prevented = 0;
  gate.dispatch('mousedown', blank);
  eq(active === pwd, true, '点空白也把焦点交回密码框');
  eq(prevented, 1, '并且拦掉默认行为（否则浏览器又把焦点丢给 body）');

  console.log('不该抢的三种情形');
  active = doc.body;
  gate.dispatch('mousedown', onPwd);
  eq(active === doc.body, true, '点密码框本身：不拦、不动（用户可能要点到中间改字）');

  gate.dispatch('mousedown', onEye);
  eq(active === doc.body, true, '点眼睛按钮：交给 toggleEye 自己 focus，这里不插手');

  pwd.disabled = true;
  active = doc.body;
  fireWin('focus');
  eq(active === doc.body, true, '已锁定（密码框 disabled）：不往里面塞焦点');
  pwd.disabled = false;

  console.log('放行之后');
  bridgeReady = true;
  onReady(true);
  pwd.value = 'secret';
  els.lgCard.dispatch('submit', { preventDefault() {} });
  await tick();
  advance(400);
  active = doc.body;
  fireWin('focus');
  eq(active === doc.body, true, '进了花园就不再跟焦点，正文/搜索框的焦点不会被抢回来');

  console.log(failed ? `\nFAILED ${failed}` : `\nOK  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
})();
