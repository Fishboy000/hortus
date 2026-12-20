window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* Elastic Slider —— reactbits.dev/c/components/elastic-slider 的原生 JS 移植。
   官网是 React 组件，本项目无 React，故保留其弹簧算法与 DOM 结构，改用闭包 + rAF。
   物理本体在同目录 elastic-slider-physics.js（先加载）。CSS 在 css/elastic-slider.css。
   API：G.elasticSlider.mount(host, opts) -> { setValue(v), value(), destroy() }
   opts: { min, max, value, step, format(v), onChange, onChangeEnd, ticks,
           maxStretch, bounce, activeThickness, thickness, thumb, growOnHover } */

const P = G.elasticPhysics;
const clamp = P.clamp, rubber = P.rubber, snap = P.snap, spring = P.spring,
      reduced = P.reduced, TAU = P.TAU;

const VOL_LOW = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/></svg>';
const VOL_HIGH = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15 9a4 4 0 0 1 0 6"/><path d="M18 6a8 8 0 0 1 0 12"/></svg>';
const PLAY = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>';
const PAUSE = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>';

function iconHtml(opts, key, fallback) {
  const v = opts[key] === undefined ? fallback : opts[key];
  return v ? '<span class="elastic-slider__icon elastic-slider__icon--' + key + '">'
    + '<span class="elastic-slider__icon-inner">' + v + '</span></span>' : '';
}

function build(opts) {
  const root = document.createElement('div');
  root.className = 'elastic-slider';
  root.dataset.orientation = 'horizontal';
  const thick = Math.max(1, opts.thickness);
  const active = Math.max(1, opts.activeThickness);
  const thumbSize = clamp(active + 6, 16, 28);
  root.style.setProperty('--elastic-slider-thumb-size', thumbSize + 'px');
  root.style.setProperty('--elastic-slider-hit', Math.max(34, thick, active) + 'px');
  root.style.setProperty('--elastic-slider-pad', Math.max(8, Math.round(thick * 0.32)) + 'px');
  root.style.setProperty('--elastic-slider-bubble-offset', ((opts.thumb ? thumbSize * 1.12 : active) / 2 + 8) + 'px');
  root.innerHTML =
    (opts.valuePosition === 'none' ? '' : '<span class="elastic-slider__value" aria-hidden="true"></span>') +
    '<div class="elastic-slider__body">' +
      iconHtml(opts, 'leftIcon', VOL_LOW) +
      '<div class="elastic-slider__hit" role="slider" tabindex="0">' +
        '<div class="elastic-slider__track"><div class="elastic-slider__range"></div></div>' +
        (opts.thumb ? '<span class="elastic-slider__thumb" aria-hidden="true"></span>' : '') +
        '<span class="elastic-slider__bubble" aria-hidden="true"><span class="elastic-slider__bubble-text"></span></span>' +
      '</div>' +
      iconHtml(opts, 'rightIcon', VOL_HIGH) +
    '</div>';
  const q = (s) => root.querySelector(s);
  return {
    root: root, body: q('.elastic-slider__body'), hit: q('.elastic-slider__hit'),
    track: q('.elastic-slider__track'), range: q('.elastic-slider__range'),
    thumb: q('.elastic-slider__thumb'), value: q('.elastic-slider__value'),
    bubble: q('.elastic-slider__bubble'), bubbleText: q('.elastic-slider__bubble-text'),
    icons: [q('.elastic-slider__icon--leftIcon'), q('.elastic-slider__icon--rightIcon')]
  };
}

function labelOf(ctx, value) {
  return ctx.opts.format ? ctx.opts.format(value) : String(Math.round(value));
}

