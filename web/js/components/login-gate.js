/* 登录门禁：同窗 overlay，不另开窗口、不另起进程。

   旧版 digital_garden 为什么必须丢进子进程：Tk 主窗的 GraphPanel（tkwebview）要 STA，
   而 pywebview 会把所在线程永久拽成 MTA，两套 COM 套间互斥（见 main.py 注释）。
   v2 整块界面就是这个窗口里的一个网页，没有 Tk 承载的 WebView2，前提不存在。

   口令比对只在后端 auth_check 做，前端只收 accepted 布尔值；后端没就绪时**不放行**，
   也不做任何本地兜底口令（旧版 DEMO 123456 那种分支不重犯）。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const MAX_TRIES = 5;
const gate = document.getElementById('loginGate');
if (!gate) return;

/* 手机端（安卓壳 ?host=mobile）不做登录锁：boot-theme.js 首帧已摘掉 data-locked，
   这里直接移除门禁元素并早退，不绑事件、不请求 auth_status / auth_background。桌面端照旧。 */
if (document.documentElement.dataset.host === 'mobile') {
  if (gate.parentNode) gate.parentNode.removeChild(gate);
  return;
}

const root = document.documentElement;
const $ = (id) => document.getElementById(id);
const head = $('lgHead'), card = $('lgCard'), pwd = $('lgPwd'), field = $('lgField');
const err = $('lgErr'), go = $('lgGo'), eye = $('lgEye'), state = $('lgState'), photo = $('lgPhoto');

const EYE_ON = '<path d="M1.8 12S5.6 5.6 12 5.6 22.2 12 22.2 12 18.4 18.4 12 18.4 1.8 12 1.8 12z"/><circle cx="12" cy="12" r="2.8"/>';
const EYE_OFF = '<path d="M17.9 17.9A10.6 10.6 0 0 1 12 20C5.6 20 1.8 12 1.8 12a19.6 19.6 0 0 1 5-5.3M9.9 4.3A10.6 10.6 0 0 1 12 4c6.4 0 10.2 8 10.2 8a19.7 19.7 0 0 1-2.9 3.9"/><path d="M2 2l20 20"/><path d="M14.1 14.1a3 3 0 1 1-4.2-4.2"/>';

let tries = 0;
let busy = false;
let open = false;                 // 已放行
let drag = null;
let rect = null;                  // 壳模式下的窗口矩形（逻辑像素）
const sleep = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

/* ---------------- 提示 ---------------- */
function showErr(msg) {
  err.textContent = msg;
  field.classList.add('bad');
  card.classList.remove('shake');
  void card.offsetWidth;                    // 强制回流，同一动画才能重播
  card.classList.add('shake');
}

function clearErr() {
  err.textContent = '';
  field.classList.remove('bad');
}

/* ---------------- 放行 ---------------- */
function unlock() {
  if (open) return;
  open = true;
  root.removeAttribute('data-locked');
  gate.classList.add('out');
  stopDrag();
  setTimeout(() => {
    if (gate.parentNode) gate.parentNode.removeChild(gate);
    const search = document.getElementById('search');
    if (search) search.focus();
  }, 320);
}

/* ---------------- 提交 ---------------- */
async function submit() {
  if (busy || open) return;
  if (!pwd.value.trim()) { showErr('请输入密码'); pwd.focus(); return; }
  if (!G.bridge.isReady()) { showErr('后端还在连接，请稍候再试'); return; }

  busy = true;
  go.disabled = true;
  go.classList.add('busy');
  const res = await G.bridge.call('auth_check', { password: pwd.value });
  busy = false;
  go.classList.remove('busy');
  if (open) return;

  if (!res || res.ok !== true) {
    go.disabled = false;
    const why = (res && res.error && res.error.message) || '后端无响应';
    showErr('校验失败：' + why);
    return;
  }
  if (res.data && res.data.accepted === true) { unlock(); return; }

  tries += 1;
  if (tries >= MAX_TRIES) {
    pwd.disabled = true;
    eye.disabled = true;
    showErr('尝试次数过多，已锁定。关闭本窗口重新打开即可再试。');
    return;
  }
  go.disabled = false;
  showErr('密码错误（还剩 ' + (MAX_TRIES - tries) + ' 次机会）');
  pwd.select();
}

