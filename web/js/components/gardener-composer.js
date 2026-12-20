/* 园丁抽屉：输入区（prompt bar）。
   一块圆角输入条 + 底部工具行：范围（＋）、模式、思考程度、语音、发送。
   模式沿用原「深聊模式」的注入方式：把贤者时间提示词逐字填进输入框，不自动发送；
   思考程度只在本机记忆，暂不参与模型调用（后端尚无 effort 参数）。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { esc, toast } = G.ui;
const K = G.gardenerKit;
const st = K.st;

/* 深聊提示词由 gardener-dom 统一持有（K.DEEP_PROMPT），这里只负责逐字填进输入框。
   文案改哪里都不用碰流式与打断逻辑。 */
const DEEP_PROMPT = K.DEEP_PROMPT || '';
const DEEP_TICK = 25;                  // 每拍一个字，约 40 字/秒
const EFFORT_KEY = 'dg-gd-effort';
const EFFORTS = ['轻', '标准', '深入', '极致'];

let deepTimer = 0;                     // 流式定时器句柄；0 表示没在填
let effortIdx = 1;                     // 默认中间档
let dictate = null;                    // 语音输入接口：外部挂载后才会真正工作

/* ---------------- 结构 ---------------- */
function modeRowsHtml() {
  return `<button type="button" class="gd-menu-row" data-mode="work">
      <span class="ico">${G.icons.html('toolbox', 15)}</span>
      <span class="txt"><span>工作模式</span><span class="d">检索、整理、执行计划</span></span>
    </button>
    <button type="button" class="gd-menu-row" data-mode="deep">
      <span class="ico">${G.icons.html('moon', 15)}</span>
      <span class="txt"><span>深聊模式</span><span class="d">填入贤者时间提示词，陪我向内聊</span></span>
    </button>`;
}

function effortTicksHtml() {
  return EFFORTS.map((label) => `<span>${esc(label)}</span>`).join('');
}

function toolsHtml() {
  return '<div class="gd-bar-tools">'
    +   '<div class="gd-bar-left">'
    +     `<button type="button" class="gd-bar-icon" id="gdPlusBtn" title="工作范围" aria-haspopup="true">${G.icons.html('plus', 18)}</button>`
    +     '<button type="button" class="gd-bar-pill" id="gdModeBtn" title="切换对话模式" aria-haspopup="true">'
    +       '<span class="ico" id="gdModeIco"></span><span id="gdModeLabel">工作模式</span>'
    +       `<span class="caret">${G.icons.html('chevron-down', 10)}</span>`
    +     '</button>'
    +     '<button type="button" class="gd-bar-pill" id="gdEffortBtn" title="思考程度" aria-haspopup="true">'
    +       `<span class="ico">${G.icons.html('bolt', 14)}</span><span id="gdEffortLabel">标准</span>`
    +       `<span class="caret">${G.icons.html('chevron-down', 10)}</span>`
    +     '</button>'
    +   '</div>'
    +   '<div class="gd-bar-right">'
    +     `<button type="button" class="gd-bar-icon" id="gdMicBtn" title="语音输入（未接入）">${G.icons.html('mic', 18)}</button>`
    +     `<button type="button" class="gd-bar-send" id="gdSend" title="发送">${G.icons.html('arrow-up', 18)}</button>`
    +   '</div>'
    + '</div>';
}

function scopeMenuHtml() {
  return '<div class="gd-menu gd-scope-pop" id="gdScopePop">'
    +   '<div class="gd-menu-head"><span>工作范围</span><span class="now" id="gdScopeLabel">当前文件夹</span></div>'
    +   '<div class="gd-scope-opt" data-scope="current">'
    +     '<span class="mark">●</span>'
    +     '<span><span class="t">当前文件夹（子树）</span><span class="d" id="gdScopeCurrentDesc">根目录</span></span>'
    +   '</div>'
    +   '<div class="gd-scope-opt" data-scope="all">'
    +     '<span class="mark">○</span>'
    +     '<span><span class="t">全库</span><span class="d" id="gdScopeAllDesc">所有节点</span></span>'
    +   '</div>'
    +   '<div class="gd-scope-opt" data-scope="custom">'
    +     '<span class="mark">○</span>'
    +     '<span><span class="t">自定义范围</span><span class="d" id="gdCustomDesc">点此搜索并选择若干个节点作为范围</span></span>'
    +   '</div>'
    + '</div>';
}

function popoversHtml() {
  return scopeMenuHtml()
    + '<div class="gd-menu gd-mode-pop" id="gdModePop">'
    +   '<div class="gd-menu-head"><span>对话模式</span></div>'
    +   modeRowsHtml()
    + '</div>'
    + '<div class="gd-menu gd-effort-pop" id="gdEffortPop">'
    +   '<div class="gd-menu-head"><span>思考程度</span><span class="now" id="gdEffortNow">标准</span></div>'
    +   `<input type="range" class="gd-effort-range" id="gdEffortRange" min="0" max="${EFFORTS.length - 1}" step="1" aria-label="思考程度">`
    +   `<div class="gd-effort-ticks" id="gdEffortTicks">${effortTicksHtml()}</div>`
    +   '<div class="gd-menu-note">只记在本机，暂不影响模型调用</div>'
    + '</div>';
}

