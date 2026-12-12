window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 对账面板「重新扫描」的按钮反馈：扫描中（转圈）→ ✓ 已完成 / 扫描失败 → 复位。
// 本地对账几十毫秒就回来，不垫一个最小停留时长的话这三态等于看不见。
// 只管按钮与汇总行的表现；什么时候扫、扫完画什么留在 views/attachaudit.js。

const { el } = G.ui;

const MIN_BUSY_MS = 420;   // 「扫描中…」至少停这么久（从按下到结果落地算）
const DONE_MS = 1500;      // 「✓ 已完成」停留多久后复位成「重新扫描」
const TEXT = { busy: '扫描中…', done: '✓ 已完成', fail: '扫描失败', idle: '重新扫描' };

let btn = null;
let label = null;
let sum = null;
let timer = 0;

/* 面板每次打开重新挂一次；关闭时 release() 清引用，免得定时器打到已卸载的节点 */
function bind(refs) {
  btn = refs.btn;
  label = refs.label;
  sum = refs.sum;
  apply('idle');
}

function release() {
  clearTimer();
  if (sum) sum.classList.remove('is-flash');
  btn = null;
  label = null;
  sum = null;
}

function clearTimer() {
  if (timer) {
    clearTimeout(timer);
    timer = 0;
  }
}

function apply(state) {
  if (!btn) return;
  btn.classList.toggle('is-busy', state === 'busy');
  btn.classList.toggle('is-done', state === 'done');
  btn.classList.toggle('is-fail', state === 'fail');
  btn.disabled = state === 'busy';
  if (label) label.textContent = TEXT[state] || TEXT.idle;
}

/* 列表还空着（首次扫描）才画进度行；重扫保留旧列表，不闪 */
function showLoading(body) {
  body.textContent = '';
  const line = el('div', 'aa-loading');
  line.appendChild(el('span', 'aa-spin'));
  line.appendChild(el('span', '', '正在扫描磁盘…'));
  body.appendChild(line);
}

/* 跑一次扫描并表现成三态。task 返回布尔（是否拿到数据）；够慢的扫描不再额外垫时长。 */
async function hold(task) {
  if (!btn) return task();
  const owner = btn;          // 认准开局那颗按钮：中途关掉再打开会换一颗新的，别越界写状态
  clearTimer();
  if (sum) sum.classList.remove('is-flash');
  apply('busy');
  const started = Date.now();
  const ok = await task();
  const left = MIN_BUSY_MS - (Date.now() - started);
  if (left > 0) await new Promise((resolve) => setTimeout(resolve, left));
  if (btn !== owner) return ok;        // 扫描途中面板被关：状态不再画，也别留定时器
  apply(ok ? 'done' : 'fail');
  if (ok && sum) sum.classList.add('is-flash');
  timer = setTimeout(() => {
    timer = 0;
    if (btn !== owner) return;
    if (sum) sum.classList.remove('is-flash');
    apply('idle');
  }, DONE_MS);
  return ok;
}

G.attachscan = { bind, release, hold, showLoading };
})(window.Garden);
