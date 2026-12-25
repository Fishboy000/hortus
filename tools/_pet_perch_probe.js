/* 桌宠「工作让位」逻辑探针（Node vm，假时钟 + 假 DOM，不开浏览器）。
   只测判定与闸门，不判断动画好不好看 —— 观感交用户肉眼。
   跑法：node tools/_pet_perch_probe.js                                   */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = path.resolve(__dirname, '../web/js/components/pet-perch.js');
let pass = 0, fail = 0;
function ok(name, cond, got) {
  if (cond) { pass++; console.log('  ok  ' + name); }
  else { fail++; console.log('  FAIL ' + name + ' → ' + JSON.stringify(got)); }
}

let now = 1000000;
let perchOn = true, sideOn = true;
let said = [], wanders = [], paces = [], logs = [];
const listeners = {};

function makeCtx() {
  said = []; wanders = []; paces = []; logs = [];
  const app = { getBoundingClientRect: () => ({ left: 0, top: 0, right: 1080, bottom: 760 }) };
  const sidebar = {
    get offsetWidth() { return sideOn ? 260 : 0; },
    getBoundingClientRect: () => ({ left: 0, top: 48, right: 260, bottom: 760 }),
  };
  const sandbox = {
    window: { addEventListener: (ev, fn) => { (listeners['w:' + ev] || (listeners['w:' + ev] = [])).push(fn); } },
    console,
    Math,
    Date: class { static now() { return now; } },
    document: {
      addEventListener: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
      querySelector: (sel) => (sel === '.app' ? app : null),
      getElementById: (id) => (id === 'sidebar' ? sidebar : null),
    },
  };
  const G = sandbox.window.Garden = sandbox.window.Garden || {};
  G.pet = {
    S: { curState: 'idle', phase: 'none', eventLock: null },
    PET_W: 52, PET_H: 66,
    scaleOf: () => 1,
    appSize: () => ({ w: 1080, h: 760 }),
    topbarH: () => 48,
    clampX: (x) => Math.max(0, Math.min(x, 1028)),
    clampY: (y) => Math.max(54, Math.min(y, 688)),
    pos: () => ({ left: 1000, top: 58 }),
    say: (text, ms) => said.push({ text, ms }),
    log: (msg) => logs.push(msg),
    prefs: { get: () => ({ perch: perchOn }) },
    summon: { toWander: (d, pace) => { wanders.push(d); paces.push(pace); G.pet.S.curState = 'wander'; return true; } },
  };
  vm.runInNewContext(fs.readFileSync(SRC, 'utf8'), sandbox, { filename: SRC });
  G.pet.perch.bind();
  return G.pet;
}

function fire(ev, inWork) {
  const target = { closest: () => !!inWork };
  (listeners[ev] || []).forEach((fn) => fn({ target, buttons: 1 }));
}

console.log('== 桌宠工作让位 ==');
const pet = makeCtx();
const P = pet.perch;
ok('A1 模块挂载 + 常量', !!P && P.WORK_MS === 3500, P && P.WORK_MS);
ok('A2 初始空闲', P.active() === false, P.active());

const d = P.dest();
ok('B1 落点贴侧栏右缘（196=260-52-12）', d.left === 196, d);
ok('B2 落点靠底并留 76px（618）', d.top === 618, d);
sideOn = false;
ok('B3 侧栏折叠退到左缘 12', P.dest().left === 12, P.dest());
sideOn = true;

fire('keydown', false);
ok('C1 非工作区按键不算工作', P.active() === false && wanders.length === 0, { a: P.active(), w: wanders.length });

fire('keydown', true);
ok('C2 正文按键进入工作态', P.active() === true, P.active());
ok('C3 空闲时发起一次让位', wanders.length === 1, wanders.length);
ok('C4 让位落点就是左栏安全位', wanders[0] && wanders[0].left === 196 && wanders[0].top === 618, wanders[0]);
ok('C5 让位途中说一句（3.2s）', said.length === 1 && said[0].ms === 3200, said);
ok('C6 台词在词表里', ['我先靠边啦', '你写你的，我在这儿', '躲旁边，免得碍你事',
  '乖乖去一边等你', '你忙，我不吵你', '我挪一挪就好'].indexOf(said[0] && said[0].text) >= 0, said[0]);
ok('C7 让位走自然配比低速档（265px/s·2.95×，远距 jiza 270/2.60）',
  paces[0] && paces[0].speed === 265 && paces[0].rate === 2.95
  && paces[0].jiza && paces[0].jiza.speed === 270 && paces[0].jiza.rate === 2.60, paces[0]);

for (let i = 0; i < 8; i++) fire('input', true);
ok('D1 连续打字不重复让位', wanders.length === 1, wanders.length);
ok('D2 连续打字不重复说话', said.length === 1, said.length);

pet.S.curState = 'chase';
fire('pointerdown', true);
ok('E1 追鼠标链占用时不抢画面', wanders.length === 1, wanders.length);
pet.S.curState = 'idle';
fire('pointerdown', true);
ok('E2 那条链收尾后补让位', wanders.length === 2, wanders.length);

now += 3600;
ok('F1 停手 3.6s 恢复自由', P.active() === false, P.active());
pet.S.curState = 'idle';
fire('keydown', false);
ok('F2 空闲期输入不触发让位', wanders.length === 2, wanders.length);

perchOn = false;
fire('keydown', true);
ok('G1 设置关掉后不让位', wanders.length === 2, wanders.length);
perchOn = true;

now += 100;
const pLine = makeCtx();      // 同一个模块实例：lastLine 要跨 12 次生效
const lines = [];
for (let i = 0; i < 12; i++) {
  pLine.S.curState = 'idle';
  now += 100;
  pLine.perch.note();
  lines.push(said[said.length - 1] && said[said.length - 1].text);
}
let adjacent = 0;
for (let i = 1; i < lines.length; i++) if (lines[i] === lines[i - 1]) adjacent++;
ok('H1 连抽 12 次不出现相邻重复台词', adjacent === 0, { adjacent, lines });

/* 追鼠标抑制是 pet-react 里的一处条件，用源码断言钉住，防手滑改回去 */
const reactSrc = fs.readFileSync(path.resolve(__dirname, '../web/js/components/pet-react.js'), 'utf8');
ok('I1 工作期间不发起追鼠标', /branch === 'move' && !working && G\.pet\.chase/.test(reactSrc), 'missing');

/* 低速档要一路传到 planRun：唤出链路不传 pace，仍走默认 380px/s */
const summonSrc = fs.readFileSync(path.resolve(__dirname, '../web/js/components/pet-summon.js'), 'utf8');
const motionSrc = fs.readFileSync(path.resolve(__dirname, '../web/js/components/pet-motion.js'), 'utf8');
ok('I2 游荡链把 pace 透传到 run 计划', /planRun\(dist, st, endF, p\.speed, p\.maxRate\)/.test(summonSrc), 'missing');
ok('I3 唤出链路不传 pace（保持原速）', /function toSummon\(\)[\s\S]*?const c = summonCtx\(\);/.test(summonSrc), 'missing');
ok('I4 planRun 支持速度/倍速上限覆盖', /function planRun\(dist, stride, endF, speed, maxRate\)/.test(motionSrc), 'missing');

console.log('\n结果：' + pass + '/' + (pass + fail) + '，FAIL ' + fail);
process.exit(fail ? 1 : 0);
