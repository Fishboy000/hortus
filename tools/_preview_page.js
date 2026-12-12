/* 预览页的冒烟：`web/preview.html` 那套（preview.js + markdown.js）在「没有应用上下文」
 * 的页面里也得能正常渲染。
 *
 * 这一页有意不加载 api.js / store.js / ui.js，所以最容易坏的不是排版而是**依赖**：
 * markdown.js 顶层就 `const { esc } = G.ui`，少了那份最小替身，整页直接白屏；
 * preview.js 又依赖后端塞进来的 JSON 结构与 localStorage 里的主题偏好。
 * 没有真 DOM，用最小 stub 撑住 preview.js 用到的那几个成员。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
let failed = 0;
function ok(name, cond, extra) {
  if (cond) console.log('ok   ' + name);
  else { failed += 1; console.log('FAIL ' + name + (extra ? '  → ' + extra : '')); }
}

const SRC = [
  '# 标题一',
  '',
  '正文 **加粗** 与 `行内码`。',
  '',
  '| 甲 | 乙 |',
  '|:--|--:|',
  '| 1 | 2 |',
  '',
  '- [x] 做完',
  '- 没做',
  '',
  '![蝴蝶](蝴蝶.jpg)',
  '',
  '[网页原文](C:/x/页.html)',
  '[另一篇笔记](C:/x/笔记.md)',
].join('\n');

const store = { 'dg-theme': 'dark', 'dg-accent': 'cyan', 'dg-font': '17' };
const els = {
  'doc-src': { textContent: JSON.stringify({ name: '笔记.md', path: 'C:/x/笔记.md', text: SRC }) },
  doc: { innerHTML: '', handlers: {}, addEventListener(t, fn) { this.handlers[t] = fn; } },
};
const root = { dataset: {}, style: { _v: {}, setProperty(k, v) { this._v[k] = v; } } };

const sandbox = {
  console,
  document: {
    documentElement: root,
    readyState: 'complete',
    getElementById: (id) => els[id] || null,
    addEventListener() {},
    title: '',
  },
  localStorage: { getItem: (k) => (k in store ? store[k] : null) },
  matchMedia: () => ({ matches: false }),
  location: { origin: 'http://127.0.0.1:51234', href: '' },
  setTimeout,
};
sandbox.window = sandbox;

vm.createContext(sandbox);
// 照抄 http_preview.py 里那段最小替身（markdown.js 加载时就要 G.ui.esc）
vm.runInContext(`window.Garden = window.Garden || {};
window.Garden.ui = { esc: function (s) {
  return String(s === undefined || s === null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
} };`, sandbox, { filename: 'preview-shell.js' });

for (const file of ['web/js/markdown-table.js', 'web/js/markdown-media.js',
                    'web/js/markdown.js', 'web/js/preview.js']) {
  try {
    vm.runInContext(fs.readFileSync(path.join(ROOT, file), 'utf8'), sandbox,
      { filename: path.basename(file) });
  } catch (err) {
    failed += 1;
    console.log(`FAIL 加载 ${file} 抛错  → ${err.message}`);
  }
}

const html = els.doc.innerHTML;
ok('标题渲染出来了', html.includes('<h1') && html.includes('标题一'), html.slice(0, 120));
ok('表格走的是 .md-table', html.includes('md-table') && html.includes('<table'));
ok('任务列表打了勾选框', html.includes('class="tbox on"'));
ok('图片指向附件解析口', html.includes('/attachment/ref?p='), html.match(/<img[^>]*>/));
ok('本地网页链接带 data-suffix', html.includes('data-suffix="html"'));
ok('本地 md 链接带 data-suffix', html.includes('data-suffix="md"'));
ok('标题用了文件名', sandbox.document.title === '笔记.md', sandbox.document.title);

// 主题：localStorage 里的偏好必须盖过系统色（同源，读得到）
ok('主题读 dg-theme', root.dataset.theme === 'dark', root.dataset.theme);
ok('强调色读 dg-accent', root.dataset.accent === 'cyan', root.dataset.accent);
ok('字号写进 --doc-font', root.style._v['--doc-font'] === '17px',
  JSON.stringify(root.style._v));

// 点另一篇 .md：同页导航（不叠标签），地址要编码
const handlers = els.doc.handlers.click;
ok('预览页绑了点击委托', typeof handlers === 'function');
function fire(dataset, opts) {
  let prevented = false;
  handlers({
    target: {
      closest: (sel) => (sel === '.md-filelink'
        ? { dataset, textContent: 'x' } : null),
    },
    preventDefault() { prevented = true; },
  });
  return prevented;
}
const fixturePath = 'C:/fixture/另一篇 笔记.md';
const prevented = fire({ file: fixturePath, suffix: 'md' });
ok('点 .md 接管了默认跳转', prevented === true);
ok('点 .md 换到预览地址（空格已编码）',
  sandbox.location.href === `/preview?p=${encodeURIComponent(fixturePath)}`,
  sandbox.location.href);

sandbox.location.href = '';
const htmlPrevented = fire({ file: 'C:/x/页.html', suffix: 'html' });
ok('非 md 后缀不接管（预览页里开不了网页）',
  htmlPrevented === false && sandbox.location.href === '', sandbox.location.href);

console.log(failed ? `\n${failed} 条失败` : '\n全部断言通过');
process.exit(failed ? 1 : 0);
