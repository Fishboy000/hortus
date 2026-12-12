/* 首帧主题：必须在 index.html 第一个 <link rel=stylesheet> 之前同步加载。
   主文档 CSP 是 script-src 'self'，不能像预览页那样内联脚本；而外链 CSS 到达前
   浏览器会先按默认白铺一帧，深色主题那道光就是「闪白」。这里只同步读主题偏好
   设到根节点，底色由紧随其后的内联 <style> 按 data-theme 给出；tokens.css 到达
   后 --bg 接管，主题切换时两条规则自动跟着换，无需清理内联样式。 */
(function () {
  var root = document.documentElement;
  var saved = '';
  try { saved = localStorage.getItem('dg-theme') || ''; } catch (err) { /* 存储被禁：按默认 */ }
  root.setAttribute('data-theme', saved === 'dark' ? 'dark' : 'light');
})();
