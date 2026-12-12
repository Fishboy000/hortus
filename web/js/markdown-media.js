window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件引用 → 可加载的 URL。页面上唯一允许的图片来源是后端 attachments 目录
// （用户 2026-10-28 拍板：只允许 data/attachments 内）。
//
// 认这几种写法（v1 正文里都存在）：
//   https://…                     外部图片，直连
//   attachment://att_xxx          标准附件引用
//   att_xxx                       裸 id
//   日常琐记/xxx/蝴蝶.jpg          记录里的相对路径
//   蝴蝶.jpg                       仅文件名（后端按全库唯一性判定）

const ATTACH_REF = '/attachment/ref?p=';
const ATTACH_ID = '/attachment/';

function isRemote(ref) {
  return /^(https?:)?\/\//i.test(ref || '');
}

// 正文里的写法五花八门（实测）：`attachments/日常琐记\缸中小世界\x.jpeg`、
// 反斜杠分隔、带 attachments/ 前缀。这里统一归一，再交给后端解析。
function normalizeRef(ref) {
  let out = (ref || '').trim().replace(/\\/g, '/');
  if (out.startsWith('./')) out = out.slice(2);
  if (out.startsWith('attachments/')) out = out.slice('attachments/'.length);
  return out;
}

function imageSrc(ref) {
  const raw = normalizeRef(ref);
  if (!raw) return '';
  if (isRemote(raw)) return raw;
  if (raw.startsWith('attachment://')) return ATTACH_ID + encodeURIComponent(raw.slice(13));
  if (/^att_[A-Za-z0-9]+$/.test(raw)) return ATTACH_ID + encodeURIComponent(raw);
  return ATTACH_REF + encodeURIComponent(raw);
}

/* 附件卡片用：图片内嵌、视频给播放器、其余给下载链接 */
function isImage(suffix) {
  return ['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'svg'].includes((suffix || '').toLowerCase());
}

function isVideo(suffix) {
  return ['mp4', 'webm', 'ogg', 'mov', 'avi', 'mkv'].includes((suffix || '').toLowerCase());
}

/* 附件文字链接 / 图片的 markdown 文本生成（插入附件、复制附件链接共用）。
   label 不能含 ]（会提前闭合方括号），dest 不能含 )（会提前闭合圆括号）。
   name 含 ] 时 label 用 ) 替换；name 含 ) 或为空 / 纯空白时 dest 退回 attachment://id，
   避免产出 []() 这种无意义串。空格在 label 与 dest 里都安全（后端扫描口径已支持）。 */
function linkText(name, id) {
  const n = (name || '').trim();
  const label = n.replace(/]/g, ')') || '(未命名附件)';
  const ref = (!n || /\)/.test(n)) ? `attachment://${id}` : n;
  return `[${label}](${ref})`;
}

function imageText(name, id) {
  const n = (name || '').trim();
  const ref = (!n || /\)/.test(n)) ? `attachment://${id}` : n;
  return `![](${ref})`;
}

G.markdownMedia = { imageSrc, normalizeRef, isRemote, isImage, isVideo, linkText, imageText };
})(window.Garden);
