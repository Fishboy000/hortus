// 起始页「聚焦沉浸参数」冒烟：web/js/start/searchlook.js 在假 DOM 上的行为。
//
// 它管三件事：从 localStorage 读、把设置写成 html 上的 CSS 变量、面板控件的接线。
// 这里钉的关键点：
//   A. 没存过 → 用默认值，而且**页面一打开就生效**（面板不必被打开过）；
//   B. 存过的值要读回来，并写进内联样式；
//   C. 坏 JSON / 越界值 / 非数字都回落，不许把 999px 的模糊带进画面；
//   D. 关掉开关 → 四个变量全部中性（壁纸不糊、不放大、时钟不淡、时长为 0）；
//   E. 拖滑杆当场更新变量并挂 .shot-peek（否则调参时背景毫无反应）；
//   F. 松手 700ms 后撤掉预览；
//   G. 连续拖动只落盘一次；
//   H. 面板控件缺失（旧缓存页面）不抛错，默认值照样生效。
// 用法：node tools/_start_searchlook.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web', 'js', 'start', 'searchlook.js'), 'utf8');
const KEY = 'dg-start-shot';

function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    id: '', className: '', value: '', checked: false, parentNode: null,
    listeners: {},
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    removeEventListener() {},
  };
  const set = () => new Set(String(node.className || '').split(/\s+/).filter(Boolean));
  node.classList = {
    add(n) { const s = set(); s.add(n); node.className = [...s].join(' '); },
    remove(n) { const s = set(); s.delete(n); node.className = [...s].join(' '); },
    contains(n) { return set().has(n); },
  };
  return node;
}

function makeWorld(opts) {
  const opt = opts || {};
  const saved = Object.assign({}, opt.store || {});
  const writes = [];
  const clock = { queue: [], set(fn) { clock.queue.push(fn); return clock.queue.length; },
    clear(id) { const t = clock.queue[id - 1]; if (t) t.dead = true; },
    /* 必须跳过已被 clear 的：persist 每次 input 都先 clear 再重设，
       不判 dead 就变成「拖四下写四次」，那是 harness 的错，不是代码的错。 */
    run() { const q = clock.queue.splice(0); q.forEach((t) => { if (!t.dead) { t.dead = true; t(); } }); },
    size: () => clock.queue.filter((t) => t && !t.dead).length };

  /* 拖滑杆的 CSS 变量写入走 rAF 合并（searchlook::push），假 DOM 得有一条等价队列，
     否则 requestAnimationFrame 直接 ReferenceError。测试里手动 flushRaf() 推进一帧。 */
  const raf = {
    queue: [], seq: 0,
    set(fn) { raf.queue.push({ id: ++raf.seq, fn }); return raf.seq; },
    clear(id) { const t = raf.queue.find((x) => x.id === id); if (t) t.dead = true; },
    run() { const q = raf.queue.splice(0); q.forEach((t) => { if (!t.dead) { t.dead = true; t.fn(0); } }); },
    size: () => raf.queue.filter((t) => t && !t.dead).length,
  };

  const styles = {};
  const paint = { n: 0 };
  const htmlEl = makeEl('html');
  htmlEl.style = { setProperty(k, v) { styles[k] = v; paint.n += 1; } };

  const ids = {};
  if (!opt.noPanel) {
    ['shot-on', 'shot-blur', 'shot-scale', 'shot-dim', 'shot-ms'].forEach((id) => {
      const el = makeEl('input');
      el.id = id;
      ids[id] = el;
    });
    ids['shot-on'].checked = true;
  }

  const doc = {
    readyState: 'complete',
    documentElement: htmlEl,
    getElementById: (id) => ids[id] || null,
    addEventListener() {},
  };

  const win = {
    document: doc,
    localStorage: {
      getItem(k) { return k in saved ? saved[k] : null; },
      setItem(k, v) { writes.push([k, v]); saved[k] = v; },
    },
    setTimeout: (fn) => clock.set(fn),
    clearTimeout: (id) => clock.clear(id),
    requestAnimationFrame: (fn) => raf.set(fn),
    cancelAnimationFrame: (id) => raf.clear(id),
  };
  win.window = win;

  let crashed = null;
  try {
    new Function('window', 'document', 'localStorage', 'setTimeout', 'clearTimeout',
      'requestAnimationFrame', 'cancelAnimationFrame', SRC)(
      win, doc, win.localStorage, win.setTimeout, win.clearTimeout,
      win.requestAnimationFrame, win.cancelAnimationFrame);
  } catch (e) {
    crashed = e;
  }

  function fire(el, type) {
    (el.listeners[type] || []).forEach((fn) => fn({ target: el }));
  }

  return {
    ids, styles, writes, clock, raf, htmlEl, crashed, fire,
    flushRaf: () => raf.run(),
    paints: () => paint.n,
    peek: () => htmlEl.classList.contains('shot-peek'),
    stored: () => (KEY in saved ? JSON.parse(saved[KEY]) : null),
  };
}

