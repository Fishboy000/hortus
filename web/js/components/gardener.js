/* 园丁（AI 助手）右侧抽屉 —— 壳：常量、共享状态、小工具、开关。
   交互规格来自 `重构demo/ai-gardener-demo.html`；检索/校验/执行/撤销全部在后端
   （app/services/gardener_*.py），前端的其余部分按职责拆在 gardener-*.js。

   三条硬约束（不要改）：
   1. 一次对话 = 后台任务 + 轮询：模型调用常超过 WS 的 15 秒超时，不能同步等；
   2. 写操作只认计划：界面永远先展示计划，勾选后才调 ai_plan_exec；
   3. 历史计划只读：只有 pending 能勾选，已执行/已撤销的卡片只剩状态与撤销入口。
*/
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { call } = G.api;
const { overlayHold, dockHold } = G.ui;

const AGENT = 'gardener';
const POLL_MS = 700;
const POLL_FAIL_MAX = 6;                 // 连续拿不到任务状态就报错，别无限转圈
const SESSION_GAP = 12 * 3600 * 1000;    // 与后端 AIService.SESSION_GAP 保持一致
/* 计划条目的 label 由后端生成（形如「🚚 名字」），OP_ICON 只作纯文本前缀，
   不能塞 SVG，所以这里保留 emoji；CAP_ICON 走 G.icons.html() 画线条图标，
   键名对齐 app/core/agent.py::TOOL_LABELS，缺一个就会退化成圆点。 */
const OP_ICON = { move_node: '🚚', move_attachment: '📎', add_tag: '🏷', remove_tag: '🏷',
  rename_node: '✏️', rename_attachment: '✏️', append_content: '✍️',
  replace_content: '✍️', create_node: '➕', delete_node: '🗑',
  add_node_ref: '🔗', add_att_ref: '🔗', add_att_refs: '🔗' };
const CAP_ICON = {
  search_notes: 'search', get_note: 'doc', list_tree: 'tree', list_tags: 'tag',
  find_by_tag: 'tag', list_attachments: 'clip', read_attachment: 'doc',
  attachment_overview: 'archive',
  get_links: 'link', library_stats: 'chart',
  find_nodes: 'search', list_descendants: 'list', scope_overview: 'grid',
  link_health: 'link', check_scope: 'fit',
  find_duplicate_attachments: 'copy', recall_history: 'clock',
};
const st = {
  open: false,
  scope: 'current',
  prevScope: 'current',  // 上一次的非自定义档；范围清空时回退到这里
  custom: [],            // 已确认的自定义范围根节点 id（范围管理器的数据）
  mode: 'work',          // 输入区模式：work / deep（深聊只决定是否注入提示词）
  busy: false,
  follow: true,          // 对话区是否自动跟随到底部（上滑即关，贴底即开）
  lockScroll: false,     // 程序滚动中，别把这一步误判成用户上滑
  agent: AGENT,          // 当前活动档案
  catalog: [],           // ai_status 回传的档案目录
  byAgent: {},           // agent_id -> { welcomed, history, status, plans }，由 gardener-agents 惰性建
  polls: new Map(),      // job_id -> 轮询上下文（全抽屉共享）
  dom: null,
};

/* ---------------- 小工具 ---------------- */
function $(id) {
  return document.getElementById(id);
}

function nodeName(id) {
  const node = G.store.nodeOf(id);
  return node ? node.name : '（已不存在）';
}

function trail(id) {
  const names = id === null || id === undefined ? [] : G.store.pathNames(id);
  return names.length ? names.join(' / ') : '根目录';
}

/* 工作范围默认取当前节点：这个库不分文件夹和笔记，任何节点都可以有正文 / 附件 / 子项 */
function currentNode() {
  const id = G.store.get().currentId;
  if (id === null || id === undefined) return null;
  return G.store.nodeOf(id) ? id : null;
}

function clockText(ts) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(String(ts || ''));
  if (!m) return '';
  const now = new Date();
  const today = Number(m[1]) === now.getFullYear()
    && Number(m[2]) === now.getMonth() + 1 && Number(m[3]) === now.getDate();
  return (today ? '今天 ' : `${m[2]}-${m[3]} `) + `${m[4]}:${m[5]}`;
}

