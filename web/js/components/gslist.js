window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 搜索下拉列表外壳：顶栏全局搜索（笔记页与知识图谱共用一个框）画同一套行样式（css/panels.css 的 .gs-*）。
// 只负责「把一批条目画出来 + 键盘选中 + 点击回调」；取数、防抖、点了去哪一律由调用方决定。
// 条目结构：{ key, label, sub, badge }，key 由调用方解释（节点 id / 图谱 id），这里只回传。

const wired = new WeakSet();

/* 画一批条目；dd 是定位用的容器，items 为空就收起。onPick(item) 在点击或回车时调用。 */
function render(dd, items, onPick) {
  if (!dd) return;
  wire(dd);
  dd._gs = { items: items || [], pick: onPick || null, idx: -1 };
  dd.innerHTML = '';
  if (!dd._gs.items.length) { dd.style.display = 'none'; return; }
  dd._gs.items.forEach((item, i) => dd.appendChild(row(item, i)));
  dd.style.display = 'block';
}

function hide(dd) {
  if (!dd) return;
  dd.style.display = 'none';
  if (dd._gs) dd._gs.idx = -1;
}

function row(item, i) {
  const el = document.createElement('div');
  el.className = 'gs-item';
  el.dataset.idx = String(i);
  if (item.badge) {
    const badge = document.createElement('span');
    badge.className = 'gs-badge';
    badge.textContent = item.badge;
    el.appendChild(badge);                 // 先挂徽标再挂文字：float:right 才靠得住
  }
  const label = document.createElement('div');
  label.className = 'gs-label';
  label.textContent = item.label || '';
  el.appendChild(label);
  if (item.sub) {
    const sub = document.createElement('div');
    sub.className = 'gs-sub';
    sub.textContent = item.sub;
    el.appendChild(sub);
  }
  el.title = [item.label, item.sub].filter(Boolean).join(' · ');
  return el;
}

/* 点选：鼠标点行、键盘回车都走这里；先收起再回调，回调里再改输入框也不会把列表顶回来 */
function pick(dd, idx) {
  const st = dd && dd._gs;
  const item = st && st.items[idx];
  if (!item) return false;
  hide(dd);
  if (st.pick) st.pick(item);
  return true;
}

/* 行点击只绑一次；重画只换内容，不重挂事件 */
function wire(dd) {
  if (wired.has(dd)) return;
  wired.add(dd);
  dd.addEventListener('mousedown', (event) => event.stopPropagation());
  dd.addEventListener('click', (event) => {
    const el = event.target.closest ? event.target.closest('.gs-item') : null;
    if (el) pick(dd, Number(el.dataset.idx));
  });
}

/* 键盘：↑↓ 换选中、回车执行（未选中时落首项）、Esc 收起。
   图谱是全屏画布，Esc 顺带关图是旧行为——这里 stopPropagation，收起列表算它自己那一档。
   聚焦 / 再点一下输入框时把上次的列表摊回来：二次查找不必重敲（只认缓存，不偷发请求）。 */
function bindKeys(input, dd) {
  if (!input || !dd || wired.has(input)) return;
  wired.add(input);
  input.addEventListener('focus', () => reopen(input, dd));
  input.addEventListener('click', () => reopen(input, dd));
  input.addEventListener('keydown', (event) => {
    const st = dd._gs;
    if (dd.style.display === 'none' || !st || !st.items.length) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      st.idx = st.idx < 0
        ? (step > 0 ? 0 : st.items.length - 1)
        : (st.idx + step + st.items.length) % st.items.length;
      paintActive(dd, st.idx);
      return;
    }
    if (event.key === 'Enter') {
      event.preventDefault();
      pick(dd, st.idx < 0 ? 0 : st.idx);
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      hide(dd);
    }
  });
}

function paintActive(dd, idx) {
  for (let i = 0; i < dd.children.length; i += 1) {
    dd.children[i].classList.toggle('on', i === idx);
  }
  const el = dd.children[idx];
  if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
}

/* 二次查找：输入框里还有词、列表也还在内存里，就原样摊开。
   缓存空了（上次真的没命中）就什么都不做，别弹一个空框出来。 */
function reopen(input, dd) {
  const st = dd._gs;
  if (!input.value.trim() || !st || !st.items.length) return;
  st.idx = -1;
  paintActive(dd, -1);
  dd.style.display = 'block';
}

G.gslist = { render, hide, bindKeys };
})(window.Garden);
