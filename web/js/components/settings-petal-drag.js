/* 设置 → 桌宠 → 花瓣盘 · 拖拽层
   只做三件事：造替身、让它跟手、让它从 A 飞到 B。谁该飞去哪由调用方决定，
   这里不认识「槽位」「花瓣堆」，也不读写设置 —— 换瓣的业务判断在主文件。

   跟手口径对齐桌宠的快速跳转排序（web/js/components/pet-quick-sort.js）：
   记下按下点相对卡片中心的偏移，移动时让替身中心 = 指针 − 该偏移，
   不做居中吸附、不加 scale 弹出。指针在原地，卡片就不会往右上角飘。

   ★ translate 与 rotate 必须写在同一个 transform 里（11-29 踩过）：
   分两句写时 rotate 会把已经位移过的坐标系再转一次，替身斜着飞走。
   ★ 替身挂 body：.settings 有弹入动画（transform），fixed 会退化成相对它定位。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function sizeOf(el) {
  const cs = getComputedStyle(el);
  return { w: parseFloat(cs.width) || 56, h: parseFloat(cs.height) || 56 };
}

function faceHtml(shape) {
  return '<span class="petal-face">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + shape.d + '"/>' + (shape.c || '') + '</svg>'
    + '<em>' + shape.label + '</em></span>';
}

/* rot = 替身的总角度（花瓣自身 45° + 所在槽位/扇面的角度） */
function makeGhost(shape, w, h, rot, colors) {
  const g = document.createElement('div');
  g.className = 'petal-ghost';
  g.style.width = w + 'px';
  g.style.height = h + 'px';
  g.style.background = 'linear-gradient(145deg,' + colors.a + ',' + colors.b + ')';
  g.dataset.rot = String(rot);
  g.style.transform = 'translate3d(0,0,0) rotate(' + rot + 'deg)';
  g.style.setProperty('--a', (rot - 45) + 'deg');   // face 反向抵消，字始终正
  g.innerHTML = faceHtml(shape);
  return g;
}

/* grab = 按下点 − 卡片中心；x/y 是指针位置 */
function placeGhost(g, x, y, size, grab, rot) {
  g.style.transform = 'translate3d(' + (x - grab.x - size.w / 2) + 'px,'
    + (y - grab.y - size.h / 2) + 'px,0) rotate(' + rot + 'deg)';
  g.style.setProperty('--a', (rot - 45) + 'deg');
  g.dataset.rot = String(rot);
}

/* 取消拖拽：替身飞回原位，落定后回调（主文件用它把原节点恢复可见） */
function flyBack(ghost, rect, size, cb) {
  const from = ghost.style.transform;
  const rot = ghost.dataset.rot || '45';
  const anim = ghost.animate([
    { transform: from, opacity: .95 },
    { transform: 'translate3d(' + (rect.left + rect.width / 2 - size.w / 2) + 'px,'
      + (rect.top + rect.height / 2 - size.h / 2) + 'px,0) rotate(' + rot + 'deg)', opacity: 1 },
  ], { duration: 280, easing: 'cubic-bezier(.3,.8,.4,1)' });
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    ghost.remove();
    if (cb) cb();
  };
  anim.onfinish = finish;
  anim.oncancel = finish;
  setTimeout(finish, 380);      // 系统打断动画时也要把原节点放回来
}

/* 从 from 矩形飞到 toRect，落地时给目标一个短促的「按下去又回弹」 */
function flyTo(opts) {
  const from = opts.from, to = opts.toRect, shape = opts.shape;
  if (!from || !to) return;
  const w = opts.size ? opts.size.w : 56, h = opts.size ? opts.size.h : 56;
  const fromRot = opts.rot == null ? 45 : opts.rot;
  /* 最短弧：直接数值补间会「拧一整圈」 */
  const toRot = fromRot + G.settingsPetalGeom.norm(opts.toRot - fromRot);
  const g = makeGhost(shape, w, h, fromRot, opts.colors);
  document.body.appendChild(g);
  const sx = from.left + from.width / 2, sy = from.top + from.height / 2;
  const tx = to.left + to.width / 2, ty = to.top + to.height / 2;
  /* 替身自身转了 45°，可见宽度是 (w+h)/√2，缩放到目标尺寸才不突然变大/变小 */
  const ghostBox = (w + h) / Math.SQRT2;
  const scale = Math.max(.55, Math.min(1.4, to.width / Math.max(1, ghostBox)));
  /* 原地落位（卡片本来就压在目标上）用短促吸附收尾，远距离才走 560ms */
  const dist = Math.hypot(tx - sx, ty - sy);
  const timing = { duration: dist < 46 ? 220 : 560, easing: 'cubic-bezier(.22,.9,.28,1)' };
  const anim = g.animate([
    { transform: 'translate3d(' + (sx - w / 2) + 'px,' + (sy - h / 2) + 'px,0) rotate(' + fromRot + 'deg) scale(1)' },
    { transform: 'translate3d(' + (tx - w / 2) + 'px,' + (ty - h / 2) + 'px,0) rotate(' + toRot + 'deg) scale(' + scale + ')' },
  ], timing);
  g.querySelector('.petal-face').animate([
    { rotate: (-fromRot) + 'deg' },
    { rotate: (-toRot) + 'deg' },
  ], timing);
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    g.remove();
    if (opts.onLand) opts.onLand();
  };
  anim.onfinish = finish;
  anim.oncancel = finish;
  setTimeout(finish, 900);
}

G.settingsPetalDrag = { sizeOf, faceHtml, makeGhost, placeGhost, flyBack, flyTo };
})(window.Garden);
