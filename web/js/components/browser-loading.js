window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 内置浏览器的加载页：宿主在等第一份文档时亮一下（建块前那一瞬顶在 .browser-stage 上，
   随后网页层掀上来盖住它；新标签加载中照常掀，压在应用页下面会让 Chromium 按不可见
   节流，见 app/platform/browser_loading.py）。宿主建新标签前会直接 eval 一次
   set(true, 目标地址)——建块要半秒，那半秒不能露出应用页里的旧占位；状态推送到达后
   由 browser-tabs.js 按 loading 列表续上/收掉；标签条上的转圈也跟着 loading 列表走。
   花与欢迎页同源（components/flower.js），动效见 css/brandflower.css 的 .bf-load。 */

let els = null;

function cache() {
  els = {
    box: document.getElementById('browserLoading'),
    flower: document.getElementById('bLoadingFlower'),
    site: document.getElementById('bLoadingHost'),
  };
  return !!els.box;
}

/* 目标站点：网页取主机名，本地文件取文件名（file:// 没有 host）。 */
function siteName(url) {
  try {
    const u = new URL(url);
    if (u.host) return u.host;
    return decodeURIComponent((u.pathname || '').split('/').pop() || '');
  } catch (err) {
    return '';
  }
}

function set(on, url) {
  if (!els && !cache()) return;
  if (!on) {
    els.box.hidden = true;
    return;
  }
  if (els.flower && !els.flower.firstChild && G.flower) {
    els.flower.innerHTML = G.flower.svg('bf-load');
  }
  if (els.site) els.site.textContent = siteName(url);
  els.box.hidden = false;
}

G.browserloading = { set };
})(window.Garden);