function stampMs(ts) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})/.exec(String(ts || ''));
  if (!m) return 0;
  return new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]).getTime();
}

/* ---------------- 对话区滚动跟随 ----------------
   「翻记录不被拽走」：只有已经贴底时才跟着新内容走；上滑即停。
   判定口径是「视口底部离内容末端还剩多少像素」，留一行正文的余量：
   .gd-bubble 是 13px × 1.62 ≈ 21px，实测行高 + 3px 作阈值。
   超过一行就算用户主动上滑，此后任何追加（含轮询刷新步骤）都不再动滚动条。
   「跳至最新」：整条被甩到视口下方的消息超过 3 条才出现，回到贴底自动收起。 */
const FOLLOW_LINE = 24;       // 拿不到行高时的兜底值（≈ 一行 13px 正文）
const JUMP_MSGS = 3;          // 「超过三条」：第 4 条整条掉下去才出现

function logEl() {
  return st.dom && st.dom.log ? st.dom.log : null;
}

function gapToEnd(log) {
  return Math.max(0, log.scrollHeight - log.scrollTop - log.clientHeight);
}

function lineGap(log) {
  const bubble = log.querySelector('.gd-bubble');
  const lh = bubble ? parseFloat(getComputedStyle(bubble).lineHeight) : NaN;
  return isFinite(lh) && lh > 0 ? lh + 3 : FOLLOW_LINE;
}

/* 整条落在视口下方的消息数：部分露着的不算，避免半条就弹按钮 */
function hiddenMsgs(log) {
  const bottom = log.getBoundingClientRect().bottom;
  let n = 0;
  const rows = log.querySelectorAll('.gd-msg');
  for (let i = 0; i < rows.length; i++) {
    if (rows[i].getBoundingClientRect().top >= bottom) n += 1;
  }
  return n;
}

function syncJump() {
  const jump = st.dom && st.dom.jump;
  const log = logEl();
  if (!jump || !log) return;
  jump.classList.toggle('show', shouldJump(log));
}

/* 一条长回复可能本身就有两三屏，这时「隐藏了几条」永远是 0，
   所以再补一条兜底：上滑超过两屏也给出口。短对话两屏都要滚很久，
   正常场景仍是「超过三条消息」先触发。 */
function shouldJump(log) {
  if (hiddenMsgs(log) > JUMP_MSGS) return true;
  return gapToEnd(log) > log.clientHeight * 2;
}

let scrollFrame = 0;
function onLogScroll() {
  if (st.lockScroll) return;
  if (scrollFrame) return;                   // scroll 事件很密：读写布局全部并到一帧里
  scrollFrame = requestAnimationFrame(() => {
    scrollFrame = 0;
    const log = logEl();
    if (!log) return;
    st.follow = gapToEnd(log) <= lineGap(log);
    syncJump();
  });
}

/* force：用户自己发消息、重画历史、刚打开抽屉 —— 这些必须落到底 */
function scrollLog(force) {
  const log = logEl();
  if (!log) return;
  if (force) st.follow = true;
  if (!st.follow) {
    syncJump();
    return;
  }
  st.lockScroll = true;
  log.scrollTop = log.scrollHeight;
  requestAnimationFrame(() => {
    st.lockScroll = false;
    syncJump();
  });
}

function jumpLatest() {
  scrollLog(true);
}

/* 各拆分子文件读写同一个状态与工具：名字集中在 gardenerKit，避免各自复制一份 */
G.gardenerKit = {
  AGENT, POLL_MS, POLL_FAIL_MAX, SESSION_GAP, OP_ICON, CAP_ICON, st,
  $, nodeName, trail, currentNode, clockText, stampMs,
  scrollLog, onLogScroll, syncJump, jumpLatest,
};
const K = G.gardenerKit;

/* ---------------- 打开 / 关闭 ----------------
   抽屉是应用页 DOM，原生浏览器层是独立 WebView2，永远盖在它上面。以前用
   overlayHold 把整块网页压到应用页底下——抽屉看得见了，浏览器那块却只剩
   #browserStage 的空白占位。原生窗口里改成「让位」：网页缩到抽屉左侧继续显示，
   抽屉占右侧 404px；普通浏览器（没有宿主桥）仍然只走 overlayHold。 */
