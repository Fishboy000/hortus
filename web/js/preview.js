/* Markdown 预览页：内置浏览器打开本地 .md 时看到的那一页。
   内容由后端塞在 #doc-src 的 JSON 里（不直接拼进 HTML——原文里的 </script> 会提前
   闭合脚本块，把后半篇当 HTML 执行），排版复用正文那份 markdown.js + css/markdown.css。

   这一页**不加载 api.js / store.js / 任何应用模块**：它只负责渲染，后端没起来时
   也得能看见东西。所以主题、字号这些偏好自己从 localStorage 读（同源，读得到）。 */
(function () {
'use strict';

const THEME_KEY = 'dg-theme';
const ACCENT_KEY = 'dg-accent';
const FONT_KEY = 'dg-font';
const MD_LINK = /\.(?:md|markdown)$/i;

function read(key) {
  try {
    return localStorage.getItem(key) || '';
  } catch (err) {
    return '';                       // 隐私模式 / 存储被禁：用回默认，不因为偏好读不到就不渲染
  }
}

/* 主题跟正文区一套变量（css/tokens.css 的 [data-theme]）：同一篇笔记在正文里
   是什么样，在预览页就该是什么样。默认值也照 app-shell.js —— 空就是 light，
   **不跟随系统**：应用本身不跟系统，预览页跟系统就会出现「正文浅色、预览深色」。
   首帧那段内联脚本（http_preview.py::_BOOT_THEME）用的是同一条规则。 */
function applyTheme() {
  const root = document.documentElement;
  root.dataset.theme = read(THEME_KEY) === 'dark' ? 'dark' : 'light';
  root.style.colorScheme = root.dataset.theme;
  const accent = read(ACCENT_KEY);
  if (accent) root.dataset.accent = accent;
  const font = Number(read(FONT_KEY));
  if (font > 0) root.style.setProperty('--doc-font', `${font}px`);
}

function payload() {
  const node = document.getElementById('doc-src');
  if (!node) return {};
  try {
    return JSON.parse(node.textContent || '{}') || {};
  } catch (err) {
    return {};                       // 兜底：至少还剩后端那条错误提示，不要把整页弄白
  }
}

/* 本地文件链接：另一篇 .md 就地换（同页导航，不叠一层标签，返回键就能回去）；
   其它后缀在预览页里开不了（没有宿主、没有 api），保持不动。 */
function onClick(event) {
  const link = event.target.closest('.md-filelink');
  if (!link) return;
  const file = link.dataset.file || '';
  if (!MD_LINK.test(file)) return;
  event.preventDefault();
  location.href = `/preview?p=${encodeURIComponent(file)}`;
}

function boot() {
  applyTheme();
  const data = payload();
  if (data.name) document.title = data.name;
  const doc = document.getElementById('doc');
  if (!doc) return;
  if (!window.Garden || !window.Garden.markdown) {
    doc.textContent = data.text || '';        // 渲染器没加载上时退回纯文本，别显示空白
    return;
  }
  doc.innerHTML = window.Garden.markdown.renderMarkdown(data.text || '');
  doc.addEventListener('click', onClick);
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();
})();
