// 前端脚本「加载期」冒烟：严格按 index.html 里 <script src> 的**真实顺序**依次执行
// 每个文件，只问一件事——模块体有没有当场抛错。
//
// 为什么需要它：views/ 与 components/ 里的文件习惯在模块顶部 `const x = G.yyy`，
// 一旦某个 G.yyy 的定义文件排在自己后面，这里就是 `undefined`，随后在启动装配里
// 某次调用才炸（表现是整棵树不渲染、统计停在占位符），而单元测试通常早已把 G.shell
// 之类预置好，压根测不出来。deselect.js 就这么崩过一次。
//
// 只跑模块体，不调 init：所以 stub 很薄，任何「拿 DOM 做事」的错误都不该在这里出现。
// 用法：node tools/_load_order.js   （退出码 0 = 全部文件都干净加载）

'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const INDEX = fs.readFileSync(path.join(ROOT, 'web', 'index.html'), 'utf8');

/* ---------------- 薄 stub ---------------- */
function klass() {
  const set = new Set();
  return {
    add: (...n) => n.forEach((x) => set.add(x)),
    remove: (...n) => n.forEach((x) => set.delete(x)),
    contains: (n) => set.has(n),
    toggle: () => {},
  };
}

function el(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', textContent: '', innerHTML: '', value: '', style: {}, dataset: {},
    classList: klass(), children: [], childElementCount: 0, offsetWidth: 0, offsetHeight: 0,
    appendChild(c) { node.children.push(c); return c; },
    append() {}, remove() {}, removeChild() {},
    addEventListener() {}, removeEventListener() {}, dispatchEvent() {},
    querySelector() { return null; }, querySelectorAll() { return []; },
    getBoundingClientRect() { return { top: 0, left: 0, width: 0, height: 0 }; },
    setAttribute() {}, getAttribute() { return null; }, hasAttribute() { return false; },
    focus() {}, blur() {}, click() {}, closest() { return null; }, contains() { return false; },
    insertBefore(c) { return c; }, cloneNode() { return el(tag); },
    getContext() { return { measureText: () => ({ width: 0 }), setTransform() {}, clearRect() {}, fillText() {} }; },
  };
  return node;
}

const doc = {
  readyState: 'complete',
  body: el('body'),
  head: el('head'),
  documentElement: el('html'),
  createElement: (t) => el(t),
  hasFocus: () => true,
  createElementNS: (ns, t) => el(t),
  createTextNode: (t) => ({ textContent: t }),
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener() {}, removeEventListener() {},
  execCommand() {}, createRange() { return { selectNodeContents() {}, setStart() {}, setEnd() {} }; },
};

const storage = {
  _m: new Map(),
  getItem(k) { return storage._m.has(k) ? storage._m.get(k) : null; },
  setItem(k, v) { storage._m.set(k, String(v)); },
  removeItem(k) { storage._m.delete(k); },
  clear() { storage._m.clear(); },
  key: () => null,
  get length() { return storage._m.size; },
};

const win = {
  Garden: {},
  document: doc,
  localStorage: storage,
  sessionStorage: storage,
  location: { href: 'about:blank', search: '', hash: '', reload() {} },
  navigator: { userAgent: 'node', language: 'zh-CN', clipboard: null },
  innerWidth: 1280, innerHeight: 800, devicePixelRatio: 1,
  addEventListener() {}, removeEventListener() {},
  setTimeout, clearTimeout, setInterval, clearInterval,
  requestAnimationFrame: (fn) => setTimeout(fn, 0),
  cancelAnimationFrame: (id) => clearTimeout(id),
  matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  alert() {}, confirm: () => true, prompt: () => null,
  __gardenLoadOrderGuard: true,
};
win.window = win;

/* ---------------- 抓 script 顺序 ----------------
   body 末尾的脚本带 defer（2026-12-06 起，让解析不被 224 个同步脚本堵住）；
   head 里唯一的 boot-theme.js 保持同步——它必须在第一个 <link> 之前定主题，否则首帧闪白。
   defer 只改「什么时候执行」，不改「按文档顺序执行」，所以这里仍按出现顺序跑，
   判定规则一个字都不用变；正则必须允许 src 之后还有别的属性，否则整份清单会被漏掉。 */
const scripts = [...INDEX.matchAll(/<script\s+src="([^"]+)"[^>]*><\/script>/g)]
  .map((m) => m[1])
  .filter((src) => !src.startsWith('vendor/'));

/* ---------------- 第二段：模块级快照的定义顺序 ----------------
   `const shell = G.shell;` 写在 G.shell 定义之前**不会报错**，只会快照成 undefined，
   等某次调用再炸——deselect.js 那次就是这个形状，加载期冒烟看不出来。
   纯文本扫一遍谁定义了谁、谁在哪个文件里提前快照，比运行时可靠。 */
function scanSnapshots() {
  const defs = new Map();                    // G 上的名字 → 最早定义它的文件序号
  const bodies = scripts.map((src, i) => {
    const body = fs.readFileSync(path.join(ROOT, 'web', src), 'utf8');
    for (const m of body.matchAll(/\bG\s*\.\s*([A-Za-z_$][\w$]*)\s*=/g)) {
      if (!defs.has(m[1])) defs.set(m[1], i);
    }
    return { src, i, body };
  });

  const hits = [];
  for (const { src, i, body } of bodies) {
    const lines = body.split(/\r?\n/);
    // 只认模块顶层：本项目 IIFE 里的顶层函数一律顶格写，第一个 function 之后就是函数体了。
    // 函数内部临时取 G.xxx 是正常的（而且往往带 null 守卫），不算快照。
    const topEnd = lines.findIndex((t) => /^(?:async\s+)?function\s/.test(t));
    const limit = topEnd === -1 ? lines.length : topEnd;
    for (let ln = 0; ln < limit; ln += 1) {
      const text = lines[ln];
      // const X = G.name      const { a, b } = G.name
      const m = text.match(/^\s*(?:const|let|var)\s+(?:\{[^}]*\}|\w+)\s*=\s*G\s*\.\s*([A-Za-z_$][\w$]*)/);
      if (!m) continue;
      const at = defs.get(m[1]);
      if (at !== undefined && at > i) {
        hits.push(`${src}:${ln + 1}  快照 G.${m[1]}，但它直到 ${scripts[at]} 才定义`);
      }
    }
  }
  return hits;
}

const snapHits = scanSnapshots();
for (const h of snapHits) console.log(`ORDER ${h}`);

let failed = 0;
for (const src of scripts) {
  const abs = path.join(ROOT, 'web', src);
  if (!fs.existsSync(abs)) {
    console.log(`MISS  ${src}`);
    failed += 1;
    continue;
  }
  const code = fs.readFileSync(abs, 'utf8');
  try {
    // 每个文件都在同一个 win 作用域里跑，等价于浏览器里共享 window
    new Function('window', 'document', 'localStorage', 'sessionStorage', 'navigator',
      'location', 'console', 'setTimeout', 'clearTimeout', 'requestAnimationFrame', code)(
      win, doc, storage, storage, win.navigator, win.location, console, setTimeout, clearTimeout,
      win.requestAnimationFrame);
  } catch (err) {
    failed += 1;
    const line = (err && err.stack ? String(err.stack).split('\n')[0] : '') || '';
    console.log(`FAIL  ${src}\n      ${line}`);
  }
}

console.log(`\n脚本 ${scripts.length} 个，加载失败 ${failed} 个，快照顺序问题 ${snapHits.length} 处`);
process.exit(failed === 0 && snapHits.length === 0 ? 0 : 1);
