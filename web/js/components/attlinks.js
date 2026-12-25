window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件文字链接 `[描述](附件引用)` 与正文图片的水合、点击打开。
//   - hydrate：正文渲染后收集 .md-attlink 与 .md-img[data-ref] 的去重 ref →
//     attachments_resolve_many 批量解析，打 .missing、把 id/suffix 写进 dataset；
//     seq 守卫防切节点竞态。
//   - open：missing → toast；图片 → lightbox（按解析出的 id）；其余 → G.attopen.open(id)
//     按 id 二次打开，杜绝重名二次歧义（方案 §3.2）。网页类附件由 attopen 交给内置
//     浏览器另开标签，其余后缀交系统程序。
//   - 右键（contextmenu）也在这里：附件链接上的右键出「打开 / 在资源管理器里定位 /
//     复制附件链接」三项，复用 attachmenu.quickItems；正文空白处不拦原生右键。
//   - 正文图片走**和附件列表同一套打开方式**（lightbox，同组可左右翻），不再
//     在新标签页里显示一张裸图。
//   - .md-filelink 是另一类：正文里写的本地绝对路径（`[原文](C:\...\x.html)`）。
//     网页走内置浏览器（hostOpen → 宿主另开标签），其他后缀交 open_path 给系统程序。

const { api } = G.api;
const { toast } = G.ui;

const seqByHost = new WeakMap();               // 每个容器各自计数：园丁对话与正文不会互抢
let hostEl = null;                             // 当前正文容器，图片连翻要靠它取同组

function bind(host) {
  hostEl = host;
  host.addEventListener('click', (event) => {
    const file = event.target.closest('.md-filelink');
    if (file) {
      event.preventDefault();
      openFile(file);
      return;
    }
    const link = event.target.closest('.md-attlink');
    if (link) {
      event.preventDefault();
      open(link);
      return;
    }
    const fig = event.target.closest('.md-img');
    if (!fig) return;
    if (event.target.tagName !== 'IMG' && event.target.tagName !== 'A') return;
    // 拦不下来（还没解析出 id）就放行，让它走 <a target=_blank> 的老路，别把图点死
    if (openImage(fig)) event.preventDefault();
  });
  /* 右键附件链接：附件栏那套菜单的前三项。只在命中链接时拦默认菜单——正文空白处的
     原生右键（复制、翻译）要留住，这也是 ctxmenu.js「正文区不 bind」的既有约定。 */
  host.addEventListener('contextmenu', (event) => {
    const link = event.target.closest('.md-attlink');
    if (!link) return;
    event.preventDefault();
    menu(link, event);
  });
  // 破图兜底：error 不冒泡，只能在捕获阶段听。文案必须区分「文件没了」和
  // 「文件在但读不出来」——只写一句「图片找不到」会把人引向「解析坏了」。
  host.addEventListener('error', (event) => {
    const img = event.target;
    if (!img || img.tagName !== 'IMG') return;
    const wrap = img.closest('.md-img, .att-item');
    if (!wrap || wrap.querySelector('.img-missing')) return;
    wrap.classList.add('img-dead');
    const tip = G.ui.el('span', 'img-missing', '图片找不到');
    wrap.appendChild(tip);
    explain(img.src, tip);
  }, true);
}

/* img 的 error 事件不给状态码，单独探一次（Range 只要 1 字节，别为报错再拉整张图）。 */
async function explain(src, tip) {
  try {
    const res = await fetch(src, { headers: { Range: 'bytes=0-0' } });
    if (res.status === 403) tip.textContent = '读不出来：系统拒绝当前账户读取';
    else if (res.status === 404) tip.textContent = '附件已不在（可能被移动或删除）';
    else if (res.ok) tip.textContent = '图片无法解码（文件可能损坏或是空文件）';
    else tip.textContent = `图片打不开（HTTP ${res.status}）`;
  } catch (err) { /* 探测本身失败就保留「图片找不到」，不打断渲染 */ }
}

