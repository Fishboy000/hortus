/* 探针：睡觉链与「切回来东张西望」的竞态（用户 18:24 报「睡完觉马上就东张西望」）。
   不开浏览器，只把两个模块装进假时钟里，复现四条时序：
     A 已经睡着时切回来        → 不该再演张望
     B 沉默计时已够入睡时切回来 → 让给睡眠链，也不演张望
     C 只离开 1 分钟切回来      → 正常演张望，且把沉默计时重新起算
     D 张望在重试排队时睡着     → 待办要被清掉（否则惊醒回待机那一瞬命中）
   用法：node tools/_nap_gaze_probe.js */
'use strict';
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const DIR = process.env.PROBE_DIR || path.join(__dirname, '..', 'web', 'js', 'components');

let now = 0;
let tid = 1;
let lastTimer = 0;
const cleared = new Set();
const calls = [];
let busy = false;

const video = {
  dataset: { key: '' }, paused: true, ended: true, currentTime: 0, readyState: 2,
  play() { return { catch() {} }; },
};

const S = { curState: 'idle', phase: 'none', eventLock: false };
let auto = true;
const prefFns = [];

const G = {
  pet: {
    S,
    assets: { BASE: 'assets/pet/' },
    log() {},
    setPhase(p) { S.phase = p; },
    clearTimers() {},
    video() { return video; },
    stroke: { state() { return { active: false }; }, inside() { return false; } },
    menu: { isOpen() { return false; } },
    prefs: { onChange(fn) { prefFns.push(fn); } },
    react: { toIdle() { S.curState = 'idle'; }, randomOn() { return auto; } },
    motion: {
      DUR: 10.041, FPS: 24,
      clickEnd() { return 240; },
      playRange(key, from, to, rate, onEnd) {
        calls.push({ key, from, to, hasEnd: !!onEnd });
      },
    },
    timing: {},   // 由 pet-timing.js 填
  },
};

const sandbox = {
  window: null,
  document: {
    hidden: false,
    addEventListener() {},
  },
  performance: { now: () => now },
  setTimeout(fn, ms) { lastTimer = tid++; cleared.delete(lastTimer); return lastTimer; },
  clearTimeout(id) { if (id) cleared.add(id); },
  setInterval() { return 0; },
  addEventListener() {},
  console,
};
sandbox.window = sandbox;
sandbox.Garden = G;
vm.createContext(sandbox);

for (const f of ['pet-timing.js', 'pet-event.js', 'pet-nap.js']) {
  vm.runInContext(fs.readFileSync(path.join(DIR, f), 'utf8'), sandbox, { filename: f });
}
G.pet.event = sandbox.Garden.pet.event;
const NAP = G.pet.timing.NAP;
const ev = G.pet.event;
const nap = G.pet.nap;

let fail = 0;
function ok(cond, label, extra) {
  console.log((cond ? '  ✅ ' : '  ❌ ') + label + (extra === undefined ? '' : '   ' + extra));
  if (!cond) fail++;
}
function gazeCount() { return calls.filter(c => c.key === '东张西望').length; }
function reset() { calls.length = 0; S.curState = 'idle'; S.phase = 'none'; busy = false; nap._reset(); }
function setAuto(v) { auto = v; prefFns.forEach((fn) => fn()); }

/* ---- A 已经睡着时切回来 ---- */
reset();
now += 6 * 60 * 1000;              // 离开 6 分钟
nap._tick();                       // 巡检到点 → 打哈欠
const a1 = nap.state().stage === 'yawn' && S.curState === 'nap';
const a0 = gazeCount();
ev._gaze();                        // 焦点回来
ok(a1, 'A1 离开 6 分钟 → 进入 nap(yawn)');
ok(gazeCount() === a0, 'A2 她已在睡 → 不再演东张西望', 'gaze=' + gazeCount());

/* ---- B 沉默计时够入睡、但 nap 还没跑起来时切回来 ---- */
reset();
now += 6 * 60 * 1000;
const b0 = gazeCount();
ev._gaze();
ok(gazeCount() === b0, 'B  够入睡的沉默 + 回来 → 让给睡眠链，不演张望', 'gaze=' + gazeCount());

/* ---- C 只离开 1 分钟 ---- */
reset();
now += 60 * 1000;
const c0 = gazeCount();
ev._gaze();
const idleAfter = nap.state().idleMs;
ok(gazeCount() === c0 + 1, 'C1 离开 1 分钟 → 正常演张望');
ok(idleAfter < 100, 'C2 张望后沉默计时重新起算（不在你面前立刻打哈欠）', 'idleMs=' + idleAfter);

/* ---- D 张望在重试排队时睡着 ---- */
reset();
now += 60 * 1000;                  // 回来得早，本该演张望
busy = true;                       // 但她正在播一段动作 → 只能排队重试
video.dataset.key = 'stretch';
video.paused = false;
video.ended = false;
const d0 = gazeCount();
ev._gaze();
const retryId = lastTimer;
ok(gazeCount() === d0, 'D1 有动作在播 → 张望进重试队列');
busy = false;
video.paused = true;
video.ended = true;
now += 5 * 60 * 1000;              // 又坐了 5 分钟，巡检到点 → 睡
nap._tick();
ok(nap.state().asleep === true, 'D2 巡检到点 → 入睡');
ok(cleared.has(retryId), 'D3 入睡时把排队中的张望待办清掉', 'timer#' + retryId);

/* ---- E 清醒后（惊醒播完）不该有张望补上 ---- */
const e0 = gazeCount();
now += 300;
ev._gaze();
ok(gazeCount() === e0, 'E  惊醒回待机那一瞬的 focus 不再补张望');

/* ---- F 随机动作开关关闭：睡眠与回来张望都不再自己发生 ---- */
auto = false;
reset();
now += 6 * 60 * 1000;
nap._tick();
ok(nap.state().asleep === false && S.curState === 'idle', 'F1 关开关 → 5 分钟也不入睡');
const f0 = gazeCount();
ev._gaze();
ok(gazeCount() === f0, 'F2 关开关 → 切回来不演东张西望');

/* ---- G 睡着时关掉：当前睡眠立即收掉，不留惊醒/张望尾巴 ---- */
auto = true;
reset();
now += 6 * 60 * 1000;
nap._tick();
ok(nap.state().asleep === true, 'G1 开开关 → 正常入睡');
setAuto(false);
ok(nap.state().asleep === false && S.curState === 'idle', 'G2 睡着时关开关 → 立即取消睡眠');
const g0 = gazeCount();
now += 300;
ev._gaze();
ok(gazeCount() === g0, 'G3 取消睡眠后回来 → 不补张望');

console.log(fail === 0 ? '\n全部通过' : '\n失败 ' + fail + ' 项');
process.exit(fail === 0 ? 0 : 1);
