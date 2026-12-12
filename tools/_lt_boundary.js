// 附件文字链接 / 插入附件的前端边界冒烟：把 markdown-media / markdown 拉进 Node，
// 校验 linkText / imageText 的产出与渲染口径（md-attlink / <img>），确保插入的
// 文本在前端能显示、后端扫描器能对齐扫到。
// 跑法：node tools/_lt_boundary.js   （不连后端、不写库）
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');

function esc(str) {
  return String(str === undefined || str === null ? '' : str)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

const sandbox = { window: {}, console };
sandbox.window.Garden = { ui: { esc } };
sandbox.Garden = sandbox.window.Garden;
vm.createContext(sandbox);
for (const f of ['web/js/markdown-media.js', 'web/js/markdown-table.js', 'web/js/markdown.js']) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, f), 'utf8'), sandbox, { filename: f });
}

const mm = sandbox.window.Garden.markdownMedia;
const md = sandbox.window.Garden.markdown;

let bad = 0;
function eq(label, got, want) {
  if (got === want) {
    console.log(`ok   ${label}`);
  } else {
    bad += 1;
    console.log(`FAIL ${label}\n      期望 ${JSON.stringify(want)}\n      实际 ${JSON.stringify(got)}`);
  }
}
function has(label, html, needle) {
  if (html.indexOf(needle) >= 0) {
    console.log(`ok   ${label}`);
  } else {
    bad += 1;
    console.log(`FAIL ${label}\n      渲染里找不到 ${JSON.stringify(needle)}\n      实际 ${html}`);
  }
}

// ---- linkText / imageText 产出 ----
eq('linkText 普通', mm.linkText('蝴蝶.jpg', 'att_1'), '[蝴蝶.jpg](蝴蝶.jpg)');
eq('linkText 含)', mm.linkText('蝴蝶 (2).jpg', 'att_1'), '[蝴蝶 (2).jpg](attachment://att_1)');
eq('linkText 含]', mm.linkText('a]b.jpg', 'att_1'), '[a)b.jpg](a]b.jpg)');
eq('linkText 空名退回 id', mm.linkText('', 'att_1'), '[(未命名附件)](attachment://att_1)');
eq('linkText 纯空格退回 id', mm.linkText('   ', 'att_1'), '[(未命名附件)](attachment://att_1)');
eq('imageText 普通', mm.imageText('蝴蝶.jpg', 'att_1'), '![](蝴蝶.jpg)');
eq('imageText 含)', mm.imageText('蝴蝶 (2).jpg', 'att_1'), '![](attachment://att_1)');
eq('imageText 空格', mm.imageText('截图 2026.png', 'att_1'), '![](截图 2026.png)');
eq('imageText 空名退回 id', mm.imageText('', 'att_1'), '![](attachment://att_1)');

// ---- 渲染口径：插入的文本必须能被前端渲染成附件链接 / 图片 ----
has('图片空格渲染成 <img>', md.renderMarkdown('![](带 空格.jpg)'), '<img');
has('链接空格渲染成 md-attlink', md.renderMarkdown('[描述](带 空格.jpg)'), 'md-attlink');
has('名字含] 渲染不损坏', md.renderMarkdown(mm.linkText('a]b.jpg', 'att_1')),
  'data-att="a]b.jpg"');
has('名字含) 渲染成 id 链接', md.renderMarkdown(mm.linkText('蝴蝶 (2).jpg', 'att_1')),
  'data-att="attachment://att_1"');
has('图片含) 渲染成 <img>', md.renderMarkdown(mm.imageText('蝴蝶 (2).jpg', 'att_1')), '<img');

console.log(bad ? `\n${bad} 个断言失败` : '\n全部断言通过');
process.exit(bad ? 1 : 0);
