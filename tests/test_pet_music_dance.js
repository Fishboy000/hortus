/* 听歌反应回归（12-22）：真播放判定 / 必播一个 / 播放期加权。
   跑法：node --test tests/test_pet_music_dance.js */
'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.join(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');
const ACTS = ['轻快摇摆舞', '小提琴演奏', '吹笛子', '悠闲哼歌'];
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function bootAll() {
  const window = { Garden: {} };
  const context = { window, console, setTimeout, clearTimeout, setInterval, clearInterval };
  vm.createContext(context);
  const G = window.Garden;
  G.pet = { log() {}, event: { playOnce() { return true; } } };
  vm.runInContext(read('web/js/components/pet-context.js'), context);
  let sub = null;
  G.musicPlayer = { subscribe(fn) { sub = fn; } };
  vm.runInContext(read('web/ext/music/pet-music-dance.js'), context);
  const played = [];
  const busy = { on: false };
  G.pet.event.playOnce = function (key, tag) {
    if (busy.on) return false;
    played.push([key, tag]);
    return true;
  };
  return { G, D: G.petMusicDance, played, busy, sub: (s) => sub(s), state: () => G.petMusicDance.state() };
}

async function testRealPlay(env) {
  const { D, played, sub, state } = env;
  assert.deepStrictEqual(Array.from(D.ACTS).sort(), ACTS.slice().sort(), '四段听歌动作不对');
  /* A 播放中但 time 没走（缓冲/刚 play）不算真播放 */
  sub({ playing: true, track: { id: 't1' }, time: 0 });
  sub({ playing: true, track: { id: 't1' }, time: 0 });
  assert.strictEqual(D.boostOf('小提琴演奏'), 1, '未真正开始不应加权');
  assert.strictEqual(played.length, 0, '未真正开始不应必播');
  /* B time 推进 → 必播一个；播放期加权 */
  sub({ playing: true, track: { id: 't1' }, time: 0.25 });
  assert.strictEqual(state().realPlaying, true);
  assert.strictEqual(played.length, 1, '真正开始播放应必播一个动作');
  assert.strictEqual(played[0][1], 'dance');
  assert.ok(ACTS.indexOf(played[0][0]) >= 0, '必播动作应在四段之内');
  assert.strictEqual(D.boostOf('小提琴演奏'), D.BOOST);
  assert.strictEqual(D.boostOf('三球抛接'), 1, '无关动作不加权');
  /* C 后续 timeupdate 不重复必播 */
  sub({ playing: true, track: { id: 't1' }, time: 0.5 });
  sub({ playing: true, track: { id: 't1' }, time: 0.75 });
  assert.strictEqual(played.length, 1, '同一轮播放不应再次必播');
  /* D 切歌瞬时 paused 不重触发（1.2s 防抖内恢复） */
  sub({ playing: false, track: { id: 't1' }, time: 0.75 });
  assert.strictEqual(D.boostOf('小提琴演奏'), 1, '暂停后加权应停');
  sub({ playing: true, track: { id: 't2' }, time: 0 });
  sub({ playing: true, track: { id: 't2' }, time: 0.3 });
  assert.strictEqual(played.length, 1, '切歌不应再触发必播');
  assert.strictEqual(D.boostOf('小提琴演奏'), D.BOOST, '切歌后仍算在播');
  /* E 暂停超过防抖再恢复 → 再算一次开始 */
  sub({ playing: false, track: { id: 't2' }, time: 0.3 });
  await wait(1350);
  assert.strictEqual(state().sessionOn, false, '停够久应结束会话');
  sub({ playing: true, track: { id: 't2' }, time: 1.0 });
  assert.strictEqual(played.length, 1, '恢复瞬间还没推进，先不播');
  sub({ playing: true, track: { id: 't2' }, time: 1.3 });
  assert.strictEqual(played.length, 2, '重新开始播放应再必播一个');
  assert.notStrictEqual(played[1][0], played[0][0], '两次必播不连同一段');
}

async function testBusyRetry(env) {
  const { played, busy, sub } = env;
  /* F 桌宠正忙：等空档重试，成功后再打一条 */
  sub({ playing: false, track: { id: 't2' }, time: 1.3 });
  await wait(1350);
  busy.on = true;
  sub({ playing: true, track: { id: 't2' }, time: 2.0 });
  sub({ playing: true, track: { id: 't2' }, time: 2.3 });
  assert.strictEqual(played.length, 2, '忙时不应立刻播');
  await wait(900);
  busy.on = false;
  await wait(900);
  assert.strictEqual(played.length, 3, '空了之后应补播必播动作');
}

function testBoost(G) {
  /* G pet-context 抽到加权：2000 次里四段应明显多于无关段 */
  const pool = ['轻快摇摆舞', '小提琴演奏', '吹笛子', '悠闲哼歌', '三球抛接'];
  let hit = 0;
  for (let i = 0; i < 2000; i++) {
    if (ACTS.indexOf(G.pet.context.pickAct(pool, null)) >= 0) hit++;
  }
  assert.ok(hit > 1700, '播放期四段应占绝大多数，实测 ' + hit + '/2000');
}

async function main() {
  const env = bootAll();
  await testRealPlay(env);
  await testBusyRetry(env);
  testBoost(env.G);
  console.log('pet-music-dance passed');
}

main().catch((err) => { console.error(err); process.exit(1); });