function html() {
  const name = esc(K.agents.activeMeta().name);
  // M13：手机端抽屉宽 273px，长示例占位符会被折成三行截断，换一句短的。
  const mobile = document.documentElement.getAttribute('data-host') === 'mobile';
  const ph = mobile ? `让${name}做点什么…` : `让${name}做点什么，例如：把 2026 年 6 月的日记按主题归到对应文件夹`;
  return ''
    + '<div class="gd-composer" id="gdComposer">'
    +   '<div class="gd-bar" id="gdBar">'
    +     `<textarea class="gd-input" id="gdInput" rows="1" placeholder="${ph}"></textarea>`
    +     toolsHtml()
    +   '</div>'
    +   popoversHtml()
    + '</div>';
}

/* ---------------- 状态绘制 ---------------- */
function paintMode() {
  const deep = st.mode === 'deep';
  const ico = K.$('gdModeIco');
  const label = K.$('gdModeLabel');
  if (ico) ico.innerHTML = G.icons.html(deep ? 'moon' : 'toolbox', 14);
  if (label) label.textContent = deep ? '深聊模式' : '工作模式';
  const btn = K.$('gdModeBtn');
  if (btn) btn.classList.toggle('on', deep);
  document.querySelectorAll('#gdModePop .gd-menu-row').forEach((row) => {
    row.classList.toggle('on', row.dataset.mode === st.mode);
  });
}

function paintEffort() {
  const cur = EFFORTS[effortIdx] || EFFORTS[1];
  const label = K.$('gdEffortLabel');
  const now = K.$('gdEffortNow');
  const range = K.$('gdEffortRange');
  if (label) label.textContent = cur;
  if (now) now.textContent = cur;
  if (range) range.value = String(effortIdx);
  const ticks = K.$('gdEffortTicks');
  if (ticks) {
    ticks.querySelectorAll('span').forEach((span, i) => {
      span.classList.toggle('on', i <= effortIdx);
      span.classList.toggle('last', i === EFFORTS.length - 1);
    });
  }
  const pop = K.$('gdEffortPop');
  if (pop) pop.classList.toggle('spark', effortIdx === EFFORTS.length - 1);
  const bar = K.$('gdBar');
  if (bar) bar.classList.toggle('spark', effortIdx === EFFORTS.length - 1);
}

function saveEffort() {
  if (G.persist) G.persist.set(EFFORT_KEY, { i: effortIdx });
}

function restoreEffort() {
  const saved = G.persist ? G.persist.readJSON(EFFORT_KEY, null) : null;
  if (saved && Number.isInteger(saved.i) && EFFORTS[saved.i]) effortIdx = saved.i;
}

/* 输入框随内容长高，到上限后自己出滚动条。
   输入/深聊逐字都是高频事件：合并到一帧，且只读一次 scrollHeight —— 原先写完 height
   又读一次 overflow 判据，一帧内两次强制同步布局。 */
let growFrame = 0;
function autogrow() {
  if (growFrame) return;
  growFrame = requestAnimationFrame(() => {
    growFrame = 0;
    const input = st.dom && st.dom.input;
    if (!input) return;
    input.style.height = 'auto';
    const need = input.scrollHeight;
    input.style.height = `${Math.min(need, 120)}px`;
    input.style.overflowY = need > 120 ? 'auto' : 'hidden';
  });
}

function resetHeight() {
  // 撤销还没跑的 autogrow：否则发送/切模式清空输入后，旧高度又被补回来
  if (growFrame) { cancelAnimationFrame(growFrame); growFrame = 0; }
  const input = st.dom && st.dom.input;
  if (!input) return;
  input.style.height = '';
  input.style.overflowY = '';
}

/* ---------------- 深聊模式的流式注入 ---------------- */
function stopDeep() {
  if (deepTimer) clearInterval(deepTimer);
  deepTimer = 0;
  if (st.mode === 'deep' && st.dom && st.dom.input.value !== DEEP_PROMPT) {
    st.mode = 'work';                  // 被中途打断：模式标签跟着回到工作模式
    paintMode();
  }
}

function fillDeep() {
  if (!DEEP_PROMPT || !st.dom) return false;
  const input = st.dom.input;
  if (input.value === DEEP_PROMPT) return true;   // 已经填好了，再点一次不报错
  if (input.value.trim()) {            // 有没发出去的字：不覆盖，交回用户处理
    toast('输入框里还有字：先发掉或清空，再切深聊');
    return false;
  }
  stopDeep();
  input.focus();
  const reduced = window.matchMedia
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduced) {                       // 关掉动效：整段直填，不走逐字
    input.value = DEEP_PROMPT;
    autogrow();
    return true;
  }
  const chars = Array.from(DEEP_PROMPT);   // 按码点切，别把 emoji 劈成半个代理对
  let at = 0;
  deepTimer = setInterval(() => {
    if (!st.open) { stopDeep(); return; }  // 抽屉已被关掉（含快捷键路径）：停
    at += 1;
    input.value = chars.slice(0, at).join('');
    autogrow();
    if (at >= chars.length) stopDeep();
  }, DEEP_TICK);
  return true;
}

