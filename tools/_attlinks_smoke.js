/* attlinks 的冒烟测试：正文图片也要跟附件列表走同一套打开方式。
 *
 * 没有真 DOM，用最小 stub 只撑住 attlinks.js 用到的那几个成员
 * （querySelectorAll / dataset / classList / closest / addEventListener）。
 * 验五件事，都是改这里时最容易静默坏掉的：
 *   1. hydrate 的 refs 必须**同时**包含 .md-attlink 和 .md-img[data-ref]，且去重；
 *   2. 解析结果要回填到 img.dataset.attid（没这个 id，点图就退化成新标签页裸图）；
 *   3. 点正文图片 → lightbox.open(同组, 当前下标)，不再让 <a> 跳走；
 *   4. 图片链接点开必须进 lightbox，**不能**交给系统（否则 Windows 弹「选择一个应用」）；
 *   5. 边界：归一后的回键、大小写扩展名、无扩展名、解析失败 / 未命中 / 切节点竞态。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
let failed = 0;

function ok(name, cond, extra) {
  if (cond) {
    console.log('ok   ' + name);
  } else {
    failed += 1;
    console.log('FAIL ' + name + (extra ? '  → ' + extra : ''));
  }
}

function el(tag, ds) {
  const node = {
    tagName: tag,
    dataset: Object.assign({}, ds || {}),
    classList: {
      _s: new Set(),
      add(c) { this._s.add(c); },
      remove(c) { this._s.delete(c); },
      contains(c) { return this._s.has(c); },
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },
    contains() { return false; },
    appendChild() {},
    addEventListener() {},
  };
  return node;
}

/* 后端 _shape 里 name/path 的个别边界：按 ref 覆盖返回体，其余走默认 */
const OVERRIDE = {
  日出: { name: '', path: 'F:/照片/日出.JPG' },     // 只有 path 能取扩展名
  无名: { name: 'README', path: '' },               // 压根没有扩展名
};
const ABSENT = new Set(['早就删了.jpg']);           // 后端解析不到（字典里没有这条）

const calls = [];
const opened = [];                       // 交给系统打开（os.startfile）的记录
const toasts = [];
const queue = [];                        // 手动模式：挂起的请求，按入队顺序放行
let manual = false;
let hostOpened = [];                     // 宿主另开标签的记录（window.hostOpen）
let inAppFlags = [];                     // 每次 attachments_open 上报的 in_app
let reply = {};                          // attachments_open 的回执（默认空壳 = 非网页）
let pathCalls = [];                      // 每次 open_path 的记录（正文里的本地文件链接）
let pathReply = { opened: true };        // open_path 的回执（默认不带 web_url = 交系统程序）
const IMAGES = ['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'svg'];
const ORIGIN = 'http://127.0.0.1:51234';
const sandbox = {
  window: {},
  console,
  // attopen.absUrl 靠它补协议与端口：后端只知道相对路径（端口是启动时系统分配的）
  location: { origin: ORIGIN },
  fetch: async () => ({ ok: true, status: 200, headers: { get: () => null } }),
};
sandbox.window.Garden = {
  api: {
    api: {
      // 故意**不回 suffix**，模拟老后端：前端必须自己从 name/path 里取，
      // 否则 isImage('') 恒假 → 图片被丢给系统 → 弹「选择一个应用」。
      // 回键照抄后端 normalize_rel：反斜杠转正斜杠、去首尾斜杠——查表口径必须一致。
      attachmentsResolveMany: async (refs, nodeId) => {
        calls.push({ refs: refs.slice(), nodeId });
        const items = {};
        for (const r of refs) {
          if (ABSENT.has(r)) continue;               // 解析不到的就是字典里没这个键
          const key = String(r).replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
          items[key] = Object.assign(
            { id: 'att_' + String(r.length).padStart(2, '0'), name: r, ambiguous: false, state: 'ok' },
            OVERRIDE[r] || {},
          );
        }
        if (manual) return new Promise((res) => queue.push({ refs, nodeId, res: () => res({ items }) }));
        return { items };
      },
      attachmentsOpen: async (ref, inApp) => {
        opened.push(ref);
        inAppFlags.push(inApp);
        return reply;
      },
      openPath: async (p, inApp) => {
        pathCalls.push({ path: p, inApp });
        return pathReply;
      },
    },
  },
  ui: { toast(msg) { toasts.push(msg); }, el() {} },
  lightbox: { open(items, at) { sandbox.opened = { items, at }; } },
  // 真判断，不用 () => true：分支走错正是这次要抓的 bug
  markdownMedia: { isImage: (s) => IMAGES.includes(String(s || '').toLowerCase()) },
};
sandbox.Garden = sandbox.window.Garden;

vm.createContext(sandbox);
// attlinks 的「打开」现在统一走 G.attopen（网页进内置浏览器标签、其余交系统程序），
// 所以这两个文件要一起装进来——少装一个，点附件那条链路就整段是 undefined。
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web/js/components/attopen.js'), 'utf8'),
  sandbox, { filename: 'attopen.js' });
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web/js/components/attlinks.js'), 'utf8'),
  sandbox, { filename: 'attlinks.js' });
