window.Garden = window.Garden || {};
(function (G) {
'use strict';

const prefs = G.welcomeLightPrefs;
const palette = G.welcomeLightPalette;
const settleResize = G.ui.debounce(resize, 140);
const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
/* 正文列下方按回背景色的柔边遮罩：上沿少留、下沿多留，避免压暗右上的叶子。 */
const VEIL_PAD = 26;
const VEIL_PAD_TOP = 62;
const VEIL_PAD_BOTTOM = 274;
const VEIL_TEXT = ['.welcome-hero', '.welcome-switch', '.welcome-stats'];
const FRAME_MS = 1000 / 30;         // 缓慢光影 30 帧足够，别跟着高刷屏跑满
let host = null;
let layer = null;
let veil = null;
let canvas = null;
let renderer = null;
let model = null;
let modelKey = '';
let settings = prefs.defaults;
let frameId = 0;
let lastFrame = 0;
let elapsed = 0, windTime = 0, gust = 0;
let introStart = null;
let visible = false, focused = true;
let disposed = true;
let failed = false;
let observer = null, resizeObserver = null, veilObserver = null, themeObserver = null;
let veilFrame = 0;
let renderCount = 0, fpsCount = 0, fpsSince = 0, fps = 0;
const pointer = { x: 0, y: 0, previous: null };
/* 取景框缓存 200ms：避免 1000Hz 指针与栏宽动画下每帧强制同步布局；resize() 主动作废。 */
let rectCache = null;
let rectAt = 0;
/* 缓存的 --bg：apply() 时读一次，state() 每帧只取值，不碰 getComputedStyle。 */
let backgroundColor = '';

function hostRect(now) {
  if (rectCache && now - rectAt < 200) return rectCache;
  rectCache = host.getBoundingClientRect();
  rectAt = now;
  return rectCache;
}

function smooth(value) {
  const t = Math.min(1, Math.max(0, value));
  return t * t * t * (t * (t * 6 - 15) + 10);
}

function stop() {
  cancelAnimationFrame(frameId);
  frameId = 0;
  lastFrame = 0;
}

function state(delta, timestamp) {
  const intro = introStart === null ? 0 : smooth((timestamp - introStart) / 2400);
  const cloudWave = smooth((Math.sin(0.037 * windTime + 1.3) * Math.sin(0.023 * windTime) - 0.25) / 0.45);
  return {
    settings, theme: palette.theme(), delta, reduced: motion.matches, nowSeconds: timestamp,
    background: backgroundColor,
    windTime, intro, pointer, gust, elapsed,
    windowSoftness: 1 + 0.8 * 0.25 * cloudWave + 1.5 * (1 - intro),
  };
}

function render(timestamp, delta) {
  if (!renderer || !settings.enabled || failed || !backgroundColor) return;
  const size = renderer.stats();
  const aspect = size.width / size.height;
  const key = `${settings.plant}|${aspect.toFixed(3)}`;
  if (!model || modelKey !== key) {
    model = G.welcomeLightGeometry.create(settings.plant, aspect);
    modelKey = key;
  }
  const result = renderer.draw(model, state(delta || 0, timestamp));
  renderCount += 1;
  if (delta > 0) {
    fpsCount += 1;
    if (timestamp - fpsSince >= 600) {
      fps = Math.round(fpsCount * 1000 / (timestamp - fpsSince));
      fpsCount = 0;
      fpsSince = timestamp;
    }
  }
  model.lastCounts = { leaves: result.leafCount, stems: result.stemCount };
}

function tick(timestamp) {
  frameId = 0;
  if (!visible || disposed || !settings.enabled || motion.matches || document.hidden || !focused) return;
  if (lastFrame && timestamp - lastFrame < FRAME_MS - 1) {
    frameId = requestAnimationFrame(tick);
    return;
  }
  const delta = lastFrame ? Math.min(0.05, Math.max(0, (timestamp - lastFrame) / 1000)) : 1 / 30;
  lastFrame = timestamp;
  elapsed += delta;
  windTime += delta * (1 + 0.8 * Math.min(Math.hypot(pointer.x, pointer.y), 1.5) + gust);
  const decay = Math.exp(-delta / 1.3);
  pointer.x *= decay;
  pointer.y *= decay;
  gust *= Math.exp(-delta / 1.6);
  if (gust < 0.001) gust = 0;
  render(timestamp, delta);
  frameId = requestAnimationFrame(tick);
}

function start() {
  if (frameId || !visible || disposed || !settings.enabled || motion.matches || document.hidden || !focused || failed || !backgroundColor) return;
  lastFrame = 0;
  fpsSince = performance.now();
  fpsCount = 0;
  frameId = requestAnimationFrame(tick);
}

function ensureRenderer() {
  if (renderer || failed || !canvas) return;
  try {
    renderer = G.welcomeLightRenderer.create(canvas);
    renderer.resize(Math.max(1, host.clientWidth), Math.max(1, host.clientHeight));
  } catch (error) {
    failed = true;
    canvas.hidden = true;
    layer.classList.add('is-fallback');
    console.warn('[welcome-light]', error);
  }
}

function layoutVeil() {
  if (!veil || !layer || disposed) return;
  const base = layer.getBoundingClientRect();
  let left = Infinity;
  let top = Infinity;
  let right = -Infinity;
  let bottom = -Infinity;
  VEIL_TEXT.forEach((selector) => {
    const node = host.querySelector(selector);
    if (!node) return;
    const rect = node.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    left = Math.min(left, rect.left - base.left);
    top = Math.min(top, rect.top - base.top);
    right = Math.max(right, rect.right - base.left);
    bottom = Math.max(bottom, rect.bottom - base.top);
  });
  if (!Number.isFinite(left) || right <= left || bottom <= top) {
    veil.hidden = true;
    return;
  }
  veil.hidden = false;
  veil.style.left = `${left - VEIL_PAD}px`;
  veil.style.top = `${top - VEIL_PAD_TOP}px`;
  veil.style.width = `${right - left + VEIL_PAD * 2}px`;
  veil.style.height = `${bottom - top + VEIL_PAD_TOP + VEIL_PAD_BOTTOM}px`;
}

function scheduleVeil() {
  if (veilFrame || disposed) return;
  veilFrame = requestAnimationFrame(() => {
    veilFrame = 0;
    layoutVeil();
  });
}

function resize() {
  if (!host || disposed) return;
  rectCache = null;                 // 尺寸变了，缓存的取景框立刻作废
  layoutVeil();
  if (!renderer) return;
  renderer.resize(Math.max(1, host.clientWidth), Math.max(1, host.clientHeight));
  modelKey = '';
  render(performance.now(), false);
  start();
}

function apply() {
  if (!host || !layer || disposed) return;
  const background = palette.background(host);
  backgroundColor = background;
  /* 三级都读不到底色：不画也不染色，直接露出 `.content` 自己的 `var(--bg)`，
     视觉上跟正常路径一样，也不会把一份过期颜色写死进 canvas。 */
  if (!background) {
    canvas.hidden = true;
    layer.classList.add('is-off');
    stop();
    return;
  }
  host.style.backgroundColor = background;
  layer.style.backgroundColor = background;
  if (veil) veil.style.backgroundColor = background;
  layer.classList.toggle('is-off', !settings.enabled || failed);
  canvas.hidden = !settings.enabled || failed;
  if (!settings.enabled || failed) {
    stop();
    return;
  }
  ensureRenderer();
  resize();
}

function refresh() {
  settings = prefs.get();
  modelKey = '';
  apply();
}

function setVisible(next) {
  if (disposed || visible === next) return;
  visible = next;
  if (!visible) {
    stop();
    pointer.previous = null;
  } else if (settings.enabled) {
    resize();
    start();
  }
}

function checkVisibility() {
  if (!host || disposed) return;
  const view = document.getElementById('view-edit');
  setVisible(Boolean(view && getComputedStyle(view).display !== 'none'
    && document.getElementById('body').classList.contains('welcome-body')));
}

function onPointerLeave() {
  pointer.previous = null;
}

function onPointerMove(event) {
  if (!renderer || !settings.enabled || !visible || motion.matches || event.target.closest('.mask,.ctxdlg-mask')) return;
  const now = performance.now();
  const rect = hostRect(now);
  const x = (event.clientX - rect.left) / Math.max(1, rect.width);
  const y = -(event.clientY - rect.top) / Math.max(1, rect.height);
  if (pointer.previous) {
    const dt = Math.max((now - pointer.previous.time) / 1000, 1 / 240);
    const blend = 0.35 * Math.min(1, dt / 0.12);
    pointer.x += (Math.min(4, Math.max(-4, (x - pointer.previous.x) / dt)) - pointer.x) * blend;
    pointer.y += (Math.min(4, Math.max(-4, (y - pointer.previous.y) / dt)) - pointer.y) * blend;
    const length = Math.hypot(pointer.x, pointer.y);
    if (length > 2) {
      pointer.x *= 2 / length;
      pointer.y *= 2 / length;
    }
  }
  pointer.previous = { x, y, time: now };
  if (motion.matches) render(now, false);
}

function onPointerDown(event) {
  if (!renderer || !model || !settings.enabled || !visible || motion.matches || !event.isPrimary || event.button > 0) return;
  if (event.target.closest('a,button,input,textarea,select,label,[role=button],.mask,.ctxdlg-mask')) return;
  const now = performance.now();
  model.branches.forEach((branch, index) => {
    branch.kick = Math.min(branch.kick + 0.9 * (0.75 + 0.2 * Math.sin(2.3 * index)), 2.2);
    branch.kickAt = now + 50 + 90 * index + 80 * branch.depth;
  });
  gust = Math.min(gust + 0.54, 1.5);
}

function onMotionChange() {
  stop();
  if (motion.matches) render(performance.now(), false);
  else start();
}

function onVisibilityChange() {
  if (document.hidden) stop();
  else start();
}

function onFocus() { focused = true; start(); }
function onBlur() { focused = false; stop(); }

function onContextLost(event) {
  event.preventDefault();
  stop();
  failed = true;
  canvas.hidden = true;
  layer.classList.add('is-fallback');
}

function bind() {
  window.addEventListener('pointermove', onPointerMove, { passive: true });
  window.addEventListener('pointerdown', onPointerDown, { passive: true });
  window.addEventListener('pointerleave', onPointerLeave, { passive: true });
  window.addEventListener('focus', onFocus);
  window.addEventListener('blur', onBlur);
  document.addEventListener('visibilitychange', onVisibilityChange);
  motion.addEventListener('change', onMotionChange);
  canvas.addEventListener('webglcontextlost', onContextLost);
  observer = new MutationObserver(checkVisibility);
  observer.observe(document.getElementById('view-edit'), { attributes: true, attributeFilter: ['style'] });
  observer.observe(document.getElementById('body'), { attributes: true, attributeFilter: ['class'] });
  resizeObserver = new ResizeObserver(() => { stop(); settleResize(); });
  resizeObserver.observe(host);
  veilObserver = new ResizeObserver(scheduleVeil);
  VEIL_TEXT.forEach((selector) => {
    const node = host.querySelector(selector);
    if (node) veilObserver.observe(node);
  });
  themeObserver = new MutationObserver(() => {
    apply();
    if (G.welcomeLightPanel) G.welcomeLightPanel.sync();
  });
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-accent'] });
}

function unbind() {
  window.removeEventListener('pointermove', onPointerMove);
  window.removeEventListener('pointerdown', onPointerDown);
  window.removeEventListener('pointerleave', onPointerLeave);
  window.removeEventListener('focus', onFocus);
  window.removeEventListener('blur', onBlur);
  document.removeEventListener('visibilitychange', onVisibilityChange);
  motion.removeEventListener('change', onMotionChange);
  if (observer) observer.disconnect();
  if (resizeObserver) resizeObserver.disconnect();
  if (veilObserver) veilObserver.disconnect();
  if (veilFrame) cancelAnimationFrame(veilFrame);
  veilFrame = 0;
  if (themeObserver) themeObserver.disconnect();
}

function unmount() {
  if (disposed) return;
  disposed = true;
  visible = false;
  stop();
  unbind();
  if (renderer) renderer.destroy();
  renderer = null;
  model = null;
  if (layer) layer.remove();
  if (host) {
    host.classList.remove('has-welcome-light');
    host.style.backgroundColor = '';
  }
  layer = null;
  canvas = null;
  veil = null;
  host = null;
  if (G.welcomeLightPanel) G.welcomeLightPanel.close();
}

function createLayer() {
  layer = document.createElement('div');
  layer.className = 'welcome-light';
  layer.setAttribute('aria-hidden', 'true');
  canvas = document.createElement('canvas');
  layer.appendChild(canvas);
  veil = document.createElement('div');
  veil.className = 'welcome-light-veil';
  veil.setAttribute('aria-hidden', 'true');
  layer.appendChild(veil);
  host.prepend(layer);
  host.classList.add('has-welcome-light');
}

function mount(content) {
  if (!disposed) unmount();
  host = content;
  settings = prefs.get();
  disposed = false;
  visible = true;
  focused = document.hasFocus();
  failed = false;
  model = null;
  modelKey = '';
  introStart = performance.now();
  elapsed = 0;
  windTime = 0;
  gust = 0;
  pointer.x = 0;
  pointer.y = 0;
  pointer.previous = null;
  createLayer();
  bind();
  apply();
  start();
}

function stats() {
  return {
    enabled: settings.enabled, mounted: !disposed, visible, focused, playing: Boolean(frameId),
    failed, reduced: motion.matches, frames: renderCount, fps, plant: settings.plant,
    background: backgroundColor,
    elapsed, windTime,
    leaves: model && model.lastCounts ? model.lastCounts.leaves : 0,
    ...(renderer ? renderer.stats() : {}),
  };
}

G.welcomeLight = { mount, unmount, refresh, stats, settings: () => prefs.get() };
})(window.Garden);
