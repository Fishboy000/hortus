window.Garden = window.Garden || {};
(function (G) {
'use strict';

const KEY = 'dg-welcome-background';
const PLANTS = ['ficus', 'olive', 'palm', 'fern'];
const PLANT_NAMES = { ficus: 'Ficus', olive: 'Olive', palm: 'Palm', fern: 'Fern' };
const DEFAULTS = {
  enabled: true,
  plant: 'ficus',
  lightColors: { dark: '#ffd08a', light: '#fff0c8' },
  shadowColors: { dark: '#4a351d', light: '#52613b' },
  windowSize: 0.52,
  leafSize: 1,
  softness: 0.62,
  wind: 0.7,
};

/* 底色不是参数：welcome-light.js 在每次 apply() 时从 documentElement 读当前主题的
   --bg（tokens.css）。早先这里存过两套背景色（深 #17191f / 浅 #d8cfb8），浅色那份
   比左栏的 --bg 深约 14 个 L*、还偏黄，欢迎页一进来就像贴了另一张壁纸。挪进 CSS
   变量后，换主题、改设计变量、换色调都自动跟随，参数窗里也少一个会打错的值。 */

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function color(value, fallback) {
  return typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value) ? value : fallback;
}

function amount(value, fallback) {
  return typeof value === 'number' && Number.isFinite(value)
    ? Math.min(1, Math.max(0, value)) : fallback;
}

/* 叶片倍率：1 是当前几何（叶片长度已含窗口宽高比那层 scale），
   上下留 0.5–2 倍，再大叶片会整块糊在一起、看不出形状。 */
function ratio(value, fallback) {
  return typeof value === 'number' && Number.isFinite(value)
    ? Math.min(2, Math.max(0.5, value)) : fallback;
}

function palette(value, fallback) {
  const source = value && typeof value === 'object' ? value : {};
  return {
    dark: color(source.dark, fallback.dark),
    light: color(source.light, fallback.light),
  };
}

function normalize(value) {
  const source = value && typeof value === 'object' ? value : {};
  return {
    enabled: typeof source.enabled === 'boolean' ? source.enabled : DEFAULTS.enabled,
    plant: PLANTS.includes(source.plant) ? source.plant : DEFAULTS.plant,
    lightColors: palette(source.lightColors, DEFAULTS.lightColors),
    shadowColors: palette(source.shadowColors, DEFAULTS.shadowColors),
    windowSize: amount(source.windowSize, DEFAULTS.windowSize),
    leafSize: ratio(source.leafSize, DEFAULTS.leafSize),
    softness: amount(source.softness, DEFAULTS.softness),
    wind: amount(source.wind, DEFAULTS.wind),
  };
}

function get() {
  return normalize(G.persist.readJSON(KEY, DEFAULTS));
}

function set(value) {
  const next = normalize(value);
  G.persist.set(KEY, next);
  return next;
}

function reset() {
  return set(clone(DEFAULTS));
}

function summary(value) {
  const settings = normalize(value);
  return `${settings.enabled ? '已开启' : '已关闭'} · ${PLANT_NAMES[settings.plant]}`;
}

G.welcomeLightPrefs = { get, set, reset, summary, defaults: clone(DEFAULTS), plantNames: PLANT_NAMES };
})(window.Garden);
