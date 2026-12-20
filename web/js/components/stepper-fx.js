/* 设置面板步进器（.stepper）的按压动效：参考 Motion Prompt #063
   - 数字每次按下从 1.18 线性回弹到 1（0.25s），回弹期间染成强调色；
   - 按下那一侧铺浅强调底：按下即亮，click 后保留 0.15s 再熄灭
     （参考是 click 前 0.05s ~ 后 0.15s；真实输入预知不了按下，按下那一刻当起点）。
   走 document 委托，外观 / 桌宠 / 数据三处分页与以后新增的 .stepper 自动生效，工场不各自接线。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const HOLD_MS = 150;   // click 后浅底保留（参考 +0.15s）
const POP_MS = 250;    // 数字回弹时长（参考 .25s 线性）

let lit = null;        // 当前亮着的按钮
let releaseTimer = 0;
const popTimers = new WeakMap();

function btnOf(target) {
  return target && target.closest ? target.closest('.stepper button') : null;
}

/* 按下的那段亮起；换按钮时先把旧的那颗熄灭，不会两颗同时亮 */
function light(btn) {
  if (lit && lit !== btn) lit.classList.remove('is-press');
  lit = btn;
  btn.classList.add('is-press');
}

/* 延迟熄灭：连点时以最后一次 click 重新计时 */
function scheduleRelease(ms) {
  if (!lit) return;
  const btn = lit;
  clearTimeout(releaseTimer);
  releaseTimer = setTimeout(() => {
    btn.classList.remove('is-press');
    if (lit === btn) lit = null;
  }, ms);
}

/* 数值格弹一下（外观 / 桌宠是 span，数据页是 input）：先摘类再强制回流，连点每次从头弹 */
function popValue(btn) {
  const box = btn.parentElement;
  const val = box && (box.querySelector('span') || box.querySelector('input'));
  if (!val) return;
  val.classList.remove('is-pop');
  void val.offsetWidth;
  val.classList.add('is-pop');
  clearTimeout(popTimers.get(val));
  popTimers.set(val, setTimeout(() => val.classList.remove('is-pop'), POP_MS));
}

document.addEventListener('pointerdown', (e) => {
  if (e.button !== 0) return;                    // 只认主键，右键不亮
  const btn = btnOf(e.target);
  if (btn) light(btn);
});

/* 按住拖走 / 触控取消没有 click，松手后也按 0.15s 熄灭 */
document.addEventListener('pointerup', () => scheduleRelease(HOLD_MS));
document.addEventListener('pointercancel', () => scheduleRelease(HOLD_MS));

/* click 兜底键盘触发（没有 pointerdown）：亮起 + 计时熄灭 + 数字回弹 */
document.addEventListener('click', (e) => {
  const btn = btnOf(e.target);
  if (!btn) return;
  light(btn);
  scheduleRelease(HOLD_MS);
  popValue(btn);
});

})(window.Garden);