/* 正文图片点击：按解析出的 id 交给 lightbox，同节点所有图片作为一个组（可 ←→ 翻）。
   返回 true = 已接管这次点击。 */
function openImage(fig) {
  const img = fig.querySelector('img');
  if (!img || !img.dataset.attid || !G.lightbox || !hostEl) return false;
  const all = Array.from(hostEl.querySelectorAll('.md-img img[data-attid]'));
  const at = all.indexOf(img);
  if (at < 0) return false;
  G.lightbox.open(all.map((im) => ({ id: im.dataset.attid, name: im.dataset.ref || '' })), at);
  return true;
}

/* 扩展名：优先用后端回的 suffix；后端若是老版本没这个字段，就从 name/path 里取。
   缺了它 isImage('') 恒为假 → 图片被当成普通文件交给系统 → 弹「选择一个应用」。 */
function suffixOf(info) {
  if (info.suffix) return info.suffix;
  const n = info.name || info.path || '';
  const dot = n.lastIndexOf('.');
  return dot > 0 ? n.slice(dot + 1).toLowerCase() : '';
}

/* 后端按归一后的相对路径回键（反斜杠转正斜杠、去首尾斜杠），而 data-att 保留正文原样
   —— 老笔记里有 9 条用反斜杠写法。查表时两种形态都试一遍，别把能解析的说成「不存在」。 */
function pick(map, ref) {
  if (!ref) return null;
  const alt = ref.replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  return map[ref] || map[alt] || null;
}

/* 正文渲染完成后调用：收集去重 ref 批量解析（链接 + 图片一起，一趟请求）。
   nodeId 用于 prefer 当前笔记附件。 */
async function hydrate(bodyEl, nodeId) {
  if (!bodyEl) return;
  const links = Array.from(bodyEl.querySelectorAll('.md-attlink'));
  const imgs = Array.from(bodyEl.querySelectorAll('.md-img img[data-ref]'));
  const refs = [];
  const seen = new Set();
  const push = (ref) => {
    if (!ref || seen.has(ref)) return;
    seen.add(ref);
    refs.push(ref);
  };
  for (const a of links) push(a.dataset.att || '');
  for (const im of imgs) push(im.dataset.ref || '');
  if (!refs.length) return;
  const my = (seqByHost.get(bodyEl) || 0) + 1;
  seqByHost.set(bodyEl, my);
  let resolved = {};
  try {
    const res = await api.attachmentsResolveMany(refs, nodeId);
    resolved = (res && res.items) || {};
  } catch (err) {
    return;                                    // 解析服务不可用就保持原样，不打扰正文
  }
  if (seqByHost.get(bodyEl) !== my) return;    // 同一容器里已有更新的解析，别把旧结果贴回去
  for (const a of links) {
    const info = pick(resolved, a.dataset.att || '');
    if (!info || !info.id) {
      a.classList.add('missing');
      continue;
    }
    a.dataset.attid = info.id;
    a.dataset.attname = info.name || '';       // 右键「复制附件链接」要用真实文件名，不是别名
    a.dataset.suffix = suffixOf(info);
    a.classList.remove('missing');             // 同一块 DOM 再解析一次时，别留着上一次的红字
    if (info.ambiguous) a.classList.add('ambiguous');
  }
  for (const im of imgs) {
    const info = pick(resolved, im.dataset.ref || '');
    if (info && info.id) im.dataset.attid = info.id;   // 拿不到就保留 <a> 原行为
  }
}

/* 点击 .md-attlink：按 dataset 里已解析的 id 二次打开。 */
function open(link) {
  if (!link) return;
  if (link.classList.contains('missing')) {
    toast('附件不存在');
    return;
  }
  const id = link.dataset.attid;
  const suffix = link.dataset.suffix || '';
  if (!id) {
    toast('附件还没解析出来，稍后再点');
    return;
  }
  if (G.markdownMedia.isImage(suffix) && G.lightbox) {
    G.lightbox.open([{ id, name: link.textContent || '' }], 0);
    return;
  }
  G.attopen.open(id, suffix);
}

