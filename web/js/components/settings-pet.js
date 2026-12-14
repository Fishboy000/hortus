/* 设置 → 桌宠：桌宠分页。所有设置即时生效（pet-prefs.set 落库）。
   控件选型遵循 Apple HIG（2026 通用规范）：
   - 开关 switch：只有开/关两态、立即生效（显示 / 随机动作 / 工作态）
   - 滑块 slider：连续范围、精确值不重要（尺寸 50–150% / 音量 0–100）
   - 步进 stepper：小幅精确整数（随机间隔秒数）
   - 分段 seg：2–5 个互斥短选项（互动时长 短/中/长）
   一条铁律：一行只放一种控件 —— 不再把「开关+步进+按钮」挤在一行。
   声音只有一个音量滑块：拖到 0 即静音（sfx 随 volume 派生，不再单独给开关）。
   样式集中在 settings-pet.css（作用域锁 data-pane="pet"）。

   上一轮清掉的灰色小字注释不恢复 —— 层次靠分组与状态表达，不靠堆文字。

   注意：设置遮罩（--z-scope 90）盖过桌宠（--z-pet 85），在面板里看不到她 ——
   音效有「试听」可当场验；其余项调完关面板再看（用户 18:14 定：先复用，别造第二套壳）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el } = G.ui;

const LEN_LABEL = { short: '短（约 3 秒）', normal: '中（约 6 秒）', long: '长（约 9 秒）' };
let swEnabled = null, swRotate = null, swWork = null, swPerch = null;
let volVal = null, secSpan = null, sizeVal = null, seg = null;
let heroRef = null, heroStateRef = null, hostRef = null, tryBtnRef = null;
const sliders = [];   // 滑块实例集合，refresh 时统一对齐（库里的值晚到）

/* getVal 一律读 live：连点两次也不会拿挂载时的快照算旧账。 */
const live = () => G.pet.prefs.get();

/* 语义分组：一个两字标题 + 若干行。标题是结构标签，不是被清掉的注释小字。 */
function group(title) {
  const g = el('div', 'petset-group');
  g.appendChild(el('div', 'petset-group-h', title));
  return g;
}

/* 极简小鱼头像：内联 SVG、用 currentColor 随 hero 启用态变色。
   自己画的几何形，不引入桌宠素材（CC BY-NC-SA，不商用）。 */
function fishAvatar() {
  const NS = 'http://www.w3.org/2000/svg';
  const av = el('div', 'petset-hero-av');
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 40 40');
  svg.setAttribute('width', '24');
  svg.setAttribute('height', '24');
  svg.setAttribute('aria-hidden', 'true');
  const parts = [
    ['polygon', { points: '29,20 38,13 38,27', fill: 'currentColor' }],
    ['ellipse', { cx: '18', cy: '20', rx: '12', ry: '9', fill: 'currentColor' }],
    ['circle',  { cx: '12', cy: '17', r: '2', fill: 'var(--panel)' }],
  ];
  for (const [tag, attrs] of parts) {
    const node = document.createElementNS(NS, tag);
    for (const k in attrs) node.setAttribute(k, attrs[k]);
    svg.appendChild(node);
  }
  av.appendChild(svg);
  return av;
}

/* ---- 控件工厂 ---- */

/* 开关：点击即刻写库（布尔设置，HIG 要求立即生效） */
function mkSwitch(getVal, apply) {
  const sw = el('button', 'switch');
  sw.type = 'button';
  sw.setAttribute('role', 'switch');
  sw.appendChild(el('span'));
  sw.addEventListener('click', () => apply(!getVal()));
  return sw;
}

/* 分段：互斥短选项。选中块由一条轨道上的底片跟着滑（settings.css 的 .seg），
   底片只认哪个按钮带 .on —— 所以点击先把 .on 就地翻过去，不等写库回来的那一次
   refresh，否则手指已经落下、底片还在原地等着（IPC 往返看得见）。 */
function mkSeg(apply) {
  const box = el('div', 'seg');
  for (const key of ['short', 'normal', 'long']) {
    const btn = el('button', '', LEN_LABEL[key].split('（')[0]);
    btn.type = 'button';
    btn.dataset.len = key;
    btn.addEventListener('click', () => {
      for (const b of box.children) b.classList.toggle('on', b === btn);
      apply(key);
    });
    box.appendChild(btn);
  }
  return box;
}

/* 步进：小幅精确整数（秒数）。夹取范围，防越界。 */
function stepperCtl(key, fmt, step, min, max) {
  const box = el('div', 'stepper');
  const span = el('span', '', fmt(live()[key]));
  box.appendChild(stepBtn('−', () => {
    save({ [key]: Math.max(min, live()[key] - step) });
  }));
  box.appendChild(span);
  box.appendChild(stepBtn('＋', () => {
    save({ [key]: Math.min(max, live()[key] + step) });
  }));
  return { box, span };
}

