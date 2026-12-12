/* 起始页「聚焦沉浸」的可调参数：读 / 存 / 应用到 CSS 变量。

   为什么存 localStorage 而不是写进 startpage.json：这是纯视觉偏好，与
   `dg-start-engine`（搜索引擎）同级——不是用户内容，丢了不用重写，也不该为了
   拖一下滑杆就触发整库写盘与 `.bak` 轮转。代价是不随「配置导出」走，这一点在
   面板里没写，但施工日志里记了。

   参数怎么落到画面上：CSS 侧分两层（见 start-search.css），`--shot-on-*` 是
   「亮起来该到多少」，由这里写到 html 的内联样式上；`--shot-*` 是实际值，只在
   `html.focusing` / `html.shot-peek` 时取目标值。

   上下限是给手改 localStorage 兜底的：模糊拉到 20px 背景已经没了，再高纯烧
   GPU（这一层是每帧重算的）；时长下限 100ms 免得调成「啪」地闪一下。

   纯函数（`normalize` / `varsOf`）挂 module.exports，Node 侧可测。 */

(function (G, isNode) {
  'use strict';

  var KEY = 'dg-start-shot';
  var DEFAULTS = { on: true, blur: 6, scale: 3, dim: 42, ms: 340 };
  var LIMITS = { blur: [0, 20], scale: [0, 8], dim: [0, 100], ms: [100, 800] };
  var SAVE_MS = 250;        // 拖滑杆会连发 input，攒一下再落盘
  var PEEK_MS = 700;        // 松手后效果多留一会儿，让人看清

  var FIELDS = Object.keys(LIMITS);

  /* 别直接 `Number(raw)`：`Number(null)` / `Number([])` / `Number('')` 都是 0，
     一个坏字段会被悄悄算成「0 模糊、0 淡化」，看着像功能坏了而不是设置丢了。
     对象（含数组、null）与布尔一律当没填。 */
  function clamp(raw, low, high, fallback) {
    if (raw === null || raw === undefined || raw === '' || raw === true || raw === false) {
      return fallback;
    }
    if (typeof raw === 'object') return fallback;
    var value = Number(raw);
    if (!isFinite(value)) return fallback;
    return Math.min(Math.max(Math.round(value), low), high);
  }

  function normalize(raw) {
    var src = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
    var out = { on: src.on !== false };
    FIELDS.forEach(function (key) {
      out[key] = clamp(src[key], LIMITS[key][0], LIMITS[key][1], DEFAULTS[key]);
    });
    return out;
  }

  /* 关掉时全部推回中性值，视觉上等于没有效果——比另加一套「关闭」选择器省事，
     也不会漏掉某一处（壁纸、搜索框、时钟三处都吃这几个变量）。 */
  function varsOf(s) {
    var off = !s.on;
    return {
      '--shot-on-blur': (off ? 0 : s.blur) + 'px',
      '--shot-on-scale': String(off ? 1 : +(1 + s.scale / 100).toFixed(3)),
      '--shot-on-dim': String(off ? 1 : +(1 - s.dim / 100).toFixed(3)),
      '--shot-ms': (off ? 0 : s.ms) + 'ms'
    };
  }

  var pure = {
    KEY: KEY, DEFAULTS: DEFAULTS, LIMITS: LIMITS,
    normalize: normalize, varsOf: varsOf
  };

  if (isNode) { module.exports = pure; }
  if (G) { G.DGStart = G.DGStart || {}; G.DGStart.searchLook = pure; }
  if (!G) { return; }

  /* ---------------- 以下只在浏览器里跑 ---------------- */

  var state = normalize(null);
  var saveTimer = 0;
  var peekTimer = 0;
  var paintFrame = 0;
  var els = {};

  function $(id) { return document.getElementById(id); }

  function paint() {
    var root = document.documentElement;
    var vars = varsOf(state);
    Object.keys(vars).forEach(function (name) {
      root.style.setProperty(name, vars[name]);
    });
  }

  function persist() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(function () {
      try {
        localStorage.setItem(KEY, JSON.stringify(state));
      } catch (e) { /* 隐私模式：这次能用就行 */ }
    }, SAVE_MS);
  }

  /* 拖滑杆时让效果先亮着：调参时焦点在面板上，真实聚焦态已经退出，不预览的
     话拖了半天背景毫无反应，看着像滑杆没接上。 */
  function peek() {
    clearTimeout(peekTimer);
    document.documentElement.classList.add('shot-peek');
  }

  function unpeek() {
    clearTimeout(peekTimer);
    peekTimer = setTimeout(function () {
      document.documentElement.classList.remove('shot-peek');
    }, PEEK_MS);
  }

  /* 落盘自带 250ms 去抖；写 CSS 变量则要合并。
     拖一下滑杆 `input` 是每帧（乃至 120Hz 指针报点）都发一次的，而每次 paint 都要
     写 4 个自定义属性：`shot-peek` 正亮着时这 4 个变量驱动的是整屏 blur + scale，
     等于一秒钟让合成器重算 120 次 —— 而一帧只认最后那个值。合并成一帧一次，最终
     值不变。 */
  function flushPaint() {
    if (paintFrame) { cancelAnimationFrame(paintFrame); paintFrame = 0; }
    paint();
  }

  function push() {
    persist();
    if (paintFrame) return;
    paintFrame = requestAnimationFrame(function () {
      paintFrame = 0;
      paint();
    });
  }

  /* 一次性动作（总开关）不合并：它不连发，立即生效更符合直觉，也免得“点了没反应”。 */
  function applyNow() {
    flushPaint();
    persist();
  }

  function bindRange(key, el) {
    el.addEventListener('input', function () {
      state[key] = clamp(el.value, LIMITS[key][0], LIMITS[key][1], DEFAULTS[key]);
      peek();
      push();
    });
    /* 松手这一下把最后一帧的合并立即落定：万一 rAF 被节流（窗口切走），也不会
       停在上一个值上等下次拖拽。 */
    el.addEventListener('change', function () { flushPaint(); unpeek(); });
  }

  function bind() {
    els = {
      on: $('shot-on'), blur: $('shot-blur'), scale: $('shot-scale'),
      dim: $('shot-dim'), ms: $('shot-ms')
    };
    /* 面板里没有这组控件（例如浏览器缓存了旧页面）就什么都不做，
       上面的 paint() 已经按默认值生效了。 */
    if (!els.on || !els.blur || !els.scale || !els.dim || !els.ms) return;
    els.on.checked = state.on;
    els.blur.value = String(state.blur);
    els.scale.value = String(state.scale);
    els.dim.value = String(state.dim);
    els.ms.value = String(state.ms);
    els.on.addEventListener('change', function () {
      state.on = !!els.on.checked;
      peek();
      unpeek();
      applyNow();
    });
    bindRange('blur', els.blur);
    bindRange('scale', els.scale);
    bindRange('dim', els.dim);
    bindRange('ms', els.ms);
  }

  function load() {
    try {
      return normalize(JSON.parse(localStorage.getItem(KEY) || 'null'));
    } catch (e) {
      return normalize(null);
    }
  }

  function boot() {
    state = load();
    paint();            // 面板还没打开也得先生效
    bind();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