const dockLive = () => typeof window.hostDock === 'function';

function syncDock() {
  if (!dockLive()) return;
  if (!st.open || !st.dom) {
    dockHold('gardener', 0);
    return;
  }
  const width = Math.round(st.dom.drawer.getBoundingClientRect().width);
  /* 走 ui 的让位登记表而不是直接调宿主：收藏夹侧栏也用同一条桥，谁更宽听谁的，
     关掉一个不会把另一个的宽度一并还回去。 */
  dockHold('gardener', width > 0 ? width : 0);
}

async function open() {
  const fresh = !st.dom;
  K.dom.ensure();
  /* 首开时抽屉与 .open 在同一个任务里创建，浏览器没机会算过关闭态，transition 会被跳过。
     先读一次布局让 translateX(104%) 落定，再切类，首开才有滑出动画。 */
  if (fresh) void st.dom.drawer.offsetWidth;
  st.open = true;
  st.dom.scrim.classList.add('show');
  st.dom.drawer.classList.add('open');
  st.dom.drawer.setAttribute('aria-hidden', 'false');
  overlayHold('gardener', true);        // 普通浮层语义：先把浏览器层压下去
  syncDock();                           // 有宿主桥时改为让位，网页留在左侧
  K.scope.closeCap();
  K.scope.closePop();
  K.scope.closeConfig();
  K.composer.closeMenus();
  K.scope.restoreScope();
  K.scope.refreshScope();
  const cur = K.agents.state();
  if (!cur.welcomed) {
    cur.welcomed = true;
    await bootLog();
  } else {
    K.scope.refreshStatus();
    K.sessions.refresh();          // 标签标题 / 归档数可能在上次关闭后变过
  }
  /* 抽屉被打开（不论谁开的）—— 桌宠挂 onOpened 后自己决定要不要让位。
     同 onBusy：gardener 不知道桌宠存在，没人挂就什么都不做。 */
  if (G.gardener.onOpened) G.gardener.onOpened();
  /* 重新打开抽屉回到最新：上一次关闭时可能停在历史里，跟随标志要复位 */
  K.scrollLog(true);
  setTimeout(() => st.dom.input.focus(), 240);
}

function close() {
  if (!st.dom) return;
  st.open = false;
  K.scope.closePop();
  K.scope.closeCap();
  K.scope.closeConfig();
  K.composer.closeMenus();
  st.dom.drawer.classList.remove('open');
  st.dom.drawer.setAttribute('aria-hidden', 'true');
  st.dom.scrim.classList.remove('show');
  overlayHold('gardener', false);
  syncDock();
}

async function bootLog() {
  const id = st.agent;
  let status = null;
  try {
    status = await call('ai_status', { agent_id: id });
  } catch (err) {
    // 配置读取失败不挡对话：下面还会渲染开场卡与失败提示
  }
  if (st.agent !== id) return;              // 拉取期间切了档案，写回交给 agents.load
  if (status) K.scope.applyStatus(status);
  /* 标签页模式下历史按当前标签读：列表 + 该标签的流水都在这里拉齐，
     不再走不带 session_id 的 ai_history（那样只会拿到空列表）。 */
  await K.sessions.load();
}

/* 抽屉开着时切换文件夹：范围标签跟着当前文件夹走 */
function syncScopeOnNavigate() {
  if (st.open && st.scope === 'current') K.scope.refreshScope();
}

/* 抽屉宽在窄窗下走 max-width:94vw，窗口尺寸变了就得重报，否则网页还按旧宽让位。 */
window.addEventListener('resize', () => { if (st.open) syncDock(); });

/* onBusy(busy, reason) 由 gardener-job.setBusy 广播，桌宠（pet-work.js）启动时挂进来。
   这里只留接口、不赋值 —— 没有桌宠时它就是 null，一行 if 都不会走。 */
G.gardener = { open, close, syncScopeOnNavigate, isOpen: () => st.open, onBusy: null, onOpened: null };
})(window.Garden);
