/* 园丁对话里的长列表：超过 5 项的列表自动套一个可展开、可滚动的框。
   收起时显示 5 项，展开后显示 10 项；两种状态都能在框内滚动看完所有条目。
   高度按实际条目的布局算，不写死像素，换行多也不会露半条。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el } = G.ui;
const K = G.gardenerKit;

const COLLAPSED = 5;
const EXPANDED = 10;

function enhance(box) {
  const lists = Array.from(box.querySelectorAll('ul, ol'))
    .filter((list) => !list.parentElement.closest('ul, ol'));
  for (const list of lists) {
    const count = directItems(list).length;
    if (count > COLLAPSED) wrap(list, count);
  }
}

function directItems(list) {
  return Array.from(list.children).filter((node) => node.tagName === 'LI');
}

function wrap(list, count) {
  const section = el('div', 'gd-listbox');
  const scroll = el('div', 'gd-list-scroll');
  list.parentNode.insertBefore(section, list);
  scroll.appendChild(list);
  section.appendChild(scroll);

  const toggle = el('button', 'gd-list-toggle');
  toggle.type = 'button';
  toggle.setAttribute('aria-expanded', 'false');
  section.appendChild(toggle);

  const state = { expanded: false, count, collapsedHeight: 0, expandedHeight: 0 };
  toggle.addEventListener('click', () => {
    state.expanded = !state.expanded;
    apply(section, scroll, toggle, state);
  });
  apply(section, scroll, toggle, state);
  measureLater(section, scroll, toggle, state);
  watchLayout(section, scroll, toggle, state);
}

/* 历史区默认收起（display:none）时量不到高度；等它真正显示出来再补量一次 */
function watchLayout(section, scroll, toggle, state) {
  if (typeof ResizeObserver !== 'function') return;
  const list = scroll.firstElementChild;
  if (!list) return;
  const observer = new ResizeObserver(() => {
    if (!list.clientHeight) return;
    measure(scroll, state);
    apply(section, scroll, toggle, state);
  });
  observer.observe(list);
}

function measureLater(section, scroll, toggle, state, tries = 4) {
  requestAnimationFrame(() => {
    if (!scroll.isConnected && tries > 0) {
      measureLater(section, scroll, toggle, state, tries - 1);
      return;
    }
    measure(scroll, state);
    apply(section, scroll, toggle, state);
  });
}

/* 第 n 条底边到容器顶边的距离：含条目间距与换行，正好露出 n 条 */
function heightOf(scroll, rows, n) {
  if (!rows.length) return 0;
  const end = rows[Math.min(n, rows.length) - 1];
  return Math.ceil(end.getBoundingClientRect().bottom - scroll.getBoundingClientRect().top);
}

function measure(scroll, state) {
  const list = scroll.firstElementChild;
  const rows = list ? directItems(list) : [];
  if (!rows.length) return;
  scroll.scrollTop = 0;
  state.collapsedHeight = heightOf(scroll, rows, COLLAPSED);
  state.expandedHeight = heightOf(scroll, rows, EXPANDED);
}

function apply(section, scroll, toggle, state) {
  const height = state.expanded ? state.expandedHeight : state.collapsedHeight;
  scroll.style.maxHeight = height ? `${height}px` : '';
  section.classList.toggle('expanded', state.expanded);
  toggle.setAttribute('aria-expanded', state.expanded ? 'true' : 'false');
  toggle.textContent = `${state.expanded ? '收起列表' : '展开列表'} · 共 ${state.count} 项`;
}

K.listbox = { enhance };
})(window.Garden);
