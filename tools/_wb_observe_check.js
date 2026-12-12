#!/usr/bin/env node
/* 白板只读观察层的纯逻辑自检（不需要浏览器 / CDP / 真 CSS）。
   用 vm 起一个只有 window.Garden 的沙箱，按 index.html 的顺序加载三个模块，
   断言口径与后端 board_tools 对齐：方向折算、读入丢弃计数、引用解析、rev 差量。
   由 tests/test_wb_observe.py 调用；单独跑：node tools/_wb_observe_check.js */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.join(__dirname, '..');
const FILES = ['web/js/views/wb-model.js', 'web/js/views/wb-ref-locate.js',
  'web/js/views/wb-observe.js'];

const tree = [
  { id: 1, name: '甲', children: [
    { id: 2, name: '乙', children: [] },
    { id: 3, name: '丙', children: [] },
  ] },
  { id: 4, name: '丁', children: [] },
];
const flat = new Map();
(function walk(list) {
  for (const n of list) {
    flat.set(n.id, n);
    if (n.children) walk(n.children);
  }
}(tree));

const G = {
  store: {
    get: () => ({ tree }),
    nodeOf: (id) => (flat.get(Number(id)) || null),
  },
};
const sandbox = { window: { Garden: G }, console };
vm.createContext(sandbox);
for (const rel of FILES) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), sandbox, { filename: rel });
}

const B = sandbox.window.Garden.whiteboard;
let failed = 0;
function ok(cond, msg) {
  if (cond) { console.log('  ok  ' + msg); return; }
  failed += 1;
  console.error('  FAIL ' + msg);
}

/* 一块有：单向、双向、无向、断头线、活引用、死引用、分组、孤立卡 的板 */
const canvas = {
  nodes: [
    { id: 'n1', type: 'text', text: '根节点', x: 0, y: 0, width: 200, height: 80 },
    { id: 'n2', type: 'text', text: '子节点\n第二行', x: 300, y: 0, width: 200, height: 80 },
    { id: 'n3', type: 'file', file: '甲/乙.md', x: 600, y: 0, width: 200, height: 80 },
    { id: 'n4', type: 'file', file: '甲/没有.md', x: 900, y: 0, width: 200, height: 80 },
    { id: 'n6', type: 'text', text: '孤立卡', x: 400, y: 100, width: 120, height: 60 },
    { id: 'g1', type: 'group', label: '第一组', x: 0, y: -50, width: 800, height: 200 },
    { id: 'bad', type: 'text', x: 'oops', y: 0, width: 100, height: 50 },
  ],
  edges: [
    { id: 'e1', fromNode: 'n1', toNode: 'n2' },
    { id: 'e2', fromNode: 'n2', toNode: 'n1', fromEnd: 'arrow', toEnd: 'arrow' },
    { id: 'e3', fromNode: 'n1', toNode: 'n3', toEnd: 'none', fromEnd: 'none' },
    { id: 'e4', fromNode: 'n1', toNode: 'missing', label: '断头' },
    { id: 'e5', fromNode: 'n1', toNode: 'n4', label: '引用丢失' },
  ],
};

const state = B.geo.parseCanvas(JSON.stringify(canvas));
console.log('parseCanvas');
ok(state.dropped.nodes === 1, '坏节点计入 dropped.nodes');
ok(state.dropped.edges === 1, '端点不存在的连线计入 dropped.edges');
ok(state.nodes.length === 6 && state.edges.length === 4, '坏卡与断头线不进内存');

const meta = { attId: 'att_x', name: '测试板', nodeId: 1 };
const snap = B.observe.snapshot(state, meta);
console.log('snapshot 口径');
ok(snap.counts.cards === 6 && snap.counts.edges === 4, '卡与线的数量');
ok(snap.counts.directed === 2 && snap.counts.bidirectional === 1
  && snap.counts.undirected === 1, '方向按 forward/both/none 折算');
ok(snap.counts.dropped === 1, '读入丢弃数原样带出');
ok(snap.counts.broken === 1, '断掉的引用计入 broken');
const n3 = snap.cards.find((c) => c.id === 'n3');
const n4 = snap.cards.find((c) => c.id === 'n4');
ok(n3.resolved === 'ok' && n3.nodeId === 2, '活引用按路径认到节点 id');
ok(n4.resolved === 'missing', '路径认不出的引用标 missing');
ok(snap.cards.find((c) => c.id === 'n1').deg === 4, '出入度按边数累计');
ok(snap.groups[0].ids.sort().join(',') === 'n1,n2,n3,n6', '分组按矩形包含派生成员');
ok(snap.cards.find((c) => c.id === 'n2').label === '子节点', '摘要只取首行');

console.log('brief');
const line = B.observe.brief(state, meta);
ok(line.includes('6 张卡') && line.includes('双向 1'), '一行摘要包含卡数与方向');
ok(line.includes('引用断了 1 张'), '摘要点出断引用');
ok(!line.includes('第二行'), '摘要不塞正文');

console.log('rev / payload 差量');
const p1 = B.observe.payload(state, meta);
ok(!!p1.rev && !p1.unchanged, '第一次给全量');
const p2 = B.observe.payload(state, meta, { since: p1.rev });
ok(p2.unchanged === true, 'rev 没变只回一行 unchanged');
state.nodes.find((n) => n.id === 'n2').x += 120;
const p3 = B.observe.payload(state, meta, { since: p1.rev });
ok(p3.unchanged !== true, '移动卡片后 rev 变了');
ok(p3.diff.changed.includes('n2'), '差量点出被移动的卡');
ok(B.observe.revOf(state) !== p1.rev, 'rev 随几何变化');

console.log('树未加载');
const realGet = G.store.get;
G.store.get = () => ({ tree: [] });
const cold = B.observe.snapshot(state, meta);
ok(cold.cards.find((c) => c.id === 'n3').resolved === 'unresolved',
  '节点树还没加载时不把活引用误报成 missing');
G.store.get = realGet;

console.log('文本裁剪');
const long = B.geo.parseCanvas(JSON.stringify({ nodes: [
  { id: 't1', type: 'text', text: '字'.repeat(500), x: 0, y: 0, width: 200, height: 80 }],
  edges: [] }));
const longSnap = B.observe.snapshot(long, meta);
ok(longSnap.cards[0].text.length === 300 && longSnap.cards[0].text.endsWith('…'),
  '正文最多 300 字并带省略号');

if (failed) {
  console.error('\n[FAIL] ' + failed + ' 条断言未通过');
  process.exit(1);
}
console.log('\n[PASS] 白板观察层断言全部通过');
