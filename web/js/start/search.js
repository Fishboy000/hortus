/* 起始页搜索：引擎切换 + 地址/搜索词判别（从 start.html 的内联脚本搬出来）。

   引擎偏好存 localStorage（`dg-start-engine`）：这是纯前端选择，不必写进
   startpage.json，也不该触发整库写盘。地址语义与宿主 browser_url.normalize_url
   对齐：scheme 原样、像域名补 https、其余当搜索词。 */

(function () {
  'use strict';

  var KEY = 'dg-start-engine';
  var ENGINES = {
    bing: { label: 'Bing', url: 'https://www.bing.com/search?q=' },
    google: { label: 'Google', url: 'https://www.google.com/search?q=' },
    baidu: { label: '百度', url: 'https://www.baidu.com/s?wd=' }
  };
  var SCHEME = /^[a-z][a-z0-9+.-]*:\/\//i;
  var DOMAIN = /^[\w-]+(\.[\w-]+)+(:\d+)?([/?#].*)?$/;

  var els = {};
  var engine = 'bing';

  function $(id) { return document.getElementById(id); }

  function load() {
    try {
      var saved = localStorage.getItem(KEY);
      if (saved && ENGINES[saved]) engine = saved;
    } catch (e) { /* 隐私模式读不到就用默认 */ }
  }

  function save() {
    try {
      localStorage.setItem(KEY, engine);
    } catch (e) { /* 写不进去不影响本次使用 */ }
  }

  function target(text) {
    var value = String(text || '').trim();
    if (!value) return '';
    if (SCHEME.test(value) || /^about:/i.test(value)) return value;
    if (!/\s/.test(value) && DOMAIN.test(value)) return 'https://' + value;
    return ENGINES[engine].url + encodeURIComponent(value);
  }

  function sync() {
    els.label.textContent = ENGINES[engine].label;
    var btns = els.menu.querySelectorAll('button[data-engine]');
    for (var i = 0; i < btns.length; i++) {
      btns[i].setAttribute('aria-checked',
                           btns[i].dataset.engine === engine ? 'true' : 'false');
    }
  }

  function toggle(force) {
    var open = typeof force === 'boolean' ? force : els.menu.hidden;
    els.menu.hidden = !open;
    els.btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  function submit(e) {
    e.preventDefault();
    var url = target(els.input.value);
    if (url) location.href = url;
    else els.input.focus();
  }

  function bind() {
    els.btn.addEventListener('click', function (e) {
      e.stopPropagation();
      toggle();
    });
    els.menu.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('button[data-engine]') : null;
      if (!btn) return;
      engine = btn.dataset.engine;
      save();
      sync();
      toggle(false);
      els.input.focus();
    });
    document.addEventListener('click', function () { toggle(false); });
    els.form.addEventListener('submit', submit);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') toggle(false);
      if (e.key === '/' && document.activeElement !== els.input) {
        e.preventDefault();
        els.input.focus();
      }
    });
  }

  function boot() {
    els = {
      form: $('search'), input: $('q'), btn: $('engine-btn'),
      label: $('engine-label'), menu: $('engine-menu')
    };
    if (!els.form) return;
    load();
    sync();
    bind();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
