/* 预览 ↔ 编辑滚动定位守卫：markdown 每个原文行都要带 data-src 锚点，
   editor 切换时走 G.scrollsync，而不是旧的「只认标题 / 滚动比例」兜底。 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.join(__dirname, '..');

function renderMarkdown(text) {
  const files = ['web/js/ui.js', 'web/js/markdown-media.js', 'web/js/markdown-table.js', 'web/js/markdown.js'];
  const sandbox = { window: {}, console };
  sandbox.window.Garden = {};
  vm.createContext(sandbox);
  for (const rel of files) {
    vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), sandbox, { filename: rel });
  }
  return sandbox.window.Garden.markdown.renderMarkdown(text);
}

test('markdown 为段落/列表/标题/代码块/表格写下原文行锚点', () => {
  const src = [
    '# 标题',
    '',
    'A段',
    '第二行',
    '',
    '- 列表项',
    '',
    '```',
    'code',
    '```',
    '',
    '| a | b |',
    '|---|---|',
    '| 1 | 2 |',
    '',
    '尾部',
  ].join('\n');
  const html = renderMarkdown(src);
  assert.match(html, /<h1 id="标题" data-src="0">/);
  assert.match(html, /<span data-src="2">A段<\/span>/);
  assert.match(html, /<span data-src="3">第二行<\/span>/);
  assert.match(html, /<span data-src="5">列表项<\/span>/);
  assert.match(html, /<pre data-src="7" data-src-count="3">/);
  assert.match(html, /class="md-table" data-src="11" data-src-count="3"/);
  assert.match(html, /<span data-src="15">尾部<\/span>/);
});

test('切换编辑/预览走 scrollsync，双端内容定位同一套锚点', () => {
  const index = fs.readFileSync(path.join(ROOT, 'web', 'index.html'), 'utf8');
  const at = index.indexOf('js/components/scrollsync.js');
  const editorAt = index.indexOf('js/components/editor.js');
  assert.ok(at > 0 && editorAt > at, 'scrollsync.js 要先于 editor.js 加载');

  const editor = fs.readFileSync(path.join(ROOT, 'web', 'js', 'components', 'editor.js'), 'utf8');
  assert.match(editor, /G\.scrollsync/);
  assert.match(editor, /capturePreview/);
  assert.match(editor, /captureEditor/);
  assert.doesNotMatch(editor, /function previewAnchor\(/);

  const sync = fs.readFileSync(path.join(ROOT, 'web', 'js', 'components', 'scrollsync.js'), 'utf8');
  for (const name of ['capturePreview', 'placePreview', 'captureEditor', 'placeEditor', 'caretAtSourceLine']) {
    assert.match(sync, new RegExp(`function ${name}\\(`));
  }
});