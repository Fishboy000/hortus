// 图标按钮可访问名称静态回归：只做字节级字符串断言，不启 DOM。
// 口径：按钮的 accessible name 来自 aria-label > 可见文字 > title（回退）。
// 纯符号文字（⋯ / × / ‹ / › / ⚙ ...）不算有效 name，必须补 aria-label 或 title。
// 用法：node tools/_a11y_labels.js
'use strict';
const fs = require('fs');
const path = require('path');

const WEB = path.join(__dirname, '..', 'web');
const read = (p) => fs.readFileSync(path.join(WEB, p), 'utf8');

let passed = 0, failed = 0;
function ok(cond, name, extra) {
  if (cond) { passed += 1; }
  else { failed += 1; console.log('  FAIL ' + name + (extra ? '  << ' + extra : '')); }
}
function eq(a, b, name) { ok(a === b, name, `got=${JSON.stringify(a)} want=${JSON.stringify(b)}`); }

// 只由装饰符号组成的可见文字，读屏时给不出有意义的名字
const SYMBOLS = new Set([...'⋯×✕‹›⚙🧰▸↩→↓✎🔗🗑⛓⇄🔓📁📂↗▾＋#·']);
function hasName(attrs, inner) {
  if (/\baria-label\s*=\s*["'][^"']+["']/.test(attrs)) return true;
  const text = inner.replace(/<[^>]+>/g, '').replace(/&[a-z]+;/gi, '').trim();
  if (text && [...text].some((c) => !SYMBOLS.has(c) && !/\s/.test(c))) return true;
  return /\btitle\s*=\s*["'][^"']+["']/.test(attrs);
}

const index = read('index.html');
const buttons = [...index.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)]
  .map((m) => ({ attrs: m[1], inner: m[2] }));
const byId = (id) => buttons.find((b) => new RegExp(`\\bid=["']${id}["']`).test(b.attrs));

// ---- 1. 静态骨架：每个按钮都要有可访问名称 ----
ok(buttons.length >= 30, '解析到 index.html 的按钮', `count=${buttons.length}`);
const nameless = buttons.filter((b) => !hasName(b.attrs, b.inner));
eq(nameless.length, 0, '所有静态按钮都有可访问名称');

// ---- 2. 三个纯图标按钮的既有口径不许退化 ----
ok(!!byId('lgEye') && /\baria-label=/.test(byId('lgEye').attrs), '密码眼睛按钮有 aria-label');
ok(!!byId('rpToggle') && /\baria-label=/.test(byId('rpToggle').attrs), '右栏箭头按钮有 aria-label');
ok(!!byId('railToggle') && /\btitle=/.test(byId('railToggle').attrs), '左栏折叠按钮有 title 作 name 回退');
eq(buttons.filter((b) => /\baria-label=/.test(b.attrs)).length, 6,
  '静态骨架里带 aria-label 的按钮恰好 6 个（lgEye / gsearchClear / searchClear / rpToggle / rpMobileBtn / moreBtn）');

// ---- 3. 本轮补的 moreBtn：⋯ 不能当名字，且不能被可见文字覆盖 ----
const more = byId('moreBtn');
ok(!!more, '找得到 moreBtn');
ok(!!more && /aria-label="更多操作"/.test(more.attrs), 'moreBtn 的 aria-label 写明「更多操作」');
eq(more ? more.inner.trim() : null, '<span data-icon="more" data-size="15"></span>', 'moreBtn 是线条图标占位（视觉已换）');

// ---- 4. railToggle 的 name 与展开状态由 JS 同步，不能写死 ----
const rail = read('js/app-rail.js');
ok(/t\.setAttribute\('aria-expanded'/.test(rail), 'railState 同步 aria-expanded');
ok(/t\.title\s*=\s*collapsed\s*\?/.test(rail), 'railState 按折叠态同步 title（name 不会写反）');

// ---- 5. 图片浏览器：‹ / › 两个导航按钮 ----
const lb = read('js/lightbox.js');
ok(/nav\('chevron-left',\s*-1,\s*'lb-prev'\)/.test(lb), '上一张按钮 delta = -1');
ok(/nav\('chevron-right',\s*1,\s*'lb-next'\)/.test(lb), '下一张按钮 delta = +1');
ok(/btn\.setAttribute\('aria-label',\s*delta < 0 \? '上一张' : '下一张'\)/.test(lb),
  'nav 按 delta 设 aria-label');
ok(/closeBtn\.title\s*=\s*'关闭（Esc）'/.test(lb), '关闭按钮保留 title 作 name');

// ---- 6. 动态轨道按钮：图标由注册表给，name 由 tip 给 ----
const features = read('js/features.js');
ok(/btn\.title\s*=\s*f\.tip/.test(features), '动态轨道按钮设 title');
ok(/G\.icons\.fill\(btn,\s*f\.icon,\s*20\)/.test(features), '动态轨道按钮改用线条图标（name 仍由 title 给）');

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
