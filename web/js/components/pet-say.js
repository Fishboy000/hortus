/* 桌宠 · 说话气泡的文案投递 —— 短句一次贴，长文案按句切段轮播（不截断）
   从 pet-mount.js 抽出来单独一文件：pet-mount 已贴 400 行红线，
   轮播这段是纯文案逻辑、与几何无关，抽走最干净。

   口径（R26 定稿）：
   - 短句（≤40 字）照旧一次性贴上、到点收起 —— 她平时说的都是短句，不该为此付代价；
   - 长文案按 。！？； 切句，最多三段，再长并到末段；
   - 每段停留 max(1400ms, 字数×90ms)，末段说完再整体收起；
   - 换段前后用 min-width 锁住最长那段，气泡不会一缩一胀；
   - 气泡本身 4 行封顶（pet.css 的 line-clamp）只是兜底。
   调用：G.pet.sayRoll(bubbleEl, text, ms) —— bubbleEl 由 pet-mount 建好并传进来。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const ROLL_MIN = 40;          // 超过这个字数才分段（约两行半）
const ROLL_PARTS = 3;         // 最多三段，再长并到末段
const MS_PER_CHAR = 90;       // 每段停留 = 字数 × 90ms（下限 MS_MIN）
const MS_MIN = 1400;
const HOLD_DEFAULT = 1600;    // 短句默认停留

/* 按句号类标点切段；切不开就整段当一句 */
function splitSay(text) {
  const parts = String(text).split(/(?<=[。！？；!?;])/).map((s) => s.trim()).filter(Boolean);
  if (parts.length <= 1) return [String(text)];
  if (parts.length <= ROLL_PARTS) return parts;
  const out = parts.slice(0, ROLL_PARTS - 1);
  out.push(parts.slice(ROLL_PARTS - 1).join(''));
  return out;
}

function longest(parts) {
  return parts.reduce((a, b) => (a.length >= b.length ? a : b));
}

/* 主入口：接管一个气泡元素的文案与定时器。
   定时器挂在元素上（_t 短句收尾 / _r 轮播推进），重复调用会先清旧的，
   所以连续 say 不会出现两段文案叠在一起。 */
function sayRoll(bubble, text, ms) {
  if (!bubble) return;
  const full = String(text == null ? '' : text);
  clearTimeout(bubble._t);
  clearTimeout(bubble._r);
  bubble.style.minWidth = '';
  bubble.textContent = full;
  bubble.classList.add('show');

  if (full.length <= ROLL_MIN) {
    bubble._t = setTimeout(() => bubble.classList.remove('show'), ms || HOLD_DEFAULT);
    return;
  }

  /* 先按最长那段锁一次宽度：轮播换段时气泡不会一缩一胀 */
  const parts = splitSay(full);
  bubble.textContent = longest(parts);
  bubble.style.minWidth = bubble.offsetWidth + 'px';

  let i = 0;
  const step = () => {
    bubble.textContent = parts[i];
    const hold = Math.max(MS_MIN, parts[i].length * MS_PER_CHAR);
    i += 1;
    if (i < parts.length) {
      bubble._r = setTimeout(step, hold);
    } else {
      bubble._r = setTimeout(() => {
        bubble.classList.remove('show');
        bubble.textContent = full;      // 收起来后还原全文，下次直接贴不会只剩最后一段
        bubble.style.minWidth = '';
      }, hold);
    }
  };
  step();
}

/* 气泡挂在角色正上方居中；她贴到窗口边上时，长句会顶出屏幕被裁掉——报余额那几句
   比点击台词长一倍，是第一个真撞上的。这里按**布局尺寸**算一次溢出（用
   `offsetWidth` 而不是 `getBoundingClientRect`，免得量到 bubble-in 还没放完的缩放），
   再把气泡整体挪回视口内、留 6px 边。`PET_W` 从 pet-mount 取，不在这里认死盒子。 */
function fitBubble(bubble, petEl) {
  if (!bubble || !petEl) return;
  bubble.style.left = '';
  const pr = petEl.getBoundingClientRect();
  if (!pr.width) return;
  const k = pr.width / G.pet.PET_W;            // 桌宠尺寸倍率（容器 scale）
  const half = bubble.offsetWidth * k / 2;
  const cx = pr.left + pr.width / 2;
  const pad = 6;
  const overRight = cx + half - (window.innerWidth - pad);
  const overLeft = pad - (cx - half);
  if (overRight > 0.5) bubble.style.left = 'calc(50% - ' + overRight.toFixed(1) + 'px)';
  else if (overLeft > 0.5) bubble.style.left = 'calc(50% + ' + overLeft.toFixed(1) + 'px)';
}

G.pet = G.pet || {};
G.pet.sayRoll = sayRoll;
G.pet.fitBubble = fitBubble;
G.pet.splitSay = splitSay;
})(window.Garden);
