window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* Elastic Slider 的纯物理件，从 reactbits 官方实现逐式翻译。无 DOM、无副作用，
   便于单测与复用。三套弹簧共用 spring()，各自不同 omega/zeta：
   p=进度、s=越界拉伸（rubber 是 sigmoid，越往外拉越紧）、a=激活（轨道变粗）。 */

const TAU = Math.PI * 2;

function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}

function rubber(distance, limit) {
  return limit > 0 ? 2 * (1 / (1 + Math.exp(-distance / limit)) - 0.5) * limit : 0;
}

function snap(raw, lo, hi, step) {
  let next = clamp(raw, lo, hi);
  if (step) next = clamp(lo + Math.round((next - lo) / step) * step, lo, hi);
  return Number(next.toFixed(10));
}

function spring(prop, target, omega, zeta, dt) {
  prop.vel += (-omega * omega * (prop.v - target) - 2 * zeta * omega * prop.vel) * dt;
  prop.v += prop.vel * dt;
}

function reduced() {
  return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

G.elasticPhysics = { TAU: TAU, clamp: clamp, rubber: rubber,
                     snap: snap, spring: spring, reduced: reduced };
})(window.Garden);
