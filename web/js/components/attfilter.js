window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件栏筛选条：范围（当前层级 / 全部附件）+ 类型（图片 / 影音 / 文档 / 其它）。
// 范围**不在这里决定**——它只负责把 attachments.js 算出的结果显示出来，
// 用户点一下时喊一声。看到哪些附件取决于「从哪个层级打开的」，
// 筛选条再存一份 scope 状态就是第二份真相，早晚会和列表对不上。
// 取数同样在 attachments.js：那边握着请求序号与缓存，这里只报「用户改了什么」。

const { el } = G.ui;

const KINDS = [['image', '图片'], ['video', '影音'], ['document', '文档'], ['other', '其它']];

let els = null;
let onChange = null;
let onToggleScope = null;
let kind = '';
let counts = null;
let all = true;
let label = '';

function init(opts) {
  els = {
    scope: document.getElementById('attachScope'),
    kinds: document.getElementById('attachKinds'),
  };
  if (!els.scope) return;
  onChange = (opts && opts.onChange) || (() => {});
  onToggleScope = (opts && opts.onToggleScope) || (() => {});
  els.scope.addEventListener('click', () => onToggleScope());
}

/* toggleable = 有层级可言：在根层看到的就是全部，再给个「切回本节点」的按钮只会让人点空 */
function setScope(isAll, text, toggleable) {
  all = isAll;
  label = text || '';
  if (!els || !els.scope) return;   // 元素不在（别的视图 / 精简页面）时只记状态，不画
  els.scope.textContent = label;
  els.scope.classList.toggle('on', isAll);
  els.scope.disabled = !toggleable;
  els.scope.title = toggleable
    ? '看的是这个层级及其全部子节点；点一下换成全部附件'
    : '已经在根层级，看到的就是全部附件';
}

function currentKind() {
  return kind;
}

function kindLabel() {
  const hit = KINDS.find(([value]) => value === kind);
  return hit ? hit[1] : '';
}

/* 条数由后端按「同范围、同关键词」的整批命中算，选中某个类型不会让别的数字缩水 */
function render(nextCounts) {
  counts = nextCounts || null;
  if (!els || !els.kinds) return;
  els.kinds.textContent = '';
  const total = counts ? (counts.all || 0) : 0;
  els.kinds.style.display = total ? 'flex' : 'none';
  if (!total) return;
  for (const [value, text, n] of chips(total)) {
    els.kinds.appendChild(chip(value, text, n));
  }
}

/* 加载期占位：保住类型条的高度，否则数据回来时这一块从 0 长到两行，
   下面的列表整体下移，骨架和真实条目就对不上了。
   不拿上一次的 counts 顶替——那是别的范围的统计，显示出来会误导。 */
function skeleton() {
  if (!els || !els.kinds) return;
  els.kinds.style.display = '';         // 上次失败时被设成 none，这里交回 CSS 决定
  els.kinds.textContent = '';
  for (let i = 0; i < 5; i += 1) els.kinds.appendChild(el('span', 'att-chip skel'));
}

/* 类型是这一屏的临时收窄：换层级（或整批数据被换掉）就归零，
   否则「上次筛了图片」会追着用户跑到别的节点去，看着像附件少了。 */
function resetKind() {
  kind = '';
}

/* 还原跳走前的类型筛选（配件页返回现场用）；调用方随后 render 会重画类型条 */
function setKind(value) {
  kind = value || '';
}

function chips(total) {
  const out = [['', '全部', total]];
  for (const [value, text] of KINDS) {
    const n = (counts && counts[value]) || 0;
    if (n || value === kind) out.push([value, text, n]);   // 选中的类型即使 0 也留着，否则筛选条会「自己消失」
  }
  return out;
}

function chip(value, text, n) {
  const btn = el('button', `att-chip${kind === value ? ' on' : ''}`, `${text} ${n}`);
  btn.type = 'button';
  btn.addEventListener('click', () => {
    if (kind === value) return;
    kind = value;
    render(counts);                  // 先亮起来，不等请求回来
    onChange();
  });
  return btn;
}

G.attfilter = { init, render, skeleton, setScope, currentKind, kindLabel, resetKind, setKind };
})(window.Garden);
