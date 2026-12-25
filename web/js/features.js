window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 小功能注册表：左侧轨道的按钮与设置面板「功能区」共用这一张表。
// 新增功能只需在 FEATURES 里加一条（id 唯一），rail 与设置面板自动同步，不用改两处。
// kind 决定点击行为：view 切左栏并常驻高亮，command 执行一次、不抢高亮。
// 顺序与显示由用户在设置 → 功能区里维护，配置持久化在 localStorage。

const KEY = 'dg-rail-features';
// 轨道只放左栏视图与轻量开关：图谱走顶栏 tab，不再占按钮；
// 附件总览 10-30 曾摘掉（就近看够了），11-04 放回——跨节点找文件时「就近」解决不了。
const DEFAULT_IDS = ['tree', 'attachments', 'recent', 'fav', 'ai'];
const TRIM_KEY = 'dg-rail-trim-v1';
const BACK_KEY = 'dg-rail-attach-back-v1';
const RETIRED = ['graph'];

const FEATURES = [
  { id: 'tree', icon: '🌳', label: '导航树', kind: 'view', tip: '左栏：导航树（再点一次回到根目录）' },
  { id: 'attachments', icon: '📎', label: '附件', kind: 'view', tip: '左栏：当前层级的附件（根层 = 全部，子层含子孙）' },
  { id: 'recent', icon: '🕘', label: '历史浏览', kind: 'view', tip: '左栏：最近访问（最多 10 条）' },
  { id: 'fav', icon: '★', label: '收藏', kind: 'view', tip: '左栏：已加星标的节点' },
  { id: 'quicknote', icon: '⚡', label: '快捷记录', kind: 'command', settings: 'quicknote', tip: '快捷记录（Ctrl+Shift+N）' },
  { id: 'wander', icon: '🎲', label: '随机漫游', kind: 'command', settings: 'wander', tip: '随机漫游：跳到一篇有正文的笔记' },
  { id: 'theme', icon: '🌗', label: '界面主题', kind: 'command', tip: '主题管理：明暗与主题配色' },
  { id: 'ai', icon: '🤖', label: 'AI 助手', kind: 'command', tip: 'AI 助手：检索 / 移动 / 标签，改动先出计划再确认' },
  { id: 'agent-access', icon: '🔗', label: '外部接入', kind: 'command', settings: 'agent-access', tip: '外部 Agent 接入：可读写范围、口令与调用流水' },
];

const BY_ID = new Map(FEATURES.map((f) => [f.id, f]));
let ids = load();
let activeId = 'tree';
let wired = null;

/* 手机端藏掉的入口：口径在 js/mobile.js::featureAllowed（附件 / AI / 外部接入）；
   桌面端（没有 G.mobile 或不是 mobile 宿主）全部放行。 */
function allowed(id) {
  if (!G.mobile || !G.mobile.isMobile()) return true;
  return G.mobile.featureAllowed(id);
}

function defaults() {
  return DEFAULT_IDS.filter(allowed);
}

function load() {
  // persist 层：localStorage 先行（本会话最新），后端 ui_state 兜底（private_mode 重启兜回）
  const raw = G.persist ? G.persist.readJSON(KEY, null) : null;
  if (Array.isArray(raw)) {
    const kept = raw.filter((id) => BY_ID.has(id) && allowed(id));
    // 配置整体失效（改名/清空）时回落默认，避免轨道空掉没入口
    if (kept.length) return restoreAttachments(trimRetired(kept));
  }
  return restoreAttachments(defaults());
}

/* 一次性迁移：老配置里的「知识图谱」按钮删掉（入口已搬到顶栏 tab）。
   后端 ui_state 兜回来的旧配置也会过这一道。 */
function trimRetired(list) {
  if (!G.persist) return list;
  if (G.persist.readStr(TRIM_KEY) === '1') return list;
  const next = list.filter((id) => RETIRED.indexOf(id) < 0);
  const kept = next.length ? next : defaults();
  G.persist.set(KEY, kept);
  G.persist.set(TRIM_KEY, '1');
  return kept;
}

