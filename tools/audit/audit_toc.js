/**
 * 体检 5：节点 626 / 625 / 409 的大纲口径对账。
 *
 * 跑的是真实函数：
 *  - web/js/components/rightpanel.js::extractToc（内存里把内部函数追加导出，磁盘文件不动）；
 *  - web/js/markdown.js::extractFences + classify（渲染器自己的围栏/标题口径）当“真实标题”基准。
 * 只读：只读 data/node_contents.json。
 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = require('path').resolve(__dirname, '..', '..').replace(/\\/g, '/');
const CONTENTS = path.join(ROOT, 'data', 'node_contents.json');
const GARDEN = path.join(ROOT, 'data', 'garden.json');
const JS_DIR = path.join(ROOT, 'web', 'js');

globalThis.document = {
  getElementById: () => ({ style: {}, classList: { toggle: () => {}, add: () => {}, remove: () => {} },
    addEventListener: () => {}, appendChild: () => {}, textContent: '', dataset: {} }),
  createElement: () => ({ style: {}, classList: { toggle: () => {} }, appendChild: () => {}, dataset: {} }),
};
globalThis.window = { Garden: {} };
const G = globalThis.window.Garden;

/**
 * 载入一个模块，必要时把内部函数追加进它的导出对象。
 *
 * 补丁不再靠「整行字符串精确匹配」——那会在导出行一变（比如加个 dest、加个
 * paintToc）就整份审计哑掉。改成按导出对象名找 `G.xxx = { ... }`，在右括号前
 * 补上缺的名字：导出行怎么写都不影响。
 */
function load(file, patch) {
  let src = fs.readFileSync(path.join(JS_DIR, file), 'utf8');
  if (patch) {
    const [anchor, extra] = patch;
    const re = new RegExp('(' + anchor.replace(/[.]/g, '\\.') + '\\s*=\\s*\\{)([^}]*)\\}');
    if (!re.test(src)) throw new Error('导出锚点未命中：' + file + ' :: ' + anchor);
    src = src.replace(re, (m, head, body) => {
      const parts = body.split(',').map((s) => s.trim()).filter(Boolean);
      extra.split(',').map((s) => s.trim()).filter(Boolean)
        .forEach((name) => { if (!parts.includes(name)) parts.push(name); });
      return head + ' ' + parts.join(', ') + ' };';
    });
  }
  new Function('window', src)(globalThis.window);
}

load('ui.js', null);
load('markdown-media.js', null);
load('markdown-table.js', ['G.markdownTable', 'cells, alignOf']);
load('markdown.js', ['G.markdown', 'extractFences, classify, parseBlocks']);
// rightpanel.js 顶层只用 G.api.api 与 G.store（都在函数体内才真正使用），给最小桩
G.api = { api: {} };
G.store = {};
load('components/rightpanel.js', ['G.rightpanel', 'extractToc']);

const contents = JSON.parse(fs.readFileSync(CONTENTS, 'utf8'));
const garden = JSON.parse(fs.readFileSync(GARDEN, 'utf8'));
const nameOf = new Map((garden.nodes || []).map((n) => [Number(n.id), n.name]));

const IDS = (process.argv[3] || '626,625,409').split(',').map(Number);
const outFile = process.argv[2];

function textOf(id) {
  const rec = contents[String(id)];
  return typeof rec === 'string' ? rec : String((rec && rec.c) || '');
}

// Python 侧会再用同一规则独立复算一遍做交叉验证；这里只产出事实
const results = IDS.map((id) => {
  const text = textOf(id);
  const toc = G.rightpanel.extractToc(text);

  // 基准 A：渲染器口径（markdown.js 的围栏正则 + classify）
  const srcLines = G.markdown.extractFences(text).src.split('\n');
  const rendered = [];
  srcLines.forEach((line, i) => {
    const t = G.markdown.classify(line);
    if (t && t.type === 'heading') {
      rendered.push({ srcLine: i, level: t.level,
                      rawLevel: (line.trim().match(/^(#{1,6})\s/) || [, ''])[1].length,
                      text: t.text });
    }
  });

  // 基准 B：原始文本里所有 # 标题行（含代码块内的），带行号
  const raw = [];
  text.split(/\r?\n/).forEach((line, i) => {
    const m = line.trim().match(/^(#{1,6})\s+(.*)$/);
    if (m) raw.push({ line: i, level: Math.min(m[1].length, 3), rawLevel: m[1].length, text: m[2] });
  });

  // 基准 C：按 rightpanel 的 ```` 开关` 判定，哪些 # 行落在围栏内
  let inFence = false;
  const fenced = [];
  text.split(/\r?\n/).forEach((line, i) => {
    const trimmed = line.trim();
    if (trimmed.startsWith('```')) { inFence = !inFence; return; }
    if (inFence && /^#{1,6}\s+/.test(trimmed)) fenced.push({ line: i, text: trimmed.slice(0, 60) });
  });

  // 未闭合围栏检测：``` 标记数为奇数
  const fenceMarkers = (text.match(/^```/gm) || []).length;

  return {
    id, name: nameOf.get(id) || '', chars: text.length,
    fence_markers: fenceMarkers,
    fence_blocks: (G.markdown.extractFences(text).blocks || []).length,
    toc_count: toc.length,
    toc_items: toc.map((t) => ({ level: t.level, text: t.text })),
    rendered_heading_count: rendered.length,
    rendered_headings: rendered,
    raw_heading_count: raw.length,
    raw_headings: raw,
    headings_inside_fence: fenced,
    diff_raw_minus_toc: raw.length - toc.length,
    diff_rendered_minus_toc: rendered.length - toc.length,
  };
});

const out = { source: { contents: CONTENTS, rightpanel: path.join(JS_DIR, 'components', 'rightpanel.js') },
              ids: IDS, results };
if (outFile) { fs.writeFileSync(outFile, JSON.stringify(out, null, 2), 'utf8'); console.error('written: ' + outFile); }
else console.log(JSON.stringify(out, null, 2));
