/* 白板内存卡随附件改名 / 移动换路径（纯函数，无 DOM）。
 *
 * 为什么要有这条：白板的 `file` 卡只记相对路径、不记 id。后端改名时已经把磁盘上的
 * 画布卡补好了（`AttachmentOps::_relink_canvas`），但**正开着**的白板内存里还是旧路径，
 * 再存一次盘就会把旧路径写回去，左栏引用也跟着认不出、整栏被清空。
 * 这里只有一件事：把内存里 `ref` 全等于旧路径的卡换成新路径。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failed = 0;

function ok(name, cond, extra) {
  if (cond) console.log('ok   ' + name);
  else { failed += 1; console.log('FAIL ' + name + (extra ? '  → ' + extra : '')); }
}

const root = path.join(__dirname, '..');
const ctx = { window: { Garden: {} } };
vm.runInNewContext(
  fs.readFileSync(path.join(root, 'web/js/views/wb-model.js'), 'utf8'),
  ctx, { filename: 'wb-model.js' }
);
const geo = ctx.window.Garden.whiteboard.geo;

function card(ref, extra) {
  return Object.assign({ id: 'f1', type: 'file', ref, thumbId: 'att_x',
    thumbUrl: '/attachment/att_x?w=360' }, extra || {});
}

// 1. 命中：换路径、清缩略图缓存、返回改过的卡
{
  const a = card('甲/图.png');
  const changed = geo.relinkCards([a], '甲/图.png', '甲/图2.png');
  ok('命中时换路径', a.ref === '甲/图2.png');
  ok('命中时清掉旧缩略图地址', a.thumbId === '' && a.thumbUrl === '');
  ok('返回改过的卡', changed.length === 1 && changed[0] === a);
}

// 2. 大小写 / 反斜杠都认
{
  const a = card('甲/图.PNG');
  geo.relinkCards([a], '甲/图.png', '甲/新.png');
  ok('大小写不敏感', a.ref === '甲/新.png');
  const b = card('甲\\子\\图.png');
  geo.relinkCards([b], '甲/子/图.png', '甲/子/新.png');
  ok('反斜杠归一后命中', b.ref === '甲/子/新.png');
}

// 3. 不吃子串：相似名不动
{
  const a = card('甲/图.png.old');
  const b = card('甲/旧图.png');
  geo.relinkCards([a, b], '甲/图.png', '甲/图2.png');
  ok('相似路径不误伤', a.ref === '甲/图.png.old' && b.ref === '甲/旧图.png');
}

// 4. 非 file 卡 / 空 ref 不动
{
  const t = { id: 't1', type: 'text', ref: '', text: '甲/图.png' };
  const g = { id: 'g1', type: 'group', ref: '' };
  geo.relinkCards([t, g], '甲/图.png', '甲/图2.png');
  ok('文本卡与分组不动', t.ref === '' && g.ref === '');
}

// 5. 无变化 / 参数不全都原样返回
{
  const a = card('甲/图.png');
  ok('同一路径不返回改动', geo.relinkCards([a], '甲/图.png', '甲/图.png').length === 0);
  ok('缺参数不返回改动', geo.relinkCards([a], '', '甲/图2.png').length === 0);
  ok('空节点表不炸', geo.relinkCards(null, 'a', 'b').length === 0);
}

// 6. 只改一张：同表里别的卡不受牵连
{
  const a = card('甲/图.png', { id: 'f1' });
  const b = card('乙/图.png', { id: 'f2' });
  geo.relinkCards([a, b], '甲/图.png', '甲/图2.png');
  ok('只改命中的那一张', a.ref === '甲/图2.png' && b.ref === '乙/图.png');
}

// 7. 边界：深层目录、名字带空格、重复卡、绝对路径、缺字段
{
  const deep = card('甲/乙/丙/丁/图 1 (2).png');
  geo.relinkCards([deep], '甲/乙/丙/丁/图 1 (2).png', '甲/乙/丙/丁/新 名.png');
  ok('深层目录 + 空格命中', deep.ref === '甲/乙/丙/丁/新 名.png');

  const d1 = card('甲/图.png', { id: 'f1' });
  const d2 = card('甲/图.png', { id: 'f2' });
  const changed = geo.relinkCards([d1, d2], '甲/图.png', '甲/图2.png');
  ok('同一路径的重复卡全改', d1.ref === d2.ref && d1.ref === '甲/图2.png'
    && changed.length === 2);

  const abs = card('C:/notes/data/attachments/甲/图.png');
  geo.relinkCards([abs], '甲/图.png', '甲/图2.png');
  ok('绝对路径不被当成相对路径改', abs.ref.indexOf('C:/') === 0);

  const bare = { id: 'f3', type: 'file' };
  ok('缺 ref 字段不炸', geo.relinkCards([bare], '甲/图.png', '甲/图2.png').length === 0);

  const spaced = card('甲/图.png ');
  geo.relinkCards([spaced], '甲/图.png', '甲/图2.png');
  ok('带尾空格的 ref 不白替（整条全等）', spaced.ref === '甲/图.png ');
}

// 8. 只差大小写：旧路径与新路径大小写不同也要换过去
{
  const a = card('甲/图.PNG');
  geo.relinkCards([a], '甲/图.png', '甲/图.PNG');
  ok('大小写差异也算改动', a.ref === '甲/图.PNG');
}

console.log(failed ? ('\n结果：FAIL —— ' + failed + ' 项') : '\n结果：PASS');
process.exit(failed ? 1 : 0);
