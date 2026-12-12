window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 星标粒子：从按钮中心沿圆周迸发一圈金点，WAAPI 播完自删，不累积节点。

   做成独立模块是因为它有两个调用方——主界面的星标节点（app-side.js）和
   内置浏览器工具栏的收藏星（browser-fav.js）。两边要的是同一个观感：
   用户在两处看到的「收藏」应当是同一个动作，只是位置不同。

   取消收藏不调用它：庆祝「取消」读起来是反的（app-side 的 shrink 同理）。

   粒子挂 body、position: fixed（样式在 css/microfx.css 的 .star-p），
   所以坐标直接取按钮的视口矩形。`prefers-reduced-motion` 下整段跳过。 */

function burst(anchor) {
  if (!anchor || !anchor.animate) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const r = anchor.getBoundingClientRect();
  const cx = r.left + r.width / 2;
  const cy = r.top + r.height / 2;
  const N = 12;
  for (let i = 0; i < N; i++) {
    const p = document.createElement('span');
    p.className = 'star-p';
    const sz = 3 + Math.random() * 2.4;
    p.style.left = cx + 'px';
    p.style.top = cy + 'px';
    p.style.width = sz + 'px';
    p.style.height = sz + 'px';
    document.body.appendChild(p);
    const ang = (i / N) * Math.PI * 2 + (Math.random() - .5) * .55;
    const dist = (24 + Math.random() * 10) * (0.8 + Math.random() * .45);
    const dx = Math.cos(ang) * dist;
    const dy = Math.sin(ang) * dist;
    const anim = p.animate([
      { transform: 'translate(-50%,-50%) translate(0,0) scale(1)', opacity: 1 },
      { transform: 'translate(-50%,-50%) translate(' + (dx * .55).toFixed(1) + 'px,'
        + (dy * .55).toFixed(1) + 'px) scale(.8)', opacity: 1, offset: .45 },
      { transform: 'translate(-50%,-50%) translate(' + dx.toFixed(1) + 'px,'
        + dy.toFixed(1) + 'px) scale(.15)', opacity: 0 },
    ], {
      duration: 600 + Math.random() * 170,
      delay: Math.random() * 45,
      easing: 'cubic-bezier(.16,.62,.3,1)',
      fill: 'forwards',
    });
    anim.onfinish = () => p.remove();
  }
}

G.starfx = { burst };
})(window.Garden);
