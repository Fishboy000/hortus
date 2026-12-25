/* 首帧主题：必须在 index.html 第一个 <link rel=stylesheet> 之前同步加载。
   主文档 CSP 是 script-src 'self'，不能像预览页那样内联脚本；而外链 CSS 到达前
   浏览器会先按默认白铺一帧，深色主题那道光就是「闪白」。这里只同步读主题偏好
   设到根节点，底色由紧随其后的内联 <style> 按 data-theme 给出；tokens.css 到达
   后 --bg 接管，主题切换时两条规则自动跟着换，无需清理内联样式。 */
(function () {
  var root = document.documentElement;
  function queryParam(name) {
    try {
      var m = new RegExp('(?:^|[?&])' + name + '=([^&]*)').exec(location.search || '');
      return m ? decodeURIComponent(m[1]) : '';
    } catch (err) { return ''; }
  }
  /* 首帧主题三个来源，优先级从高到低：
     1) 启动 URL 的 ?theme=...：进程启动时从库里 settings.theme 读出，最权威；
     2) 安卓原生壳上次缓存的主题（HortusNative.bootTheme）：WebView 每次换随机端口，
        localStorage 按 origin 隔离，重新打开时经常读不到上次的 dg-theme；
     3) localStorage：桌面浏览器 / 本地服务同端口时仍可用。 */
  var fromUrl = queryParam('theme');
  var fromNative = '';
  try {
    if (window.HortusNative && typeof window.HortusNative.bootTheme === 'function') {
      fromNative = String(window.HortusNative.bootTheme() || '');
    }
  } catch (err) { /* 浏览器里没有原生桥：跳过 */ }
  var saved = '';
  try { saved = localStorage.getItem('dg-theme') || ''; } catch (err) { /* 存储被禁：按默认 */ }
  var theme = 'light';
  if (fromUrl === 'dark' || fromUrl === 'light') theme = fromUrl;
  else if (fromNative === 'dark' || fromNative === 'light') theme = fromNative;
  else if (saved === 'dark') theme = 'dark';
  root.setAttribute('data-theme', theme);
  /* 主题包二个来源，优先级：1) 启动 URL ?accent=...（手机端从库里读出，随机端口
     下也能首帧到位）；2) localStorage['dg-accent']。历史 tone 值（purple / cyan / gold）
     与非法值一律回落默认包峡湾，与 app-shell.js 同口径。 */
  var PACKS = ['fjord', 'paper', 'broadsheet'];
  var packFromUrl = queryParam('accent');
  var pack = '';
  if (PACKS.indexOf(packFromUrl) >= 0) pack = packFromUrl;
  else {
    try { pack = localStorage.getItem('dg-accent') || ''; } catch (err) { /* 存储被禁：按默认 */ }
  }
  if (PACKS.indexOf(pack) < 0) pack = 'fjord';
  root.setAttribute('data-accent', pack);
  /* 宿主标记：安卓壳加载的是 index.html?host=mobile（见 app/mobile_entry.py::start）。
     和主题一样在首帧同步挂上，css/mobile.css 的选择器才不会先闪一下桌面布局。 */
  try {
    if (/(?:^|[?&])host=mobile(?:&|$)/.test(location.search || '')) {
      root.setAttribute('data-host', 'mobile');
      /* 手机端不做登录锁：index.html 上默认带 data-locked，这里首帧摘掉，
         页面直接出主界面（门禁元素由 css/mobile.css 藏、js/components/login-gate.js 早退）。 */
      root.removeAttribute('data-locked');
    }
  } catch (err) { /* 读不到查询串：按桌面处理 */ }
})();