/* 一次性回迁：附件总览 10-30 被摘掉轨道按钮，老配置里已经没有它，
   光改 FEATURES 加不回来。插在「树」后面——那是它被摘走前的位置。
   标记先落盘再判断，保证只跑一次：之后用户在功能区里去掉，不会再粘回来。 */
function restoreAttachments(list) {
  if (!G.persist) return list;
  const done = G.persist.readStr(BACK_KEY) === '1';
  if (!done) G.persist.set(BACK_KEY, '1');
  if (done || list.indexOf('attachments') >= 0 || !allowed('attachments')) return list;
  const at = list.indexOf('tree');
  const next = list.slice();
  next.splice(at < 0 ? 0 : at + 1, 0, 'attachments');
  G.persist.set(KEY, next);
  return next;
}

function save() {
  if (G.persist) G.persist.set(KEY, ids.slice());
}

/* persist.load() 完成后由 app.js 调：后端兜底值可能改变轨道组成，重读重渲染 */
function refresh(host) {
  const next = load();
  if (JSON.stringify(next) === JSON.stringify(ids)) return false;
  ids = next;
  render(host);
  return true;
}

function all() {
  return FEATURES.filter((f) => allowed(f.id));
}

/* 已添加的，按用户排好的顺序 */
function enabled() {
  return ids.slice();
}

function isOn(id) {
  return ids.indexOf(id) >= 0;
}

function get(id) {
  return BY_ID.get(id) || null;
}

function add(id) {
  if (!BY_ID.has(id) || !allowed(id) || isOn(id)) return false;
  ids.push(id);
  save();
  return true;
}

function remove(id) {
  const i = ids.indexOf(id);
  if (i < 0) return false;
  ids.splice(i, 1);
  save();
  return true;
}

function toggle(id) {
  return isOn(id) ? remove(id) : add(id);
}

/* delta = -1 上移 / 1 下移 */
function move(id, delta) {
  const i = ids.indexOf(id);
  const j = i + delta;
  if (i < 0 || j < 0 || j >= ids.length) return false;
  ids.splice(i, 1);
  ids.splice(j, 0, id);
  save();
  return true;
}

/* 拖拽落位：把 id 移到最终数组下标 toIndex（移除自身后再插入的口径） */
function reorder(id, toIndex) {
  const i = ids.indexOf(id);
  if (i < 0) return false;
  const j = Math.max(0, Math.min(toIndex, ids.length - 1));
  if (i === j) return false;
  ids.splice(i, 1);
  ids.splice(j, 0, id);
  save();
  return true;
}

function reset() {
  ids = DEFAULT_IDS.slice();
  save();
}

/* ---------------- 左侧轨道渲染 ---------------- */
/* 分组线：只在「相邻两条 kind 不同」的位置插一条，不按 kind 强制归并。
   用户在设置 → 功能区里拖过的次序是用户数据，强制把 view 全挪到上面会打乱它；
   而相邻插线既能把「切左栏」和「执行一次」分开，又完全保留原顺序。 */
function railSep() {
  const sep = document.createElement('div');
  sep.className = 'rail-sep';
  sep.setAttribute('aria-hidden', 'true');
  return sep;
}

/* ---------------- 高亮滑块（.rail-hl）：果冻式压缩 / 拉伸位移 ----------------
   位移沿用 240ms cubic-bezier(.34,1.56,.64,1)（与 .seg / .mode-toggle 底片同拍）。
   控制点 P1=(.34,1.56) 的起始斜率最大：对进度曲线求导得到瞬时速度，按峰值归一化后
   驱动 scaleY —— 起步猛冲时拉长（锚在起点边，头部先伸向目标、尾部滞后），减速逐步
   收拢；末段轻过冲回弹（速度为负）再压短一下复原。拉伸幅度与时长随行程增长且封顶：
   相邻一格只是轻呼吸，跨多格才读得出明显果冻。滑块节点跨渲染留用；首次落位、
   启动恢复视图、功能区配置重画、reduced-motion 都直接落位，免得进界面自己抽一下。 */
