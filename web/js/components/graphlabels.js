window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱标签：短名 / 高亮全名 / 同档位避让。只读 DOM 类名与坐标，不碰布局与生命周期。
// 从 graphdraw.js 拆出（那边顶着 400 行 FAIL 线，再加避让缓存就破线）。

/* 标签宽度预算：按「全角 1 / 半角 0.55」粗估，12 ≈ 12 个汉字宽（10.5px 下约 100px）。
   旧实现按字符数切 11 个字：日期前缀全是半角，占了配额却只占一半宽度，
   于是 `2026.11.28 …` 这种标签一屏几十个，标题全被挤没。 */
const LABEL_UNITS = 12;

/* 名字开头的日期：`2026.5.29`、`（2026.5.29）`、`(2026-05-29)` 都认。
   括号可省、全角半角都行，年月日之间认 `.` / `-` / `/`；只认开头，
   日期在中间的名字照旧走普通截断。 */
const DATE_HEAD = /^[（(]?\s*\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}\s*[）)]?/;

/* 宽度粗估只用于分配预算，不参与布局：ASCII（数字/英文/半角括号）记 0.55 个全角宽 */
function textWidth(s) {
  let w = 0;
  for (const ch of s) w += ch.charCodeAt(0) < 0x2E80 ? 0.55 : 1;
  return w;
}

/* 按宽度预算截断；预算内原样返回，超了才补省略号 */
function clipWidth(s, units) {
  if (textWidth(s) <= units) return s;
  let w = 0;
  let out = '';
  for (const ch of s) {
    const cw = ch.charCodeAt(0) < 0x2E80 ? 0.55 : 1;
    if (w + cw > units) break;
    w += cw;
    out += ch;
  }
  return `${out}…`;
}

/* 默认短名：日期开头的名字**把日期整段藏起来**，只留标题（用户 2026-12-01 定）。
   一屏几十个日期笔记时，日期前缀占满预算却哪个都区分不了，标题才是辨识点。
   没有日期、或只有日期没有标题的名字退回整名截断，否则标签会变空。
   高亮态由 labelText 换成全名，日期在那里才出现。 */
function shortName(d) {
  const name = d.name || '';
  const head = DATE_HEAD.exec(name);
  // 日期后紧跟的分隔点（`2026.5.29. 旧事` 里那个点）不算标题，先剥掉
  const tail = head ? name.slice(head[0].length).replace(/^[.。·、,，:：\s]+/, '') : '';
  return clipWidth(tail || name, LABEL_UNITS);
}

/* 标签文字按状态分叉：被点中 / 一跳邻居（hit / near）给全名，其余只给短名。
   类名在画标签时就挂上了（labelClass 与 highlight），这里读 DOM 即可，不用再传一遍状态。 */
function labelText(d, el) {
  const hot = el && el.classList && (el.classList.contains('hit') || el.classList.contains('near'));
  return hot ? (d.name || '') : shortName(d);
}

/* 标签避让：同一档位放出来的名字会互相压住（日期笔记那一族最明显）。
   按优先级贪心放行：命中 > 邻居 > key > 笔记 > 内容 > 结构；冲突的整条隐藏。
   只在跨缩放档位时跑，tier 不变不进这里。 */
const TIER_ALLOW = {
  off: ['key', 'near', 'hit'],
  mid: ['key', 'near', 'hit', 'note'],
  near: ['key', 'near', 'hit', 'note', 'content'],
  close: null,
};

function hasClass(t, name) {
  return t.classList.contains(name);
}

function priority(t) {
  if (hasClass(t, 'hit')) return 0;
  if (hasClass(t, 'near')) return 1;
  if (hasClass(t, 'key')) return 2;
  if (hasClass(t, 'note')) return 3;
  return 4;
}

function cull(svg, tier) {
  const allow = TIER_ALLOW[tier];
  const all = [...svg.querySelectorAll('text.gv-label')];
  for (const t of all) if (hasClass(t, 'cull')) t.classList.remove('cull');
  const list = all.filter((t) => !allow || allow.some((k) => hasClass(t, k)));
  // 同一优先级里先留连接度高的：扇出很密的叶子被挤掉，枢纽的名字保住
  list.sort((a, b) => priority(a) - priority(b)
    || ((b.__data__ && b.__data__.__deg) || 0) - ((a.__data__ && a.__data__.__deg) || 0));
  // 读、写分两段：先量完所有标签的宽度 / 字号 / 坐标，再统一写 .cull。
  // 旧写法在测量循环里逐个 classList.add('cull')（display:none），每次都让布局作废、
  // 下一次 getComputedTextLength 又强制同步重排 —— 345 个标签一次 cull 能卡上百毫秒。
  // 宽度按「字号档 + 文字」缓存在标签上：高亮 / 缩放重跑 cull 时绝大多数标签文字没变，
  // 不再重复量 getComputedTextLength / getComputedStyle；隐藏时量到 0 不进缓存。
  const lblOff = svg.classList.contains('lbl-off');
  const items = [];
  for (const t of list) {
    if (priority(t) === 0) continue;      // 命中项永远显示，也不参与占位
    if (t.classList.contains('deep') && !hasClass(t, 'near')) continue;   // CSS 隐藏的不用量
    const m = measureOf(t, lblOff);
    if (!m) continue;
    const x = +t.getAttribute('x');
    const y = +t.getAttribute('y');
    items.push({ t, box: [x - m.w / 2 - 5, y - m.fs - 2, x + m.w / 2 + 5, y + 4], clash: false });
  }
  const boxes = [];
  for (const it of items) {
    const b = it.box;
    it.clash = boxes.some((o) => b[0] < o[2] && o[0] < b[2] && b[1] < o[3] && o[1] < b[3]);
    if (!it.clash) boxes.push(b);
  }
  for (const it of items) if (it.clash) it.t.classList.add('cull');
}

/* 标签宽度缓存：font-size 只由这几个类 + svg.lbl-off 决定（hit 是 priority 0，不会进这里）。
   尺寸变了（文字变全名 / 换档）key 自然不匹配，重新量一次。 */
function measureOf(t, lblOff) {
  const cls = t.classList;
  const fsKey = (lblOff && (cls.contains('key') || cls.contains('near'))) ? 'l13'
    : cls.contains('board') ? 'b10' : cls.contains('lv1') ? 'l115' : 'd105';
  const key = fsKey + '|' + (t.textContent || '');
  const old = t.__gvMeasure;
  if (old && old.key === key) return old;
  const w = t.getComputedTextLength();
  if (!w) return null;                     // 被 CSS 藏起来量不到宽度：不缓存，免得把 0 当真
  const m = { key, w, fs: parseFloat(getComputedStyle(t).fontSize) || 10 };
  t.__gvMeasure = m;
  return m;
}

G.graphlabels = { shortName, labelText, cull };
})(window.Garden);