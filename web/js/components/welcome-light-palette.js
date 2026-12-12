window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* 欢迎页光影的「主题 + 底色」：只负责回答两件事——现在是明还是暗、主区底色到底是什么。
   底色只有一个来源：当前主题的 --bg。三级解析，越往后越"可靠但越贵"：
   ① 令牌字面量（平常就是 #f6f6f4）；② body 的计算色（浏览器已经把 --bg 解析成
   rgb()，所以将来改成 color-mix / oklch 也读得出来）；③ 主区自身的计算色（上一次
   写进 inline 的好值）。全部失败返回空串，由调用方走"不画、不染色"的降级——
   这样 JS 里不再需要第二份硬编码默认色（那正是文档禁止的"两处默认"）。 */

const TRANSPARENT = /^rgba?\(\s*[\d.]+\s*[,\s]\s*[\d.]+\s*[,\s]\s*[\d.]+\s*(?:[,\s/]\s*0\s*)\)$/;

function theme() {
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
}

/* #rrggbb / rgb() / rgba() / transparent → #rrggbb；认不出返回空串。 */
function toHex(value) {
  const raw = String(value || '').trim().toLowerCase();
  if (raw === 'transparent' || TRANSPARENT.test(raw)) return '';
  if (/^#[0-9a-f]{6}$/.test(raw)) return raw;
  const match = /^rgba?\(([^)]+)\)$/.exec(raw);
  if (!match) return '';
  const parts = match[1].split(/[\s,/]+/).filter(Boolean).map(Number);
  if (parts.length < 3 || !parts.slice(0, 3).every(Number.isFinite)) return '';
  return `#${parts.slice(0, 3)
    .map((n) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, '0')).join('')}`;
}

/* host 是可选的第四级：只用于在令牌与 body 都读不出时，沿用上一次写进 inline 的好值。 */
function background(host) {
  const root = document.documentElement;
  return toHex(getComputedStyle(root).getPropertyValue('--bg'))
    || toHex(getComputedStyle(document.body).backgroundColor)
    || (host ? toHex(getComputedStyle(host).backgroundColor) : '')
    || '';
}

G.welcomeLightPalette = { theme, toHex, background };
})(window.Garden);
