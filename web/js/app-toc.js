window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右栏大纲跳转：定位正文里的标题并滚过去。

const shell = G.shell;

/* 大纲跳转：优先「序号 + slug」定位（同名标题不会跳错），文本匹配只作兜底。
   长文里懒加载图片后到会把内容挤偏，所以滚完再看一眼未完成的图，加载完补正一次。 */
function scrollToHeading(target) {
  const heads = Array.from(shell.dom.body.querySelectorAll('.md h1, .md h2, .md h3'));
  if (!heads.length) return;
  const want = typeof target === 'string' ? { text: target } : (target || {});
  const index = Number.isInteger(want.index) ? want.index : -1;
  let head = null;
  if (index >= 0 && heads[index]
      && (!want.slug || heads[index].id === want.slug || heads[index].textContent === want.text)) {
    head = heads[index];
  }
  if (!head && want.slug) head = heads.find((item) => item.id === want.slug) || null;
  if (!head && want.text) head = heads.find((item) => item.textContent === want.text) || null;
  if (!head) return;
  scrollBodyTo(head);
  settleAfterImages(head);
}

function scrollBodyTo(head) {
  const body = shell.dom.body;
  const offset = head.getBoundingClientRect().top - body.getBoundingClientRect().top
    + body.scrollTop - 8;
  body.scrollTop = Math.max(0, offset);
}

function settleAfterImages(head) {
  const body = shell.dom.body;
  const pending = Array.from(body.querySelectorAll('.md img')).filter((img) => !img.complete);
  if (!pending.length) return;
  let left = pending.length;
  const realign = () => {
    left -= 1;
    if (left <= 0) scrollBodyTo(head);
  };
  pending.forEach((img) => {
    img.addEventListener('load', realign, { once: true });
    img.addEventListener('error', realign, { once: true });
  });
  setTimeout(() => scrollBodyTo(head), 400);   // 兜底：缓存命中时不发 load 事件
}

G.apptoc = { scrollToHeading, scrollBodyTo, settleAfterImages };
})(window.Garden);
