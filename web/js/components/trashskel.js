window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 回收站首屏骨架：从 trashpanel.js 按职责拆出——主文件贴 400 行红线，
// 这里只管「等数据时先铺什么」，不碰列表数据与恢复动作。
// 行高从一条隐藏的「真结构」量出来，数据回来时列表不会上下跳。

const { el } = G.ui;

let timer = 0;
let shown = false;       // 这一屏是否铺过骨架（决定数据回来要不要淡入）

function schedule(list, token, isCurrent, force) {
  if (!list) return;
  // 已经有上一份列表就不铺，别把旧内容顶掉；打开回收站时 force=true 例外：
  // 旧列表可能正缺刚删的那条，先换骨架比让用户对着旧内容等更诚实。
  if (!force && list.childElementCount) return;
  clearTimeout(timer);
  timer = setTimeout(() => {
    if (!isCurrent(token) || !list || list.childElementCount) return;
    shown = true;
    paint(list);
  }, force ? 0 : 150);
}

function clear() {
  clearTimeout(timer);
}

function consume() {
  const took = shown;
  shown = false;
  return took;
}

function paint(list) {
  const rowH = measureRow(list);
  const rows = Math.max(4, Math.min(Math.floor(list.clientHeight / rowH), 12));
  list.textContent = '';
  for (let i = 0; i < rows; i += 1) list.appendChild(skelRow(rowH));
}

function measureRow(list) {
  const probe = el('div', 'trash-row');
  probe.style.position = 'absolute';
  probe.style.visibility = 'hidden';
  probe.style.width = `${list.clientWidth}px`;
  probe.appendChild(el('div', 'trash-ico'));
  const main = el('div', 'trash-main');
  const line = el('div', 'trash-line');
  line.appendChild(el('span', 'trash-name', '占位'));
  line.appendChild(el('span', 'trash-time', '00:00'));
  main.appendChild(line);
  main.appendChild(el('div', 'trash-snippet', '占位'));
  probe.appendChild(main);
  list.appendChild(probe);
  const h = probe.offsetHeight || 78;
  probe.remove();
  return h;
}

function skelRow(h) {
  const row = el('div', 'trash-row trash-skel');
  row.style.height = `${h}px`;
  row.appendChild(el('div', 'trash-ico skel-block'));
  const main = el('div', 'trash-main');
  main.appendChild(el('div', 'skel-line w1'));
  main.appendChild(el('div', 'skel-line w2'));
  row.appendChild(main);
  return row;
}

function fadeIn(list) {
  if (!list) return;
  list.classList.remove('trash-fresh');
  void list.offsetWidth;               // 连续刷新也要能重播
  list.classList.add('trash-fresh');
}

G.trashskel = { schedule, clear, consume, fadeIn };
})(window.Garden);