/* 把物理状态写成几何：轨道 scale 形变、range 的 clip-path、thumb/气泡/图标位移。 */
function paint(ctx) {
  const m = ctx.m, s = ctx.opts, r = ctx.refs;
  const thick = s.thickness + (s.activeThickness - s.thickness) * m.a.v;
  r.track.style.height = thick.toFixed(2) + 'px';
  r.track.style.setProperty('--elastic-slider-reveal', clamp((thick - 14) / 10, 0, 1).toFixed(3));
  const length = Math.max(1, m.length);
  const along = 1 + m.s.v / length;
  const across = 1 - 0.22 * clamp(m.s.v / Math.max(1, s.maxStretch), -1, 1);
  const atEnd = m.side > 0;
  r.track.style.transformOrigin = atEnd ? '0% 50%' : '100% 50%';
  r.track.style.transform = 'scale(' + along.toFixed(4) + ', ' + across.toFixed(4) + ')';
  r.track.style.setProperty('--elastic-slider-unscale',
    'scale(' + (1 / along).toFixed(4) + ', ' + (1 / across).toFixed(4) + ')');
  const p = clamp(m.p.v, 0, 1);
  const from = (Math.min(s.origin, p) * 100).toFixed(3);
  const to = ((1 - Math.max(s.origin, p)) * 100).toFixed(3);
  const round = (s.radius == null ? thick / 2 : s.radius).toFixed(2);
  r.range.style.clipPath = 'inset(0 ' + to + '% 0 ' + from + '% round ' + round + 'px)';
  const position = atEnd ? p * length * along : length - (1 - p) * length * along;
  const shift = 'translate3d(' + position.toFixed(2) + 'px, 0, 0)';
  if (r.thumb) r.thumb.style.transform = shift + ' scale(' + (1 + 0.12 * m.a.v).toFixed(3) + ')';
  if (r.bubble) {
    r.bubble.style.transform = shift + ' translate(-50%, 0) scale(' + (0.7 + 0.3 * m.a.v).toFixed(3) + ')';
    r.bubble.style.opacity = clamp(m.a.v * 1.4 - 0.2, 0, 1).toFixed(3);
  }
  const iconScale = (1 + 0.08 * m.a.v).toFixed(3);
  const startShift = atEnd ? 0 : m.s.v;
  const endShift = atEnd ? m.s.v : 0;
  if (r.icons[0]) r.icons[0].style.transform = 'translate3d(' + (-startShift).toFixed(2) + 'px,0,0) scale(' + iconScale + ')';
  if (r.icons[1]) r.icons[1].style.transform = 'translate3d(' + endShift.toFixed(2) + 'px,0,0) scale(' + iconScale + ')';
  if (r.body) r.body.style.opacity = s.restOpacity < 1
    ? (s.restOpacity + (1 - s.restOpacity) * m.a.v).toFixed(3) : '';
  const label = labelOf(ctx, ctx.current);
  if (r.value) r.value.textContent = label;
  if (r.bubbleText) r.bubbleText.textContent = label;
  r.hit.setAttribute('aria-valuenow', String(ctx.current));
  r.hit.setAttribute('aria-valuetext', label);
}

function integrate(ctx, dt) {
  const m = ctx.m, s = ctx.opts;
  const fillOmega = TAU / (m.dragging ? 0.09 : 0.3);
  const fillZeta = m.dragging ? 1 : 0.86;
  const stretchOmega = TAU / 0.42;
  const stretchZeta = 1 - 0.9 * s.bounce;
  const activeOmega = TAU / 0.32;
  spring(m.p, m.target, fillOmega, fillZeta, dt);
  if (!m.held) spring(m.s, 0, stretchOmega, stretchZeta, dt);
  spring(m.a, m.goal, activeOmega, 0.9, dt);
}

function settled(m) {
  return Math.abs(m.p.v - m.target) < 0.0004 && Math.abs(m.p.vel) < 0.002 &&
    (m.held || (Math.abs(m.s.v) < 0.05 && Math.abs(m.s.vel) < 0.5)) &&
    Math.abs(m.a.v - m.goal) < 0.002 && Math.abs(m.a.vel) < 0.005;
}

function frame(ctx, now) {
  const m = ctx.m;
  m.raf = 0;
  const elapsed = clamp((now - m.last) / 1000, 0, 1 / 20);
  m.last = now;
  if (reduced()) {
    m.p.v = m.target; m.p.vel = 0;
    if (!m.held) { m.s.v = 0; m.s.vel = 0; }
    m.a.v = m.goal; m.a.vel = 0;
  } else {
    const steps = Math.max(1, Math.ceil(elapsed / (1 / 240)));
    const dt = elapsed / steps;
    for (let i = 0; i < steps; i++) integrate(ctx, dt);
  }
  const done = settled(m);
  if (done) {
    m.p.v = m.target; m.p.vel = 0;
    m.a.v = m.goal; m.a.vel = 0;
    if (!m.held) { m.s.v = 0; m.s.vel = 0; }
  }
  paint(ctx);
  if (!done || m.dragging) kick(ctx);
}

function kick(ctx) {
  if (ctx.m.raf || typeof window === 'undefined') return;
  ctx.m.last = performance.now();
  ctx.m.raf = requestAnimationFrame(function (now) { frame(ctx, now); });
}

