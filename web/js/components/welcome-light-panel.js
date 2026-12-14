window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el } = G.ui;
const prefs = G.welcomeLightPrefs;
let mask = null;
let onChange = null;
let controls = {};

function theme() {
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
}

function switchRow() {
  const row = el('div', 'wlb-row');
  const text = el('div');
  text.appendChild(el('div', 'wlb-label', '启用欢迎页背景'));
  text.appendChild(el('div', 'wlb-hint', '关闭后停止渲染，仅保留纯色背景'));
  const button = el('button', 'switch');
  button.type = 'button';
  button.setAttribute('role', 'switch');
  button.appendChild(el('span'));
  row.append(text, button);
  return { row, button };
}

function selectRow() {
  const row = el('div', 'wlb-row');
  const text = el('div');
  const label = el('label', 'wlb-label', '树叶种类');
  label.htmlFor = 'wlbPlant';
  text.appendChild(label);
  text.appendChild(el('div', 'wlb-hint', 'Ficus / Olive / Palm / Fern'));
  const select = el('select', 'wlb-select');
  select.id = 'wlbPlant';
  for (const [id, label] of Object.entries(prefs.plantNames)) {
    const option = el('option', '', label);
    option.value = id;
    select.appendChild(option);
  }
  row.append(text, select);
  return { row, select };
}

function colorRow() {
  const row = el('div', 'wlb-colors');
  const fields = [
    ['lightColor', '阳光颜色', 'lightColors'],
    ['shadowColor', '阴影颜色', 'shadowColors'],
  ];
  const inputs = {};
  const wraps = {};
  for (const [key, label, palette] of fields) {
    const wrap = el('label', 'wlb-color');
    wrap.appendChild(el('span', 'wlb-label', label));
    inputs[key] = el('input', '');
    inputs[key].type = 'color';
    inputs[key].dataset.palette = palette;
    wrap.appendChild(inputs[key]);
    wraps[key] = wrap;
    row.appendChild(wrap);
  }
  const note = el('div', 'wlb-hint', '');
  return { row, note, inputs, wraps };
}

function rangeRow(id, label, hint, span) {
  const row = el('div', 'wlb-range');
  const head = el('div', 'wlb-range-head');
  const title = el('label', 'wlb-label', label);
  title.htmlFor = id;
  const value = el('output', 'wlb-output');
  value.htmlFor = id;
  head.append(title, value);
  const input = el('input', '');
  input.type = 'range';
  input.id = id;
  const [min, max, step] = span || [0, 100, 1];
  input.min = String(min);
  input.max = String(max);
  input.step = String(step);
  row.append(head, input, el('div', 'wlb-hint', hint));
  return { row, input, output: value };
}

function shellHtml() {
  return '<div class="ctxdlg wlb-dialog" role="dialog" aria-modal="true" aria-label="欢迎页背景">'
    + '<div class="ctxdlg-head"><span>欢迎页背景</span>'
    + `<button class="ctxdlg-x" type="button" title="关闭（Esc）">${G.icons.html('close', 14)}</button></div>`
    + '<div class="ctxdlg-body wlb-body"></div>'
    + '<div class="ctxdlg-foot"><span class="ctxdlg-hint">阳光与阴影按主题分别保存</span>'
    + '<button class="btn" type="button" data-reset>恢复默认</button>'
    + '<button class="btn primary" type="button" data-done>完成</button></div></div>';
}

function save() {
  const settings = prefs.get();
  controls.enabled.classList.toggle('on', settings.enabled);
  controls.enabled.setAttribute('aria-checked', String(settings.enabled));
  controls.enabled.title = settings.enabled ? '关闭欢迎页背景' : '开启欢迎页背景';
  for (const input of [controls.plant, ...Object.values(controls.colors),
    controls.leaf.input, controls.size.input, controls.softness.input, controls.wind.input]) {
    input.disabled = !settings.enabled;
  }
  if (G.welcomeLight) G.welcomeLight.refresh();
  if (typeof onChange === 'function') onChange();
}

function change(key, value) {
  const settings = prefs.get();
  settings[key] = value;
  prefs.set(settings);
  save();
}

