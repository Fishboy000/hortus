/* 桌宠「深深」· 花朵径向菜单 —— 右键桌宠打开，挂在「开心跃动」的帧号上
   行为口径：项目记录/2026-11-21_桌宠交互_取证与实现手册.md §十
   搬入说明：项目记录/2026-11-22_桌宠花朵菜单_搬入正式版.md
   样式：css/pet-menu.css（锚点基准与样机不同的原因写在那份文件开头）

   这个文件只管「菜单自己怎么弹、怎么收、点花瓣交给谁」，不碰视频播放之外的任何状态：
   她的动画由 pet-motion 放、开关窗由 pet-react 管。花瓣的形状与动作都在
   G.pet.petals 注册表里（核心三瓣 + 扩展自注册），这里只按 id 取形状 / 调 run。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* ---------------- 时序 ----------------
   「开心跃动」逐帧 alpha 轮廓量出来的拐点（_probe_hop.py）：
     f74 起播蓄势 → f89 起跳（身体向上抽长、冒爱心）→ f119 最高点 → f155 落定
   弹射时长 = (119−89) ÷ 24 ÷ 倍速，正好在到达最高点那一刻结束 —— 改倍速不用重调任何时间。 */
const HOP = { from: 74, takeoff: 89, apex: 119, to: 155 };
const RATE = 2;                 // 跃动倍速（2× → 弹射 625ms）
const RISE_MIN = 240;           // 极快倍速下别让弹射短到看不见
const BOUNCE_MS = 340;          // 到位回弹：花瓣在这一下里开满
const CLOSE_MS = 260;

/* ---------------- 几何 ----------------
   花盘挂在哪、朝哪弹、要不要夹进窗口，全在 pet-menu-geom.js（本文件已贴 400 行红线）。
   坐标一律相对 .pet 盒子、屏幕 px；只有脚底要乘「桌宠尺寸」的缩放。 */
const GM = G.pet.menuGeom;

const BUD_D = 'M12 8.8C10 7 10 4.5 12 3c2 1.5 2 4 0 5.8zM15.2 12c1.8-2 4.3-2 5.8 0'
  + '-1.5 2-4 2-5.8 0zM12 15.2c2 1.8 2 4.3 0 5.8-2-1.5-2-4 0-5.8zM8.8 12c-1.8 2-4.3 2-5.8 0'
  + ' 1.5-2 4-2 5.8 0z';

let pet = null, pf = null, bloom = null, ring = null, bud = null;
let openFlag = false;
let down = false;               // false = 朝上弹（头顶）· true = 朝下弹（顶上放不下时翻到脚下）
let backTo = null;              // 打开前她停在哪儿：'hold' / 'stand' / null
let timers = [];
let shift = 0;                  // 垂直夹取偏移：窗口/边缘放不下时把花盘整体挪一点（px，已含缩放）
let guardTimer = 0, openSeq = 0;  // 花心自检定时器 + 打开代次（挡收起后残留的回调）

function S() { return G.pet.S; }
function M() { return G.pet.motion; }

function pfClear() {
  timers.forEach(clearTimeout);
  timers = [];
}

function pfLater(fn, ms) {
  const t = setTimeout(fn, ms);
  timers.push(t);
  return t;
}

function riseMs() {
  return Math.max(RISE_MIN, Math.round((HOP.apex - HOP.takeoff) / M().FPS / RATE * 1000));
}

/* 在指定帧「到点」时触发一次（菜单挂在开心跃动的起跳帧 f89 上）。
   fromFrame 是这一段的起播帧：换源时 seek 还没生效，currentTime 还是上一段的旧值，
   旧值若已越过目标帧，第一帧就会误判「早过了」—— 所以先等时间落到起播点附近再开判。
   只服务菜单，所以留在这一层，不往播放内核里加（那个文件已贴着 400 行红线）。 */
