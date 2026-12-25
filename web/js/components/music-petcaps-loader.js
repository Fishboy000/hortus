window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐扩展给桌宠的按需能力装载器。
   必须是外部文件：主文档 CSP 是 script-src 'self'、不含 unsafe-inline，
   内联 <script> 会被浏览器整段拒绝（11-29 踩过：改成内联软装载后音乐直接没接入）。
   fetch(ext/index.json) 走 connect-src 'self'，是允许的。
   整块摘掉 web/ext/music 后清单里没有 music，五条脚本就不注入 —— 零 404、零报错；
   能力对象运行时查 G.petcaps、花瓣注册触发 onChange 重画，故晚到也生效。 */

function loadMusicPetCaps() {
  ['pet-bridge.js', 'pet-music-mode.js', 'pet-track-pick.js', 'pet-petal.js',
    'pet-music-dance.js'].forEach(function (name) {
    var s = document.createElement('script');
    s.src = 'ext/music/' + name;
    s.async = false;                   // 五份有依赖顺序：bridge → mode → 选队列 → petal → 听歌反应
    document.head.appendChild(s);
  });
}

fetch('ext/index.json', { cache: 'no-store' })
  .then(function (r) { return r.ok ? r.json() : null; })
  .then(function (data) {
    var tools = (data && data.tools) || [];
    if (tools.some(function (t) { return t && t.id === 'music'; })) loadMusicPetCaps();
  })
  .catch(function () { /* 清单读不到就不装扩展，主体功能照常 */ });
})(window.Garden);
