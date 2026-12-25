// 布局尺度静态回归：两条整栏抽屉的展开宽度、动画期冻结宽、z-index 阶梯。
// 解析 CSS 规则与声明，不启 DOM。用法：node tools/_layout_tokens.js
'use strict';
const fs = require('fs');
const path = require('path');

const WEB = path.join(__dirname, '..', 'web');
const read = (p) => fs.readFileSync(path.join(WEB, p), 'utf8');
const cssDir = path.join(WEB, 'css');
const allCss = fs.readdirSync(cssDir).filter((f) => f.endsWith('.css'));

let passed = 0, failed = 0;
function ok(cond, name, extra) {
  if (cond) { passed += 1; }
  else { failed += 1; console.log('  FAIL ' + name + (extra ? '  << ' + extra : '')); }
}
function eq(a, b, name) { ok(a === b, name, `got=${JSON.stringify(a)} want=${JSON.stringify(b)}`); }
function declarations(body) {
  const out = [];
  let start = 0, quote = '', escaped = false, parens = 0;
  for (let i = 0; i < body.length; i++) {
    const ch = body[i];
    if (quote) {
      if (escaped) escaped = false;
      else if (ch === '\\') escaped = true;
      else if (ch === quote) quote = '';
      continue;
    }
    if (ch === '"' || ch === "'") { quote = ch; continue; }
    if (ch === '(') parens++;
    else if (ch === ')') parens = Math.max(0, parens - 1);
    else if (ch === ';' && parens === 0) {
      out.push(body.slice(start, i));
      start = i + 1;
    }
  }
  out.push(body.slice(start));
  return out.map((item) => {
    const colon = item.indexOf(':');
    return colon < 0 ? null : [item.slice(0, colon).trim(), item.slice(colon + 1).trim()];
  }).filter(Boolean);
}

// 按花括号深度解析规则：@media / @keyframes 递归，声明末尾允许省略分号。
// 这样 z-index 扫描不会越过 } 抓到下一条规则，也不会把 CSS 嵌套误当成声明文本。
function cssRules(css) {
  const src = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const rules = [];
  function walk(text, parent = '') {
    let start = 0, depth = 0, prelude = '', quote = '', escaped = false, parens = 0;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (quote) {
        if (escaped) escaped = false;
        else if (ch === '\\') escaped = true;
        else if (ch === quote) quote = '';
        continue;
      }
      if (ch === '"' || ch === "'") { quote = ch; continue; }
      if (ch === '(') parens++;
      else if (ch === ')') parens = Math.max(0, parens - 1);
      else if (parens === 0 && ch === '{') {
        if (depth === 0) prelude = text.slice(start, i).trim();
        depth++;
      } else if (parens === 0 && ch === '}' && depth > 0) {
        depth--;
        if (depth === 0) {
          const body = text.slice(prelude ? text.indexOf('{', start) + 1 : start, i);
          const selector = parent ? `${parent} ${prelude}` : prelude;
          if (prelude.startsWith('@')) walk(body, selector);
          else rules.push({ selector, body });
          start = i + 1;
        }
      }
    }
  }
  walk(src);
  return rules;
}

function rule(css, selector) {
  const hit = cssRules(css).find((item) => item.selector === selector);
  return hit ? hit.body : null;
}

// 局部层级只接受整数、全局 --z-* 引用或全局值 +/- 整数；不接受 fallback / 任意表达式。
function resolveZ(value, globals) {
  const number = value.match(/^(-?\d+)$/);
  if (number) return +number[1];
  const ref = value.match(/^var\((--z-[a-z-]+)\)$/);
  if (ref) return Object.prototype.hasOwnProperty.call(globals, ref[1]) ? globals[ref[1]] : null;
  const calc = value.match(/^calc\(var\((--z-[a-z-]+)\)\s*([+-])\s*(\d+)\)$/);
  if (calc && Object.prototype.hasOwnProperty.call(globals, calc[1])) {
    return globals[calc[1]] + (calc[2] === '+' ? +calc[3] : -calc[3]);
  }
  return null;
}

const tokens = read('css/tokens.css');
const sideCss = read('css/sidebar.css');
const rpCss = read('css/rightpanel.css');
const index = read('index.html');

/* ---------------- ④ 栏宽变量 ---------------- */
console.log('A. 栏宽变量 --sidebar-w / --rp-w');

