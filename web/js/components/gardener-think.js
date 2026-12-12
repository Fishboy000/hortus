/* 园丁抽屉：AI 回复的「思考行」。
   一轮回复的第一块：会呼吸的星形标记 + 「正在想」+ 实时秒表，步骤轨迹挂在
   下面（导引线 + 节点，跑着那步有扩散光圈）；收尾时那行字换成「想了 x.x 秒」，
   轨迹折进折叠层、点这行还能展开回看。

   分工：这里只管这一块视觉与计时；气泡里的正文、计划块、错误仍归
   gardener 的对话模块与任务模块。任务模块每拍把后端 steps 交给 setSteps，
   收尾时调 settle —— 计时在这里冻结，不在调用方算。
*/
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el, clear } = G.ui;
const K = G.gardenerKit;

const TICK_MS = 100;        // 秒表刷新：0.1s 一位，肉眼够顺，也不至于每帧都改 DOM
const SWAP_MS = 140;        // 换字前先模糊淡出一下，盖住「正在想 → 想了 x.x 秒」的接缝
const FALLBACK = '正在联系模型…';

const GLYPH_WORK = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">'
  + '<path d="M8 1 Q8.9 6.1 15 7 Q8.9 7.9 8 13 Q7.1 7.9 1 7 Q7.1 6.1 8 1 Z" fill="currentColor"/></svg>';
const GLYPH_DONE = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">'
  + '<path d="M3.4 8.4 6.6 11.6 12.6 5.2" fill="none" stroke="currentColor" stroke-width="1.6"'
  + ' stroke-linecap="round" stroke-linejoin="round"/></svg>';
const CHEV = '<svg viewBox="0 0 12 12" width="10" height="10" aria-hidden="true">'
  + '<path d="M4.4 2.4 8 6l-3.6 3.6" fill="none" stroke="currentColor" stroke-width="1.3"'
  + ' stroke-linecap="round" stroke-linejoin="round"/></svg>';

/* 一位小数；超过十秒就不必精确到 0.1 了 */
function secsText(sec) {
  return sec < 10 ? sec.toFixed(1) : String(Math.round(sec));
}

/* ---------------- 骨架 ---------------- */
function build() {
  const root = el('div', 'gd-think working');
  const line = el('button', 'gd-tline');
  line.type = 'button';
  line.setAttribute('aria-expanded', 'true');

  const glyph = el('span', 'gd-tglyph');
  glyph.innerHTML = GLYPH_WORK;

  /* 两层同字叠放：下面那层定宽定色，上面那层只有渐变亮带处显色 = 一道高光掠过 */
  const label = el('span', 'gd-tlabel');
  const base = el('span', 'gd-tbase', '正在想');
  const sheen = el('span', 'gd-tsheen', '正在想');
  sheen.setAttribute('aria-hidden', 'true');
  label.appendChild(base);
  label.appendChild(sheen);

  const time = el('span', 'gd-ttime', '0.0s');
  time.setAttribute('aria-hidden', 'true');
  const chev = el('span', 'gd-tchev');
  chev.innerHTML = CHEV;

  line.appendChild(glyph);
  line.appendChild(label);
  line.appendChild(time);
  line.appendChild(chev);

  const trace = el('div', 'gd-tsteps');
  root.appendChild(line);
  root.appendChild(trace);
  return { root, line, glyph, label, base, sheen, time, trace };
}

/* ---------------- 轨迹 ---------------- */
function stepNode(row, running, last) {
  const live = running && last;
  const step = el('div', 'gd-tstep' + (live ? ' live' : (running ? ' done' : '')));
  const txt = el('span', 'gd-ttxt', row.label || '');
  if (row.detail) txt.appendChild(el('span', 'gd-td', row.detail));
  step.appendChild(txt);
  return step;
}

/* 内容没变就不重画：轮询每 700ms 一拍，白重建会让节点上的扩散光圈不停从零开始 */
function stepsKey(list, running) {
  let key = running ? 'r' : 'i';
  for (const row of list) key += '\u0001' + (row.label || '') + '\u0002' + (row.detail || '');
  return key;
}

function setSteps(d, state, rows, running) {
  if (state.settled) return;
  const list = rows && rows.length ? rows : [{ label: FALLBACK }];
  const key = stepsKey(list, running);
  if (key === state.key) return;
  state.key = key;
  clear(d.trace);
  list.forEach((row, i) => d.trace.appendChild(stepNode(row, running, i === list.length - 1)));
  d.trace.classList.toggle('hide', !state.opened);
}

function setOpen(d, state, on) {
  state.opened = on;
  d.root.classList.toggle('folded', !on);
  d.line.setAttribute('aria-expanded', on ? 'true' : 'false');
  G.inlineanim.fold(d.trace,
    (collapsed) => d.trace.classList.toggle('hide', collapsed), !on);
}

/* ---------------- 计时与收尾 ---------------- */
function paintTime(d, state) {
  if (!d.time.isConnected) {          // 气泡被重画掉了就别再空转
    clearInterval(state.timer);
    return;
  }
  if (state.settled) return;
  d.time.textContent = secsText((performance.now() - state.t0) / 1000) + 's';
}

function finish(d, state) {
  d.glyph.innerHTML = GLYPH_DONE;
  d.base.textContent = `想了 ${secsText(state.frozen)} 秒`;
  d.sheen.remove();
  d.time.remove();
  d.root.classList.remove('settling');
  d.root.classList.add('settled');
  setOpen(d, state, false);           // 轨迹折起来，那行字留着
}

function settle(d, state) {
  if (state.settled) return state.frozen;
  state.settled = true;
  clearInterval(state.timer);
  state.frozen = (performance.now() - state.t0) / 1000;
  d.root.classList.remove('working');
  d.root.classList.add('settling');
  setTimeout(() => finish(d, state), SWAP_MS);
  return state.frozen;
}

/* ---------------- 对外 ---------------- */
/* mount(bubble) 在气泡里铺好这一块并开始计时；返回的 settle 可重复调用 */
function mount(bubble) {
  const d = build();
  const state = { t0: performance.now(), timer: 0, settled: false, frozen: 0, opened: true, key: '' };
  bubble.appendChild(d.root);
  d.line.addEventListener('click', () => setOpen(d, state, !state.opened));
  state.timer = setInterval(() => paintTime(d, state), TICK_MS);
  return {
    el: d.root,
    setSteps: (rows, running) => setSteps(d, state, rows, running),
    settle: () => settle(d, state),
    isSettled: () => state.settled,
  };
}

K.think = { mount, secsText };
})(window.Garden);
