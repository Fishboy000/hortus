window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 品牌像素花：造型与动效都在 css/brandflower.css，这里只有那串 SVG。
   欢迎页（views/welcome.js）与内置浏览器的加载页共用这一份——坐标、比例都是
   实测值，⛔ 不要各写一套（理由见 css/brandflower.css 文件头）。

   尺寸 / 配色由 CSS 的 .flower 决定；`extra` 再多挂一个动效 class（如 bf-load）。 */
const SVG = '<svg class="flower bf-b" viewBox="0 0 116 155" aria-hidden="true">'
  + '<rect class="p1" x="48" y="0" width="20" height="20" rx="4" style="--d:0;--row:4"/>'
  + '<rect class="p1" x="24" y="24" width="20" height="20" rx="4" style="--d:2;--row:3"/>'
  + '<rect class="p2" x="48" y="24" width="20" height="20" rx="4" style="--d:1;--row:3"/>'
  + '<rect class="p1" x="72" y="24" width="20" height="20" rx="4" style="--d:2;--row:3"/>'
  + '<rect class="p1" x="0" y="48" width="20" height="20" rx="4" style="--d:2;--row:2"/>'
  + '<rect class="p2" x="24" y="48" width="20" height="20" rx="4" style="--d:1;--row:2"/>'
  + '<rect class="p2" x="48" y="48" width="20" height="20" rx="4" style="--d:0;--row:2"/>'
  + '<rect class="p2" x="72" y="48" width="20" height="20" rx="4" style="--d:1;--row:2"/>'
  + '<rect class="p1" x="96" y="48" width="20" height="20" rx="4" style="--d:2;--row:2"/>'
  + '<rect class="p1" x="24" y="72" width="20" height="20" rx="4" style="--d:2;--row:1"/>'
  + '<rect class="p2" x="48" y="72" width="20" height="20" rx="4" style="--d:1;--row:1"/>'
  + '<rect class="p1" x="72" y="72" width="20" height="20" rx="4" style="--d:1;--row:1"/>'
  + '<rect class="p1" x="48" y="96" width="20" height="20" rx="4" style="--d:2;--row:0"/>'
  + '<path class="bf-stem" d="M57.5 116C57.5 133.5 75.4 147.5 75.4 149.5" pathLength="1"/>'
  + '<path class="bf-leaf bf-l1" d="M56.6 130.5Q50.5 120.2 39.9 125.7Q46 136 56.6 130.5Z"/>'
  + '<path class="bf-leaf bf-l2" d="M72.5 141Q83.5 145.8 89.1 135.2Q78.1 130.4 72.5 141Z"/>'
  + '</svg>';

function svg(extra) {
  return extra ? SVG.replace('class="flower bf-b"', `class="flower bf-b ${extra}"`) : SVG;
}

G.flower = { svg };
})(window.Garden);