function onceAtFrame(key, frame, fromFrame, fn) {
  const v = G.pet.video();
  const target = frame / M().FPS;
  let armed = false, fired = false, seq = openSeq;
  const tick = () => {
    if (fired || seq !== openSeq || v.dataset.key !== key) return;
    if (!armed) {
      if (Math.abs(v.currentTime - fromFrame / M().FPS) < 0.5) armed = true;
      requestAnimationFrame(tick);
      return;
    }
    if (v.currentTime >= target) { fired = true; fn(); return; }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

/* ---------------- 建 DOM ----------------
   六瓣 = 固定三瓣（chat/manage/setting）+ pet.petals 三个自定义槽位。
   形状（label/d/c）一律取自注册表；绑定了但没注册的 id（扩展脚本缺席、
   star 尚无 run）就空着这个槽 —— 不补位、不报错，CSS 的 --n 按实际瓣数走。 */
function petalIds() {
  return G.pet.petals.ids().filter(function (id) { return !!G.pet.petals.shape(id); });
}
function petalHtml(id, i) {
  const p = G.pet.petals.shape(id);
  return '<li class="pf-slot" style="--i:' + i + '">'
    + '<button type="button" class="pf-petal" data-act="' + p.id + '" data-label="' + p.label + '">'
    + '<span><svg viewBox="0 0 24 24"><path d="' + p.d + '"/>' + (p.c || '') + '</svg>' + p.label + '</span>'
    + '</button></li>';
}
function rebuild() {
  if (!ring) return;
  const ids = petalIds();
  ring.style.setProperty('--n', String(ids.length));
  ring.innerHTML = ids.map(petalHtml).join('');
  G.pet.log('✿ 花瓣按槽位重画：' + (ids.join(' / ') || '全空'));
}

function mount() {
  pet = G.pet.el();
  if (!pet || pf) return !!pf;

  const ids = petalIds();
  pf = document.createElement('div');
  pf.className = 'pf';
  pf.id = 'petMenu';
  pf.innerHTML = '<div class="pf-bloom" id="petBloom">'
    + '<ul class="pf-ring" id="petRing" style="--n:' + ids.length + ';--pf-r:56px">'
    + ids.map(petalHtml).join('')
    + '</ul>'
    + '<button type="button" class="pf-bud" id="petBud" aria-label="收起菜单" title="收起菜单">'
    + '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3.2"/><path d="' + BUD_D + '"/></svg>'
    + '</button></div>';
  pet.appendChild(pf);

  bloom = pf.querySelector('.pf-bloom');
  ring = pf.querySelector('.pf-ring');
  bud = pf.querySelector('.pf-bud');
  bind();
  G.pet.petals.onChange(rebuild);   // 槽位改了 / 新扩展注册了，就地重画花瓣
  G.pet.log('花朵菜单已挂载（右键桌宠打开）');
  return true;
}

/* ---------------- 弹出 / 收起 ---------------- */
/* 弹射：位移 / 缩放 / 透明度同一条动画，每段 keyframe 各自带 easing ——
   透明度单独走贝塞尔（低→高）才「透」得自然，位移才不会被她身体边缘咬住。
   起点压在**她胸口**（位移 84px、缩放 .28）：花盘被 <video> 挡在身后，看着像从身体里拉出来。 */
function rise(rise_) {
  const D = GM.dir(down);
  ring.classList.remove('open');
  bud.classList.remove('open');
  bloom.getAnimations().forEach(function (a) { a.cancel(); });
  bloom.animate([
    { transform: GM.at(down, shift, D * 84, .28), opacity: 0, offset: 0, easing: 'cubic-bezier(.15,.7,.3,1)' },
    { transform: GM.at(down, shift, D * 38, .64), opacity: .55, offset: .45, easing: 'cubic-bezier(.25,1,.35,1)' },
    { transform: GM.at(down, shift, -D * 8, 1.07), opacity: 1, offset: .86, easing: 'cubic-bezier(.3,.9,.4,1)' },
    { transform: GM.at(down, shift, 0, 1), opacity: 1, offset: 1 },
  ], { duration: rise_, easing: 'linear', fill: 'forwards' });

  // 生长花瓣：「即将到达最高处」才开始（弹射 78% 处），错峰 42ms
  pfLater(function () {
    ring.classList.add('open');
    bud.classList.add('open');
  }, Math.round(rise_ * 0.78));

  // 到位动效：回弹一下，花瓣在这一下里几乎开满（最后一瓣比回弹晚 ~70ms 收尾）
  // 回弹收尾时顺手做一次花心自检：位置跑偏就地复位（见 guardBud 的注释）
  pfLater(function () {
    const bounce = bloom.animate([
      { transform: GM.at(down, shift, 0, 1), offset: 0 },
      { transform: GM.at(down, shift, -D * 7, 1.12), offset: .3 },
      { transform: GM.at(down, shift, D * 2, .96), offset: .62 },
      { transform: GM.at(down, shift, -D * 3, 1.03), offset: .82 },
      { transform: GM.at(down, shift, 0, 1), offset: 1 },
    ], { duration: BOUNCE_MS, easing: 'cubic-bezier(.3,.9,.4,1)' });
    bounce.onfinish = guardBud;
  }, rise_);
}

/* 花心自检（用户 2026-11-22 报「花朵菜单有时候会丢失中心圆」）。
   花心本该落在花盘正中：`.pf-bud` 是 `left/top:50%` + `margin:-28px`，相对 `.pf-bloom`。
   真机截图里拍到过它跑到花盘左上角、只露出几个绿色碎片 —— 而那种位置只在
   「绝对定位的包含块不是 bloom、而是 0×0 的 .pf」时才可能出现。
   原因未知、也不便靠猜去改结构，所以这里收敛成一道自检：量到偏移就把它挂回 bloom
   并清掉内联样式，宁可重新生一次，也别让她「没有心」。
   正常时零开销（两次 rect + 一次比较），不做任何改动。 */
function guardBud() {
  if (!bud || !bloom) return false;
  const f = bloom.getBoundingClientRect();
  const b = bud.getBoundingClientRect();
  const dx = (b.left + b.width / 2) - (f.left + f.width / 2);
  const dy = (b.top + b.height / 2) - (f.top + f.height / 2);
  const orphan = bud.parentElement !== bloom;
  if (!orphan && Math.abs(dx) <= 6 && Math.abs(dy) <= 6) return false;
  const where = orphan ? (bud.parentElement && bud.parentElement.className) : 'bloom';
  if (orphan) bloom.appendChild(bud);
  bud.removeAttribute('style');
  G.pet.log('⚠ 花心位置异常（dx=' + Math.round(dx) + ' dy=' + Math.round(dy)
    + '，原父级=' + where + '），已挂回花盘中心');
  return true;
}

/* 花心自检常驻调度：guardBud 原来只绑 bounce.onfinish（一次性），refit 的 cancel 走
   oncancel 不触发它 → 弹射结束约 1s 后自检通道永久关闭（实测 C/D）。改成打开期每
   200ms 探一次（正常时零写入）。
   ★ 用 setInterval 而不是 rAF：这里只要 5Hz，而 rAF 在打开期会把整页拖成「每帧出帧」
   ——实测 60fps 空转约 0.85% 单核（tools/_pet_idle_load.py），其中回调体只占 7%，
   其余全是整帧生命周期。原来写「rAF 后台自动降频不堆积」的理由不成立：菜单打开时
   用户正在交互，窗口必定可见，后台节流不会发生；setInterval 也不累积（错过就只发一次）。 */
function guardLoop() {
  if (!openFlag) { guardStop(); return; }
  guardBud();
}
function guardStart() {
  if (guardTimer) return;
  guardTimer = setInterval(guardLoop, 200);
}
function guardStop() {
  if (guardTimer) clearInterval(guardTimer);
  guardTimer = 0;
}

/* 桌宠尺寸变了：`--pf-inv`（菜单对 .pet 缩放的抵消比例）必须在 open() 时算一次，
   之后尺寸再变就过期了 —— 实测菜单开着时从 100% 调到 150%，花心从 56px 涨到 126px
   （双重缩放），花瓣会互相压住、整朵花糊成一团。这里按新的比例重算抵消，
   再把花盘按新的夹取偏移落回原位；动画已 fill:forwards 停在旧终点，先 cancel。 */
function refit() {
  if (!openFlag || !pf) return false;
  pf.style.setProperty('--pf-inv', String(1 / GM.petScale()));
  shift = GM.fitShift(down);
  pf.style.left = GM.anchorX() + 'px';
  bloom.getAnimations().forEach(function (a) { a.cancel(); });
  bloom.style.transform = GM.at(down, shift, 0, 1);
  guardBud();                     // cancel 掉 bounce 后 onfinish 不会来，这里补一次自检
  G.pet.log('✿ 桌宠尺寸变了，花盘按新比例重新落位（shift=' + shift + '）');
  return true;
}

function hideBloom() {
  if (bloom) bloom.getAnimations().forEach(function (a) { a.cancel(); });
  if (pf) pf.classList.remove('on');
}

/* 收：先缩回她身后再隐藏，别「啪」地消失。
   起点读**当前计算值**（必须在 cancel 之前读，cancel 之后计算值就退回 CSS 基础态了），
   弹射途中被收起时才不会先瞬移到终点再缩。 */
function collapse() {
  pfClear();
  ring.classList.remove('open');
  bud.classList.remove('open');
  const cs = getComputedStyle(bloom);
  const from = { transform: cs.transform, opacity: cs.opacity };
  hideBloom();
  const out = bloom.animate([
    { transform: from.transform, opacity: from.opacity, offset: 0 },
    { transform: GM.at(down, shift, GM.dir(down) * 72, .38), opacity: 0, offset: 1 },
  ], { duration: CLOSE_MS, easing: 'cubic-bezier(.4,0,.75,.5)', fill: 'forwards' });
  out.onfinish = hideBloom;
}

/* ---------------- 开 / 关 ---------------- */
/* 打开前她停在哪儿要记下来：停在 AI 窗边压扁待命时右键，关掉菜单得趴回去，
   不然窗还开着、人却站到了角落里，那条链路就断了。 */
function remember() {
  const s = S();
  backTo = (s.curState === 'summon' && (s.phase === 'hold' || s.phase === 'stand')) ? s.phase : null;
}

function open() {
  if (openFlag) return false;
  if (!mount()) return false;
  pfClear();
  G.pet.clearTimers();            // 先掐掉上一轮跑位/敲击，别两条链抢同一部 video
  remember();
  openFlag = true;
  pet.classList.add('menu-open');
  S().curState = 'menu';
  G.pet.setPhase('none');
  guardStart();                   // 花心自检覆盖整个打开期，不再只靠 bounce.onfinish

  /* scale(s)×scale(1/s) 相消 → 花盘恒定 178px，锚点仍随桌宠走；弹射前设好 */
  pf.style.setProperty('--pf-inv', String(1 / GM.petScale()));
  const ms = riseMs();
  M().playRange('clickHop', HOP.from, HOP.to, RATE, settle);
  // 起跳那一帧才开始弹射（藏在 video 后面，所以观感是「她一跳，花从身后升出来」）
  onceAtFrame('clickHop', HOP.takeoff, HOP.from, function () {
    if (S().curState !== 'menu') return;
    down = GM.needDown();
    shift = GM.fitShift(down);              // 窗口边缘先算好垂直偏移，再起弹射动画
    pf.classList.toggle('down', down);
    pf.style.left = GM.anchorX() + 'px';    // 贴右边缘时把花盘夹回窗口内
    pf.classList.add('on');
    rise(ms);
    G.pet.log('✿ 花朵菜单弹出（' + (down ? '朝下·头顶放不下' : '朝上') + '）：弹射 '
      + ms + 'ms（未展开）→ 长花瓣 → 回弹 ' + BOUNCE_MS + 'ms');
  });
  G.pet.log('✿ 右键 → 开心跃动 f' + HOP.from + '→' + HOP.to + '（' + RATE + '×）：f'
    + HOP.takeoff + ' 起跳弹射 → f' + HOP.apex + ' 到最高点');
  return true;
}

/* 跃动播完（f155 落定）：她站定待机，**花留在原位**，等用户点花瓣或再右键收起。
   curState 保持 'menu' —— 语义上「菜单开着」，而且 leave() 靠它判断「这次收起要不要接管」。
   别在这里回 backTo：那会把她切回压扁待命，花却还挂在半空。 */
function settle() {
  if (!openFlag) return;
  G.pet.react.toIdle(true);
  S().curState = 'menu';
}

/* 菜单收起之后去哪：原本停在 AI 窗边就回到那条链路，否则回待机。
   若注册表里的花瓣动作已经把状态改掉了，就什么都不做。 */
function leave() {
  if (S().curState !== 'menu') return;
  if (backTo === 'hold' && G.pet.react.panelOpen()) {
    S().curState = 'summon';
    G.pet.setPhase('none');
    G.pet.react.enterHold();
    return;
  }
  if (backTo === 'stand' && G.pet.react.panelOpen()) {
    S().curState = 'summon';
    G.pet.setPhase('none');
    G.pet.react.toStand();
    return;
  }
  G.pet.react.toIdle(true);       // 保持原位：刚把花收起来，人就跳回角落会很突兀
}

function close() {
  if (!openFlag) return false;
  openFlag = false; openSeq++;   // 代次 +1：这一轮挂起的起跳帧回调直接作废，别把收起又弹回来
  pet.classList.remove('menu-open');
  guardStop();                    // 收起就停自检，别留常驻 rAF
  pfClear();
  collapse();
  G.pet.log('✿ 花朵菜单收起');
  pfLater(leave, CLOSE_MS);       // 等收起动画走完再切她的动画
  return true;
}

function toggle() {
  return openFlag ? close() : open();
}

function isOpen() { return openFlag; }

/* ---------------- 花瓣：只按 id 调注册表 ----------------
   具体动作由各模块自己注册 run()，菜单不认识任何扩展，也不按名字分支。 */
function petalAct(e) {
  const btn = e.target.closest('.pf-petal');
  if (!btn) return;
  e.stopPropagation();
  const act = btn.dataset.act;
  const label = btn.dataset.label;
  close();
  if (G.pet.petals.run(act)) return;
  G.pet.log('✿ 花瓣「' + label + '」(' + act + ') → 未接线');
  G.pet.say(label + '：还没接线', 1100);
}

/* ---------------- 事件 ----------------
   菜单里的任何指针事件都不能漏给桌宠：漏下去就变成「点花瓣顺手把她戳了一下」
   或者「在菜单上拖动把她拖走」。 */
function bind() {
  pet.addEventListener('contextmenu', function (e) {
    e.preventDefault();
    e.stopPropagation();
    toggle();
  });
  // 左键按住桌宠本体准备拖动时，先把花收起来，别让它跟着一路飘。
  // ★ 花瓣 / 花蕾是菜单自己的按钮，必须排除：点它们时若在这里先 close()，
  //   collapse() 会把 .pf 设成 visibility:hidden + pointer-events:none，
  //   紧随其后的 click 就派发不到花瓣，petalAct 永远不执行 ——
  //   表现就是「点花瓣只把菜单关了、功能完全没触发」（R24 吩咐 bug）。
  pet.addEventListener('pointerdown', function (e) {
    if (e.button !== 0 || !openFlag) return;
    if (e.target.closest && e.target.closest('.pf')) return;
    close();
  }, true);
  pf.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
  pf.addEventListener('contextmenu', function (e) {
    e.preventDefault();
    e.stopPropagation();
  });
  ring.addEventListener('click', petalAct);
  bud.addEventListener('click', function (e) {
    e.stopPropagation();
    close();
  });

  /* 点页面别处（空白 / 抽屉 / 树节点 / 输入框）自动收起菜单。
     挂在 document 捕获阶段：不受目标组件 stopPropagation 的影响，点到哪都能收。
     三道排除，缺一不可：
       · button!==0 —— 右键是 toggle（开/收）。若在 pointerdown 先 close，紧随的
         contextmenu 又 toggle 打开，「右键收起」就变成「收了又弹」。
       · !openFlag —— 菜单没开，无事可做。
       · 目标在 #pet 内 —— 桌宠本体 / 花瓣 / 花蕾各有自己的关闭逻辑，这里不插手；
         菜单 DOM 是 pet 的子节点，一并排除（点花瓣不能先被外部收起打断）。 */
  document.addEventListener('pointerdown', function (e) {
    if (e.button !== 0 || !openFlag) return;
    if (e.target.closest && e.target.closest('#pet')) return;
    close();
  }, true);
}

const api = {
  mount, open, close, toggle, isOpen, rebuild,
  refit,                  // 桌宠尺寸变化时由 pet-mount.setScale 调用：重算抵消与落位
  guardBud,               // 花心自检（弹射结束自动跑一次，也可手动调）
};

G.pet.menu = api;

})(window.Garden);
