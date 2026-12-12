/**
 * 体检 1：逐条正文过 web/js/markdown.js 的真实渲染规则。
 *
 * 口径（全部来自真实源码，不重写规则）：
 *  - 直接加载 web/js/ui.js / markdown-media.js / markdown-table.js / markdown.js 原文；
 *  - 仅做「内存里追加导出」的字符串替换，把内部函数暴露出来（磁盘文件不动）；
 *  - renderMarkdown 真跑一遍，抛异常即记「渲染报错」；
 *  - 表格列数：包裹真实 markdownTable.collect，记录渲染器真正建出来的每张表；
 *  - 图片：包裹真实 markdownMedia.imageSrc，记录每条 ref 与它生成的 src；
 *  - 标题：用真实 classify 判定（渲染层级 = min(# 个数, 3)）；
 *  - 代码块行数：用与 extractFences 完全相同的正则取原始代码。
 *
 * 只读：只用 fs.readFileSync 读 data/*.json，不写任何文件（结果走 stdout 或 --out）。
 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = require('path').resolve(__dirname, '..', '..').replace(/\\/g, '/');
const CONTENTS = path.join(ROOT, 'data', 'node_contents.json');
const GARDEN = path.join(ROOT, 'data', 'garden.json');
const JS_DIR = path.join(ROOT, 'web', 'js');

// ---- 最小 DOM 桩：这几个模块顶层不用 document，只防函数里误触发 ----
globalThis.document = {
  getElementById: () => ({
    style: {}, classList: { toggle: () => {}, add: () => {}, remove: () => {} },
    addEventListener: () => {}, appendChild: () => {}, textContent: '', dataset: {},
  }),
  createElement: () => ({ style: {}, classList: { toggle: () => {}, add: () => {}, remove: () => {} },
    appendChild: () => {}, dataset: {}, set textContent(v) { this._t = v; }, get textContent() { return this._t || ''; } }),
};

function loadModule(file, exportPatch) {
  const raw = fs.readFileSync(path.join(JS_DIR, file), 'utf8');
  let src = raw;
  if (exportPatch) {
    const [from, to] = exportPatch;
    if (!src.includes(from)) throw new Error('导出补丁未命中（源码已变）：' + from + ' @ ' + file);
    src = src.replace(from, to);
  }
  const fn = new Function('window', src);
  fn(globalThis.window);
  return raw;
}

globalThis.window = { Garden: {} };
const G = globalThis.window.Garden;

loadModule('ui.js', null);
loadModule('markdown-media.js', ['G.markdownMedia = { imageSrc, normalizeRef, isRemote, isImage, isVideo };',
                                 'G.markdownMedia = { imageSrc, normalizeRef, isRemote, isImage, isVideo };']);
loadModule('markdown-table.js', ['G.markdownTable = { isRow, isSeparator, collect };',
                                 'G.markdownTable = { isRow, isSeparator, collect, cells, alignOf };']);
loadModule('markdown.js', ['G.markdown = { renderMarkdown, slug, inline };',
                           'G.markdown = { renderMarkdown, slug, inline, extractFences, classify, parseBlocks };']);

// ---- 包裹真实的 collect / imageSrc，记录渲染器实际行为 ----
const tablesSeen = [];
const imagesSeen = [];
const origCollect = G.markdownTable.collect;
G.markdownTable.collect = function (lines, start) {
  const res = origCollect(lines, start);
  if (res) {
    const head = G.markdownTable.cells(lines[start]);
    const body = [];
    for (let i = start + 2; i < res.next; i += 1) body.push(G.markdownTable.cells(lines[i]));
    tablesSeen.push({ startLine: start, head: head.length,
                      rows: body.map((r, k) => ({ rowLine: start + 2 + k, n: r.length })),
                      headText: head, aligns: G.markdownTable.cells(lines[start + 1]).map(G.markdownTable.alignOf) });
  }
  return res;
};
const origImageSrc = G.markdownMedia.imageSrc;
G.markdownMedia.imageSrc = function (ref) {
  const src = origImageSrc(ref);
  imagesSeen.push({ ref, src });
  return src;
};

// ---- 数据 ----
const contentsRaw = JSON.parse(fs.readFileSync(CONTENTS, 'utf8'));
const gardenRaw = JSON.parse(fs.readFileSync(GARDEN, 'utf8'));
const nameOf = new Map();
for (const n of gardenRaw.nodes || []) nameOf.set(Number(n.id), n.name);

const FENCE_SRC = /```[a-zA-Z0-9_-]*\n?([\s\S]*?)```/g;   // 与 markdown.js::extractFences 同一正则

const errors = [];
const longCode = [];
const jumps = [];
const fenceOdd = [];
const perDoc = [];
let scanned = 0, nonEmpty = 0;

for (const key of Object.keys(contentsRaw)) {
  if (!/^-?\d+$/.test(key)) continue;                       // 非节点键（如 _version）跳过
  const nid = Number(key);
  const rec = contentsRaw[key];
  const text = typeof rec === 'string' ? rec : String((rec && rec.c) || '');
  scanned += 1;
  if (text.trim()) nonEmpty += 1;

  const doc = { id: nid, name: nameOf.get(nid) || '', chars: text.length };
  tablesSeen.length = 0;
  imagesSeen.length = 0;

  // 1) 渲染报错
  let html = '';
  try {
    html = G.markdown.renderMarkdown(text);
  } catch (e) {
    errors.push({ id: nid, name: doc.name, error: String(e && e.message || e), stack: String(e && e.stack || '').split('\n')[1] || '' });
  }

  // 2) 代码块：与 extractFences 同正则取原始代码；并与真实 extractFences 的块数对账
  const rawBlocks = [];
  FENCE_SRC.lastIndex = 0;
  let m;
  while ((m = FENCE_SRC.exec(text)) !== null) rawBlocks.push(m[1]);
  let realBlockCount = -1;
  try { realBlockCount = G.markdown.extractFences(text).blocks.length; } catch (e) { /* 空文本不会到这 */ }
  const consistent = rawBlocks.length === realBlockCount;
  rawBlocks.forEach((code, idx) => {
    const lines = code.replace(/\n$/, '').split('\n').length;
    if (lines > 200) {
      longCode.push({ id: nid, name: doc.name, blockIndex: idx, lines,
                      firstLine: code.split('\n')[0].slice(0, 60) });
    }
  });

  // 3) 围栏是否成对（不成对 = 尾部整段被当正文，属结构性渲染缺陷）
  const fenceLines = (text.match(/^```/gm) || []).length;
  if (fenceLines % 2 === 1) fenceOdd.push({ id: nid, name: doc.name, fenceMarkers: fenceLines });

  // 4) 表格列数不齐：以渲染器真正建出来的表为准
  const badTables = tablesSeen
    .map((t) => ({ ...t, bad: t.rows.filter((r) => r.n !== t.head) }))
    .filter((t) => t.bad.length);
  const tablesScanned = tablesSeen.length;

  // 5) 疑似表格但渲染器没建出来（在「剥掉围栏后的 src」上扫，避免把代码块里的示例误算）
  let suspected = 0;
  let srcLines = [];
  try { srcLines = G.markdown.extractFences(text).src.split('\n'); } catch (e) { srcLines = lines; }
  const renderedStarts = new Set(tablesSeen.map((t) => t.startLine));
  for (let i = 0; i < srcLines.length; i += 1) {
    if (G.markdownTable.isRow(srcLines[i]) && i + 1 < srcLines.length && G.markdownTable.isSeparator(srcLines[i + 1])) {
      if (!renderedStarts.has(i)) suspected += 1;
    }
  }

  // 6) 图片引用：remote 即指向 attachments 之外
  const outside = imagesSeen.filter((im) => G.markdownMedia.isRemote(G.markdownMedia.normalizeRef(im.ref)));
  const local = imagesSeen.filter((im) => !G.markdownMedia.isRemote(G.markdownMedia.normalizeRef(im.ref)));

  // 7) 标题层级跳级（用真实 classify，渲染层级 min(n,3)）
  const heads = [];
  try {
    const src = G.markdown.extractFences(text).src;
    src.split('\n').forEach((line, i) => {
      const t = G.markdown.classify(line);
      if (t && t.type === 'heading') {
        const rawLevel = (line.trim().match(/^(#{1,6})\s/) || [, ''])[1].length;
        heads.push({ line: i, level: t.level, rawLevel, text: t.text });
      }
    });
  } catch (e) { /* 忽略：extractFences 不抛 */ }
  for (let i = 1; i < heads.length; i += 1) {
    if (heads[i].level > heads[i - 1].level + 1) {
      jumps.push({ id: nid, name: doc.name, from: heads[i - 1].level, to: heads[i].level,
                   rawFrom: heads[i - 1].rawLevel, rawTo: heads[i].rawLevel,
                   line: heads[i].line, text: heads[i].text.slice(0, 60),
                   prevText: heads[i - 1].text.slice(0, 60) });
    }
  }

  perDoc.push({ id: nid, name: doc.name, chars: text.length, htmlLen: html.length,
                codeBlocks: rawBlocks.length, blockCountConsistent: consistent,
                maxCodeLines: rawBlocks.reduce((a, c) => Math.max(a, c.replace(/\n$/, '').split('\n').length), 0),
                tables: tablesScanned, badTables, suspectedTables: suspected,
                tableShapes: tablesSeen.map((t) => ({ startLine: t.startLine, headCells: t.head,
                                                      rowCells: t.rows.map((r) => r.n) })),
                images: imagesSeen.length, imagesOutside: outside.map((o) => o.ref),
                imagesLocal: local.map((o) => o.ref), headings: heads.length,
                headLevels: heads.map((h) => h.level) });
}

const out = {
  generated_at: new Date().toISOString(),
  source: { contents: CONTENTS, garden: GARDEN, js: JS_DIR },
  scanned_docs: scanned,
  non_empty_docs: nonEmpty,
  totals: {
    render_errors: errors.length,
    docs_with_bad_tables: perDoc.filter((d) => d.badTables.length).length,
    bad_table_count: perDoc.reduce((a, d) => a + d.badTables.length, 0),
    docs_with_outside_images: perDoc.filter((d) => d.imagesOutside.length).length,
    outside_image_refs: perDoc.reduce((a, d) => a + d.imagesOutside.length, 0),
    heading_jumps: jumps.length,
    h1_to_h3: jumps.filter((j) => j.from === 1 && j.to === 3).length,
    long_code_blocks: longCode.length,
    odd_fence_docs: fenceOdd.length,
    tables_rendered: perDoc.reduce((a, d) => a + d.tables, 0),
    docs_with_tables: perDoc.filter((d) => d.tables).length,
    max_code_lines: perDoc.reduce((a, d) => Math.max(a, d.maxCodeLines), 0),
    total_code_blocks: perDoc.reduce((a, d) => a + d.codeBlocks, 0),
    total_headings: perDoc.reduce((a, d) => a + d.headings, 0),
    heading_level_hist: perDoc.reduce((acc, d) => {
      d.headLevels.forEach((lv) => { acc[lv] = (acc[lv] || 0) + 1; }); return acc;
    }, {}),
    total_images: perDoc.reduce((a, d) => a + d.images, 0),
  },
  render_errors: errors,
  bad_tables: perDoc.filter((d) => d.badTables.length)
    .map((d) => ({ id: d.id, name: d.name,
                   tables: d.badTables.map((t) => ({ startLine: t.startLine, headCells: t.head,
                     badRows: t.bad.map((r) => ({ rowLine: r.rowLine, cells: r.n })) })) })),
  suspected_tables: perDoc.filter((d) => d.suspectedTables).map((d) => ({ id: d.id, name: d.name, count: d.suspectedTables })),
  outside_images: perDoc.filter((d) => d.imagesOutside.length)
    .map((d) => ({ id: d.id, name: d.name, refs: d.imagesOutside })),
  local_images: perDoc.filter((d) => d.imagesLocal.length)
    .map((d) => ({ id: d.id, name: d.name, refs: d.imagesLocal })),
  heading_jumps: jumps,
  long_code_blocks: longCode,
  odd_fence_docs: fenceOdd,
  docs_with_code: perDoc.filter((d) => d.codeBlocks).map((d) => ({ id: d.id, name: d.name, blocks: d.codeBlocks, maxLines: d.maxCodeLines })),
  docs_with_tables: perDoc.filter((d) => d.tables)
    .map((d) => ({ id: d.id, name: d.name, tables: d.tableShapes })),
  docs_with_headings: perDoc.filter((d) => d.headings).length,
  block_count_mismatch: perDoc.filter((d) => !d.blockCountConsistent).map((d) => ({ id: d.id, name: d.name })),
};

const outFile = process.argv[2];
if (outFile) { fs.writeFileSync(outFile, JSON.stringify(out, null, 2), 'utf8'); console.error('written: ' + outFile); }
else console.log(JSON.stringify(out, null, 2));
