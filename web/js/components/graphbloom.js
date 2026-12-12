window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 图谱加载态：一朵像素花按「长出来 → 停住 → 收起 → 空一拍」循环（brandflower.css 的 .bf-load：
   2.2s 一轮，前 12% 茎 → 叶 → 花瓣自下而上长成，保持到 66%，之后自下而上淡掉）。
   首开要拉 d3（280KB）+ 后端数据 + 力导收敛，三到六秒里画布是纯黑的，看着像没反应。
   花与欢迎页同源（G.flower.svg），不另画一套像素。

   UI 只有三行代码量，单独成文件是因为 views/graph.js 贴着 400 行红线。 */

let box = null;

function node() {
  if (box) return box;
  box = document.getElementById('gvBloom');
  if (box && !box.dataset.seeded) {
    box.dataset.seeded = '1';
    box.innerHTML = G.flower.svg('bf-load') + '<span class="gv-bloom-tip">正在生长…</span>';
  }
  return box;
}

function show(text) {
  const el = node();
  if (!el) return;
  const tip = el.querySelector('.gv-bloom-tip');
  if (tip && text) tip.textContent = text;
  el.hidden = false;
}

function hide() {
  const el = node();
  if (el) el.hidden = true;
}

/* 包一层异步：请求失败也要收起花，否则错误提示浮在一片「正在生长」上 */
function wrap(promise) {
  show();
  return promise.then(
    (value) => { hide(); return value; },
    (err) => { hide(); throw err; },
  );
}

G.graphbloom = { show, hide, wrap };
})(window.Garden);
