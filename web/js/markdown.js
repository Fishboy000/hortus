window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 轻量 Markdown 渲染：标题 / 多级列表 / 任务 / 引用 / 代码块 / 表格 / 分隔线 /
// 行内样式 / 链接 / 锚点 / [[双链]] / 图片。规则口径照 v1 markdown_renderer.py，
// 代码不搬（v1 往 Tk Text 里插 tag，这里生成 HTML）。
// 表格单独在 markdown-table.js；附件 src 解析在 markdown-media.js。

const { esc: escapeHtml } = G.ui;
const PLACEHOLDER = /\u0000(\d+)\u0000/;

/* 最近渲染过的几份正文。一次「打开笔记」只在这里渲染一遍正文；标题下的「N 字」
   与悬停卡走 web/js/textstat.js 的源码计数（2026-12-14 起不再借渲染结果），
   但同一篇被反复切回来时，悬停卡与预览仍会命中同一份 HTML，留着缓存省全量解析。
   键只认 text 是安全的：imageSrc 是纯函数、输出不依赖任何外部状态，同 text 必得同 HTML。
   留 3 条，是因为真实命中分布就是「当前正文 + 刚悬停过的两篇」。 */
const CACHE_MAX = 3;
const cache = [];                       // [{ text, html }]，最近命中的挪到最前

function renderMarkdown(text) {
  if (!text || !text.trim()) return '<p class="faint">（此节点暂无正文）</p>';
  const cached = takeCached(text);
  if (cached) return cached;
  const { src, blocks } = extractFences(text);
  const html = parseBlocks(src)
    .map((token) => (token.code !== undefined ? (blocks[token.code] || {}).html || '' : token.html))
    .join('\n');
  remember(text, html);
  return html;
}

function takeCached(text) {
  for (let i = 0; i < cache.length; i += 1) {
    if (cache[i].text === text) {
      const hit = cache.splice(i, 1)[0];
      cache.unshift(hit);               // 命中即提到最前，腾出末尾给新正文
      return hit.html;
    }
  }
  return '';
}

function remember(text, html) {
  cache.unshift({ text, html });
  if (cache.length > CACHE_MAX) cache.length = CACHE_MAX;
}

// 先把 ``` 代码块摘出来占位，避免块内 Markdown 被误解析。
// 占位符后面要按原文补齐换行：任务项的 data-line 是「原文第几行」，勾选时靠它回写。
// 代码块一折叠，后面所有行号都会整体前移，复选框就会改到别的行上。
function extractFences(text) {
  const blocks = [];
  const src = text.replace(/```[a-zA-Z0-9_-]*\n?([\s\S]*?)```/g, (match, code, offset, whole) => {
    const startLine = (whole.slice(0, offset).match(/\n/g) || []).length;
    const count = (match.match(/\n/g) || []).length + 1;
    // data-src / data-src-count 给预览↔编辑滚动定位用：原文起始行 + 代码块占几行
    blocks.push({ line: startLine, count, html: `<pre data-src="${startLine}" data-src-count="${count}"><code>${escapeHtml(code.replace(/\n$/, ''))}</code></pre>` });
    const pad = '\n'.repeat((match.match(/\n/g) || []).length);
    return `\u0000${blocks.length - 1}\u0000${pad}`;
  });
  return { src, blocks };
}

/* ---------------- 行内 ---------------- */
function inline(text) {
  let out = escapeHtml(text);
  // 图片要在链接之前：否则 ![a](b) 里的 [a](b) 会被链接规则先吃掉
  out = out.replace(/!\[([^\]]*)\]\(([^)\s][^)]*)\)/g, (_m, alt, ref) => imageTag(alt, ref));
  // [[文字]](目标) 是 Markdown 链接的双方括号写法，不是双链，必须先吃掉：
  // 否则双链规则把 [[返回目录]] 当节点名，点击只会跳到不存在的节点（真实数据 932）。
  // 前导 ! 说明是图片，双方括号同样按图片处理。后端 linktext.LINK_RE 同口径。
  out = out.replace(/(!?)\[\[([^\]\n]+)\]\]\(([^)]+)\)/g,
    (_m, bang, label, href) => (bang ? imageTag(label, href) : linkTag(label, href)));
  out = out.replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\](?!\()/g, (_m, target, alias) => {
    const name = target.trim();
    return `<a class="wikilink" data-wiki="${name}">${(alias || name).trim()}</a>`;
  });
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/(^|[^*\w])\*([^*\n]+)\*(?![*\w])/g, '$1<em>$2</em>');
  out = out.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
  out = out.replace(/==([^=\n]+)==/g, '<mark>$1</mark>');
  out = out.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_m, label, href) => linkTag(label, href));
  return out;
}

