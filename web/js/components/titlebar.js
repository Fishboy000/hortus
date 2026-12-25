window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 自绘窗口边框：顶栏拖动 / 边缘缩放 / 窗口按钮。
   仅 pywebview 壳模式启用（frameless 窗口没有系统标题栏）；浏览器/HTTP 模式
   下后端没有可控制的窗口（win_* 恒返回 NO_WINDOW 信封），本模块探测不到窗口
   就静默退出，页面保持普通网页行为。

   坐标口径与后端约定：一律逻辑像素（CSS px = JS screenX/Y），DPI 换算在后端
   win_control 里做。左/上边缘缩放必须走 win_set_rect 原子设定——先 move 再
   resize 会互相覆盖把窗口拖走。

   **窗口矩形只信后端 winGetRect**：拖动/缩放只是「从此前的真实矩形出发加增量」。
   缓存矩形会因最大化/还原/最小化而失效，也会因后端夹取而与请求值不同；拿旧值
   起步就是「点一下窗口就跳位 / 缩放后视图偏移」的来源。手势开始时缓存不新就先
   问后端，手势中后端值回来要重锚（指针基准一起换，避免增量被重复叠加）。

   调用面只有 G.api.api（G.api 导出的后端方法表 = G.bridge 的上层封装），
   绝不直接碰 window.pywebview.api：后端 Api.win_* 的签名是「一个 params 字典」，
   直连 pywebview 传多个位置参数会抛 TypeError，而异常被 pywebview 吞进日志，
   界面表现为「拖不动」。 */

const MIN_W = 900;                     // 与 CONFIG window min_size 一致
const MIN_H = 600;

/* 缩放控制点。八向全开，**包括顶边 n**：
   窗口高度一旦超过工作区，底边（s 热区）就落到屏幕外点不到，若顶边也不能缩放，
   高度就被彻底定死。Windows 原生窗口本来就让顶边 8px 负责缩放、下面负责拖动，
   这里照做：顶边 8px 是缩放，8px 以下是标题栏拖动区。 */
const DIRS = ['n', 's', 'e', 'w', 'nw', 'ne', 'sw', 'se'];

const CURSOR_OF = {
  n: 'ns-resize', s: 'ns-resize',
  e: 'ew-resize', w: 'ew-resize',
  nw: 'nwse-resize', se: 'nwse-resize',
  ne: 'nesw-resize', sw: 'nesw-resize',
};

/* 缓存的窗口矩形超过这个时长就当成陈旧（刚最大化/还原过），起步前先问后端。
   300ms 足够覆盖一次窗口状态切换，又不至于让正常拖动多等一次 IPC。 */
const RECT_FRESH_MS = 300;

let drag = null;                       // {sx, sy, x, y, ready}
let dragPending = null;                // 拿窗口位置期间先记鼠标，防止首帧跳变
let rz = null;                         // {d, sx, sy, x, y, w, h, ready}
let rzPending = null;
let lastRect = null;                   // 最近一次**后端**给的窗口矩形（逻辑像素，含 max）
let lastRectAt = 0;                    // lastRect 的取回时刻
let lastScreen = { x: 0, y: 0 };        // 最近一次指针屏幕坐标（手势中途重锚用）
let syncTimer = 0;
let shellMode = false;                 // 探测到后端有可控制的窗口
let closing = false;                   // 关闭只触发一次；先落盘编辑器再让后端收尾

const api = G.api.api;                 // 后端方法表（与 app.js 的 `const { api } = G.api` 同源）

