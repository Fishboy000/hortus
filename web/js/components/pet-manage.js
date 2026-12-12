/* 桌宠 · 管理面板 —— 右键 → 花朵菜单 →「管理」瓣弹出的小面板。
   只放高频的 A 类自身开关：音效 / 待机小动作 / 尺寸 / 回角落。

   为什么不写新执行逻辑：四项的落库与动画全在 pet-self.js 的 G.petself.run()
   里（整词表 → quiet/still/bigger/smaller/corner → pet-prefs.set），面板只是
   给同一批命令做一层按钮皮肤。这里新增的只有「怎么显示当前状态」和「怎么收起」，
   别把 save / setScale / toIdle 之类的活搬到这里——那会让同一件事有两个出口。

   层级与挂载：和 .order-box 一样 append 到 .pet（不是 fixed），所以桌宠移动/缩放
   时面板跟着走；--z-inner+4 压过 <video>，但低于花朵菜单弹出时的身体遮挡层。
   花瓣点击路径里 petalAct 已先 close() 菜单，面板延迟到收起动画走完再弹。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

let box = null;
let openFlag = false;
let openTimer = 0;
let outsideBound = false;
const SHOW_DELAY = 300;       // 花朵菜单 CLOSE_MS(260) + 余量：错开花瓣缩回身后的动画

/* 拖尺寸滑块时钉住面板的屏幕水平中心（px）；null = 正常跟随桌宠。
   原因：setSize 会让桌宠重贴待机位，面板挂在 .pet 内会跟着左右晃。
   lockDown 同时钉住弹射方向，避免桌宠位移把面板翻到另一边。 */
let lockX = null;
let lockDown = null;

function prefs() { return G.pet.prefs && G.pet.prefs.get && G.pet.prefs.get(); }
function state() { return prefs() || {}; }

/* 每个按钮点下去发哪句整词命令 —— 全交给 G.petself.run，执行逻辑只有一份。
   尺寸已换成滑块，走 G.petself.setSize(精确值)，不在这里占 CMD 条目。 */
const CMD = {
  sfx: () => (state().sfx === false ? '开开音效' : '安静点'),
  idle: () => (state().idle_rotate === false ? '动起来' : '别动了'),
  corner: () => '回原位',
};

function row(act, label, value) {
  return '<button type="button" class="pm-row" data-act="' + act + '">'
    + '<span>' + label + '</span><b>' + value + '</b></button>';
}

function render() {
  if (!box) return;
  const s = state();
  const size = Number(s.size) || 100;
  box.innerHTML = '<div class="pm-head"><span>桌宠管理</span>'
    + '<button type="button" class="pm-x" data-act="close" aria-label="收起面板">×</button></div>'
    + row('sfx', '音效', s.sfx === false ? '关' : '开')
    + row('idle', '小动作', s.idle_rotate === false ? '关' : '开')
    + '<div class="pm-size"><span>尺寸 <b>' + size + '%</b></span>'
    + '<input type="range" class="pm-range" min="50" max="150" step="10" value="' + size + '"'
    + ' style="--pm-fill:' + ((size - 50) / 100 * 100) + '%" data-act="size" aria-label="桌宠尺寸"></div>'
    + row('corner', '回角落', '↩');
}

function mount() {
  if (box) return true;
  const pet = G.pet.el && G.pet.el();
  if (!pet) return false;
  box = document.createElement('div');
  box.className = 'pm';
  box.id = 'petManage';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', '桌宠管理');
  pet.appendChild(box);
  box.addEventListener('click', onClick);
  /* 滑块：input 是拖动过程中持续触发的，只发精确值 + 原地改数字，
     绝不能调 render() 重建 innerHTML —— 那会把正在拖的 input 从 DOM 摘掉，拖一下就断。 */
  box.addEventListener('input', onInput);
  /* 松手解除钉住：pointerup 覆盖鼠标/触摸、keyup 覆盖键盘改值、change 兜底，
     三者走同一个幂等 unlock，重复触发无害。 */
  box.addEventListener('pointerup', unlock);
  box.addEventListener('keyup', unlock);
  box.addEventListener('change', unlock);
  box.addEventListener('pointerdown', (e) => e.stopPropagation());
  if (!outsideBound) {
    outsideBound = true;
    /* 面板里的事自己处理；面板外任何一次按下都收起（含右键——
       右键桌宠要开回花朵菜单，两个浮层不该同时在场）。捕获阶段挂，
       不受目标组件 stopPropagation 影响。 */
    document.addEventListener('pointerdown', (e) => {
      if (!openFlag) return;
      if (e.target && e.target.closest && e.target.closest('#petManage')) return;
      close();
    }, true);
  }
  return true;
}

