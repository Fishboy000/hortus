window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件「打开」的最后一跳，四个入口共用：附件栏、附件卡片、树内附件行、正文附件链接。
//
// 网页类（html/htm/xhtml/shtml）在内置浏览器里另开一个标签；其余后缀仍交后端拉起
// 系统默认程序。图片不走这里——它们有自己的 lightbox（同组可左右翻），在上层分流。
//
// 为什么地址要问后端：界面只有附件 id，真实落盘路径只有后端知道（改过名、被搬到别的
// 节点、同名文件散在不同目录都会变）。前端只上报一件事——我这边有没有内置浏览器
// （in_app），后端据此决定回 web_url 还是直接启动外部程序。
//
// hostOpen 是宿主 bindjs 注进来的，**只有 `main.py --window` 有**：Edge 应用窗口与
// 普通浏览器都拿不到。所以每次调用现查 typeof，别在模块顶部缓存——那个值在窗口
// 模式下也是页面加载完之后才注入的，缓存下来就是恒 undefined。

/* 打开一个附件。返回后端回执（或 null）。
   call() 已经把失败原因 toast 过（拒绝访问 / 操作太快了），这里不再弹第二遍。 */
async function open(ref, suffix) {
  // 白板 .canvas 不走「外部程序 / 预览框架」：它要接管正文区，直接转给白板入口。
  // 后缀由四个调用点传（他们手里有 item.suffix），没传才问后端，避免每次点击多一次请求。
  const ext = String(suffix || '').toLowerCase().replace(/^\./, '');
  if (ext === 'canvas' || (!suffix && /\.canvas$/i.test(ref))) {
    return G.whiteboard ? G.whiteboard.openFromAttachment(ref) : null;
  }
  const inApp = typeof window.hostOpen === 'function';
  if (!suffix && G.api && G.api.api.attachmentsResolve) {
    const info = await G.api.api.attachmentsResolve(ref).catch(() => null);
    if (info && String(info.name || '').toLowerCase().endsWith('.canvas')) {
      return G.whiteboard ? G.whiteboard.openFromAttachment(ref) : null;
    }
  }
  let res = null;
  try {
    res = await G.api.api.attachmentsOpen(ref, inApp);
  } catch (err) {
    return null;
  }
  if (res && res.web_url && inApp) window.hostOpen(absUrl(res.web_url));
  return res;
}

/* 后端回的地址可能是相对的（`/preview?p=...`）：http 端口是启动时系统分配的
   （配置里 port=0，还会绕开浏览器的封禁端口），后端并不知道自己挂在哪个端口上，
   只有前端补得出整条 URL。file:// 与 http(s):// 原样放行。 */
function absUrl(url) {
  const u = String(url || '');
  if (!u) return '';
  if (/^[a-z][a-z0-9+.-]*:/i.test(u)) return u;
  return location.origin + (u.charAt(0) === '/' ? u : '/' + u);
}

G.attopen = { open, absUrl };
})(window.Garden);
