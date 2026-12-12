window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 图谱拖拽：按下钉住、移动只写被拖的那个节点和它两端的线、松手把回弹交给 graphreheat。
   从 components/graphrender.js 拆出来（那文件顶着 400 行 FAIL 线，再加手势就得破线），
   拆的边界是指针手势本身：这里不碰布局、不碰高亮、不碰 DOM 结构。

   onStart 由调用方给：那边要去置「用户动过视图」的标记，并在布局还没收敛时先钉死，
   免得整图跟着重排。 */

function wire(scene, onStart) {
  const drag = d3.drag()
    .on('start', (event, d) => {
      G.graphreheat.stop();            // 上一段回弹没跑完就被抓住：先撤，别抢坐标
      onStart();
      d.fx = d.x;
      d.fy = d.y;
    })
    .on('drag', (event, d) => {
      d.x = d.fx = event.x;
      d.y = d.fy = event.y;
      G.graphdraw.moveOne(scene, d);
    })
    .on('end', (event, d) => {
      // 松手就钉在原地（不 null 掉 fx/fy）：布局是死的，用户摆哪儿就是哪儿
      d.fx = event.x;
      d.fy = event.y;
      G.graphreheat.run(scene, d);
    });
  scene.node.call(drag);
}

G.graphdrag = { wire };
})(window.Garden);
