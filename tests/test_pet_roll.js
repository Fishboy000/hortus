/* 桌宠待机掷骰的概率回归（12-21）：rotate_sec 调大时，追鼠标的 move 桶要跟着变稀，
   不能像旧版那样固定 20%——否则 160s 档下追鼠标比 78 段随机动作加起来还勤。
   跑法：node --test tests/test_pet_roll.js */
'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

function boot() {
  const window = { Garden: {} };
  const document = { readyState: 'loading', addEventListener() {} };
  const context = { window, document, console, setTimeout, clearTimeout };
  vm.createContext(context);
  const root = path.join(__dirname, '..', 'web', 'js', 'components');
  window.Garden.pet = { assets: { BASE: 'assets/pet/' }, summon: {}, knock: {} };
  for (const file of ['pet-timing.js', 'pet-react.js']) {
    vm.runInContext(fs.readFileSync(path.join(root, file), 'utf8'), context);
  }
  return window.Garden;
}

const G = boot();
const pick = G.pet.react.pickBranch;

/* 40s 档（旧默认）分布不变：turn 10% / acts ~25.1% / move 20% / idle 其余 */
let b = pick(40, 0.35);
assert.strictEqual(b.branch, 'turn');
assert.ok(Math.abs(b.pTurn - 0.10) < 1e-6);
assert.ok(Math.abs(b.pMove - 0.20) < 1e-6);
assert.strictEqual(pick(40, 0.50).branch, 'acts');
assert.strictEqual(pick(40, 0.70).branch, 'move');
assert.strictEqual(pick(40, 0.90).branch, 'idle');

/* 10s 档回到原版 30/10/40/20（上限截住，不因新系数变勤） */
b = pick(10, 0.0);
assert.ok(Math.abs(b.pActs - 0.40) < 1e-6);
assert.ok(Math.abs(b.pTurn - 0.10) < 1e-6);
assert.ok(Math.abs(b.pMove - 0.20) < 1e-6);
assert.strictEqual(pick(10, 0.50).branch, 'acts');
assert.strictEqual(pick(10, 0.85).branch, 'move');
assert.strictEqual(pick(10, 0.95).branch, 'move');
assert.strictEqual(pick(10, 0.15).branch, 'idle');

/* 160s 档（用户当前设置）：move 桶从固定 20% 缩到 ~5%，acts 必须多于 move */
b = pick(160, 0.5);
assert.ok(b.pMove < 0.06, '160s 档 move 应缩到 ~5%，实际 ' + b.pMove);
assert.ok(b.pActs > b.pMove, '动作桶应多于移动桶');
assert.strictEqual(pick(160, 0.31).branch, 'turn');
assert.strictEqual(pick(160, 0.35).branch, 'acts');
assert.strictEqual(pick(160, 0.40).branch, 'move');
assert.strictEqual(pick(160, 0.60).branch, 'idle');

/* 大样本：160s 档 move 比例落在 4%~6%，且追鼠标（move 的一半）不再压过动作桶 */
let move = 0, acts = 0, idle = 0;
const N = 20000;
for (let i = 0; i < N; i++) {
  const r = pick(160).branch;
  if (r === 'move') move++;
  else if (r === 'acts') acts++;
  else if (r === 'idle') idle++;
}
assert.ok(move / N > 0.04 && move / N < 0.06, 'move 实测 ' + (move / N));
assert.ok(acts / N > 0.055 && acts / N < 0.075, 'acts 实测 ' + (acts / N));
assert.ok(acts > move, '动作桶应多于移动桶');
assert.ok(idle / N > 0.80, 'idle 实测 ' + (idle / N));

console.log('pet-roll passed');