ok(/--sidebar-w:\s*280px\s*;/.test(tokens), 'tokens.css 定义 --sidebar-w: 280px');
ok(/--rp-w:\s*152px\s*;/.test(tokens), 'tokens.css 定义 --rp-w: 152px');
eq((tokens.match(/--sidebar-w:/g) || []).length, 1, '--sidebar-w 只定义一次');
eq((tokens.match(/--rp-w:/g) || []).length, 1, '--rp-w 只定义一次');
ok(/JS 侧本来就不硬编码/.test(tokens), 'tokens.css 注明 JS 不硬编码宽度（运行时量 offsetWidth）');

// tokens.css 必须是第一个 stylesheet：var() 没定义时整条声明会被判无效
const sheets = [...index.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"/g)].map((m) => m[1]);
eq(sheets[0], 'css/tokens.css', 'tokens.css 是第一个加载的样式表');

const sideMain = rule(sideCss, '.sidebar-main');
const sideFrozen = rule(sideCss, '.sidebar-main.w-anim > *');
const rpBody = rule(rpCss, '.rp-body');
const rpFrozen = rule(rpCss, '.rp-body.w-anim > *');

ok(!!sideMain, 'sidebar.css 有 .sidebar-main 规则');
ok(/width:\s*var\(--sidebar-w\)/.test(sideMain || ''), '.sidebar-main 的 width 走 var(--sidebar-w)');
ok(/min-width:\s*var\(--sidebar-w\)/.test(sideMain || ''), '.sidebar-main 的 min-width 走 var(--sidebar-w)');
ok(!!sideFrozen, 'sidebar.css 有动画期冻结规则');
ok(/width:\s*var\(--sidebar-w\)/.test(sideFrozen || ''), '左栏冻结宽走 var(--sidebar-w)');
ok(!/\bflex\s*:/.test(sideFrozen || ''), '左栏冻结规则绝不写 flex（column 里 flex 管高度，会让底部动作条跳 375px）');
ok(/flex-direction:\s*column/.test(sideMain || ''), '.sidebar-main 仍是 column（上面那条断言的前提）');

ok(!!rpBody, 'rightpanel.css 有 .rp-body 规则');
ok(/width:\s*var\(--rp-w\)/.test(rpBody || ''), '.rp-body 的 width 走 var(--rp-w)');
ok(/min-width:\s*var\(--rp-w\)/.test(rpBody || ''), '.rp-body 的 min-width 走 var(--rp-w)');
ok(!!rpFrozen, 'rightpanel.css 有动画期冻结规则');
ok(/width:\s*var\(--rp-w\)/.test(rpFrozen || ''), '右栏冻结宽走 var(--rp-w)');

// 全 CSS 目录：width / min-width 声明里不许再出现裸 280 / 152
const bare = [];
for (const f of allCss) {
  const txt = read('css/' + f);
  for (const m of txt.matchAll(/(?:^|[;{\s])((?:min-)?width)\s*:\s*(280|152)px/gm)) {
    bare.push(`${f}: ${m[1]}=${m[2]}px`);
  }
}
const bareReal = bare.filter((x) => !x.startsWith('mobile-panels.css: width=280px'));
ok(bareReal.length === 0, '所有 CSS 的 width/min-width 声明都不再有裸 280/152（手机端图谱详情 280 固定宽在白名单）', bareReal.join(' | '));

// JS 侧：运行时量宽，不能出现把行程写死成数字的赋值
const railJs = read('js/app-rail.js');
const rpJs = read('js/components/rpcollapse.js');
ok(/offsetWidth/.test(railJs), 'app-rail.js 用 offsetWidth 量自然宽');
ok(/offsetWidth/.test(rpJs), 'rpcollapse.js 用 offsetWidth 量自然宽');
ok(!/(?:mainW|panelW|SLIDE_W|RAIL_W)\s*=\s*(?:280|152)\b/.test(railJs + rpJs),
  'JS 没有把抽屉行程写死成 280/152（改 CSS 变量就能改宽）');

// 上一轮修掉的坑：.side-view 仍靠 flex:1 撑满，动画期不许被盖掉
const sideView = read('css/sideviews.css');
ok(/\.side-view\s*\{[^}]*flex:\s*1/.test(sideView), 'sideviews.css 的 .side-view 仍是 flex:1');

/* ---------------- ⑥ z-index 阶梯 ---------------- */
console.log('\nB. z-index 阶梯 --z-*');

// 档位表：数值就是改前的散值，一个都没动（改数值会动真实层叠顺序）
const LADDER = [
  ['--z-inner', 2], ['--z-rail', 60], ['--z-panel', 70],
  ['--z-gd-scrim', 80], ['--z-gd', 81],
  ['--z-scope', 90],
  ['--z-drag', 92],
  ['--z-pet', 93],          // 2026-11-21 桌宠：高于抽屉遮罩(80)与设置遮罩(90)，设置开着仍在场
  ['--z-menu', 95], ['--z-dialog', 96],
  ['--z-audit', 97],
  ['--z-toast', 100], ['--z-lightbox', 110],
  ['--z-ghost', 200], ['--z-login', 300],
  ['--z-tip', 390],         // 2026-12-13 悬停提示：登录页的眼睛按钮也要说明，所以压过 login(300)
  ['--z-fx', 400],
];
const defined = {};
for (const m of tokens.matchAll(/(--z-[a-z-]+):\s*([0-9]+)\s*;/g)) defined[m[1]] = +m[2];
eq(Object.keys(defined).length, LADDER.length, `tokens.css 定义了 ${LADDER.length} 档 z 阶梯`);
for (const [name, value] of LADDER) {
  eq(defined[name], value, `${name} 保持改前数值 ${value}`);
}
for (let i = 1; i < LADDER.length; i++) {
  ok(defined[LADDER[i][0]] > defined[LADDER[i - 1][0]],
    `阶梯严格递增：${LADDER[i - 1][0]} < ${LADDER[i][0]}`);
}

// 组件 / 独立文档内部的局部层级：名字有语义，值锁住改前计算结果。
// 它们只在声明所在规则内定义并使用，不进入 tokens.css 的全局阶梯。
const LOCAL_Z = {
  '--z-audit-confirm': 98,
  '--z-aa-dim': 92,          // 对账压暗层：calc(--z-pet - 1)，只压背景不压桌宠
  '--z-lb-dim': 92,          // 灯箱压暗层：同上
  '--z-bm-menu': 5, '--z-bm-card': 6, '--z-bm-plugin-menu': 6,
  '--z-browser-loading': 1,
  '--z-lg-card': 1, '--z-lg-card-under': -1,
  '--z-ctx-above-dialog': 97,
  '--z-mcard-panel': 5, '--z-mcard-seg-item': 1,
  '--z-pet-manage': 6, '--z-pet-menu-behind': -1, '--z-pet-order': 4,
  '--z-petal-fixed': 1, '--z-petal-bud': 3, '--z-petal-slot-hover': 200,
  '--z-start-apps': 1, '--z-start-app-ghost': 99, '--z-start-app-pop': 8,
  '--z-start-wall-scrim': 7, '--z-start-wall-drawer': 8,
  '--z-start-wall-thumb-badge': 1, '--z-start-wall-ghost': 9,
  '--z-start-bm-scrim': 7, '--z-start-bm-panel': 8, '--z-start-bm-form': 2,
  '--z-start-config-toast': 20, '--z-start-menu': 10, '--z-start-bm-move': 3,
  '--z-start-engine-menu': 6, '--z-start-search': 1, '--z-start-search-focus': 2,
  '--z-start-wall': 0, '--z-start-veil': 1, '--z-start-sheet': 2,
  '--z-start-wall-btn': 5, '--z-start-wall-pop': 6,
  '--z-wb-card-label': 1, '--z-wb-tools': 94, '--z-wb-edge-tools': 94,
  '--z-wb-menu': 95, '--z-wb-rail': 3, '--z-wb-dock': 3,
  // welcome-light 的隔离容器内部层：值仍是改前的 0/1/1，仅改成局部语义变量。
  '--z-welcome-light': 0, '--z-welcome-veil': 1, '--z-welcome-body': 1,
  // 图谱画布自己的浮层：值仍是改前的 0/3/4/5/6/8/12，仅改成局部语义变量。
  '--z-gv-swap-out': 0, '--z-gv-count': 3, '--z-gv-zoom': 4, '--z-gv-bloom': 5,
  '--z-gv-back': 6, '--z-gv-tip': 8, '--z-gv-hover': 12,
};

const bareZ = [], badName = [], unusedLocal = [], importantZ = [], used = {}, localValues = {};
for (const f of allCss) {
  if (f === 'tokens.css') continue;
  const txt = read('css/' + f);
  for (const item of cssRules(txt)) {
    const own = new Map();
    for (const [name, value] of declarations(item.body)) {
      if (!/^--z-[a-z-]+$/.test(name)) continue;
      if (Object.prototype.hasOwnProperty.call(defined, name)) {
        badName.push(`${f}: 组件不能重定义全局档位 ${name}`);
        continue;
      }
      const resolved = resolveZ(value, defined);
      if (resolved === null) badName.push(`${f}: 局部 ${name} 的值不是严格层级表达式 ${value}`);
      else own.set(name, resolved);
    }
    const usedHere = new Set();
    for (const [name, raw] of declarations(item.body)) {
      if (name !== 'z-index') continue;
      const important = /\s*!important$/.test(raw);
      const value = raw.replace(/\s*!important$/, '').trim();
      if (important) importantZ.push(`${f}: ${item.selector}`);
      const hit = value.match(/^var\((--z-[a-z-]+)\)$/);
      if (!hit) { bareZ.push(`${f}: ${value}`); continue; }
      const zName = hit[1];
      if (Object.prototype.hasOwnProperty.call(defined, zName)) {
        used[zName] = (used[zName] || 0) + 1;
      } else if (own.has(zName)) {
        usedHere.add(zName);
        localValues[zName] = own.get(zName);
      } else badName.push(`${f}: ${zName} 未定义或不在同一规则作用域`);
    }
    for (const name of own.keys()) {
      if (!usedHere.has(name)) unusedLocal.push(`${f}: ${name}`);
    }
  }
}
const bareZAllowed = new Set(['mobile.css: 65', 'music-card.css: 7', 'music-switch.css: 6', 'start-backgrounds-rows.css: 2',
  // 悬停滑块 / 主题卡内部局部层叠：只在各自 position:relative 容器内分 0/1/-1，不参与全局阶梯
  'bm-panel.css: 0', 'bm-panel.css: 1', 'start-bm-hover.css: 0', 'start-bm-hover.css: 1',
  'theme-panel.css: 0', 'theme-panel.css: 4', 'theme-panel.css: -1', 'welcome.css: 0', 'welcome.css: 1']);
const bareZReal = bareZ.filter((x) => !bareZAllowed.has(x));
ok(bareZReal.length === 0, '组件 CSS 的 z-index 声明全部走 var(--z-*)（旧值白名单除外）', bareZReal.join(' | '));
ok(badName.length === 0, '没有拼错 / 未定义 / 越界的 --z-* 变量', badName.join(' | '));
ok(unusedLocal.length === 0, '局部 --z-* 变量都在同一规则内使用', unusedLocal.join(' | '));
eq(importantZ.length, 1, '仅保留设置花瓣悬停的 z-index !important');
ok(String(importantZ[0] || '').includes('.settings .set-pane[data-pane="pet"] .petal-pslot:hover'),
  '设置花瓣悬停仍用 !important 压住卡片 hover');
for (const [name, value] of Object.entries(localValues)) {
  eq(value, LOCAL_Z[name], `${name} 保持改前局部值 ${LOCAL_Z[name]}`);
}
eq(Object.keys(localValues).length, 54, '局部层级快照没有遗漏 / 新增');
eq(Object.keys(used).length, LADDER.length, `${LADDER.length} 档全部有实际使用者（没有空档）`);

// 关键相对次序：这几条一旦反了，视觉上会立刻看出来
ok(defined['--z-gd'] > defined['--z-gd-scrim'], '园丁抽屉本体压在它自己的遮罩之上');
ok(defined['--z-pet'] > defined['--z-gd-scrim'] && defined['--z-pet'] > defined['--z-scope']
  && defined['--z-pet'] < defined['--z-menu'],
  '桌宠高过抽屉遮罩与设置遮罩（设置开着仍在场）、低于右键菜单');
ok(defined['--z-drag'] > defined['--z-panel'] && defined['--z-drag'] < defined['--z-menu'],
  '拖拽层高于面板、低于右键菜单');
ok(defined['--z-menu'] < defined['--z-dialog'] && defined['--z-dialog'] < defined['--z-audit'],
  '右键菜单 < 菜单内对话框 < 附件对账');
ok(defined['--z-login'] > defined['--z-lightbox'] && defined['--z-login'] < defined['--z-fx'],
  '登录门禁高于灯箱、低于星标粒子');

const loginCss = read('css/login.css');
const dragCss = read('css/treedrag.css');
ok(/--z-login\(300\)/.test(loginCss), 'login.css 的层级注释改成引用档名');
ok(/--z-drag/.test(dragCss), 'treedrag.css 的相对层级注释改成引用档名');

console.log(`\n${passed} 通过 / ${failed} 失败`);
process.exit(failed ? 1 : 0);