// 文字链接：# 锚点 / 外链 / 本地文件 / 附件；认不出的目标保持纯文本，不装成死链接
function linkTag(label, href) {
  const target = dest(href);
  if (!target) return `<span class="md-link-plain">${label}</span>`;
  if (target.startsWith('#')) {
    // 实测写法是 (### 标题) / (#标题) / (## 标题)：去掉 # 与空格后再归一成标题 id
    return `<a class="anchor-link" href="#${slug(target.replace(/^#+/, '').trim())}">${label}</a>`;
  }
  if (/^(https?:)?\/\//i.test(target)) {
    return `<a href="${target}" target="_blank" rel="noopener">${label}</a>`;
  }
  // 本地文件：Windows 盘符 / UNC / file://。以前这几种全落到 md-link-plain（只剩
  // 文字、点不动），可正文里"原文存档"这类引用恰好都是绝对路径写法。
  if (LOCAL_FILE.test(target)) {
    const file = localPath(target);
    if (file) {
      return `<a class="md-filelink" data-file="${escapeHtml(file)}"`
        + ` data-suffix="${suffixOf(file)}">${label}</a>`;
    }
  }
  if (isAttRef(target)) {
    return `<a class="md-attlink" data-att="${escapeHtml(target)}">${label}</a>`;
  }
  return `<span class="md-link-plain">${label}</span>`;
}

// 本地绝对路径：C:\x、C:/x、\\server\share\x、file:///C:/x
const LOCAL_FILE = /^(?:[a-zA-Z]:[\\/]|\\\\|file:\/\/)/i;