const links = sandbox.window.Garden.attlinks;
const attopen = sandbox.window.Garden.attopen;

// ---- 造正文：1 个文字链接 + 2 张同 ref 的图（去重要覆盖到） ----
const link = el('A', { att: '蝴蝶.jpg' });
const picA = el('IMG', { ref: '晚霞.jpeg' });
const picB = el('IMG', { ref: '爱车.jpg' });

function makeHost(list, pics) {
  const handlers = {};
  return {
    handlers,
    /* 切节点时真实正文容器是同一个 DOM 元素（app-wire.js::shell.dom.body），
       docview.render 只换 innerHTML；attlinks.js 的 seqByHost 以容器为 key。
       所以竞态用例必须复用同一个 host 再换内容，造两个 host 等于绕过守卫。 */
    set(next, nextPics) { list = next; pics = nextPics || []; },
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelectorAll(sel) {
      if (sel === '.md-attlink') return list;
      if (sel === '.md-img img[data-ref]') return pics;
      if (sel === '.md-img img[data-attid]') return pics.filter((im) => im.dataset.attid);
      return [];
    },
  };
}

const host = makeHost([link], [picA, picB]);
links.bind(host);
const tick = () => new Promise((r) => setTimeout(r, 0));

(async () => {
  await links.hydrate(host, 650);

  ok('一次批量请求（不按引用条数拆成多次）', calls.length === 1, 'calls=' + calls.length);
  const refs = calls.length ? calls[0].refs : [];
  ok('refs 同时含链接与图片', refs.includes('蝴蝶.jpg') && refs.includes('晚霞.jpeg') && refs.includes('爱车.jpg'),
    JSON.stringify(refs));
  ok('refs 去重', refs.length === new Set(refs).size, JSON.stringify(refs));
  ok('带回 nodeId', calls.length === 1 && calls[0].nodeId === 650);

  ok('链接回填 attid', !!link.dataset.attid, link.dataset.attid);
  ok('老后端没回 suffix 时从名字回退', link.dataset.suffix === 'jpg', link.dataset.suffix);
  ok('图片 A 回填 attid', !!picA.dataset.attid, picA.dataset.attid);
  ok('图片 B 回填 attid', !!picB.dataset.attid, picB.dataset.attid);

  // ---- 点 jpeg 文字链接：进 lightbox，绝不交给系统（否则弹「选择一个应用」） ----
  sandbox.opened = null;
  opened.length = 0;
  links.open(link);
  ok('图片链接走 lightbox', !!sandbox.opened && sandbox.opened.items[0].id === link.dataset.attid,
    JSON.stringify(sandbox.opened));
  ok('图片链接不进系统打开', opened.length === 0, JSON.stringify(opened));

  // ---- 非图片（mp4）才交给系统 ----
  sandbox.opened = null;
  opened.length = 0;
  const video = el('A', { att: '露营.mp4', attid: 'att_video', suffix: 'mp4' });
  video.textContent = '露营.mp4';
  links.open(video);
  ok('非图片链接交给系统打开', opened.length === 1 && opened[0] === 'att_video', JSON.stringify(opened));
  ok('非图片不误开 lightbox', sandbox.opened === null);

  /* ============ 网页类附件：进内置浏览器标签，不弹外部窗口 ============
     三种壳都在这里：没有 hostOpen（Edge 应用窗口 / 普通浏览器）、有 hostOpen
     （--window 内置浏览器）、后端回执不带 web_url（pdf 之类仍交系统程序）。 */
  const page = el('A', { att: '示例网页.html', attid: 'att_page', suffix: 'html' });
  page.textContent = '示例网页.html';

  // 1) 没有内置浏览器：in_app 必须上报 false，后端才会拉起系统默认浏览器
  hostOpened = [];
  opened.length = 0;
  inAppFlags.length = 0;
  reply = { opened: true };
  links.open(page);
  await tick();
  ok('无 hostOpen 时 in_app=false', inAppFlags.length === 1 && inAppFlags[0] === false,
    JSON.stringify(inAppFlags));
  ok('无 hostOpen 时不去调宿主', hostOpened.length === 0);

  // 2) 有内置浏览器 + 后端回 web_url：交给 hostOpen，另开一个标签
  sandbox.window.hostOpen = (url) => hostOpened.push(url);
  hostOpened = [];
  inAppFlags.length = 0;
  reply = { opened: true, name: '示例网页.html', web_url: 'file:///C:/x/%E7%A6%81.html' };
  links.open(page);
  await tick();
  ok('有 hostOpen 时 in_app=true', inAppFlags.length === 1 && inAppFlags[0] === true,
    JSON.stringify(inAppFlags));
  ok('web_url 交给宿主另开标签', hostOpened.length === 1 && hostOpened[0] === reply.web_url,
    JSON.stringify(hostOpened));

  // 3) 有内置浏览器但这份文件不是网页（pdf）：不偷地址，仍由后端交系统程序
  hostOpened = [];
  reply = { opened: true, name: '报告.pdf' };
  links.open(page);
  await tick();
  ok('非网页回执不调宿主', hostOpened.length === 0, JSON.stringify(hostOpened));

  // 4) 后端报错（被拒 / 太快了）：只 toast 一次，不许把异常抛到点击处理里
  hostOpened = [];
  const saveOpen = sandbox.window.Garden.api.api.attachmentsOpen;
  sandbox.window.Garden.api.api.attachmentsOpen = async () => { throw new Error('DENIED'); };
  let threw = null;
  try {
    const res = await attopen.open('att_page');
    threw = res;
  } catch (err) { threw = err; }
  ok('后端报错不抛给调用方', threw === null, String(threw));
  ok('后端报错不去开标签', hostOpened.length === 0);
  sandbox.window.Garden.api.api.attachmentsOpen = saveOpen;

  /* ============ 本地 Markdown：走预览页，不进系统编辑器 ============
     为什么不能直接 file://：Chromium 没有 .md 渲染器，打开是一屏纯文本或直接下载。
     所以后端回 `/preview?p=...` 这种**相对**地址（端口是启动时系统分配的，它不知道
     自己挂在哪个端口上），前端必须补成绝对 URL 再喂 hostOpen——补错了宿主会按
     「地址不认识」静默丢掉，表现是点了什么都不发生。 */
  ok('absUrl 给相对地址补 origin',
    attopen.absUrl('/preview?p=a') === `${ORIGIN}/preview?p=a`, attopen.absUrl('/preview?p=a'));
  ok('absUrl 给漏斜杠的补上',
    attopen.absUrl('preview') === `${ORIGIN}/preview`, attopen.absUrl('preview'));
  ok('absUrl 不碰 file:', attopen.absUrl('file:///C:/a.html') === 'file:///C:/a.html');
  ok('absUrl 不碰 http:', attopen.absUrl('http://x/y') === 'http://x/y');
  ok('absUrl 空值回空串', attopen.absUrl('') === '');

  const mdLink = el('A', { file: 'C:/notes/笔记.md', suffix: 'md' });
  mdLink.textContent = '笔记.md';

  hostOpened = [];
  pathCalls = [];
  opened.length = 0;
  pathReply = { opened: true, name: '笔记.md', web_url: '/preview?p=C%3A%5C%E7%AC%94%E8%AE%B0.md' };
  links.openFile(mdLink);
  await tick();
  ok('md 走 open_path（不是 attachments_open）',
    pathCalls.length === 1 && opened.length === 0, JSON.stringify(pathCalls));
  ok('有内置浏览器时 md 上报 in_app=true',
    pathCalls.length === 1 && pathCalls[0].inApp === true, JSON.stringify(pathCalls));
  ok('md 的预览地址补成绝对再交宿主',
    hostOpened.length === 1 && hostOpened[0] === `${ORIGIN}${pathReply.web_url}`,
    JSON.stringify(hostOpened));

  // 没有内置浏览器（Edge 应用窗口 / 普通浏览器）：照旧交系统编辑器，不硬拦
  delete sandbox.window.hostOpen;
  pathCalls = [];
  hostOpened = [];
  links.openFile(mdLink);
  await tick();
  ok('无 hostOpen 时 md 上报 in_app=false',
    pathCalls.length === 1 && pathCalls[0].inApp === false, JSON.stringify(pathCalls));
  ok('无 hostOpen 时 md 不去调宿主', hostOpened.length === 0);
  sandbox.window.hostOpen = (url) => hostOpened.push(url);

  // 其余后缀（pdf）不进预览，仍由后端交系统程序。这里允许 inApp 为 undefined：
  // 老调用点本来就不传这个参数，后端 `bool(params.get("in_app"))` 缺省 False，等价。
  pathCalls = [];
  pathReply = { opened: true };
  links.openFile(el('A', { file: 'C:/x/报告.pdf', suffix: 'pdf' }));
  await tick();
  ok('pdf 仍交系统程序', pathCalls.length === 1 && !pathCalls[0].inApp,
    JSON.stringify(pathCalls));

  // html 老路没变：前端直接拼 file:// 交宿主，不多走一次接口
  hostOpened = [];
  pathCalls = [];
  links.openFile(el('A', { file: 'C:/x/页.html', suffix: 'html' }));
  await tick();
  ok('html 仍直接 file:// 交宿主（不多走接口）',
    pathCalls.length === 0 && hostOpened.length === 1
      && hostOpened[0].startsWith('file:///') === true, JSON.stringify(hostOpened));

  // ---- 点第二张图：应开 lightbox、当前下标 1、同组 2 张 ----
  const fig = {
    querySelector(sel) { return sel === 'img' ? picB : null; },
  };
  picB.closest = (sel) => (sel === '.md-img' ? fig : null);
  picB.tagName = 'IMG';
  let prevented = false;
  host.handlers.click({
    target: picB,
    preventDefault() { prevented = true; },
  });
  ok('点图片接管了默认跳转', prevented === true);
  ok('lightbox 收到同组两张', !!sandbox.opened && sandbox.opened.items.length === 2,
    JSON.stringify(sandbox.opened && sandbox.opened.items));
  ok('停在点中的那张', !!sandbox.opened && sandbox.opened.at === 1, String(sandbox.opened && sandbox.opened.at));
  ok('lightbox 拿到的是 id 不是文件名',
    !!sandbox.opened && sandbox.opened.items[1].id === picB.dataset.attid);

  // ---- 没解析出 id 时不能拦：得放行让 <a target=_blank> 兜底 ----
  sandbox.opened = null;
  const orphan = el('IMG', { ref: '没解析.jpg' });
  const orphanFig = { querySelector(sel) { return sel === 'img' ? orphan : null; } };
  orphan.closest = (sel) => (sel === '.md-img' ? orphanFig : null);
  let prevented2 = false;
  host.handlers.click({ target: orphan, preventDefault() { prevented2 = true; } });
  ok('未解析的图不拦截点击（走老路而不是点死）', prevented2 === false && sandbox.opened === null);

  /* ================= 边界 ================= */
  const back = el('A', { att: '日常琐记\\缸中小世界\\晚霞.jpeg' });     // 老笔记里的反斜杠写法
  const onlyPath = el('A', { att: '日出' });                            // 后端只给 path，name 为空
  const noExt = el('A', { att: '无名' });                               // 名字里没扩展名
  const upCase = el('A', { att: '花开.JPG' });                          // 大写扩展名（后端不回 suffix）
  const absent = el('A', { att: '早就删了.jpg' });                       // 解析不到（会被标 missing）
  const host2 = makeHost([back, onlyPath, noExt, upCase, absent], []);
  await links.hydrate(host2, 651);

  ok('反斜杠 ref 仍能命中（后端按归一后的键回）', !!back.dataset.attid, back.dataset.attid);
  ok('反斜杠 ref 不被误标 missing', !back.classList.contains('missing'));
  ok('name 空时从 path 取扩展名', onlyPath.dataset.suffix === 'jpg', onlyPath.dataset.suffix);
  ok('大写扩展名归一成小写', upCase.dataset.suffix === 'jpg', upCase.dataset.suffix);
  ok('没有扩展名 → suffix 为空串', noExt.dataset.suffix === '', JSON.stringify(noExt.dataset.suffix));
  ok('解析不到 → 标 missing', absent.classList.contains('missing'));

  sandbox.opened = null;
  opened.length = 0;
  toasts.length = 0;
  links.open(absent);
  ok('missing 链接只提示不打开', toasts.length === 1 && opened.length === 0 && sandbox.opened === null,
    JSON.stringify(toasts));

  sandbox.opened = null;
  opened.length = 0;
  links.open(upCase);                                   // 大写 JPG 也是图片
  ok('大写扩展名的链接走 lightbox', !!sandbox.opened && opened.length === 0,
    JSON.stringify(sandbox.opened));

  sandbox.opened = null;
  opened.length = 0;
  links.open(noExt);                                    // 没扩展名当普通文件
  ok('没有扩展名的链接交给系统', opened.length === 1 && sandbox.opened === null, JSON.stringify(opened));

  // ---- 同一块 DOM 再解析一次（改名同步后重画没换节点）：上一次的红字要摘掉 ----
  const retry = el('A', { att: '蝴蝶.jpg' });
  retry.classList.add('missing');
  await links.hydrate(makeHost([retry], []), 654);
  ok('再解析成功要摘掉 missing', !retry.classList.contains('missing') && !!retry.dataset.attid,
    retry.dataset.attid);

  // ---- 正文里没有附件引用：不该白发一次请求 ----
  const quiet = makeHost([], []);
  const before = calls.length;
  await links.hydrate(quiet, 652);
  ok('没有引用就不发请求', calls.length === before, 'calls=' + (calls.length - before));

  // ---- 解析接口挂了：不崩、不把链接误标成不存在 ----
  const saveApi = sandbox.window.Garden.api.api.attachmentsResolveMany;
  sandbox.window.Garden.api.api.attachmentsResolveMany = async () => { throw new Error('boom'); };
  const dying = el('A', { att: '蝴蝶.jpg' });
  await links.hydrate(makeHost([dying], []), 653);
  ok('解析失败不标 missing', !dying.classList.contains('missing') && !dying.dataset.attid);
  sandbox.window.Garden.api.api.attachmentsResolveMany = saveApi;

  // ---- 切节点竞态：旧请求晚回来，不能把新正文的解析结果盖掉 ----
  // 口径：同一个容器只换内容（见 makeHost.set），seqByHost 才会 1→2 把旧结果丢掉。
  manual = true;
  const oldLink = el('A', { att: '蝴蝶.jpg' });
  const newLink = el('A', { att: '晚霞.jpeg' });
  const raceHost = makeHost([oldLink], []);
  const pOld = links.hydrate(raceHost, 1);
  raceHost.set([newLink], []);
  const pNew = links.hydrate(raceHost, 2);
  await tick();
  if (queue.length === 2) { queue[1].res(); }          // 新的先回
  await pNew;
  const keep = newLink.dataset.attid;
  if (queue[0]) queue[0].res();                         // 旧的后回
  await pOld;
  manual = false;
  ok('旧请求晚回不覆盖新结果', newLink.dataset.attid === keep && !oldLink.dataset.attid,
    JSON.stringify([oldLink.dataset.attid, newLink.dataset.attid]));
  ok('旧请求晚回也不给新正文打标记', !newLink.classList.contains('missing'));

  console.log(failed ? `\n${failed} 条失败` : '\n全部断言通过');
  process.exit(failed ? 1 : 0);
})();
