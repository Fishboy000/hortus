// 展开徽标（+N / −N）结构回归：只做字节级断言，不启 DOM。
//
// 口径：徽标只是「一行淡数字 + 一块看不见的热区」，不许有底板（胶囊）；
//   状态靠「符号 + 有没有强调色」分（收起 +N 淡灰、展开 −N 强调色），符号必须保留 ——
//   hiddenKids() 按 baseVisible 算、不看 expanded，所以点开之后徽标会变成 −N，
//   去掉符号就分不清「还有 N 个」和「这 N 个已经点开了」。
//
// 用法：node tools/_graph_badge.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');

const WEB = path.join(__dirname, '..', 'web');
const read = (p) => fs.readFileSync(path.join(WEB, p), 'utf8');

let passed = 0;
let failed = 0;
function ok(cond, name, extra) {
  if (cond) { passed += 1; } else { failed += 1; console.log('  FAIL ' + name + (extra ? '  << ' + extra : '')); }
}

const draw = read('js/components/graphdraw.js');
const css = read('css/graph.css');
const ctx = read('js/components/ctxmenu-graph.js');
const exp = read('js/components/graphexpand.js');

/* ① 结构：一个容器 + 一块透明热区 + 一行文字（只看 drawBadges 函数体） */
const badgeFn = draw.slice(draw.indexOf('function drawBadges'), draw.indexOf('function badgeAt'));
ok(badgeFn.length > 0, '定位到 drawBadges 函数体');
ok(/gv-badge-hit/.test(badgeFn), '徽标有热区 rect');
ok(/gv-badge-txt/.test(badgeFn), '徽标有文字层');
ok(!/join\('text'\)/.test(badgeFn), '徽标不是裸 text（要 <g> 承载 id 与事件）');

/* ② 幂等：子元素只在 enter 里建，再 merge —— 否则每次 render 给旧容器重复塞 rect */
ok(/const enter = sel\.enter\(\)\.append\('g'\)/.test(draw), '用 enter 建容器');
ok(/enter\.append\('rect'\)/.test(draw) && /enter\.append\('text'\)/.test(draw), '子元素只在 enter 里建');
ok(/enter\.merge\(sel\)/.test(draw), 'update 与 enter 合并');

/* ③ 定位：整组 transform，内部坐标不动 */
ok(/function badgeAt/.test(draw), '有 badgeAt 定位函数');
ok(/badge\.attr\('transform', badgeAt\)/.test(draw), 'tick 用 transform 挪徽标');
ok(/scene\.badge[\s\S]{0,60}attr\('transform', badgeAt\(d\)\)/.test(draw), 'moveOne 用 transform 挪徽标');
ok(!/badge[\s\S]{0,80}attr\('y', \(d\) => \(d\.y \|\| 0\) - radius/.test(draw), '徽标不再按文字基线定位');

/* ④ 反回退：只有墨、没有面。
   ⛔ 不许出现任何可见底板（胶囊 fill / 描边抠底）——徽标是路标，不是画布上的第二种「面」。
   ⛔ 收起态不许用 --accent / --accent-soft：那是全屏饱和度最高的两个色，几十个铺开就抢焦点。 */
const badgeCss = css.slice(css.indexOf('.gv-badge {'), css.indexOf('.gv-badge.dim'));
ok(!/paint-order:\s*stroke/.test(badgeCss), '徽标不用文字描边抠底');
ok(!/gv-badge-bg/.test(badgeCss), '徽标没有底板 rect（胶囊已废）');
ok(/\n\.gv-badge-hit\s*\{[^}]*fill:\s*transparent/.test(badgeCss), '热区是透明的，看不见');
ok(/\n\.gv-badge-txt\s*\{[^}]*fill:\s*var\(--gv-badge-text\)/.test(badgeCss), '收起态是淡灰墨');
ok(!/\n\.gv-badge-txt\s*\{[^}]*fill:\s*var\(--accent/.test(badgeCss), '收起态不用强调色');
ok(/\.gv-badge\.open \.gv-badge-txt\s*\{[^}]*fill:\s*var\(--accent\)/.test(badgeCss), '展开态才换强调色');
ok(/\.gv-badge:hover \.gv-badge-txt\s*\{[^}]*fill:\s*var\(--text\)/.test(badgeCss), '悬停提亮到正文色');
ok(/svg\.lbl-off \.gv-badge\s*\{\s*display:\s*none/.test(css), '缩到最远时徽标退场');
/* --gv-badge-text 必须在浅色和暗色里都定义，否则换主题就退成默认黑 */
ok((css.match(/--gv-badge-text:/g) || []).length >= 2, '徽标色 token 深浅两档都有');
/* token 不该再留着底板用的 fill / line，死变量会被后来的人当成还有胶囊 */
ok(!/--gv-badge-fill:/.test(css) && !/--gv-badge-line:/.test(css), '底板 token 已清掉');

/* ④b 尺寸：徽标要比节点小一号，不能同体量 */
const hMatch = draw.match(/const BADGE_H = (\d+)/);
ok(hMatch && Number(hMatch[1]) <= 12, '徽标高度 ≤ 12（普通节点直径 10~19）',
  hMatch ? 'BADGE_H=' + hMatch[1] : '未找到 BADGE_H');

/* ⑤ 右键：命中里层 rect / text 也要能认回节点 */
ok(/hit\.closest\('\[data-node-id\]'\)/.test(ctx), 'nodeEl 顺 closest 认回容器');

/* ⑥ 语义：符号不能被去掉；展开态必须查集合，不许猜文案首字符 */
ok(/expanded\.has\(n\.id\) \? '−' : '\+'/.test(exp), '徽标保留 +N / −N 语义');
ok(/function openSet\(\)/.test(exp), 'graphexpand 暴露展开集合');
ok(/opts\.expanded/.test(badgeFn) && !/startsWith\('−'\)/.test(badgeFn), '展开态查集合，不匹配文案');

console.log(`[徽标结构] ${passed} 通过 / ${failed} 失败`);
process.exit(failed ? 1 : 0);