/* 发送 / 回车时若还在逐字填：先补全，别发半句暗号 */
function completeDeep() {
  if (!deepTimer) return;
  if (st.dom) st.dom.input.value = DEEP_PROMPT;
  stopDeep();
}

function setMode(mode) {
  if (mode === 'deep') {
    if (!fillDeep()) return;           // 输入框有字：保持原模式
  } else {
    stopDeep();                        // 流式还没填完就切回工作：先停，别继续塞字
    if (st.dom && st.dom.input.value === DEEP_PROMPT) {
      st.dom.input.value = '';         // 从深聊切回工作：把没发出的提示词撤掉
      resetHeight();
    }
  }
  st.mode = mode;
  paintMode();
  closeMenus();
}

/* 一条消息发出去后，注入的提示词就算消费掉了 */
function afterSend() {
  if (st.mode === 'deep') st.mode = 'work';
  paintMode();
  resetHeight();
}

/* ---------------- 语音输入接口（先占位） ---------------- */
function setDictate(fn) {
  dictate = typeof fn === 'function' ? fn : null;
}

function clickMic() {
  if (!dictate) {
    toast('语音输入接口已预留，还没接入');
    return;
  }
  Promise.resolve(dictate()).then((text) => {
    if (!text || !st.dom) return;
    const input = st.dom.input;
    input.value = input.value ? `${input.value} ${text}` : String(text);
    autogrow();
    input.focus();
  }).catch(() => toast('语音输入失败'));
}

/* ---------------- 菜单开合 ---------------- */
function popOpen(id) {
  const pop = K.$(id);
  return !!(pop && pop.classList.contains('show'));
}

function closeMenus() {
  ['gdModePop', 'gdEffortPop'].forEach((id) => {
    const pop = K.$(id);
    if (pop) pop.classList.remove('show');
  });
}

/* Esc 收口：收掉任意一个输入区菜单就返回 true，交给上层决定别再关抽屉 */
function escClose() {
  const open = popOpen('gdModePop') || popOpen('gdEffortPop');
  closeMenus();
  return open;
}

function toggleMenu(id, btn) {
  const pop = K.$(id);
  if (!pop) return;
  const on = pop.classList.contains('show');
  closeMenus();
  K.scope.closePop();
  if (!on) pop.classList.add('show');
  if (btn) btn.setAttribute('aria-expanded', on ? 'false' : 'true');
}

/* ---------------- 接线 ---------------- */
function wireInput() {
  const input = st.dom.input;
  input.addEventListener('input', () => {
    autogrow();
    if (deepTimer) { stopDeep(); return; }   // 流式中被打断：stopDeep 会把模式退回工作
    if (st.mode === 'deep' && input.value !== DEEP_PROMPT) {
      st.mode = 'work';
      paintMode();
    }
  });
}

function wireMode() {
  K.$('gdModeBtn').addEventListener('click', (event) => {
    event.stopPropagation();
    toggleMenu('gdModePop', event.currentTarget);
  });
  K.$('gdModePop').addEventListener('click', (event) => {
    event.stopPropagation();
    const row = event.target.closest('.gd-menu-row');
    if (row) setMode(row.dataset.mode);
  });
}

function wireEffort() {
  K.$('gdEffortBtn').addEventListener('click', (event) => {
    event.stopPropagation();
    toggleMenu('gdEffortPop', event.currentTarget);
  });
  K.$('gdEffortPop').addEventListener('click', (event) => event.stopPropagation());
  K.$('gdEffortRange').addEventListener('input', (event) => {
    effortIdx = Number(event.target.value) || 0;
    paintEffort();
    saveEffort();
  });
}

/* 点空白处收起：按钮与浮层自己的点击都 stopPropagation，这里只管剩下的区域 */
function wireOutside() {
  document.addEventListener('click', (event) => {
    if (!st.open) return;
    const pairs = [['gdModePop', 'gdModeBtn'], ['gdEffortPop', 'gdEffortBtn']];
    for (const [popId, btnId] of pairs) {
      const pop = K.$(popId);
      const btn = K.$(btnId);
      if (pop && pop.classList.contains('show')
        && !pop.contains(event.target) && !btn.contains(event.target)) {
        closeMenus();
        return;
      }
    }
  });
}

function wire() {
  wireInput();
  wireMode();
  wireEffort();
  K.$('gdMicBtn').addEventListener('click', clickMic);
  wireOutside();
  restoreEffort();
  paintMode();
  paintEffort();
}

K.composer = {
  html, wire, stopDeep, completeDeep, afterSend, setDictate, escClose, closeMenus,
};
})(window.Garden);
