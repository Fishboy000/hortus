// 起始页「聚焦沉浸」冒烟：web/js/start/focusfx.js 在假 DOM 上的行为。
//
// 这个模块只干一件事——决定 html 上的 `.focusing` 亮不亮（过渡在 CSS 里）。
// 难点全在「这次聚焦是不是用户主动的」：`#q` 带 autofocus，不区分的话
// 起始页一打开整屏壁纸就糊了，视频壁纸还会常态吃 GPU。
//
// 覆盖：
//   A. autofocus 落地不发亮；
//   B. 点搜索框立刻发亮（此时不会再发 focusin，光等事件会漏掉最主要的入口）；
//   C. 焦点在表单内部转移（引擎按钮）不发散；
//   D. 点到外部立刻复位；
//   E. 点空白（relatedTarget 为 null）等一拍再判；
//   F. 窗口失焦复位、回窗不自己亮回来；
//   G. 未交互过的 focusin 不发亮；
//   H. `/` 在表单外按下只记「用户来过」，要等焦点真进来才亮；
//   I. 自动聚焦后直接打字要亮；
//   J. 同值不重复改类（省一次样式重算）；
//   K. 页面里没有搜索框时不抛错。
// 用法：node tools/_start_focusfx.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web', 'js', 'start', 'focusfx.js'), 'utf8');
const CLASS = 'focusing';

function klass(owner) {
  const set = () => new Set(String(owner.className || '').split(/\s+/).filter(Boolean));
  const api = {
    toggles: 0,
    add(...n) { const s = set(); n.forEach((x) => s.add(x)); owner.className = [...s].join(' '); },
    remove(...n) { const s = set(); n.forEach((x) => s.delete(x)); owner.className = [...s].join(' '); },
    contains(n) { return set().has(n); },
    toggle(n, force) {
      api.toggles += 1;
      const s = set();
      const want = force === undefined ? !s.has(n) : !!force;
      if (want) s.add(n); else s.delete(n);
      owner.className = [...s].join(' ');
      return want;
    },
  };
  return api;
}

function makeEl(tag) {
  let cached = null;
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    id: '', className: '', parentNode: null, children: [],
    listeners: {}, captureListeners: {},
    appendChild(c) { c.parentNode = node; node.children.push(c); return c; },
    contains(other) {
      let cur = other;
      while (cur) { if (cur === node) return true; cur = cur.parentNode; }
      return false;
    },
    addEventListener(type, fn, capture) {
      const box = capture ? node.captureListeners : node.listeners;
      (box[type] = box[type] || []).push(fn);
    },
    removeEventListener() {},
  };
  Object.defineProperty(node, 'classList', {
    get() { if (!cached) cached = klass(node); return cached; },
  });
  return node;
}

/* opts.autofocus=false  → 焦点一开始在 body 上（模拟没开 autofocus 的场合）
   opts.noForm           → 页面里没有 #search，看模块会不会炸 */
function makeWorld(opts) {
  const opt = opts || {};
  let focused = true;
  const clock = {
    queue: [],
    set(fn) { clock.queue.push(fn); return clock.queue.length; },
    clear() {},
    run() { const q = clock.queue.splice(0); q.forEach((fn) => fn()); },
  };

  const htmlEl = makeEl('html');
  const bodyEl = makeEl('body');
  const formEl = makeEl('form');
  const inputEl = makeEl('input');
  const engineEl = makeEl('button');
  const outsideEl = makeEl('a');

  formEl.id = 'search';
  inputEl.id = 'q';
  engineEl.id = 'engine-btn';
  formEl.appendChild(inputEl);
  formEl.appendChild(engineEl);
  bodyEl.appendChild(formEl);
  bodyEl.appendChild(outsideEl);
  htmlEl.appendChild(bodyEl);

  const docListeners = { cap: {}, bub: {} };
  const ids = { search: formEl, q: inputEl };
  const doc = {
    readyState: 'complete',
    activeElement: opt.autofocus === false ? bodyEl : inputEl,
    body: bodyEl,
    documentElement: htmlEl,
    hasFocus: () => focused,
    getElementById: (id) => (opt.noForm ? null : (ids[id] || null)),
    addEventListener(type, fn, capture) {
      const box = docListeners[capture ? 'cap' : 'bub'];
      (box[type] = box[type] || []).push(fn);
    },
    removeEventListener() {},
  };

  const winListeners = {};
  const win = {
    document: doc,
    addEventListener(type, fn) { (winListeners[type] = winListeners[type] || []).push(fn); },
    setTimeout: (fn) => clock.set(fn),
    clearTimeout: () => {},
  };
  win.window = win;

  let crashed = null;
  try {
    new Function('window', 'document', 'setTimeout', 'clearTimeout', SRC)(
      win, doc, win.setTimeout, win.clearTimeout);
  } catch (e) {
    crashed = e;
  }

  /* 捕获阶段的派发与真实浏览器一致：pointerdown / keydown 走 doc 的 cap 列表 */
  function fireDoc(type, ev) {
    const event = Object.assign({ target: bodyEl, key: '', preventDefault() {}, stopPropagation() {} },
      ev || {});
    (docListeners.cap[type] || []).forEach((fn) => fn(event));
    return event;
  }

  function fireOn(node, type, ev) {
    const event = Object.assign({ target: node, relatedTarget: null }, ev || {});
    (node.listeners[type] || []).forEach((fn) => fn(event));
    return event;
  }

  return {
    doc, win, clock, htmlEl, bodyEl, formEl, inputEl, engineEl, outsideEl, crashed,
    fireDoc, fireOn,
    /* 模拟一次「真实点击」：先 pointerdown，只有焦点**真的换了**才发 focusin。
       这条别放宽：`#q` 带 autofocus，用户点搜索框时焦点本来就在输入框里，
       浏览器不会再发 focusin——无条件补一个 focusin 会把
       「onDown 里那次 apply 是多余的」这种 bug 盖成绿的。 */
    click(target) {
      const was = doc.activeElement;
      doc.activeElement = target;
      fireDoc('pointerdown', { target });
      if (was !== target) fireOn(formEl, 'focusin', { target });
    },
    focusOutTo(next, related) {
      doc.activeElement = next;
      fireOn(formEl, 'focusout', { relatedTarget: related === undefined ? next : related });
    },
    lost() { focused = false; (winListeners.blur || []).forEach((fn) => fn({})); },
    regained() { focused = true; },
    on: () => htmlEl.classList.contains(CLASS),
    cap(type) { return !!(docListeners.cap[type] || []).length; },
  };
}