// file:// URL → 磁盘路径（其余原样返回）。只剥协议与开头的斜杠：
// file:///C:/a/b.html → C:/a/b.html，中文按百分号编码还原。
function localPath(target) {
  if (!/^file:\/\//i.test(target)) return target;
  const rest = target.replace(/^file:\/\//i, '').replace(/^\/+/, '');
  try {
    return decodeURIComponent(rest);
  } catch (err) {
    return rest;                       // 编码坏了也照原样试一次，别在这里吞掉整条链接
  }
}

// 小写后缀：路径里出现 . 但不能是目录名（取最后一段）
function suffixOf(file) {
  const name = String(file || '').split(/[\\/]/).pop() || '';
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
}


// destination 归一：去掉 (<...>) 尖括号、trim；空 / 纯空白返回 ''。
function dest(href) {
  let d = (href || '').trim();
  if (d.length >= 2 && d.startsWith('<') && d.endsWith('>')) d = d.slice(1, -1).trim();
  return d;
}

// 附件文字链接过滤（§二）：ref 含 / \ : 时只放行 attachment://、att_、attachments/ 前缀，
// 其余（Windows 绝对路径、file:// 等）保持 plain，不装成死链接。
function isAttRef(ref) {
  if (!ref) return false;
  if (/^att_[A-Za-z0-9]+$/.test(ref)) return true;
  if (ref.startsWith('attachment://')) return true;
  if (/[/\\:]/.test(ref)) return ref.startsWith('attachments/');
  return true;   // 裸文件名 / 相对路径不带目录：当作附件引用交给后端判定
}

// 图片：http(s) 直连；其余一律交给后端的附件解析（只认 attachments 目录内的文件）
// 入参已经过 inline() 的 escapeHtml，这里不能再转义一次——否则 &quot; 会变成
// &amp;quot;，在 alt 里原样显示成实体，带 & 的 URL 也会被写坏。
function imageTag(alt, ref) {
  const src = G.markdownMedia.imageSrc(dest(ref));
  const cap = alt ? `<span class="md-cap">${alt}</span>` : '';
  return `<span class="md-img"><a href="${src}" target="_blank" rel="noopener">`
    + `<img src="${src}" alt="${alt}" loading="lazy" data-ref="${dest(ref)}"></a>`
    + `${cap}</span>`;
}

// 标题锚点：去空格与标点、转小写（同 v1 normalize_anchor 的口径）
function slug(text) {
  return String(text).replace(/<[^>]+>/g, '')
    .toLowerCase()
    .replace(/[\s\-_.\[\]()（）【】、，。：；！？"'“”‘’《》]/g, '');
}

/* ---------------- 块 ---------------- */

/* 任务标记：无序 `- * +` 与有序 `1.` / `1)` 同一套解析。
   无序吐 type='task'；有序仍吐 type='ol'（保住 num / <ol start>），另带 task:true 给渲染层认。
   都要求 `]` 后面至少一个空格——`- [ ]` 这种没正文的仍按普通列表原样显示。 */
function parseTask(trimmed, level) {
  const m = trimmed.match(/^(?:[-*+]|(\d+)[.)])\s+\[([ xX])\]\s+(.*)$/);
  if (!m) return null;
  const done = m[2] !== ' ';
  if (m[1] === undefined) return { type: 'task', level, done, text: m[3] };
  return { type: 'ol', level, num: Number(m[1]), task: true, done, text: m[3] };
}

function classify(line) {
  const trimmed = line.trim();
  if (!trimmed) return { type: 'blank' };

  const fence = trimmed.match(PLACEHOLDER);
  if (fence) return { type: 'code', index: Number(fence[1]) };

  const heading = trimmed.match(/^(#{1,6})\s+(.*)$/);
  if (heading) return { type: 'heading', level: Math.min(heading[1].length, 3), text: heading[2] };
  if (/^(---+|\*\*\*+|___+)$/.test(trimmed)) return { type: 'hr' };

  const quote = trimmed.match(/^>\s?(.*)$/);
  if (quote) return { type: 'quote', text: quote[1] };

  const level = listLevel(line);
  const task = parseTask(trimmed, level);
  if (task) return task;

  const bullet = trimmed.match(/^[-*+]\s+(.*)$/);
  if (bullet) return { type: 'ul', level, text: bullet[1] };

  // 记下原文序号：3. 开头就该显示 3，别让浏览器从 1 重数
  const ordered = trimmed.match(/^(\d+)[.)]\s+(.*)$/);
  if (ordered) return { type: 'ol', level, text: ordered[2], num: Number(ordered[1]) };

  return { type: 'text', text: line };
}

// 缩进 → 层级：2 空格或 1 个 tab 算一级（v1 的多级列表口径）
function listLevel(line) {
  const m = line.match(/^[\t ]*/);
  const indent = (m ? m[0] : '').replace(/\t/g, '  ').length;
  return Math.min(Math.floor(indent / 2), 4);
}

function parseBlocks(src) {
  const tokens = [];
  const lines = src.split(/\r?\n/);
  let para = [];

  const flushPara = () => {
    if (!para.length) return;
    // 段内换行保留成 <br>：笔记里一行一条是常态，拼成空格会读成一整段。
    // 每个原文行包一层 span[data-src]：滚动定位时能精确对应回编辑区第几行。
    const inner = para.map((it) => `<span data-src="${it.line}">${inline(it.text)}</span>`).join('<br>');
    tokens.push({ html: `<p>${inner}</p>` });
    para = [];
  };

  for (let i = 0; i < lines.length; i += 1) {
    const token = classify(lines[i]);
    token.line = i;                                 // 原文行号：任务项勾选回写用

    if (token.type === 'table') {                   // 理论上不会走到（见下）
      flushPara();
      continue;
    }
    if (token.type === 'ul' || token.type === 'ol' || token.type === 'task') {
      flushPara();
      const { html, next } = collectList(lines, i);
      tokens.push({ html });
      i = next - 1;
      continue;
    }
    if (token.type === 'text' && G.markdownTable.isRow(lines[i])) {
      const table = G.markdownTable.collect(lines, i);
      if (table) {
        flushPara();
        tokens.push({ html: table.html.replace('<div class="md-table">', `<div class="md-table" data-src="${i}" data-src-count="${table.next - i}">`) });
        i = table.next - 1;
        continue;
      }
    }
    if (token.type === 'text') {
      para.push({ text: token.text, line: token.line });
      continue;
    }

    flushPara();
    pushBlock(tokens, token);
  }
  flushPara();
  return tokens;
}

/* 列表：先收齐同一段（含缩进），再按层级递归成嵌套结构 */
function listKind(t) {
  return t && t.type === 'ol' ? 'ol' : 'ul';
}

const isListItem = (t) => t && (t.type === 'ul' || t.type === 'ol' || t.type === 'task');

// 列表项之间夹的空行 / 空 `>` 引用行：真实笔记里「一行一链接、行尾留 >」很常见，
// 它们不是内容，不该把同一个列表切断。只有后面确实还是同类列表项时才吞掉。
const isListGap = (t) => t.type === 'blank' || (t.type === 'quote' && !t.text.trim());

function collectList(lines, start) {
  const items = [];
  let i = start;
  while (i < lines.length) {
    const t = classify(lines[i]);
    if (isListItem(t)) {
      t.line = i;                                   // 列表项自己那一行，不是起始行
      items.push(t);
      i += 1;
      continue;
    }
    if (isListGap(t)) {
      let j = i;
      while (j < lines.length && isListGap(classify(lines[j]))) j += 1;
      const nt = j < lines.length ? classify(lines[j]) : null;
      if (isListItem(nt) && listKind(nt) === listKind(items[0])
          && nt.level >= items[0].level) {
        i = j;                                  // 跳过空隙，接着收同一个列表
        continue;
      }
    }
    break;                                     // 真内容：交回 parseBlocks 正常排版
  }
  return { html: renderList(items, 0).html, next: i };
}

// 原文序号太大时 HTML 也表达不了，退化成 1 让浏览器自己数，别吐 NaN
function orderedNum(it) {
  const n = Number(it.num);
  return Number.isSafeInteger(n) && n >= 1 ? n : 1;
}

function renderList(items, idx) {
  // 每层用自己的 tag（ul/ol），任务项不改变列表类型
  const tag = listKind(items[idx]);
  const baseLevel = items[idx].level;
  // 编号是原文语义：CommonMark 只认首项数字当 start，后面交给浏览器自动递增。
  // 以前只吐光秃秃的 <ol>，被别的块拆成几段时每段都从 1 重数，于是满屏 1.
  // 不要给 li 写 value：「每行都写 1.」是合法写法，value 反而会把它钉成 1. 1. 1.
  const first = tag === 'ol' ? orderedNum(items[idx]) : 1;
  let html = `<${tag}${tag === 'ol' && first !== 1 ? ` start="${first}"` : ''}>`;
  let i = idx;
  while (i < items.length && items[i].level >= baseLevel) {
    if (items[i].level > baseLevel) {               // 更深的整段交给递归
      const sub = renderList(items, i);
      html = html.replace(/<\/li>$/, '') + sub.html + '</li>';
      i = sub.next;
      continue;
    }
    const it = items[i];
    // 无序任务 type='task'；有序任务仍是 ol（保住序号），靠 task 标记认
    const isTask = it.type === 'task' || it.task === true;
    const cls = isTask ? ' class="task"' : '';
    const mark = isTask
      ? `<span class="tbox${it.done ? ' on' : ''}" data-line="${it.line}"></span>` : '';
    html += `<li${cls}>${mark}<span data-src="${it.line}">${inline(it.text)}</span></li>`;
    i += 1;
  }
  return { html: `${html}</${tag}>`, next: i };
}

function pushBlock(tokens, token) {
  if (token.type === 'code') {
    tokens.push({ code: token.index });
  } else if (token.type === 'heading') {
    const id = slug(token.text);
    tokens.push({ html: `<h${token.level} id="${id}" data-src="${token.line}">${inline(token.text)}</h${token.level}>` });
  } else if (token.type === 'hr') {
    tokens.push({ html: `<hr data-src="${token.line}">` });
  } else if (token.type === 'quote' && token.text.trim()) {
    // 空 `>` 只是排版占位（笔记里常跟在列表项后面），别渲染成一条空竖线
    tokens.push({ html: `<blockquote data-src="${token.line}">${inline(token.text)}</blockquote>` });
  }
}

/* 勾选：按原文行号翻转 `[ ]` / `[x]`。行号是渲染时写进 data-line 的原文行号，
   代码块占位已在 extractFences 里补齐行数，所以两边一一对应。
   列表符号认无序（- * +）与有序（1. / 1)）两套——有序任务也出复选框，回写要跟得上。

   返回 { text, done }；这一行已经不是任务项（正文刚在别处被改过、行号漂了）就返回 null——
   宁可这一次点不动，也不能把不相干的一行改花。行尾按原文保留，别把整篇 CRLF 洗成 LF。 */
function toggleTask(text, line) {
  const src = String(text == null ? '' : text);
  const eol = src.includes('\r\n') ? '\r\n' : '\n';
  const lines = src.split(/\r?\n/);
  const raw = lines[line];
  if (raw === undefined) return null;
  const m = raw.match(/^([ \t]*(?:[-*+]|\d+[.)])[ \t]+\[)([ xX])(\])/);
  if (!m) return null;
  const done = m[2] === ' ';
  lines[line] = `${m[1]}${done ? 'x' : ' '}${m[3]}${raw.slice(m[0].length)}`;
  return { text: lines.join(eol), done };
}

G.markdown = { renderMarkdown, slug, inline, dest, isAttRef, toggleTask };
})(window.Garden);
