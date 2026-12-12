// 起始页「运动窗口摘玻璃」冒烟：web/js/start/glassoff.js 在假 DOM + 假时钟上的行为。
//
// 它管三条运动窗口的开关，真正难验的不是「会挂类」，而是**挂上去之后一定会摘**：
// transitionend / animationend 只要有一次不来（过渡被中断、元素被隐藏、时长被调成 0），
// 玻璃就会永久变平，而这种「画面少了点什么」的故障没人会联想到一个类名。
// 所以这里每条窗口都配一条「事件不来也能自己摘」的用例。
//
//   A. 首屏入场：跑起来先戴，450+PAD 的兜底到点摘
//   B. 入场：animationend('rise') 立刻摘；别的动画名不理
//   C. 聚焦沉浸：transitionrun('filter') 戴上，transitionend('filter') 摘掉
//   D. 聚焦沉浸：只认 filter / transform，opacity 之类不碰
//   E. 聚焦沉浸：**只有 transitionrun、没有 transitionend** → 兜底 820ms 摘掉
//   F. 滚动：scroll 戴上，150ms 停手摘；中途再滚一下重新计时
//   G. reduced-motion：入场没有动画，不戴 rise-busy（scene 不带 .sheet 动画）
//   H. 元素缺失（没有 .wall / .sheet / #apps）不抛错
// 用法：node tools/_start_glassoff.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web', 'js', 'start', 'glassoff.js'), 'utf8');

let bad = 0;
function check(name, cond, got) {
  if (cond) { console.log('  ok  ' + name); return; }
  bad += 1;
  console.log('  FAIL ' + name + (got === undefined ? '' : '  → ' + JSON.stringify(got)));
}

/* 假时钟：只跑「到点的」定时器，测试不必真等 800ms */
function makeClock() {
  let now = 0;
  let seq = 0;
  const jobs = new Map();
  return {
    setTimeout(fn, ms) { seq += 1; jobs.set(seq, { at: now + (ms || 0), fn }); return seq; },
    clearTimeout(id) { jobs.delete(id); },
    run(ms) {
      const end = now + ms;
      for (;;) {
        let pick = 0;
        let at = Infinity;
        jobs.forEach((job, id) => { if (job.at <= end && job.at < at) { at = job.at; pick = id; } });
        if (!pick) break;
        const job = jobs.get(pick);
        jobs.delete(pick);
        now = job.at;
        job.fn();
      }
      now = end;
    },
    pending() { return jobs.size; },
  };
}

function makeEl(tag) {
  const set = new Set();
  const listeners = {};
  const el = {
    tagName: tag,
    listeners,
    classList: {
      add(c) { set.add(c); },
      remove(c) { set.delete(c); },
      contains(c) { return set.has(c); },
      toggle(c, on) { if (on) set.add(c); else set.delete(c); },
    },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    fire(type, ev) { (listeners[type] || []).forEach((fn) => fn(ev || {})); },
  };
  return el;
}

function makeWorld(opts) {
  const opt = opts || {};
  const clock = makeClock();
  const root = makeEl('html');
  const wall = makeEl('.wall');
  const sheet = makeEl('.sheet');
  const grid = makeEl('#apps');
  const doc = {
    readyState: 'complete',
    documentElement: root,
    addEventListener() {},
    querySelector(sel) {
      if (sel === '.wall') return opt.noWall ? null : wall;
      if (sel === '.sheet') return opt.noSheet ? null : sheet;
      return null;
    },
    getElementById(id) { return id === 'apps' && !opt.noGrid ? grid : null; },
  };
  const win = {
    matchMedia() { return { matches: !!opt.reduce }; },
    getComputedStyle() { return { getPropertyValue: (n) => (n === '--shot-ms' ? '340ms' : '') }; },
  };
  let crashed = null;
  try {
    new Function('window', 'document', 'setTimeout', 'clearTimeout', SRC)(
      win, doc, (fn, ms) => clock.setTimeout(fn, ms), (id) => clock.clearTimeout(id));
  } catch (e) {
    crashed = e;
  }
  return {
    clock, root, wall, sheet, grid, crashed,
    shot: () => root.classList.contains('shot-busy'),
    rise: () => root.classList.contains('rise-busy'),
    scroll: () => grid.classList.contains('scrolling'),
  };
}

/* ---------------- A / B. 首屏入场 ---------------- */
{
  const w = makeWorld();
  check('A. 启动就戴上 rise-busy', w.rise() === true);
  w.clock.run(440);
  check('A. 动画没跑完之前还在（440ms）', w.rise() === true);
  w.clock.run(200);
  check('A. 兜底到点自动摘（640ms 后）', w.rise() === false);
}
{
  const w = makeWorld();
  w.sheet.fire('animationend', { animationName: 'pop' });
  check('B. 别的动画名不摘 rise-busy', w.rise() === true);
  w.sheet.fire('animationend', { animationName: 'rise' });
  check('B. animationend(rise) 立刻摘', w.rise() === false);
}

/* ---------------- C / D / E. 聚焦沉浸 ---------------- */
{
  const w = makeWorld();
  w.clock.run(600);                        // 先让入场那段过去
  w.wall.fire('transitionrun', { propertyName: 'filter' });
  check('C. transitionrun(filter) 戴上 shot-busy', w.shot() === true);
  w.wall.fire('transitionend', { propertyName: 'filter' });
  check('C. transitionend(filter) 立刻摘', w.shot() === false);
}
{
  const w = makeWorld();
  w.clock.run(600);
  w.wall.fire('transitionrun', { propertyName: 'opacity' });
  check('D. opacity 过渡不碰图标玻璃', w.shot() === false);
  w.wall.fire('transitionrun', { propertyName: 'transform' });
  check('D. transform 过渡算数', w.shot() === true);
}
{
  const w = makeWorld();
  w.clock.run(600);
  w.wall.fire('transitionrun', { propertyName: 'filter' });
  w.clock.run(700);                        // 只有 run、没有 end（过渡被中断）
  check('E. 没有 transitionend 也还在（700ms < 820ms 兜底）', w.shot() === true);
  w.clock.run(200);
  check('E. 兜底到点自己摘（避免永久变平）', w.shot() === false);
}

/* ---------------- F. 滚动 ---------------- */
{
  const w = makeWorld();
  w.clock.run(600);
  w.grid.fire('scroll');
  check('F. scroll 戴上 .scrolling', w.scroll() === true);
  w.clock.run(120);
  w.grid.fire('scroll');                   // 中途又滚了一下：重新计时
  w.clock.run(120);
  check('F. 连着滚时不摘', w.scroll() === true);
  w.clock.run(80);
  check('F. 停手 150ms 后摘', w.scroll() === false);
}

/* ---------------- G / H. 边界 ---------------- */
{
  const w = makeWorld({ reduce: true });
  check('G. reduced-motion 不戴 rise-busy', w.rise() === false);
}
{
  const w = makeWorld({ noWall: true, noSheet: true, noGrid: true });
  check('H. 元素缺失不抛错', w.crashed === null, w.crashed && String(w.crashed));
  check('H. 缺元素时也不留残留类', w.rise() === false && w.shot() === false);
}

console.log('\n' + (bad ? bad + ' failed' : '0 failed') + '\n');
process.exit(bad ? 1 : 0);