/* 正文附件链接的右键菜单：复用附件栏的「打开 / 在资源管理器里定位 / 复制附件链接」，
   其余写操作一概不给（见 attachmenu.quickItems 的说明）。
   没解析出 id / 标记了 missing 时不要装作能用：三项都点不动比点了没反应清楚。 */
function menu(link, event) {
  const x = event.clientX;
  const y = event.clientY;
  if (link.classList.contains('missing')) {
    return G.ctxmenu.open([{ label: '附件不存在', disabled: true,
      why: '可能被删除或改名了，正文里这条引用已经断掉' }], x, y);
  }
  if (!link.dataset.attid) {
    return G.ctxmenu.open([{ label: '附件还没解析出来', disabled: true,
      why: '稍等一下再右键（解析请求还没回来）' }], x, y);
  }
  const item = { id: link.dataset.attid, name: nameOf(link) };
  G.ctxmenu.open(G.attachmenu.quickItems(item, () => open(link)), x, y);
}

/* 复制链接要一个名字：优先用解析回来的真实文件名（正文里写的可能是别名），
   没有才退回链接文字、再退回引用末段。 */
function nameOf(link) {
  const real = (link.dataset.attname || '').trim();
  if (real) return real;
  const text = (link.textContent || '').trim();
  if (text) return text;
  const ref = (link.dataset.att || '').trim();
  return ref.split(/[\\/]/).pop() || '';
}

/* 正文里的本地文件链接 `[原文](C:\...\x.html)`：
   网页交给内置浏览器（另开标签，不出窗口），Markdown 交给预览页（同一个内置浏览器，
   但地址要后端拼），其余交系统默认程序。
   走 hostOpen 而不是 location/file:// —— 应用页是 http 文档，自己跳 file:// 会被拦。 */
const PAGE_SUFFIX = { html: 1, htm: 1, xhtml: 1, shtml: 1 };
const MD_SUFFIX = { md: 1, markdown: 1 };

function openFile(link) {
  const path = link.dataset.file || '';
  if (!path) return;
  const suffix = link.dataset.suffix || '';
  if (MD_SUFFIX[suffix]) {
    openMarkdown(path);
    return;
  }
  if (PAGE_SUFFIX[suffix]) {
    if (typeof window.hostOpen !== 'function') {
      toast('打开网页要在窗口模式里（内置浏览器没起）');
      return;
    }
    window.hostOpen(toFileUrl(path));
    return;
  }
  api.openPath(path).catch((err) => {
    toast((err && err.message) || '打不开这个文件');
  });
}

/* Markdown：后端把路径拼成 `/preview?p=...`（Chromium 不会渲染 .md，直接 file://
   只能看到一屏纯文本），前端补 origin 后交给宿主另开标签。
   没有内置浏览器（Edge 应用窗口 / 普通浏览器）就照旧交系统程序——Typora 之类的
   编辑器比「点不开」有用。 */
function openMarkdown(path) {
  const inApp = typeof window.hostOpen === 'function';
  api.openPath(path, inApp).then((res) => {
    if (inApp && res && res.web_url) window.hostOpen(G.attopen.absUrl(res.web_url));
  }).catch((err) => {
    toast((err && err.message) || '打不开这个文件');
  });
}

/* 磁盘路径 → file:// URL。中文要编码，但 # 不能被当成锚点（encodeURI 不管它）。 */
function toFileUrl(path) {
  const norm = String(path).replace(/\\/g, '/');
  const abs = /^[a-zA-Z]:/.test(norm) ? '/' + norm : norm;
  return 'file://' + encodeURI(abs).replace(/#/g, '%23');
}

G.attlinks = { bind, hydrate, open, openFile, openImage, toFileUrl, menu };
})(window.Garden);