function onClick(e) {
  const btn = e.target.closest && e.target.closest('[data-act]');
  if (!btn) return;
  e.stopPropagation();                 // 别让这次点击冒泡到 .pet 变成「戳她一下」
  const act = btn.dataset.act;
  if (act === 'size') return;          // 滑块的值在 input 事件里处理，这里只挡冒泡
  if (act === 'close') { close(); return; }
  const cmd = CMD[act];
  if (!cmd || !G.petself) return;
  const res = G.petself.run(cmd());
  render();
  if (act === 'corner') close();       // 回角落会复位姿态，面板跟着收
  G.pet.log('✿ 管理面板 → ' + cmd() + '：' + ((res && res.text) || ''));
}

/* 尺寸滑块：发精确值给 petself.setSize（和按钮共用同一份 save 落库），
   然后只改数值文字 + 轨道填充，不重建 DOM（否则拖动被中断）。 */
function onInput(e) {
  if (!e.target || e.target.dataset.act !== 'size' || !G.petself) return;
  e.stopPropagation();
  /* 第一次 input 就记下当前屏幕中心（必须在 setSize 之前读）——
     setSize 会让桌宠重贴待机位，不钉住面板就跟着左右晃。 */
  if (lockX === null && G.pet.menuGeom) {
    const GM = G.pet.menuGeom;
    lockX = G.pet.pos().left + GM.anchorX() * GM.petScale();
    lockDown = box.classList.contains('down');
  }
  const val = Number(e.target.value) || 100;
  const res = G.petself.setSize(val);
  const b = box.querySelector('.pm-size b');
  if (b) b.textContent = val + '%';
  e.target.style.setProperty('--pm-fill', ((val - 50) / 100 * 100) + '%');
  G.pet.log('✿ 管理面板 → 尺寸 ' + val + '%：' + ((res && res.text) || ''));
}

/* 朝哪边弹：上方优先，但按面板自己的高度算需求（面板比花盘高，借花盘的
   UP_NEED=187 在改尺寸后会失准）。box 的 scale(inv) 与 .pet 的 scale(s) 相消，
   offsetHeight 读到的就是屏幕高度。首次 open 时内容还没填（SHOW_DELAY 后才
   render），先补一次 render 再量，否则量到空壳高度、方向判错。 */
function needDown() {
  const GM = G.pet.menuGeom;
  const s = GM.petScale();
  const p = G.pet.pos();
  const h = (box.offsetHeight || 180) + 10;    // 面板高 + 贴边间隙
  const up = p.top - (G.pet.topbarH() + 4);
  const down = G.pet.appSize().h - (p.top + GM.PET_H * s);
  if (up >= h) return false;
  if (down >= h) return true;
  return up < down;                              // 两边都放不下就选空间大的那边
}

/* 落位：贴着桌宠放（头顶上方 / 脚底下方留 10px 屏幕间隙），不再写死 -262px
   飘在远处。anchorX() 把水平中心夹进窗口；面板用 1/s 抵消桌宠缩放，
   尺寸变化时由 pet-mount.setScale → refit 重算 inv 与方向。
   拖尺寸滑块期间改用 lockX 反算局部锚点，让面板在屏幕上原地不动。 */
function place() {
  const GM = G.pet.menuGeom;
  if (!box || !GM) return;
  if (!box.firstChild) render();                 // 首次 open：先填内容，needDown 才量得到高度
  const s = GM.petScale();
  const p = G.pet.pos();
  box.style.setProperty('--pm-inv', String(1 / s));
  /* lockX 是已夹取过的屏幕中心，反算回来仍留在窗口内，不因桌宠位移出界。 */
  const ax = lockX === null ? GM.anchorX() : (lockX - p.left) / s;   // 不取整，屏幕中心丝毫不移
  box.style.setProperty('--pm-x', ax + 'px');
  box.classList.toggle('down', lockDown === null ? needDown() : lockDown);
}

/* 松手后解除钉住、重新贴合桌宠。幂等，多个事件都可调。 */
function unlock() {
  if (lockX === null) return;
  lockX = null;
  lockDown = null;
  place();
}

function open() {
  if (openFlag) return;
  if (!mount()) return;
  openFlag = true;
  place();
  clearTimeout(openTimer);
  openTimer = setTimeout(() => {
    if (openFlag) { render(); box.classList.add('show'); }
  }, SHOW_DELAY);
}

function close() {
  if (!openFlag) return;
  openFlag = false;
  clearTimeout(openTimer);
  lockX = null;                 // 中途收起也要解钉，下次 open 直接跟随桌宠
  lockDown = null;
  if (box) box.classList.remove('show');
}

function toggle() { return openFlag ? (close(), false) : (open(), true); }
function isOpen() { return openFlag; }

/* refit 暴露给 pet-mount.setScale：桌宠尺寸变化时重算 --pm-inv / 落位。
   close 态也允许重算（box 在就写），下次 open 直接用新比例。 */
G.pet.manage = { mount, open, close, toggle, isOpen, refit: place, state: () => ({ open: openFlag }) };

})(window.Garden);