function stepBtn(ch, apply) {
  const btn = el('button', '', ch);
  btn.type = 'button';
  btn.addEventListener('click', apply);
  return btn;
}

/* 两种恢复默认：花瓣组只还原三个槽位，底部还原整页（含危险按钮） */
function resetBtn(label, cls, apply) {
  const b = el('button', cls, label);
  b.type = 'button';
  b.addEventListener('click', apply);
  return b;
}

/* 滑块：连续范围值（尺寸/音量）。
   opts.read：refresh 时从 prefs 读显示值（音量在 sfx=false 时显示 0 = 关）。
   opts.commit：松手时构造写库 patch（音量同时写 sfx = v>0，拖到 0 即静音）。
   拖动中：只更新本地数值文字 + 轨道填充 + 即时音效，不写库（避免每帧一次 IPC/磁盘）。
   松手 change：才 prefs.set 一次落库。 */
function sliderCtl(key, min, max, step, fmt, onChange, opts) {
  const o = opts || {};
  const read = o.read || ((p) => p[key]);
  const commit = o.commit || ((v) => ({ [key]: v }));
  const wrap = el('div', 'petset-slider');
  const range = document.createElement('input');
  range.type = 'range';
  range.className = 'petset-range';
  range.min = String(min);
  range.max = String(max);
  range.step = String(step);
  range.value = String(read(live()));
  range.setAttribute('aria-label', key);
  const val = el('span', 'petset-slider-val', fmt(read(live())));
  wrap.appendChild(range);
  wrap.appendChild(val);

  const paint = (v) => {
    range.style.setProperty('--pet-fill', ((v - min) / (max - min) * 100) + '%');
    val.textContent = fmt(v);
  };
  paint(read(live()));

  range.addEventListener('input', () => {
    const v = Number(range.value);
    paint(v);
    if (onChange) onChange(v);       // 本地即时预览（音量走 motion.setSfx）
  });
  range.addEventListener('change', () => {
    save(commit(Number(range.value)));
  });

  const inst = {
    sync(v) { range.value = String(v); paint(v); },
  };
  sliders.push({ inst, read });
  return wrap;
}

function save(patch) {
  G.pet.prefs.set(patch).then(refresh).catch(() => {});   // 失败 toast 由 prefs 弹
}

/* 左「标题 + 一行说明」右「控件」的行，版式与外观页同一条对齐基准 */
function row(label, ctl) {
  const wrap = el('div', 'set-group set-look-item');
  const info = el('div', 'set-look-info');
  info.appendChild(el('div', 'set-label', label));
  const box = el('div', 'set-look-ctl');
  box.appendChild(ctl);
  wrap.appendChild(info);
  wrap.appendChild(box);
  return wrap;
}

/* ---- 分段装配：每段只负责本页的一组控件，mount 只清场、串联、订阅 ---- */

/* Hero：总开关单独升格，主次一眼分明 */
function buildHero(host) {
  const hero = el('div', 'petset-hero'), info = el('div', 'petset-hero-info');
  heroRef = hero; hero.appendChild(fishAvatar());
  info.appendChild(el('div', 'petset-hero-name', '大肥鱼'));
  const state = el('div', 'petset-hero-state'); heroStateRef = state; info.appendChild(state);
  hero.appendChild(info);
  swEnabled = mkSwitch(() => live().enabled, (v) => save({ enabled: v }));
  hero.appendChild(swEnabled); host.appendChild(hero);
}

/* 外观：尺寸用滑块（范围调节，精确值不重要） */
function buildLook(host) {
  const look = group('外观');
  sizeVal = sliderCtl('size', 50, 150, 10, (v) => v + '%', (v) => {
    if (G.pet.setScale) G.pet.setScale(v); });
  look.appendChild(row('尺寸', sizeVal)); host.appendChild(look);
}

/* 声音：只有一个音量滑块，拖到 0 = 静音（sfx 随 volume 派生） */
function buildSound(host) {
  const sound = group('声音'), tryBtn = el('button', 'btn btn-mini', '试听');
  tryBtn.type = 'button'; tryBtnRef = tryBtn;
  tryBtn.addEventListener('click', () => { if (G.pet.motion) G.pet.motion.playClickSfx(); });
  volVal = sliderCtl('volume', 0, 100, 10, (v) => (v === 0 ? '关' : String(v)), (v) => {
    if (G.pet.motion && G.pet.motion.setSfx) G.pet.motion.setSfx(v / 100);
    tryBtn.disabled = v === 0;
  }, { read: (p) => (p.sfx === false ? 0 : p.volume),
      commit: (v) => ({ volume: v, sfx: v > 0 }) });
  const volRow = row('音量', volVal);
  volRow.querySelector('.set-look-ctl').appendChild(tryBtn);
  sound.appendChild(volRow); host.appendChild(sound);
}

