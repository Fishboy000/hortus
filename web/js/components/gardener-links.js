/* 园丁对话的节点链接兜底：模型不一定每次肯写 [[名称]]，这里把
   「名称（1004, …）」这种真实提及补成可点链接。只认 id 能对上且名称紧挨着的，
   不做全局字符串替换，避免把普通词误判成节点。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el } = G.ui;
const K = G.gardenerKit;

const SKIP_TAGS = { A: 1, CODE: 1, PRE: 1, SCRIPT: 1, STYLE: 1 };

function linkifyNodes(box) {
  const byId = G.store.get().index;
  const byName = new Map();
  for (const node of byId.values()) {
    if (node.name) byName.set(node.name, node);
  }
  for (const strong of box.querySelectorAll('strong')) {
    const text = strong.textContent.trim();
    const node = byName.get(text);
    if (!node || strong.querySelector('*')) continue;
    const link = el('a', 'wikilink', text);
    link.dataset.wiki = text;
    strong.replaceWith(link);
  }
  for (const tn of textNodes(box)) linkNodeIds(tn, byId);
}

function textNodes(box) {
  const out = [];
  const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node) {
    if (node.nodeValue && !SKIP_TAGS[node.parentNode.nodeName]) out.push(node);
    node = walker.nextNode();
  }
  return out;
}

/* 从 before 的末尾往回匹配 name（允许中间有空格），返回名称起点；对不上返回 -1 */
function nameStartIndex(before, name) {
  let i = before.length;
  let j = name.length;
  while (j > 0 && i > 0) {
    const ch = before[i - 1];
    if (/\s|\u3000/.test(ch)) {
      i -= 1;
      continue;
    }
    if (ch !== name[j - 1]) return -1;
    i -= 1;
    j -= 1;
  }
  return j === 0 ? i : -1;
}

function hitOf(text, match, node) {
  const before = text.slice(0, match.index).replace(/[\s\u3000]+$/, '');
  const start = nameStartIndex(before, node.name || '');
  if (start >= 0) return { start, end: before.length, wiki: node.name };
  const after = text[match.index + 1 + match[1].length] || '';
  if (after !== ',' && after !== '，') return null;   // 裸数字不像节点 id 列表，不硬连
  const at = match.index + 1;
  return { start: at, end: at + match[1].length, id: node.id };
}

function linkNodeIds(tn, byId) {
  const text = tn.nodeValue;
  const hits = [];
  const re = /[（(](\d{2,})/g;
  let match = re.exec(text);
  while (match) {
    const node = byId.get(Number(match[1]));
    const hit = node ? hitOf(text, match, node) : null;
    if (hit) hits.push(hit);
    match = re.exec(text);
  }
  if (!hits.length) return;
  const frag = document.createDocumentFragment();
  let cursor = 0;
  for (const hit of hits.sort((a, b) => a.start - b.start)) {
    if (hit.start < cursor) continue;
    if (hit.start > cursor) frag.appendChild(document.createTextNode(text.slice(cursor, hit.start)));
    const link = el('a', 'wikilink', text.slice(hit.start, hit.end));
    if (hit.wiki) link.dataset.wiki = hit.wiki;
    else link.dataset.nodeId = String(hit.id);
    frag.appendChild(link);
    cursor = hit.end;
  }
  if (cursor < text.length) frag.appendChild(document.createTextNode(text.slice(cursor)));
  tn.parentNode.replaceChild(frag, tn);
}

K.links = { linkifyNodes };
})(window.Garden);
