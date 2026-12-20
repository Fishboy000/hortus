/* 手机触控 hover 守卫：Android WebView 会把最后一次点击的 :hover 粘住，
   所有 :hover 规则必须锁在 @media (hover: hover) and (pointer: fine) 里，
   否则点完取消收藏的星标仍会残留金色高亮（用户实机反馈）。 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const CSS_DIR = path.join(__dirname, '..', 'web', 'css');
const MEDIA = '@media (hover: hover) and (pointer: fine)';

function countHover(css) {
  const total = (css.match(/:hover/g) || []).length;
  let gated = 0;
  let i = 0;
  while ((i = css.indexOf(MEDIA, i)) !== -1) {
    const open = css.indexOf('{', i);
    assert.ok(open !== -1, 'hover media 缺少 {');
    let depth = 0;
    let j = open;
    for (; j < css.length; j++) {
      if (css[j] === '{') depth++;
      else if (css[j] === '}') {
        depth--;
        if (depth === 0) break;
      }
    }
    assert.ok(depth === 0, 'hover media 花括号不配对');
    gated += (css.slice(open + 1, j).match(/:hover/g) || []).length;
    i = j + 1;
  }
  return { total, gated };
}

test('所有 :hover 规则都只对可悬停的精确指针设备生效', () => {
  const files = fs.readdirSync(CSS_DIR).filter((f) => f.endsWith('.css'));
  assert.ok(files.length > 10);
  for (const file of files) {
    const raw = fs.readFileSync(path.join(CSS_DIR, file), 'utf8');
    const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');   // 注释里提到 :hover 不算规则
    const { total, gated } = countHover(css);
    assert.equal(gated, total, `${file} 有 ${total - gated} 处 :hover 没包进 hover 媒体查询`);
  }
});

test('收藏星：hover 金色被隔离，.on 选中态仍常驻', () => {
  const css = fs.readFileSync(path.join(CSS_DIR, 'content.css'), 'utf8');
  assert.match(css, /@media \(hover: hover\) and \(pointer: fine\) \{ \.star-btn:hover \{/);
  assert.match(css, /\.star-btn\.on \{/);
  const hoverRule = css.match(/@media \(hover: hover\) and \(pointer: fine\) \{ \.star-btn:hover \{[\s\S]*?\} \}/);
  assert.ok(hoverRule, '找不到 star hover 媒体规则');
  assert.match(hoverRule[0], /#e0a63c/);
});