/* ---------------- 显示密码 ---------------- */
let shown = false;
function toggleEye() {
  shown = !shown;
  pwd.type = shown ? 'text' : 'password';
  eye.querySelector('svg').innerHTML = shown ? EYE_OFF : EYE_ON;
  eye.setAttribute('aria-pressed', String(shown));
  pwd.focus();
}

/* ---------------- 壁纸 ---------------- */

/* 量壁纸亮度，决定卡片该压多深。
   亮壁纸要重遮罩才压得住白字，暗壁纸反而要减遮罩、靠亮边定形——
   两个方向相反的档，所以不能写死一套参数。

   auth_background 回的是 data URI（app/services/auth_service.py 里 _encode），
   不走网络，画布不会被跨域污染，像素读得到，不必为此动 Python。
   只取中央 50%×60%：卡片压在这块，四个角的亮度不该参与判断。 */
/* 724KB 的登录壁纸在主线程同步 drawImage 会当场解码 200ms 左右；采样前先
   img.decode() 把解码放到异步线程，解码完成后再做 16×16 亮度采样。 */
function sampleTone(img) {
  if (!img.width || !img.height) return 'mid';   // SVG 之类画不出像素，走中间档
  try {
    const n = 16;
    const cv = document.createElement('canvas');
    cv.width = cv.height = n;
    const ctx = cv.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img,
      img.width * .25, img.height * .2, img.width * .5, img.height * .6,
      0, 0, n, n);
    const d = ctx.getImageData(0, 0, n, n).data;
    let sum = 0;
    for (let i = 0; i < d.length; i += 4) {
      sum += 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2];
    }
    const luma = sum / (n * n);
    return luma > 150 ? 'light' : (luma < 80 ? 'dark' : 'mid');
  } catch (e) {
    return 'mid';                   // 读不出来就走中间档，不能让登录卡在这
  }
}

function toneOf(uri) {
  return new Promise((resolve) => {
    const img = new Image();
    img.decoding = 'async';
    const finish = () => resolve(sampleTone(img));
    img.onload = () => {
      if (typeof img.decode === 'function') img.decode().then(finish).catch(() => resolve('mid'));
      else finish();
    };
    img.onerror = () => resolve('mid');
    img.src = uri;
  });
}

async function loadBackground() {
  const res = await G.bridge.call('auth_background', {});
  const uri = res && res.ok === true && res.data && res.data.uri;
  if (!uri) return;                          // 没有就保留旧版 login.html 的兜底渐变
  // 先上壁纸再等采样，别为了一档配色把显示延后
  toneOf(uri).then((tone) => gate.setAttribute('data-wall-tone', tone));
  photo.style.backgroundImage = 'url("' + uri + '")';
  photo.classList.add('on');
}

/* ---------------- 自绘窗控（仅原生宿主） ---------------- */
async function initShell(force = false) {
  const api = G.api && G.api.api;
  if (!api) return;
  // 门禁关掉时 open 已是 true，但仍得探测窗控，原生窗口才有最小化/关闭按钮。
  for (let i = 0; i < 5 && (force || !open); i += 1) {
    const r = await api.winGetRect();
    if (r && typeof r.x === 'number') { wireShell(api, r); return; }
    await sleep(200);
  }
}

function wireShell(api, r) {
  rect = r;
  const wb = $('lgWb');
  wb.hidden = false;
  G.ui.on('lgMin', 'click', () => api.winMinimize());
  G.ui.on('lgClose', 'click', () => api.winClose());
  head.addEventListener('mousedown', (e) => {
    if (e.button !== 0 || e.target.closest('button')) return;
    e.preventDefault();
    drag = { sx: e.screenX, sy: e.screenY, x: rect.x, y: rect.y };
    document.body.classList.add('dragging');
  });
}