const SLIDE_P1 = [0.34, 1.56, 0.64, 1];
const SLIDE_PEAK = SLIDE_P1[1] / SLIDE_P1[0];   // 起始斜率 = 全程最大速度
const SLIDE_MS = 240;
const SLIDE_MAX_MS = 360;
const SLIDE_AMP_MIN = 0.16;
const SLIDE_AMP_K = 0.0032;
const SLIDE_AMP_MAX = 0.62;
const SLIDE_SQUASH_K = 2.4;                     // 回弹负速度放大成看得出的压短
const SLIDE_SQUASH_MAX = 0.18;

function railNow() {
  return typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
}

/* 解三次贝塞尔：给定进度 u 返回 [位移比例 y, 斜率 dy/du]（x 单调，二分求 t） */
function slideCurve(u) {
  const [x1, y1, x2, y2] = SLIDE_P1;
  let lo = 0, hi = 1, t = u;
  for (let i = 0; i < 16; i++) {
    const x = 3 * (1 - t) * (1 - t) * t * x1 + 3 * (1 - t) * t * t * x2 + t * t * t;
    if (x < u) lo = t; else hi = t;
    t = (lo + hi) / 2;
  }
  const a = 1 - t, b = t;
  const y = 3 * a * a * b * y1 + 3 * a * b * b * y2 + b * b * b;
  const dx = 3 * a * a * x1 + 6 * a * b * (x2 - x1) + 3 * b * b * (1 - x2);
  const dy = 3 * a * a * y1 + 6 * a * b * (y2 - y1) + 3 * b * b * (1 - y2);
  return [y, dx > 1e-4 ? dy / dx : 0];
}

/* 把「视觉顶边 + 缩放」写回元素。锚点在起点边（向下滑锚顶边、向上滑锚底边）：
   缩放围绕锚点向目标方向伸展，translateY 按锚点位置反推，两种锚点算出的视觉
   顶边与竖条中心都一致，方向半途翻转也无缝。 */
function applyRailHl(hl, topEdge, s, originTop, h) {
  const ty = originTop ? topEdge : topEdge + (s - 1) * h;
  hl.style.transform = `translateY(${ty.toFixed(2)}px) scaleY(${s.toFixed(4)})`;
  if (hl.style && typeof hl.style.setProperty === 'function') {
    hl.style.setProperty('--rail-hl-inv', (1 / s).toFixed(4));
  }
}

function stopRailHl(hl) {
  const st = hl._rx;
  if (!st || !st.raf) return;
  if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(st.raf);
  st.raf = 0;
}

/* 第 u 段进度下的形变比例：斜率正 = 按速度拉长；回弹负速度放大成可见压短。
   起步前 10% 用 smoothstep 把上一次残余形变（carry）平滑收进本段曲线。 */
function slideScale(u, amp, carry) {
  const [, slope] = slideCurve(u);
  const n = slope / SLIDE_PEAK;
  const want = n >= 0 ? n : Math.max(n * SLIDE_SQUASH_K, -SLIDE_SQUASH_MAX);
  const k = Math.min(1, u / 0.1);
  const blend = k * k * (3 - 2 * k);
  return 1 + amp * want * blend + carry * (1 - blend);
}

function settleRailHl(hl, st, y, h) {
  st.top = y;
  st.s = 1;
  st.raf = 0;
  hl.style.transformOrigin = '50% 0';
  applyRailHl(hl, y, 1, true, h);
}

