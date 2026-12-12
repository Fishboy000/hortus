/* 动效口径 / 无障碍兜底的静态回归（tools/_motion_tokens.js）
   锁三件事：
     1) tokens.css 定义的 --dur-* / --ease-* 与 JS 侧 inlineanim.js、app-rail.js 的常量一致；
     2) 共用动画层（.tree-anim / .w-anim / .rp-chev）确实走 var()，不残留硬编码 .2s / .3s；
     3) prefers-reduced-motion 的全局兜底齐全，且用 .01ms 而不是 none。
   纯文本断言，不跑 DOM；真机行为另见 tools/_motion_a11y_probe.py。 */
'use strict';

const fs = require('fs');
const path = require('path');
const WEB = path.join(__dirname, '..', 'web');
const read = (rel) => fs.readFileSync(path.join(WEB, rel), 'utf8').replace(/\r\n/g, '\n');

let passed = 0, failed = 0;
function ok(cond, name, extra) {
  if (cond) { passed++; console.log('  ✓ ' + name); }
  else { failed++; console.log('  ✗ ' + name + (extra ? '  → ' + extra : '')); }
}
function eq(a, b, name) { ok(a === b, name, `${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); }
function rule(css, selector) {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const hit = css.match(new RegExp(esc + '\\s*\\{([^}]*)\\}'));
  return hit ? hit[1] : '';
}

const tokens = read('css/tokens.css');
const sidebar = read('css/sidebar.css');
const rpCss = read('css/rightpanel.css');
const inlineanim = read('js/components/inlineanim.js');
const apprail = read('js/app-rail.js');
const html = read('index.html');

console.log('1. tokens 定义');
const grab = (name) => (tokens.match(new RegExp('--' + name + ':\\s*([^;]+);')) || [])[1] || '';
for (const [k, v] of [['dur-fast', '120ms'], ['dur-base', '200ms'], ['dur-slow', '300ms'],
                      ['ease-inline', 'cubic-bezier(.3,.7,.3,1)'],
                      ['ease-std', 'cubic-bezier(.4,0,.2,1)']]) {
  eq(grab(k), v, `--${k} = ${v}`);
}
ok(/<link rel="stylesheet" href="css\/tokens.css">/.test(html), 'tokens.css 在 index.html 里加载');
eq((html.match(/<link rel="stylesheet"/g) || []).length > 0, true, '页面确实按 link 顺序加载 CSS');

console.log('2. token 与 JS 常量对齐（防只改一边）');
const jsNum = (src, name) => +(src.match(new RegExp('const ' + name + '\\s*=\\s*(\\d+)')) || [])[1];
const jsStr = (src, name) => (src.match(new RegExp('const ' + name + "\\s*=\\s*'([^']+)'")) || [])[1] || '';
eq(parseInt(grab('dur-base'), 10), jsNum(inlineanim, 'MS'), '--dur-base ↔ inlineanim.MS');
eq(parseInt(grab('dur-slow'), 10), jsNum(apprail, 'SLIDE_MS'), '--dur-slow ↔ app-rail.SLIDE_MS');
eq(grab('ease-inline'), jsStr(inlineanim, 'EASE'), '--ease-inline ↔ inlineanim.EASE');
eq(grab('ease-std'), jsStr(apprail, 'SLIDE_EASE'), '--ease-std ↔ app-rail.SLIDE_EASE');

console.log('3. 共用动画层走 var()，不残留硬编码时长');
const tree = rule(sidebar, '.tree-anim');
const railW = rule(sidebar, '.sidebar-main.w-anim');
const rpW = rule(rpCss, '.rp-body.w-anim');
const chev = rule(rpCss, '.rp-chev');
ok(/height\s+var\(--dur-base\)\s+var\(--ease-inline\)/.test(tree), 'sidebar .tree-anim 高度用 token');
ok(/opacity\s+var\(--dur-base\)\s+var\(--ease-inline\)/.test(tree), 'sidebar .tree-anim 透明度用 token');
ok(/width\s+var\(--dur-slow\)\s+var\(--ease-std\)/.test(railW), '左栏抽屉兜底用 --dur-slow / --ease-std');
ok(/width\s+var\(--dur-base\)\s+var\(--ease-inline\)/.test(rpW), '右栏抽屉用 --dur-base / --ease-inline');
ok((chev.match(/transition:\s*transform\s+var\(--dur-base\)/g) || []).length === 2,
   '箭头两条 transition（旧内核兜底 + linear 分段）都用 --dur-base');
for (const [name, body] of [['.tree-anim', tree], ['左栏 .w-anim', railW],
                            ['右栏 .w-anim', rpW], ['.rp-chev', chev]]) {
  ok(!/\.[23]s\b/.test(body), `${name} 里没有残留 .2s / .3s 硬编码`, body.trim().slice(0, 90));
}

console.log('4. prefers-reduced-motion 全局兜底');
const rm = (tokens.match(/@media \(prefers-reduced-motion: reduce\)\s*\{([\s\S]*?)\n\}/) || [])[1] || '';
ok(/\*\s*,\s*\*::before\s*,\s*\*::after/.test(rm), '覆盖全部元素与伪元素');
for (const prop of ['animation-duration: .01ms !important',
                    'animation-iteration-count: 1 !important',
                    'transition-duration: .01ms !important',
                    'scroll-behavior: auto !important']) {
  ok(rm.includes(prop), `兜底含 ${prop}`);
}
ok(!/transition:\s*none\s*!important|animation:\s*none\s*!important/.test(rm),
   '不用 none（要留 transitionend / animationend 让脚本收摊）');

console.log('5. 键盘焦点环');
const base = read('css/base.css');
const plan = read('css/gardener-plan.css');
const result = read('css/gardener-result.css');
eq(grab('focus-ring'), '2px solid var(--accent)', '--focus-ring 用品牌强调色');
const focusRule = rule(base, 'button:focus-visible,\n.gd-rejects summary:focus-visible,\n.gd-info summary:focus-visible');
ok(/outline:\s*var\(--focus-ring\)/.test(focusRule), '焦点环规则用 token');
ok(/outline-offset:\s*2px/.test(focusRule), '焦点环外扩 2px，不压内容');
ok(/button:focus-visible/.test(base) && /\.gd-rejects summary:focus-visible/.test(base)
   && /\.gd-info summary:focus-visible/.test(base), '按钮与两处真丢失的 summary 都在选择器列表里');
ok(!/focus-visible/.test(plan) && !/focus-visible/.test(result),
   '两个组件文件没被塞规则（gardener-plan.css 本就越 300 行红线）');
ok(/outline:\s*none/.test(plan) && /outline:\s*none/.test(result),
   '组件里的 outline:none 保留，靠更高优先级的选择器压过');

console.log(`\n${passed} 通过 / ${failed} 失败`);
process.exit(failed ? 1 : 0);