/* 互动：随机动作 → AI 工作态 → 间隔 → 互动时长 */
function buildAct(host) {
  const act = group('互动');
  act.appendChild(row('随机动作', swRotate = mkSwitch(() => live().idle_rotate, (v) => save({ idle_rotate: v }))));
  act.appendChild(row('AI 工作态', swWork = mkSwitch(() => live().work, (v) => save({ work: v }))));
  act.appendChild(row('工作时让位', swPerch = mkSwitch(() => live().perch, (v) => save({ perch: v }))));
  const sec = stepperCtl('rotate_sec', (v) => v + '秒', 10, 10, 180);
  secSpan = sec.span;
  act.appendChild(row('间隔', sec.box));
  seg = mkSeg((v) => save({ react_len: v })); act.appendChild(row('互动时长', seg));
  host.appendChild(act);
}

/* ---- 花瓣：拖拽换瓣 ----
   真实花盘是「固定三瓣 + 三个自定义槽位」，槽位数不随动作数变；
   所以这里不放下拉框，改成把三个槽位按真实角度画出来，动作从下方花瓣堆拖上去。
   渲染 / 落点判定 / 动画全在 settings-petal.js，本页只提供分组外壳。 */
function buildPetals(host) {
  const g = group('花瓣');
  if (G.settingsPetal) G.settingsPetal.mount(g);
  /* 脚本没加载时宁可留一句实话，也别让分组空着 —— 空白 + 零报错最难查 */
  else g.appendChild(el('div', 'set-label', '花瓣盘没加载（检查 settings-petal*.js）'));
  host.appendChild(g);
}

function buildFoot(host) {
  const foot = el('div', 'petset-foot');
  foot.appendChild(resetBtn('恢复默认', 'btn btn-danger',
    () => G.pet.prefs.reset().then(refresh).catch(() => {})));
  host.appendChild(foot);
}

function mount(host) {
  hostRef = host;
  sliders.length = 0;   // 面板重开时丢弃上次的滑块实例，避免对已分离的 DOM 累加引用
  buildHero(host);
  buildLook(host);
  buildSound(host);
  buildAct(host);
  buildPetals(host);
  buildFoot(host);
  G.pet.prefs.ready().then(refresh);    // 库里的值比挂载晚到时，到了再对一次
  refresh();
  /* 扩展花瓣晚到注册时重画，否则 music 卡在「未启用」；mount 只跑一次，订阅不重复 */
  if (G.pet.petals && G.pet.petals.onChange) G.pet.petals.onChange(refresh);
}

/* 每次切到本页 / 每次改值后重画：控件状态永远跟 prefs.get() 对齐 */
function refresh() {
  const p = G.pet.prefs.get();
  paintSw(swEnabled, p.enabled);
  paintSw(swRotate, p.idle_rotate);
  paintSw(swWork, p.work);
  paintSw(swPerch, p.perch);
  if (secSpan) secSpan.textContent = p.rotate_sec + '秒';
  if (tryBtnRef) tryBtnRef.disabled = p.sfx === false || p.volume === 0;
  if (seg) for (const btn of seg.querySelectorAll('button')) {
    btn.classList.toggle('on', btn.dataset.len === p.react_len);
  }
  /* 滑块按库值对齐（库晚到 / 恢复默认时用） */
  for (const { inst, read } of sliders) inst.sync(read(p));
  /* 花瓣盘按库值对齐；拖拽进行中 sync 会自己让路，不抽走手里的卡 */
  if (G.settingsPetal) G.settingsPetal.sync();
  /* hero 状态与弱化联动：颜色承载在岗/隐藏，不靠文字说明 */
  if (heroRef) heroRef.classList.toggle('is-on', !!p.enabled);
  if (heroStateRef) heroStateRef.textContent = p.enabled ? '正在陪你' : '已隐藏';
  if (hostRef) hostRef.classList.toggle('is-off', !p.enabled);
}

function paintSw(sw, on) {
  if (!sw) return;
  sw.classList.toggle('on', !!on);
  sw.setAttribute('aria-checked', on ? 'true' : 'false');
}

G.settings.register({ id: 'pet', label: '桌宠', mount, refresh });

})(window.Garden);