let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`  ok  ${name}`); return; }
  fail += 1;
  console.log(`  FAIL ${name}${detail === undefined ? '' : `  -> ${detail}`}`);
}

const NEUTRAL = { '--shot-on-blur': '0px', '--shot-on-scale': '1', '--shot-on-dim': '1', '--shot-ms': '0ms' };
const DEFAULTS = { '--shot-on-blur': '6px', '--shot-on-scale': '1.03', '--shot-on-dim': '0.58', '--shot-ms': '340ms' };

function varsAre(styles, want) {
  return Object.keys(want).every((k) => styles[k] === want[k]);
}

/* ---------------- A. 没存过：默认值 + 立刻生效 ---------------- */
{
  const w = makeWorld();
  check('A. 默认值写进 html', varsAre(w.styles, DEFAULTS), JSON.stringify(w.styles));
  check('A. 面板输入框回填默认', w.ids['shot-blur'].value === '6'
    && w.ids['shot-ms'].value === '340' && w.ids['shot-on'].checked === true);
}

/* ---------------- B. 存过的值：读回来 ---------------- */
{
  const w = makeWorld({ store: { [KEY]: JSON.stringify(
    { on: true, blur: 12, scale: 6, dim: 80, ms: 500 }) } });
  check('B. 自定义值生效', varsAre(w.styles, {
    '--shot-on-blur': '12px', '--shot-on-scale': '1.06',
    '--shot-on-dim': '0.2', '--shot-ms': '500ms',
  }), JSON.stringify(w.styles));
}

/* ---------------- C. 坏数据回落 ---------------- */
{
  const w = makeWorld({ store: { [KEY]: '{{{ 不是 JSON' } });
  check('C. 坏 JSON 回落默认', varsAre(w.styles, DEFAULTS), JSON.stringify(w.styles));
}
{
  const w = makeWorld({ store: { [KEY]: JSON.stringify(
    { blur: 999, scale: -5, dim: 'abc', ms: 99999 }) } });
  check('C. 越界值被钳住', varsAre(w.styles, {
    '--shot-on-blur': '20px', '--shot-on-scale': '1',
    '--shot-on-dim': '0.58', '--shot-ms': '800ms',
  }), JSON.stringify(w.styles));
}

/* ---------------- D. 关掉开关：四个变量全中性 ---------------- */
{
  const w = makeWorld({ store: { [KEY]: JSON.stringify(
    { on: true, blur: 10, scale: 5, dim: 60, ms: 400 }) } });
  w.ids['shot-on'].checked = false;
  w.fire(w.ids['shot-on'], 'change');
  check('D. 关掉后全部中性', varsAre(w.styles, NEUTRAL), JSON.stringify(w.styles));
}

/* ---------------- E. 拖滑杆：一帧合并 + 挂预览 ---------------- */
{
  const w = makeWorld();
  const before = w.paints();
  [3, 5, 8, 14].forEach((v) => {
    w.ids['shot-blur'].value = String(v);
    w.fire(w.ids['shot-blur'], 'input');
  });
  check('E. 连拖 4 次不立刻写（合并到一帧）', w.paints() === before, `写了 ${w.paints() - before} 次`);
  check('E. 只排了一个帧回调', w.raf.size() === 1, String(w.raf.size()));
  w.flushRaf();
  check('E. 一帧只写一轮 4 个变量', w.paints() - before === 4, String(w.paints() - before));
  check('E. 模糊跟着改', w.styles['--shot-on-blur'] === '14px', w.styles['--shot-on-blur']);
  check('E. 挂上预览类', w.peek() === true);
}

/* ---------------- F. 松手 700ms 后撤预览 ---------------- */
{
  const w = makeWorld();
  w.ids['shot-scale'].value = '7';
  w.fire(w.ids['shot-scale'], 'input');
  w.fire(w.ids['shot-scale'], 'change');
  check('F. 松手立即落定最后一帧', w.styles['--shot-on-scale'] === '1.07', w.styles['--shot-on-scale']);
  check('F. 松手当下还在预览', w.peek() === true);
  w.clock.run();
  check('F. 定时器跑完就撤掉', w.peek() === false);
}

/* ---------------- G. 连续拖动只落盘一次 ---------------- */
{
  const w = makeWorld();
  [3, 5, 8, 11].forEach((v) => {
    w.ids['shot-blur'].value = String(v);
    w.fire(w.ids['shot-blur'], 'input');
  });
  check('G. 还没到点时不写', w.writes.length === 0, `${w.writes.length}`);
  w.clock.run();
  check('G. 攒完只写一次', w.writes.length === 1, `${w.writes.length}`);
  check('G. 存的是最后那个值', w.stored().blur === 11, JSON.stringify(w.stored()));
}

/* ---------------- H. 面板控件缺失 ---------------- */
{
  const w = makeWorld({ noPanel: true });
  check('H. 缺控件不抛错', w.crashed === null, w.crashed && w.crashed.message);
  check('H. 默认值照样生效', varsAre(w.styles, DEFAULTS), JSON.stringify(w.styles));
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