/* 壳模式判定：问后端要一次窗口矩形。浏览器 / HTTP 模式恒为 null。 */
async function probeWindow() {
  for (let i = 0; i < 5; i++) {
    const rect = await api.winGetRect();
    if (rect && typeof rect.x === 'number') return rect;
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  return null;
}

function buildButtons() {
  const bar = document.querySelector('.topbar');
  if (!bar) return;
  const box = document.createElement('div');
  box.className = 'win-btns';
  const mk = (id, text, title) => {
    const b = document.createElement('button');
    b.className = 'wbtn ' + id;
    b.textContent = text;
    b.title = title;
    box.appendChild(b);
    return b;
  };
  const bMin = mk('wmin', '\u2500', '最小化');
  const bMax = mk('wmax', '\u25a1', '最大化 / 还原');
  const bCls = mk('wclose', '\u2715', '关闭');
  bar.appendChild(box);
  bMin.addEventListener('click', () => api.winMinimize());
  // 最大化/还原后窗口矩形变了：等它生效再同步，否则下一次拖动/缩放还拿旧起点
  bMax.addEventListener('click', () => api.winToggleMax().then(scheduleSync).catch(scheduleSync));
  bCls.addEventListener('click', requestClose);
}

/* 关闭前先把未保存编辑器/白板内容落盘：后端在窗口销毁后的退出清理里会做云端兜底，
   若正文还压在输入框里（自动保存未到点），兜底上传的就会是旧快照。最多等 1.5 秒。 */
async function flushBeforeClose() {
  const tasks = [];
  try {
    if (G.whiteboard && G.whiteboard.isActive && G.whiteboard.isActive() && G.whiteboard.save) {
      tasks.push(G.whiteboard.save());
    }
  } catch (e) { /* 白板未打开 */ }
  try {
    if (G.app && G.app.flushEditor) tasks.push(G.app.flushEditor());
  } catch (e) { /* 编辑器未就绪 */ }
  if (!tasks.length) return;
  let timer = 0;
  try {
    await Promise.race([
      Promise.all(tasks),
      new Promise((resolve) => { timer = setTimeout(resolve, 1500); }),
    ]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function requestClose() {
  if (closing) return;
  closing = true;
  try { await flushBeforeClose(); } catch (e) { /* 保存失败也照常关闭，草稿仍在本地 */ }
  api.winClose();
}

/* 缩放热区：位置与光标写在 CSS（#rz .rz-h[data-d=xx]），这里只建元素。
   容器 pointer-events:none、只有 .rz-h 自己 pointer-events:auto，
   否则整块透明层会吃掉界面所有点击。 */
function buildEdges() {
  const host = document.createElement('div');
  host.id = 'rz';
  for (const d of DIRS) {
    const h = document.createElement('div');
    h.className = 'rz-h';
    h.setAttribute('data-d', d);
    host.appendChild(h);
  }
  document.body.appendChild(host);
  host.addEventListener('mousedown', (e) => {
    const h = e.target.closest('.rz-h');
    if (h) startResize(e, h.getAttribute('data-d'));
  });
  window.addEventListener('mousemove', moveResize);
  window.addEventListener('mouseup', endResize);
}

/* ---------------- 拖动 ---------------- */
function wireDrag() {
  const bar = document.querySelector('.topbar');
  if (!bar) return;
  bar.addEventListener('mousedown', (e) => {
    if (e.target.closest('button, input, .gs-dd, .tag-panel')) return;
    if (e.button !== 0) return;
    e.preventDefault();                       // 拦掉文本选区起点
    const sx = e.screenX, sy = e.screenY;
    lastScreen = { x: sx, y: sy };
    document.body.classList.add('dragging');
    if (lastRect && !lastRect.max && rectFresh()) {
      drag = { sx, sy, x: lastRect.x, y: lastRect.y, raf: 0, ready: true };
      dragPending = null;
    } else {
      // 没有可信起点（刚启动 / 刚最大化还原）：先等后端真值，期间只记指针
      drag = null;
      dragPending = { sx, sy };
    }
    api.winGetRect().then((r) => {
      if (!r || typeof r.x !== 'number') { if (!drag) endDrag(); return; }
      rememberRect(r);
      if (r.max) { endDrag(); return; }        // 最大化窗口不拖动（交给 □ 还原）
      if (drag) { reanchor(drag, r); return; }
      if (!dragPending) return;                // 期间已松手
      drag = { sx: lastScreen.x, sy: lastScreen.y, x: r.x, y: r.y, raf: 0, ready: true };
      dragPending = null;
    }).catch(() => { if (!drag) endDrag(); });
  });
  window.addEventListener('mousemove', (e) => {
    if (dragPending) { dragPending.sx = e.screenX; dragPending.sy = e.screenY; return; }
    if (!drag || !drag.ready) return;
    e.preventDefault();
    const k = logicalPerCss();
    const nx = Math.round(drag.x + (e.screenX - drag.sx) * k);
    const ny = Math.round(drag.y + (e.screenY - drag.sy) * k);
    if (!drag.raf) {
      drag.raf = requestAnimationFrame(() => {
        if (!drag) return;
        drag.raf = 0;
        api.winMove(nx, ny);
      });
    }
  });
  window.addEventListener('mouseup', endDrag);
  window.addEventListener('blur', endDrag);
}

function endDrag() {
  const active = !!drag || !!dragPending;
  dragPending = null;
  drag = null;
  document.body.classList.remove('dragging');
  if (active) syncAfterGesture();
}

/* ---------------- 窗口矩形：后端是唯一真值 ----------------
   lastRect 是拖动/缩放的起点，但它会因为窗口状态变化而失效（最大化 / 还原 /
   最小化后恢复），也会因为后端夹取而与「请求值」不同。所以：
   1. 手势开始时若缓存不新，先拿后端真实矩形再起步；
   2. 手势中异步回来的矩形用来重锚，指针基准一起换成当前位置——已经发出去的
      位移不会在下一帧被重复叠加（那正是「窗口跳一下 / 视图偏移」的来源）；
   3. 手势结束后再同步一次，把后端夹取后的真实值记回来。 */
function rememberRect(r) {
  if (r && typeof r.x === 'number') { lastRect = r; lastRectAt = Date.now(); }
  return lastRect;
}

function rectFresh() {
  return !!lastRect && (Date.now() - lastRectAt) <= RECT_FRESH_MS;
}

/* 1 CSS px 对应多少窗口逻辑像素。
   页面缩放（Ctrl+滚轮 / Ctrl+加减）会同时改变视口宽度：100% 时窗口宽 = 视口宽、
   系数为 1；80% 时视口变成窗口宽的 1.25 倍、系数就是 0.8。screenX 的增量是
   CSS px，而 winMove/winSetRect 收的是逻辑像素，不乘这个系数，缩放后拖 100px
   窗口会挪 125px——就是「缩放后视图不统一」。 */
function logicalPerCss() {
  const r = lastRect;
  const vw = window.innerWidth;
  if (!r || !r.w || !vw) return 1;
  const k = r.w / vw;
  return k > 0 ? k : 1;
}

/* 中途校准：基准换成真实矩形，指针基准换成当前指针位置。 */
function reanchor(g, r) {
  if (!g || !r) return;
  g.x = r.x;
  g.y = r.y;
  if (g.w !== undefined) { g.w = r.w; g.h = r.h; }
  g.sx = lastScreen.x;
  g.sy = lastScreen.y;
  g.ready = true;
}

/* 窗口状态/尺寸变化（最大化、还原、任务栏恢复）后同步真实矩形；
   手势进行中不覆盖，免得把手势起点换掉。 */
function scheduleSync() {
  if (syncTimer) clearTimeout(syncTimer);
  syncTimer = setTimeout(() => {
    syncTimer = 0;
    if (drag || dragPending || rz || rzPending) return;
    api.winGetRect().then(rememberRect).catch(() => {});
  }, 120);
}

function syncAfterGesture() {
  // 等最后一帧 winSetRect 落地再读，否则记回来的仍是上一帧的矩形
  setTimeout(() => {
    if (drag || dragPending || rz || rzPending) return;
    api.winGetRect().then(rememberRect).catch(() => {});
  }, 80);
}

/* ---------------- 八向缩放（n/s/e/w + 四角） ---------------- */
function startResize(e, d) {
  if (e.button !== 0) return;
  e.preventDefault();
  document.body.classList.add('rz-ing');
  document.body.dataset.rzCursor = CURSOR_OF[d] || 'default';
  const sx = e.screenX, sy = e.screenY;
  lastScreen = { x: sx, y: sy };
  // 有可信缓存就立刻起步（否则按下后要等 IPC，手感像「没缩动」）；
  // 缓存陈旧（刚最大化/还原过）就先等后端真值，绝不拿旧矩形起步。
  if (lastRect && !lastRect.max && rectFresh()) {
    rz = { d, sx, sy, x: lastRect.x, y: lastRect.y, w: lastRect.w, h: lastRect.h,
           raf: 0, ready: true };
    rzPending = null;
  } else {
    rz = null;
    rzPending = { d, sx, sy };
  }
  api.winGetRect().then((r) => {
    if (!r || typeof r.x !== 'number') { if (!rz) endResize(); return; }  // 期间已松手
    rememberRect(r);
    if (r.max) { endResize(); return; }        // 最大化时不允许边缘缩放
    if (rz) { reanchor(rz, r); return; }
    if (!rzPending) return;                    // 期间已松手
    rz = { d: rzPending.d, sx: lastScreen.x, sy: lastScreen.y,
           x: r.x, y: r.y, w: r.w, h: r.h, raf: 0, ready: true };
    rzPending = null;
  }).catch(() => { if (!rz) endResize(); });
}

function moveResize(e) {
  if (rzPending) { rzPending.sx = e.screenX; rzPending.sy = e.screenY; return; }
  if (!rz || !rz.ready) return;
  e.preventDefault();
  const k = logicalPerCss();
  const dx = (e.screenX - rz.sx) * k, dy = (e.screenY - rz.sy) * k;
  const d = rz.d;
  let { x, y, w, h } = rz;
  if (d.includes('e')) w = rz.w + dx;
  if (d.includes('s')) h = rz.h + dy;
  if (d.includes('w')) { w = rz.w - dx; x = rz.x + dx; }
  if (d.includes('n')) { h = rz.h - dy; y = rz.y + dy; }
  w = Math.round(w); h = Math.round(h);
  // 左/上边夹到最小值时位置同步锚住右/下边缘：只夹尺寸不夹位置会变成「拖走窗口」
  if (d.includes('w') && w < MIN_W) { w = MIN_W; x = rz.x + (rz.w - w); }
  if (d.includes('n') && h < MIN_H) { h = MIN_H; y = rz.y + (rz.h - h); }
  const cur = { x: Math.round(x), y: Math.round(y), w, h };
  if (!rz.raf) {
    const s = rz;
    rz.raf = requestAnimationFrame(() => {
      if (rz !== s) return;                        // 松手后已清空，跳过本帧
      rz.raf = 0;
      api.winSetRect(cur.x, cur.y, cur.w, cur.h);
    });
  }
}

function endResize() {
  const active = !!rz || !!rzPending;
  rzPending = null;
  rz = null;
  document.body.classList.remove('rz-ing');
  delete document.body.dataset.rzCursor;
  if (active) syncAfterGesture();                  // 记回后端夹取后的真实矩形
}

async function init() {
  await new Promise((resolve) => { G.bridge.ready(resolve); });
  const rect = await probeWindow();
  if (!rect) return;                               // 浏览器 / HTTP 模式
  shellMode = true;
  rememberRect(rect);
  document.body.classList.add('frameless');
  // 指针屏幕坐标随时记（手势中途重锚要用最新位置）
  window.addEventListener('mousemove', (e) => {
    lastScreen.x = e.screenX;
    lastScreen.y = e.screenY;
  }, true);
  // 最大化 / 还原 / 边缘缩放都会触发 resize：状态变了就重同步真实矩形
  window.addEventListener('resize', scheduleSync);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) scheduleSync(); });
  buildButtons();
  buildEdges();
  wireDrag();
}

G.titlebar = { init, available: () => shellMode };
})(window.Garden);