let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`  ok  ${name}`); return; }
  fail += 1;
  console.log(`  FAIL ${name}${detail === undefined ? '' : `  -> ${detail}`}`);
}

/* ---------------- A. autofocus 落地：不许亮 ---------------- */
{
  const w = makeWorld({});
  check('A. 自动聚焦落地不点亮', w.on() === false);
}

/* ---------------- B. 点搜索框：立刻亮 ---------------- */
{
  const w = makeWorld({});
  w.click(w.inputEl);
  check('B. 点输入框点亮', w.on() === true);
  check('B. pointerdown 注册在捕获阶段', w.cap('pointerdown'));
}

/* ---------------- C. 焦点在表单内部转移：不散 ---------------- */
{
  const w = makeWorld({});
  w.click(w.inputEl);
  w.focusOutTo(w.engineEl);
  check('C. 焦点到引擎按钮仍亮着', w.on() === true);
}

/* ---------------- D. 点到外部：立刻复位 ---------------- */
{
  const w = makeWorld({});
  w.click(w.inputEl);
  w.focusOutTo(w.outsideEl);
  check('D. 点外部立刻复位', w.on() === false);
}

/* ---------------- E. 点空白（relatedTarget 为 null）：等一拍 ---------------- */
{
  const w = makeWorld({});
  w.click(w.inputEl);
  w.focusOutTo(w.bodyEl, null);
  check('E. 还没跑定时器时先不动', w.on() === true);
  w.clock.run();
  check('E. 一拍之后复位', w.on() === false);
}

/* ---------------- F. 窗口失焦复位，回窗不自己亮 ---------------- */
{
  const w = makeWorld({});
  w.click(w.inputEl);
  w.lost();
  check('F. 窗口失焦复位', w.on() === false);
  w.regained();
  check('F. 回窗不自动亮回来', w.on() === false);
  w.click(w.inputEl);
  check('F. 回来点一下才亮', w.on() === true);
}

/* ---------------- G. 没交互过的 focusin：不亮 ---------------- */
{
  const w = makeWorld({});
  w.fireOn(w.formEl, 'focusin', { target: w.inputEl });
  check('G. 未交互的 focusin 不点亮', w.on() === false);
}

/* ---------------- H. `/` 在表单外按下：只记来过 ---------------- */
{
  const w = makeWorld({ autofocus: false });
  w.fireDoc('keydown', { key: '/', target: w.bodyEl });
  check('H. 焦点没进表单时不亮', w.on() === false);
  w.doc.activeElement = w.inputEl;
  w.fireOn(w.formEl, 'focusin', { target: w.inputEl });
  check('H. 焦点进来后点亮', w.on() === true);
}

/* ---------------- I. 自动聚焦后直接打字 ---------------- */
{
  const w = makeWorld({});
  w.fireDoc('keydown', { key: 'a', target: w.inputEl });
  check('I. 打字就算主动', w.on() === true);
}

/* ---------------- J. 同值不重复改类 ---------------- */
{
  const w = makeWorld({});
  w.click(w.inputEl);
  const base = w.htmlEl.classList.toggles;
  w.fireOn(w.formEl, 'focusin', { target: w.inputEl });
  w.click(w.inputEl);
  check('J. 已经亮着就不再 toggle', w.htmlEl.classList.toggles === base,
    `${w.htmlEl.classList.toggles} vs ${base}`);
}

/* ---------------- K. 没有搜索框：不抛错 ---------------- */
{
  const w = makeWorld({ noForm: true });
  check('K. 缺 #search 不抛错', w.crashed === null, w.crashed && w.crashed.message);
  check('K. 也不会点亮', w.on() === false);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