function onMove(e) {
  if (!drag) return;
  rect = { ...rect, x: Math.round(drag.x + e.screenX - drag.sx),
    y: Math.round(drag.y + e.screenY - drag.sy) };
  const api = G.api && G.api.api;
  if (api) api.winMove(rect.x, rect.y);
}

function onUp() {
  drag = null;
  document.body.classList.remove('dragging');
}

function stopDrag() {
  drag = null;
  document.body.classList.remove('dragging');
  window.removeEventListener('mousemove', onMove);
  window.removeEventListener('mouseup', onUp);
}

/* ---------------- 自动聚焦 ----------------
   第一顺位是 index.html 上那个 autofocus：解析到 input 当场抢焦点，不用等底部几十个
   脚本跑完（实测页面从导航到最后一个脚本要 3 秒多，纯靠 JS 补就等于干等这 3 秒）。
   但 autofocus 只发生一次，窗口激活、首次合成都可能把它打回 body，所以仍要补几轮：
   短间隔补 15 轮（≈1.8s），窗口重新激活时补一次，点卡片空白处也补一次。 */
function focusPwd() {
  if (open || !pwd || pwd.disabled) return;
  const el = document.activeElement;
  if (el === pwd) return;                     // 已在框里，重复 focus 会把光标顶到末尾
  if (el && el.tagName === 'BUTTON') return;   // 眼睛/窗控的焦点归它们自己管
  pwd.focus();
}

function autoFocus(round) {
  if (open) return;
  focusPwd();
  if (round > 0) setTimeout(() => autoFocus(round - 1), 120);
}

/* 点卡片空白（不是输入框也不是按钮）也把焦点交回来，免得多点一下 */
function onGateDown(e) {
  if (e.target.closest('input, textarea, select, button, a')) return;
  e.preventDefault();                          // 默认行为会把焦点丢给 body
  focusPwd();
}

/* ---------------- 键盘 ---------------- */
function onKey(e) {
  // 冒泡阶段截断：app.js 在 window 上挂的全局快捷键（Ctrl+S / Ctrl+N / Esc…）不响
  e.stopPropagation();
  if (e.key === 'Escape') { e.preventDefault(); return; }
  if (e.key !== 'Tab') return;
  const items = [$('lgMin'), $('lgClose'), pwd, eye, go]
    .filter((el) => el && !el.disabled && el.offsetParent !== null);
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

/* ---------------- 启动 ---------------- */
card.addEventListener('submit', (e) => { e.preventDefault(); submit(); });
pwd.addEventListener('input', clearErr);
eye.addEventListener('click', toggleEye);
gate.addEventListener('keydown', onKey);
gate.addEventListener('mousedown', onGateDown);
window.addEventListener('focus', () => focusPwd());
window.addEventListener('mousemove', onMove);
window.addEventListener('mouseup', onUp);

/* 门禁开关在库里：关掉时这次启动直接放行，不用再输一遍密码。
   状态取不到就按「有密码」处理——宁可多问一次，也不无凭据放行。 */
async function bootGate(ok) {
  if (open) return;
  if (!ok) {
    if (state) state.textContent = '后端未连接';
    showErr('后端未连接：请确认服务已启动后重开窗口');
    return;
  }
  if (state) state.textContent = '已连接后端';
  let disabled = false;
  try {
    const res = await G.bridge.call('auth_status', {});
    disabled = !!(res && res.ok === true && res.data && res.data.disabled);
  } catch (err) { /* 拿不到状态就走正常口令流程 */ }
  if (disabled) { unlock(); initShell(true); return; }
  focusPwd();                      // 桥就绪时窗口多半已安定，补一次，别赌加载时那一下
  loadBackground();
  initShell();                     // 窗控探测要等桥就绪，否则 winGetRect 全是 null
}

G.bridge.ready((ok) => { bootGate(ok); });

autoFocus(15);                     // ≈1.8s 内补 15 轮，盖住窗口激活与首次合成
})(window.Garden);
