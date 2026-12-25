/* 白板 AI 排版求解（wb-layout.js）纯几何单测：估尺寸、自动布局、避让与吸附。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/wb-layout.js'), 'utf8');
const ctx = { window: { Garden: { whiteboard: { geo: { fileKind: () => 'image' } } } } };
vm.runInNewContext(SRC, ctx);
const L = ctx.window.Garden.whiteboard.layout;
const center = (it) => ({ x: it.x + it.w / 2, y: it.y + it.h / 2 });
const overlap = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;

test('估尺寸：短文本窄、长文本宽、高度有上下限', () => {
  assert.equal(L.textSize('短').w, 180);
  assert.equal(L.textSize('很长'.repeat(40)).w, 300);
  assert.ok(L.textSize('短').h >= 64);
  assert.ok(L.textSize('字'.repeat(2000)).h <= 360);
  const note = L.estimateSize({ type: 'note' });
  assert.equal(note.w, 240); assert.equal(note.h, 120);
  const img = L.estimateSize({ type: 'attachment', ref: 'a.png' });
  assert.equal(img.w, 240); assert.equal(img.h, 160);
});

test('默认向右：子节点排在父卡右侧且自上而下、互不重叠', () => {
  const cards = [{ key: 'a', type: 'text', text: '根' }, { key: 'b', type: 'text', text: '子1' },
    { key: 'c', type: 'text', text: '子2' }, { key: 'd', type: 'text', text: '子3' }];
  const edges = ['b', 'c', 'd'].map((k) => ({ from: 'a', to: k, dir: 'forward', label: '' }));
  const out = L.layoutNewCards(cards, edges, [], 'right');
  const [a, b, c, d] = out;
  assert.ok(b.x > a.x + a.w);
  assert.ok(c.y > b.y && d.y > c.y);
  for (let i = 0; i < out.length; i += 1) {
    for (let j = i + 1; j < out.length; j += 1) assert.ok(!overlap(out[i], out[j]));
  }
});

test('用户说向下：layout=down 时子节点排在父卡下方并横排', () => {
  const cards = [{ key: 'a', type: 'text', text: '根' }, { key: 'b', type: 'text', text: '子1' },
    { key: 'c', type: 'text', text: '子2' }];
  const edges = [{ from: 'a', to: 'b', dir: 'forward' }, { from: 'a', to: 'c', dir: 'forward' }];
  const [a, b, c] = L.layoutNewCards(cards, edges, [], 'down');
  assert.ok(b.y > a.y + a.h && c.y > a.y + a.h);
  assert.ok(c.x > b.x);
  assert.ok(!overlap(b, c));
});

test('center 参考点：落盒中心对齐给定坐标', () => {
  const out = L.layoutNewCards([{ key: 'a', type: 'text', text: '中心', center: { x: 500, y: 300 } }],
    [], [], 'right');
  const c = center(out[0]);
  assert.ok(Math.abs(c.x - 500) <= 1 && Math.abs(c.y - 300) <= 1);
});

test('避让：模型把新卡中心放在已有卡正中间时被推开', () => {
  const existing = [{ id: 'n1', type: 'text', x: 0, y: 0, w: 240, h: 100 }];
  const out = L.layoutNewCards([{ key: 'a', type: 'text', text: '新', center: { x: 120, y: 50 } }],
    [], existing, 'right');
  assert.ok(!overlap(out[0], existing[0]));
});

test('锚定已有卡：边从已有卡指向新卡时挂在它右边', () => {
  const existing = [{ id: 'n1', type: 'text', x: 100, y: 200, w: 200, h: 80 }];
  const out = L.layoutNewCards([{ key: 'a', type: 'text', text: '后续' }],
    [{ from: 'n1', to: 'a', dir: 'forward' }], existing, 'right');
  assert.ok(out[0].x > 300);
  assert.ok(!overlap(out[0], existing[0]));
});

test('对齐吸附：左边缘相差 5px 的两张卡吸到同一条线', () => {
  const out = L.layoutNewCards([
    { key: 'a', type: 'text', text: 'A', center: { x: 200, y: 0 } },
    { key: 'b', type: 'text', text: 'B', center: { x: 205, y: 400 } },
  ], [], [], 'right');
  assert.equal(out[0].x, out[1].x);
});

test('拖动吸附与朝向：snapBox 在 12px 内对齐，sideToward 按相对方位选边', () => {
  const others = [{ x: 0, y: 0, w: 200, h: 100 }];
  assert.equal(L.snapBox({ x: 5, y: 300, w: 200, h: 100 }, others).x, 0);
  assert.equal(L.snapBox({ x: 40, y: 300, w: 200, h: 100 }, others).x, 40);
  const a = { x: 0, y: 0, w: 100, h: 60 }, b = { x: 400, y: 10, w: 100, h: 60 };
  assert.equal(L.sideToward(a, b), 'right');
  assert.equal(L.sideToward(b, a), 'left');
  assert.equal(L.sideToward(a, { x: 10, y: 400, w: 100, h: 60 }), 'bottom');
});