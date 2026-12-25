/* 白板连线避障路由（wb-route.js）纯几何单测。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const ctx = { window: {} };
for (const file of ['web/js/views/wb-model.js', 'web/js/views/wb-route.js']) {
  vm.runInNewContext(fs.readFileSync(path.join(ROOT, file), 'utf8'), ctx);
}
const B = ctx.window.Garden.whiteboard;

function parsePath(d) {
  const tokens = d.match(/[MLQC]|-?\d+(?:\.\d+)?/g) || [];
  const pts = [];
  let i = 0, cur = { x: 0, y: 0 };
  while (i < tokens.length) {
    const cmd = tokens[i++];
    if (cmd === 'M' || cmd === 'L') {
      cur = { x: Number(tokens[i++]), y: Number(tokens[i++]) };
      pts.push(cur);
    } else if (cmd === 'Q') {
      const c = { x: Number(tokens[i++]), y: Number(tokens[i++]) };
      const end = { x: Number(tokens[i++]), y: Number(tokens[i++]) };
      for (let k = 1; k <= 8; k++) {
        const t = k / 8, u = 1 - t;
        pts.push({ x: u * u * cur.x + 2 * u * t * c.x + t * t * end.x,
          y: u * u * cur.y + 2 * u * t * c.y + t * t * end.y });
      }
      cur = end;
    } else if (cmd === 'C') {
      const c1 = { x: Number(tokens[i++]), y: Number(tokens[i++]) };
      const c2 = { x: Number(tokens[i++]), y: Number(tokens[i++]) };
      const end = { x: Number(tokens[i++]), y: Number(tokens[i++]) };
      for (let k = 1; k <= 10; k++) {
        const t = k / 10, u = 1 - t;
        pts.push({
          x: u * u * u * cur.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * end.x,
          y: u * u * u * cur.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * end.y,
        });
      }
      cur = end;
    }
  }
  return pts;
}

function insideBox(pt, n, slack = 1) {
  return pt.x > n.x + slack && pt.x < n.x + n.w - slack
    && pt.y > n.y + slack && pt.y < n.y + n.h - slack;
}

const a = { id: 'a', type: 'text', x: 0, y: 100, w: 200, h: 100 };
const b = { id: 'b', type: 'text', x: 700, y: 100, w: 200, h: 100 };
const blocker = { id: 'm', type: 'text', x: 330, y: 80, w: 220, h: 140 };

test('背向端口保留原连接点，改走大半径曲线绕卡片而非直角描边', () => {
  const def = B.geo.bezier(a, 'left', b, 'right');
  const got = B.route.curve(a, 'left', b, 'right', [a, b]);
  assert.equal(got.p.x, a.x);
  assert.equal(got.q.x, b.x + b.w);
  assert.notEqual(got.d, def.d);
  assert.match(got.d, /Q/);
  const pts = parsePath(got.d);
  assert.ok(!pts.some((p) => insideBox(p, a, 0.5) || insideBox(p, b, 0.5)));
  assert.ok(pts.some((p) => p.y < a.y - 20 || p.y > a.y + a.h + 20), '应从卡片上下方绕过去');
});

test('卡片在上、线挂在顶部而另一端在下方：保持顶部端口并绕行', () => {
  const top = { id: 'top', type: 'text', x: 0, y: 0, w: 200, h: 100 };
  const bottom = { id: 'bot', type: 'text', x: 0, y: 320, w: 200, h: 100 };
  const def = B.geo.bezier(top, 'top', bottom, 'top');
  const got = B.route.curve(top, 'top', bottom, 'top', [top, bottom]);
  assert.equal(got.p.y, top.y);
  assert.equal(got.q.y, bottom.y);
  assert.notEqual(got.d, def.d);
  assert.match(got.d, /Q/);
  const pts = parsePath(got.d);
  assert.ok(!pts.some((p) => insideBox(p, top, 0.5) || insideBox(p, bottom, 0.5)));
  assert.ok(pts.some((p) => p.x < top.x - 20 || p.x > top.x + top.w + 20), '应从卡片侧面绕到背后');
});

test('端口本来朝向对方时保持原边不变', () => {
  const def = B.geo.bezier(a, 'right', b, 'left');
  const got = B.route.curve(a, 'right', b, 'left', [a, b]);
  assert.equal(got.d, def.d);
});

test('无遮挡时完全沿用原贝塞尔', () => {
  const def = B.geo.bezier(a, 'right', b, 'left');
  const got = B.route.curve(a, 'right', b, 'left', [a, b]);
  assert.equal(got.d, def.d);
  assert.deepEqual(got.p, def.p);
  assert.deepEqual(got.q, def.q);
});

test('中间有卡片时绕行，路径不再落入遮挡卡片框', () => {
  const def = B.geo.bezier(a, 'right', b, 'left');
  const got = B.route.curve(a, 'right', b, 'left', [a, b, blocker]);
  assert.notEqual(got.d, def.d);
  assert.deepEqual(got.p, B.geo.anchor(a, 'right'));
  assert.deepEqual(got.q, B.geo.anchor(b, 'left'));
  const pts = parsePath(got.d);
  assert.ok(pts.length > 2);
  assert.ok(!pts.some((p) => insideBox(p, blocker, 0.5)), '绕行仍与卡片框重合');
  assert.ok(pts.some((p) => p.y < blocker.y - 10 || p.y > blocker.y + blocker.h + 10), '应从上下绕开');
});

test('部分遮挡（连线穿过卡片右下角）同样绕行', () => {
  const corner = { id: 'c', type: 'text', x: 420, y: 40, w: 200, h: 130 };
  const got = B.route.curve(a, 'right', b, 'left', [a, b, corner]);
  const pts = parsePath(got.d);
  assert.ok(!pts.some((p) => insideBox(p, corner, 0.5)));
});

test('分组框不算遮挡，不因大分组改变连线', () => {
  const group = { id: 'g', type: 'group', x: 250, y: 0, w: 400, h: 320 };
  const def = B.geo.bezier(a, 'right', b, 'left');
  const got = B.route.curve(a, 'right', b, 'left', [a, b, group]);
  assert.equal(got.d, def.d);
});

test('自环连线回到默认曲线', () => {
  const def = B.geo.bezier(a, 'right', a, 'top');
  const got = B.route.curve(a, 'right', a, 'top', [a]);
  assert.equal(got.d, def.d);
});

test('自由光标预览是自然弯曲曲线且终点落在光标', () => {
  const pt = { x: 320, y: 360 };
  const got = B.route.curveToPoint(a, 'right', pt, [a, { id: 'x', type: 'text', x: 100, y: 300, w: 160, h: 80 }]);
  assert.equal(got.q.x, pt.x);
  assert.equal(got.q.y, pt.y);
  assert.match(got.d, /[CQ]/);
  const pts = parsePath(got.d);
  assert.ok(pts.length > 4);
  assert.ok(pts.some((p) => p.y > 160), '曲线应朝光标方向弯曲而不是直线贴回');
});