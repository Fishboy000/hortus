// 附件多选的选中集语义：真跑 web/js/components/attmulti.js，用最小 DOM stub 摆出
// 「左栏附件视图」与「树内附件组」两处行，验证 pruneHidden 把看不见的选中清掉、
// 看得见的不动。用户实测过的那个 bug（选 4 个显示 5 个、右键说 1 项不存在）就是
// 「翻视图后旧 id 留在选中集里」造成的，这里按同一顺序复现。
//
// 用法：node tools/_att_sel.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', 'web', 'js', 'components', 'attmulti.js'), 'utf8');

function klass() {
  const set = new Set();
  return {
    add: (...n) => n.forEach((x) => set.add(x)),
    remove: (...n) => n.forEach((x) => set.delete(x)),
    contains: (n) => set.has(n),
    toggle: (n, on) => { if (on) set.add(n); else set.delete(n); },
  };
}

/* 一行：kind='list' 造 .att-row（data-id），kind='inline' 造 .att-inline-row（data-attid）。
   offsetParent 用来模拟「这一侧视图是否显示」——真实代码靠它过滤不可见的行。 */
let rows = [];
function makeRow(id, kind) {
  const r = { dataset: kind === 'inline' ? { attid: id } : { id }, offsetParent: {} };
  r.classList = klass();
  return r;
}
function view(listIds, inlineIds) {
  rows = [];
  listIds.forEach((id) => rows.push(makeRow(id, 'list')));
  inlineIds.forEach((id) => rows.push(makeRow(id, 'inline')));
}
function hideAll() { rows.forEach((r) => { r.offsetParent = null; }); }

const doc = { querySelectorAll: () => rows.filter((r) => r.offsetParent !== null) };
const win = { Garden: {} };
new Function('window', 'document', SRC)(win, doc);
const M = win.Garden.attmulti;

let passed = 0;
let failed = 0;
function eq(got, want, label) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { passed += 1; console.log('  ok   ' + label); }
  else {
    failed += 1;
    console.log(`  FAIL ${label}\n        得到 ${JSON.stringify(got)}\n        期望 ${JSON.stringify(want)}`);
  }
}
const at = (id) => ({ ctrlKey: true, shiftKey: false });

console.log('同一屏里 Ctrl 增删 + 主选中');
view(['a', 'b', 'c', 'd'], []);
M.clear();
M.only('a');
eq([M.size(), M.leadId()], [1, 'a'], 'only 只选一条且它是主选中');
M.pick('b', at('b'));
M.pick('c', at('c'));
eq([M.size(), M.leadId()], [3, 'a'], 'Ctrl 加选不动主选中');
M.pick('c', at('c'));
eq([M.size(), M.has('c')], [2, false], '再 Ctrl 点一次就取消');
M.pick('d', { shiftKey: true });
// c 被退掉时锚点落回主选中 a，所以 a..d 一整段都进范围（替换语义，不是追加）
eq(M.list().sort(), ['a', 'b', 'c', 'd'], 'Shift 从锚点按可见行顺序取范围');

console.log('\n翻视图：上一屏的选中没有可见行，必须清掉');
// 用户那次的样子：附件总览选 4 条 → 翻回树 → 树内附件组是另一批 id。
// 选中集里 4 个 list id 一个可见行都没有；树的行是别的附件。
view(['a', 'b', 'c', 'd'], []);
M.clear();
['a', 'b', 'c', 'd'].forEach((id) => M.pick(id, at(id)));
eq(M.size(), 4, '总览里 Ctrl 选 4 条');
view([], ['x', 'y', 'z']);            // 左栏已经翻到树，附件视图不渲染
M.pruneHidden();
eq([M.size(), M.leadId()], [0, null], '换到树视图后 4 条幽灵选中被清空');

console.log('\n树里接着选：计数只数看得见的');
M.pick('x', at('x'));
M.pick('y', at('y'));
eq([M.size(), M.list().sort()], [2, ['x', 'y']], '树内 Ctrl 选 2 条就是 2 条（不再是 5、6）');
M.pick('z', { shiftKey: true });
eq(M.list().sort(), ['y', 'z'], '树内 Shift 范围也在可见行上');
M.pick('x', at('x'));
eq(M.size(), 3, '再 Ctrl 点一条回到 3 条');

console.log('\n一条可见行都没有时不做判断（面板关着 / 整组折叠）');
hideAll();
M.pruneHidden();
eq(M.size(), 3, '全隐藏时保留选中，不误清');

console.log('\npruneMissing 仍按「这批数据 ∪ 可见行」收，pruneHidden 再收一道');
view(['x', 'y'], ['z']);
M.pruneMissing(new Set(['x', 'y']));
eq(M.list().sort(), ['x', 'y', 'z'], 'z 只有树里有行，不能因为不在 items 里就被删');
view(['x'], []);
M.pruneHidden();
eq(M.list(), ['x'], '换成只剩 x 可见的那一屏，y / z 清掉');

console.log('\n在新一屏里点一条：旧屏的选中先清掉，不会 x+y');
view(['y'], []);
M.only('x');
M.pick('y', at('y'));
eq(M.list(), ['y'], '点 y 之后选中集只有 y（不是 x+y）');

console.log(`\n${failed ? 'FAILED' : 'OK'}  passed=${passed} failed=${failed}`);
process.exit(failed ? 1 : 0);
