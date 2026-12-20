/* 后台暂停模块：失焦/隐藏挂 is-background、不碰桌宠视频与桌宠动画子树、重复同步不重复派发。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web/js/components/background-pause.js'), 'utf8');
const CSS = fs.readFileSync(path.join(ROOT, 'web/css/base.css'), 'utf8');

function makeEnv({ hidden = false, focused = true } = {}) {
  const classes = new Set();
  const winListeners = {};
  const docListeners = {};
  const events = [];
  const video = {
    id: 'petV', paused: false,
    pauseCalls: 0, playCalls: 0,
    pause() { this.paused = true; this.pauseCalls += 1; },
    play() { this.paused = false; this.playCalls += 1; return Promise.resolve(); }
  };
  const document = {
    hidden,
    hasFocus: () => focused,
    documentElement: { classList: { toggle: (n, on) => { if (on) classes.add(n); else classes.delete(n); } } },
    getElementById: (id) => (id === 'petV' ? video : null),
    addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
    dispatchEvent: (ev) => { events.push(ev); return true; }
  };
  const window = {
    addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); }
  };
  vm.runInNewContext(SRC, { window, document, CustomEvent: function (type, opts) {
    this.type = type; this.detail = opts && opts.detail;
  }, console });
  const fireWin = (t) => (winListeners[t] || []).forEach((fn) => fn({ type: t }));
  const fireDoc = (t, ev) => (docListeners[t] || []).forEach((fn) => fn(ev || { type: t }));
  return { G: window.Garden.backgroundPause, classes, events, video, document,
    fireWin, fireDoc, setHidden: (v) => { document.hidden = v; fireDoc('visibilitychange'); },
    setFocus: (v) => { focused = v; } };
}

test('初始前台不挂后台类', () => {
  const e = makeEnv();
  assert.equal(e.G.active(), false);
  assert.equal(e.classes.has('is-background'), false);
});

test('失焦挂类，聚焦撤类；不暂停桌宠视频', () => {
  const e = makeEnv();
  e.setFocus(false);
  e.fireWin('blur');
  assert.equal(e.G.active(), true);
  assert.equal(e.classes.has('is-background'), true);
  assert.equal(e.video.paused, false);
  assert.equal(e.video.pauseCalls, 0);
  e.setFocus(true);
  e.fireWin('focus');
  assert.equal(e.G.active(), false);
  assert.equal(e.classes.has('is-background'), false);
  assert.equal(e.video.paused, false);
  assert.equal(e.video.playCalls, 0);
});

test('隐藏与失焦两个信号取或：只恢复一个仍保持后台', () => {
  const e = makeEnv();
  e.setFocus(false);
  e.fireWin('blur');
  e.setHidden(true);
  e.setFocus(true);
  e.fireWin('focus');                    // 仍 hidden
  assert.equal(e.G.active(), true);
  assert.equal(e.classes.has('is-background'), true);
  e.setHidden(false);                    // 仍 focused=true，这次才恢复
  assert.equal(e.G.active(), false);
});

test('后台期间不监听 play 事件，不拦桌宠彩蛋视频', () => {
  const e = makeEnv();
  e.setFocus(false); e.fireWin('blur');
  e.video.paused = false;
  e.fireDoc('play', { target: e.video });
  assert.equal(e.video.paused, false);
  assert.equal(e.video.pauseCalls, 0);
});

test('重复同步不重复派发切换事件', () => {
  const e = makeEnv();
  const before = e.events.length;
  e.G.refresh();
  assert.equal(e.events.length, before);
  e.setFocus(false); e.fireWin('blur');
  const once = e.events.length;
  e.fireWin('blur');
  assert.equal(e.events.length, once);
  assert.equal(e.events[once - 1].detail.active, true);
});

test('base.css 暂停规则排除 #pet 子树，桌宠彩蛋动画不被暂停', () => {
  assert.match(CSS, /html\.is-background \*:not\(#pet\):not\(#pet \*\)/);
  assert.match(CSS, /html\.is-background \*:not\(#pet\):not\(#pet \*\)::before/);
  assert.match(CSS, /html\.is-background \*:not\(#pet\):not\(#pet \*\)::after/);
  assert.match(CSS, /animation-play-state:\s*paused\s*!important/);
});