function refreshGoal(ctx) {
  const m = ctx.m;
  m.goal = (m.hovered && ctx.opts.growOnHover) || m.dragging || m.focused ? 1 : 0;
  kick(ctx);
}

function pulse(ctx, side) {
  const node = (side > 0 ? ctx.refs.icons[1] : ctx.refs.icons[0]);
  const icon = node && node.firstElementChild;
  if (!icon || reduced()) return;
  icon.animate([{ transform: 'scale(1)' }, { transform: 'scale(1.35)' },
                { transform: 'scale(1)' }],
               { duration: 280, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' });
}

function bump(ctx, side) {
  const m = ctx.m, s = ctx.opts;
  if (!s.maxStretch || m.held || Math.abs(m.s.vel) > 40 || Math.abs(m.s.v) > 2) return;
  m.side = side;
  m.s.vel = s.maxStretch * 5.5;
  pulse(ctx, side);
  kick(ctx);
}

function commit(ctx, next) {
  const s = ctx.opts;
  ctx.m.target = (next - s.min) / s.span;
  kick(ctx);
  if (next === ctx.current) return;
  ctx.current = next;
  const label = labelOf(ctx, next);
  ctx.refs.hit.setAttribute('aria-valuenow', String(next));
  ctx.refs.hit.setAttribute('aria-valuetext', label);
  if (ctx.refs.value) ctx.refs.value.textContent = label;
  if (s.onChange) s.onChange(next);
}

function along(ctx, clientX) {
  const rect = ctx.refs.hit.getBoundingClientRect();
  return clientX - rect.left;
}

function follow(ctx, clientX) {
  const d = ctx.drag;
  if (!d) return;
  const m = ctx.m, s = ctx.opts;
  const length = Math.max(1, m.length);
  const position = along(ctx, clientX);
  const fraction = d.from === null ? position / length : d.from + (position - d.origin) / length;
  const over = fraction < 0 ? -fraction * length : fraction > 1 ? (fraction - 1) * length : 0;
  if (over > 0 && s.maxStretch > 0) {
    const side = fraction < 0 ? -1 : 1;
    if (!m.held || m.side !== side) pulse(ctx, side);
    m.held = true; m.side = side; m.s.v = rubber(over, s.maxStretch); m.s.vel = 0;
  } else if (m.held) {
    m.held = false;
  }
  commit(ctx, snap(s.min + clamp(fraction, 0, 1) * s.span, s.min, s.max, s.step));
}

function onDown(ctx, event) {
  const hit = ctx.refs.hit, s = ctx.opts, m = ctx.m;
  if (s.disabled || event.button !== 0 || !hit) return;
  hit.setPointerCapture(event.pointerId);
  ctx.drag = { id: event.pointerId, origin: along(ctx, event.clientX),
               from: s.jumpToClick ? null : m.target };
  m.dragging = true;
  hit.setAttribute('data-dragging', '');
  refreshGoal(ctx);
  if (s.jumpToClick) {
    commit(ctx, snap(s.min + clamp(along(ctx, event.clientX) / Math.max(1, m.length), 0, 1) * s.span,
                     s.min, s.max, s.step));
  }
}

function release(ctx) {
  if (!ctx.drag) return;
  const s = ctx.opts, m = ctx.m;
  ctx.drag = null;
  m.dragging = false; m.held = false;
  ctx.refs.hit.removeAttribute('data-dragging');
  refreshGoal(ctx);
  if (s.onChangeEnd) s.onChangeEnd(ctx.current);
}

function onKey(ctx, event) {
  const s = ctx.opts;
  if (s.disabled) return;
  const unit = s.step || s.span / 100;
  const large = Math.max(unit, s.span / 10);
  const now = ctx.current;
  const keys = {
    ArrowRight: now + unit, ArrowUp: now + unit,
    ArrowLeft: now - unit, ArrowDown: now - unit,
    PageUp: now + large, PageDown: now - large,
    Home: s.min, End: s.max
  };
  if (!(event.key in keys)) return;
  event.preventDefault();
  const wanted = keys[event.key];
  const next = snap(wanted, s.min, s.max, s.step);
  if (next === now) {
    if (wanted !== now) bump(ctx, wanted > now ? 1 : -1);
    return;
  }
  commit(ctx, next);
  if (s.onChangeEnd) s.onChangeEnd(next);
}

function bind(ctx) {
  const hit = ctx.refs.hit, root = ctx.refs.root;
  hit.addEventListener('pointerdown', function (e) { onDown(ctx, e); });
  hit.addEventListener('pointermove', function (e) {
    if (ctx.drag && ctx.drag.id === e.pointerId) follow(ctx, e.clientX);
  });
  hit.addEventListener('pointerup', function () { release(ctx); });
  hit.addEventListener('pointercancel', function () { release(ctx); });
  hit.addEventListener('lostpointercapture', function () { release(ctx); });
  hit.addEventListener('keydown', function (e) { onKey(ctx, e); });
  hit.addEventListener('focus', function (e) {
    ctx.m.focused = hit.matches(':focus-visible');
    refreshGoal(ctx);
  });
  hit.addEventListener('blur', function () {
    ctx.m.focused = false;
    refreshGoal(ctx);
  });
  root.addEventListener('pointerenter', function () {
    ctx.m.hovered = true;
    refreshGoal(ctx);
  });
  root.addEventListener('pointerleave', function () {
    ctx.m.hovered = false;
    refreshGoal(ctx);
  });
  if (typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(function () {
      ctx.m.length = hit.clientWidth;
      paint(ctx);
    }).observe(hit);
  }
}

function normalize(opts) {
  const o = opts || {};
  const min = o.min == null ? 0 : o.min;
  const max = o.max == null ? 100 : o.max;
  return {
    min: min, max: max, span: (Math.max(min, max) - min) || 1,
    step: o.isStepped && o.stepSize > 0 ? o.stepSize : 0,
    value: clamp(o.value == null ? min : o.value, min, Math.max(min, max)),
    format: o.format || null,
    onChange: o.onChange || null, onChangeEnd: o.onChangeEnd || null,
    thickness: Math.max(1, o.thickness == null ? 6 : o.thickness),
    activeThickness: Math.max(1, o.activeThickness == null ? 12 : o.activeThickness),
    maxStretch: Math.max(0, o.maxStretch == null ? 50 : o.maxStretch),
    bounce: clamp(o.bounce == null ? 0.5 : o.bounce, 0, 0.95),
    restOpacity: clamp(o.restOpacity == null ? 0.7 : o.restOpacity, 0, 1),
    growOnHover: o.growOnHover !== false,
    jumpToClick: o.jumpToClick !== false,
    thumb: !!o.thumb, radius: o.radius,
    valuePosition: o.valuePosition == null ? 'top' : o.valuePosition,
    leftIcon: o.leftIcon, rightIcon: o.rightIcon,
    origin: clamp((o.fillFrom == null ? min : o.fillFrom), min, max),
    disabled: !!o.disabled
  };
}

/* 初始宽度不在这里同步读 clientWidth：挂载发生在欢迎页首屏构建途中，读一次就会
   把整页刚写好的 DOM 强制同步布局一次（两个滑块各一次）。交给 bind() 里的
   ResizeObserver 在浏览器正常布局后回调时补测并重画；只有没有 ResizeObserver
   的环境才退回同步测量。 */
function mount(host, opts) {
  const s = normalize(opts);
  if (s.origin !== s.min) s.origin = (s.origin - s.min) / s.span;
  else s.origin = 0;
  const refs = build(s);
  host.appendChild(refs.root);
  const ctx = {
    opts: s, refs: refs, drag: null, current: s.value,
    m: { p: { v: 0, vel: 0 }, s: { v: 0, vel: 0 }, a: { v: 0, vel: 0 },
         target: (s.value - s.min) / s.span, side: 1, held: false,
         goal: 0, length: 0, dragging: false, hovered: false,
         focused: false, raf: 0, last: 0, ready: false }
  };
  ctx.m.p.v = ctx.m.target;
  if (typeof ResizeObserver === 'undefined') ctx.m.length = refs.hit.clientWidth;
  bind(ctx);
  paint(ctx);
  refs.hit.setAttribute('aria-valuemin', String(s.min));
  refs.hit.setAttribute('aria-valuemax', String(s.max));
  if (s.disabled) refs.root.setAttribute('data-disabled', '');
  return {
    setValue: function (v) { commit(ctx, snap(clamp(v, s.min, s.max), s.min, s.max, s.step)); },
    value: function () { return ctx.current; },
    destroy: function () {
      if (ctx.m.raf) cancelAnimationFrame(ctx.m.raf);
      if (refs.root.parentNode) refs.root.parentNode.removeChild(refs.root);
    }
  };
}

G.elasticSlider = { mount: mount, PLAY: PLAY, PAUSE: PAUSE };
})(window.Garden);
