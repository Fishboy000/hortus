window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 「N 字」的唯一口径：对 Markdown 源码做一遍线性扫描，按可见文字计数。
 *
 * 旧实现（ui.js::bodyChars）每次都把整篇正文渲染成 HTML 再数可见字符。两处代价：
 * 打开一篇笔记为此多跑一遍全量渲染；打字时更不可能跟着刷新，标题下那行只能停在
 * 打开时算出的旧值——2026-12-14 用户看到的「写了半天，仍显示未写正文」就是它。
 *
 * 这里的规则与渲染结果对齐：语法标记、链接地址、HTML 标签、表格竖线不进账；
 * 汉字 / 假名 / 韩文、数字逐字，英文按词，空白不计。代码块里的内容是真写下的
 * 文字，照常计数（Joplin 的 splitByMarkdownFormattingApproximate 就是这个思路：
 * 计数不为了一个数字去跑渲染器，先把 Markdown 标记近似剥掉再数）。
 *
 * 只做纯函数，不碰 DOM：标题、悬停卡、选中计数共用，测试可直接 require。
 */

const FENCE = /^\s{0,3}(`{3,}|~{3,})/;
const RULE = /^\s{0,3}(?:[-*_]\s*){3,}$/;
const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$/;
const REF_DEF = /^\s{0,3}\[[^\]]+\]:\s*\S+/;
const HEADING = /^\s{0,3}#{1,6}\s+/;
const QUOTE = /^\s{0,3}(?:>\s?)+/;
const LIST = /^\s{0,3}(?:[-*+]|\d{1,9}[.)])\s+/;
const TASK = /^\[[ xX]\]\s+/;
const ZERO_WIDTH = /[\u200b-\u200f\u202a-\u202e\u2060\ufeff]/g;

// 汉字（含扩展 B–H、〇）、日文假名、韩文音节逐字算；英文按词算，数字也逐字算。
// 数字用 Unicode 十进制类（\p{Nd}）而不是 [0-9]：全角（１２３）、阿拉伯-印度数字
// 都能认出来。2026-12-14 用户确认「数字改成按字符」——12345 记 5 字，不再按一个词。
const CJK = /[\u3400-\u4dbf\u4e00-\u9fff\u3007\u3040-\u30ff\uac00-\ud7af\u{20000}-\u{2fa1f}\u{30000}-\u{3134f}]/gu;
const WORD = /[A-Za-z\uFF21-\uFF3A\uFF41-\uFF5A]+(?:['\u2019\u2010-][A-Za-z\uFF21-\uFF3A\uFF41-\uFF5A]+)*/gu;
const DIGIT = /\p{Nd}/gu;
// 圈号数字（①–⑳ / ㉑–㉟ / ㊱–㊿）不是普通数字，但也是正文里数得出来的一个「字」
const NUMBER_MARK = /[\u2460-\u2473\u3251-\u325F\u32B1-\u32BF]/g;

/* 行内标记：先摘链接目标，再摘标记本身。顺序有讲究——
   `[[返回目录]](# 目录)` 这类「双方括号 + 锚点」要先整段换成文字，
   否则残留的目标文字会被算进字数（旧渲染只显示链接文字）。 */
const INLINE_MARK = /[[\]()<>`*_~|\\!]/;

function stripInline(line) {
  if (!INLINE_MARK.test(line)) return line;       // 纯中文段落直接放过，不跑九条正则
  return line
    .replace(/!\[\[([^\]|]*)(?:\|([^\]]*))?\]\](?:\([^)]*\))?/g, (m, a, b) => b || a)
    .replace(/\[\[([^\]|]*)(?:\|([^\]]*))?\]\](?:\([^)]*\))?/g, (m, a, b) => b || a)
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\[[^\]]*\]/g, '$1')
    .replace(/`+/g, '')
    .replace(/<[^>]*>/g, ' ')
    .replace(/[*_~]{1,3}/g, '')
    .replace(/\|/g, ' ')
    .replace(/\\([\\`*_{}[\]()#+\-.!|>~])/g, '$1');
}

const PREFIX_MARK = /[#>\-*+0-9]/;

function stripPrefix(line) {
  const head = line.trimStart().charAt(0);
  if (!PREFIX_MARK.test(head)) return line;       // 普通正文不必逐条试前缀
  let s = line.replace(HEADING, '').replace(QUOTE, '');
  // 嵌套列表 / 任务项可能叠两层（`- 1. [ ] x`），最多剥两轮，别把正文里的数字吃掉
  for (let i = 0; i < 2; i += 1) {
    const next = s.replace(LIST, '').replace(TASK, '');
    if (next === s) break;
    s = next;
  }
  return s;
}

/* 把源码洗成「读者在预览里能看见的文字」。
   代码围栏行本身不计数（```js 的 js 不是正文），围栏内的行原样保留。 */
function flatten(src) {
  const out = [];
  let fence = '';
  for (const raw of src.split('\n')) {
    const line = raw.replace(/\r$/, '');
    const head = line.trimStart().charAt(0);
    if (head === '`' || head === '~') {
      const hit = FENCE.exec(line);
      if (hit) {
        const mark = hit[1].charAt(0);
        if (!fence) fence = mark;
        else if (fence === mark) fence = '';
        continue;
      }
    }
    if (fence) {
      out.push(line);
      continue;
    }
    // 按行首字先分流，避免每行都把三条整行正则跑一遍（长文里这是主要开销）
    if (head === '[' && REF_DEF.test(line)) continue;
    if ((head === '-' || head === '*' || head === '_' || head === '|' || head === ':')
      && (RULE.test(line) || TABLE_SEP.test(line))) continue;
    out.push(stripInline(stripPrefix(line)));
  }
  return out.join('\n').replace(ZERO_WIDTH, '');
}

function tally(src) {
  const stat = { blank: !src.trim(), words: 0, chars: 0, cjk: 0, latin: 0, digits: 0, marks: 0, minutes: 0 };
  if (stat.blank) return stat;
  const plain = flatten(src);
  stat.cjk = (plain.match(CJK) || []).length;
  stat.latin = (plain.match(WORD) || []).length;
  stat.digits = (plain.match(DIGIT) || []).length;
  stat.marks = (plain.match(NUMBER_MARK) || []).length;
  stat.words = stat.cjk + stat.latin + stat.digits + stat.marks;
  // 字符数按「看得见的字符」算：去掉空白后按码点计，emoji 不会因为代理对算成两个
  stat.chars = Array.from(plain.replace(/\s+/g, '')).length;
  // 中文按 300 字 / 分钟估；只在悬停说明里用，不当成精确值
  stat.minutes = stat.words ? Math.max(1, Math.round(stat.words / 300)) : 0;
  return stat;
}

// 编辑器每次按键都会问一遍同一个字符串：留最近一条，省掉重复扫描
let lastSrc = null;
let lastStat = null;

function count(text) {
  const src = text === null || text === undefined ? '' : String(text);
  if (src === lastSrc) return lastStat;
  lastSrc = src;
  lastStat = tally(src);
  return lastStat;
}

G.textstat = { count, words: (text) => count(text).words, flatten };
})(window.Garden);