function slideRailHl(hl, from, to) {
  const st = hl._rx;
  const h = hl.offsetHeight || 36;
  const dist = Math.abs(to - from);
  const ms = Math.min(SLIDE_MS + Math.max(0, dist - 42) * 0.4, SLIDE_MAX_MS);
  const amp = Math.min(SLIDE_AMP_MIN + dist * SLIDE_AMP_K, SLIDE_AMP_MAX);
  const originTop = to > from;
  const carry = st.s - 1;                   // 上一次残余形变，前 10% 平滑收进本段
  const t0 = railNow();
  hl.style.transformOrigin = originTop ? '50% 0' : '50% 100%';
  const step = (now) => {
    const u = Math.min(1, Math.max(0, (now - t0) / ms));
    const [y] = slideCurve(u);
    const s = slideScale(u, amp, carry);
    st.top = from + (to - from) * y;
    st.s = s;
    applyRailHl(hl, st.top, s, originTop, h);
    st.raf = u < 1 ? requestAnimationFrame(step) : 0;
    if (u >= 1) settleRailHl(hl, st, to, h);
  };
  st.raf = requestAnimationFrame(step);
}

function placeRailHl(host, hl, animate) {
  const btn = host.querySelector('.rbtn[data-kind="view"].active');
  if (!btn) {
    stopRailHl(hl);
    hl.classList.add('is-off');
    return;
  }
  const y = btn.offsetTop;
  const st = hl._rx || (hl._rx = { top: y, s: 1, raf: 0 });
  const from = st.top;
  const wasOff = hl.classList.contains('is-off');
  hl.classList.remove('is-off');
  stopRailHl(hl);
  const reduce = typeof matchMedia === 'function'
    && matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!animate || wasOff || reduce || Math.abs(y - from) < 1
      || typeof requestAnimationFrame !== 'function') {
    settleRailHl(hl, st, y, hl.offsetHeight || 36);
    return;
  }
  slideRailHl(hl, from, y);
}

function render(host, opts) {
  if (!host) return;
  let hl = host.querySelector(':scope > .rail-hl');
  if (!hl) {
    hl = document.createElement('div');
    hl.className = 'rail-hl';
    hl.setAttribute('aria-hidden', 'true');
  }
  /* 只换按钮与分组线：滑块留在原处，过渡才能从当前落点接着滑（整块清空会把它摘掉） */
  for (const child of Array.from(host.children)) {
    if (child !== hl) child.remove();
  }
  if (host.firstChild !== hl) host.insertBefore(hl, host.firstChild);
  let prevKind = null;
  for (const id of ids) {
    const f = BY_ID.get(id);
    if (!f) continue;
    if (prevKind && prevKind !== f.kind) host.appendChild(railSep());
    const btn = document.createElement('button');
    btn.className = `rbtn${f.kind === 'view' && f.id === activeId ? ' active' : ''}`;
    btn.dataset.feature = f.id;
    /* kind 落成属性，明度与左侧指示条由 css/sidebar.css 按它分档 */
    btn.dataset.kind = f.kind;
    btn.title = f.tip;
    G.icons.fill(btn, f.icon, 20);
    host.appendChild(btn);
    prevKind = f.kind;
  }
  placeRailHl(host, hl, !!(opts && opts.animate));
}

function setActive(id) {
  const f = BY_ID.get(id);
  if (!f || f.kind === 'command') return;
  activeId = id;
}

/* 轨道点击：只在 host 上绑一次，重渲染后依然有效。
   命令类只执行、不改 activeId，否则会把左栏视图的高亮抢走 */
function wire(host, onAct) {
  if (wired === host) return;
  wired = host;
  host.addEventListener('click', (event) => {
    const btn = event.target.closest('.rbtn[data-feature]');
    if (!btn) return;
    const f = BY_ID.get(btn.dataset.feature);
    if (f && f.kind === 'view') {
      activeId = f.id;
      for (const other of host.querySelectorAll('.rbtn[data-feature]')) {
        other.classList.toggle('active', other === btn);
      }
    }
    onAct(btn.dataset.feature, f);
  });
}

G.features = { all, enabled, isOn, get, add, remove, toggle, move, reorder, reset, render, wire, setActive, refresh };
})(window.Garden);