function colorChange(input) {
  const settings = prefs.get();
  settings[input.dataset.palette][theme()] = input.value;
  prefs.set(settings);
  save();
}

function rangeChange(input, output, key) {
  const value = Number(input.value);
  output.textContent = `${value}%`;
  change(key, value / 100);
}

function sync() {
  if (!mask) return;
  const settings = prefs.get();
  controls.enabled.classList.toggle('on', settings.enabled);
  controls.enabled.setAttribute('aria-checked', String(settings.enabled));
  controls.plant.value = settings.plant;
  controls.colors.lightColor.value = settings.lightColors[theme()];
  controls.colors.shadowColor.value = settings.shadowColors[theme()];
  /* 阳光颜色只喂 emission（`renderDark` 专属），浅色管线不读它——
     留着就是一个"能调但不生效"的控件，浅色下直接收起来。 */
  const dark = theme() === 'dark';
  controls.colorWraps.lightColor.hidden = !dark;
  controls.colorNote.textContent = dark
    ? '底色跟随软件主题，不单独设置'
    : '底色跟随软件主题；浅色只有枝叶投影，没有窗光';
  const values = [[controls.leaf, settings.leafSize], [controls.size, settings.windowSize],
    [controls.softness, settings.softness], [controls.wind, settings.wind]];
  for (const [control, value] of values) {
    control.input.value = Math.round(value * 100);
    control.output.textContent = `${control.input.value}%`;
  }
  save();
}

function bind() {
  controls.enabled.addEventListener('click', () => change('enabled', !prefs.get().enabled));
  controls.plant.addEventListener('change', () => change('plant', controls.plant.value));
  for (const input of Object.values(controls.colors)) input.addEventListener('input', () => colorChange(input));
  controls.leaf.input.addEventListener('input', () => rangeChange(controls.leaf.input, controls.leaf.output, 'leafSize'));
  controls.size.input.addEventListener('input', () => rangeChange(controls.size.input, controls.size.output, 'windowSize'));
  controls.softness.input.addEventListener('input', () => rangeChange(controls.softness.input, controls.softness.output, 'softness'));
  controls.wind.input.addEventListener('input', () => rangeChange(controls.wind.input, controls.wind.output, 'wind'));
  mask.querySelector('[data-reset]').addEventListener('click', () => {
    prefs.reset();
    sync();
  });
  mask.querySelector('[data-done]').addEventListener('click', close);
  mask.querySelector('.ctxdlg-x').addEventListener('click', close);
  mask.addEventListener('click', (event) => { if (event.target === mask) close(); });
  document.addEventListener('keydown', onEscape, true);
}

function onEscape(event) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  event.stopPropagation();
  close();
}

function open(callback) {
  if (mask) return;
  onChange = callback;
  mask = el('div', 'ctxdlg-mask wlb-mask');
  mask.innerHTML = shellHtml();
  const body = mask.querySelector('.wlb-body');
  const enabled = switchRow();
  const plant = selectRow();
  const color = colorRow();
  const leaf = rangeRow('wlbLeafSize', '叶片大小', '调整叶片长度，枝干与窗光不跟着变', [50, 200, 5]);
  const size = rangeRow('wlbLightSize', '光影尺寸', '调整窗光与枝叶投影的范围');
  const softness = rangeRow('wlbSoftness', '柔和度', '调整叶片边缘、阴影与窗光的柔化程度');
  const wind = rangeRow('wlbWind', '风', '调整枝叶摆动与鼠标掠过时的响应');
  controls = { enabled: enabled.button, plant: plant.select, colors: color.inputs,
    colorWraps: color.wraps, colorNote: color.note, leaf, size, softness, wind };
  body.append(enabled.row, plant.row, color.row, color.note, leaf.row, size.row, softness.row, wind.row);
  document.body.appendChild(mask);
  bind();
  sync();
  enabled.button.focus();
}

function close() {
  if (!mask) return;
  mask.remove();
  mask = null;
  document.removeEventListener('keydown', onEscape, true);
  const callback = onChange;
  onChange = null;
  if (typeof callback === 'function') callback();
}

G.welcomeLightPanel = { open, close, sync, isOpen: () => Boolean(mask) };
})(window.Garden);
