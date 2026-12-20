/* 起始页壁纸：读 /api/startpage_get 渲染，允许上传图片或 mp4 / webm 并调暗、模糊。

   播放策略（视频常驻播放会一直吃 GPU，笔记本上是实打实的耗电）：
   1. 必须 muted —— 否则自动播放会被浏览器直接拦掉；
   2. 标签页不可见时暂停；「被别的标签 / 应用页盖住、窗口最小化」页面自己看不见，
      由宿主 eval 进 `wallpaperMedia.setAwake`；
   3. 系统开了「减少动效」时不自动播放，停在首帧；
   4. 上传超过 1080p 由服务端转成 1080p H.264 无音轨（见 `core/wallpaper_video.py`）；
   5. 文件缺失或解码失败：清空媒体层，回落到原来的纯色 + 光斑背景，不白屏。

   这个文件只剩三件事：抽屉壳（开关 / 过渡 / Esc）、数据入口（读、存、上传）、线束。
   另外两条链各自成文件，理由都是「时机不同」：
   - js/start/wallpaper-media.js  壁纸变了 → 画媒体 / 切深浅字 / 采样亮度
   - js/start/wallpaper-list.js   列表变了 → 画行 / 选中 / 预览 / 增删排 / 右键菜单
   - js/start/wallpaper-drag.js   指针手势（谁调的不重要，落点交回来） */

(function () {
  'use strict';

  var UPLOAD = '/upload/wallpaper?name=';
  var api = window.DGStart.api;
  var check = window.DGStart.check;
  var els = {};
  var state = {
    wallpaper: { file: '', kind: 'none', dim: 0.35, blur: 0, ink: 'auto' },
    backgrounds: [],
    rotation: { enabled: false, mode: 'sequence', cursor: -1 },
    selected: -1
  };
  var Media = null;        // wallpaper-media.js 的实例，boot 里建（要等 els）
  var L = null;            // wallpaper-list.js 的实例
  var timer = 0;
  /* 抽屉滑入滑出的收尾时长，比 CSS 的 .22s 多留一帧；见 toggle() */
  var SLIDE_MS = 240;
  var isOpen = false;
  var closeTimer = 0;
  var slideTimer = 0;      /* 滑出期关模糊的收尾计时 */
  var reduced = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  function $(id) { return document.getElementById(id); }

  function upload(file) {
    return fetch(UPLOAD + encodeURIComponent(file.name), {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file
    }).then(function (r) { return r.json(); }).then(check);
  }

  /* 一条背景的字段归一。带 id 的是列表项（多出 id / name），否则是当前壁纸；
     Media.init 把本函数当 normalize 契约调用，签名与返回的基础字段不能变。 */
  function wallpaperOf(raw) {
    raw = raw || {};
    var w = {
      file: String(raw.file || ''),
      kind: raw.kind || 'none',
      dim: typeof raw.dim === 'number' ? raw.dim : 0.35,
      blur: raw.blur || 0,
      ink: raw.ink || 'auto'
    };
    if (raw.id !== undefined || raw.name !== undefined) {
      w.id = String(raw.id || w.file);
      w.name = String(raw.name || w.file);
    }
    return w;
  }

  function applyData(data, keepSelection) {
    var oldFile = keepSelection && L.selected() ? L.selected().file : '';
    state.wallpaper = wallpaperOf(data.wallpaper);
    state.backgrounds = (data.backgrounds || []).map(wallpaperOf);
    state.rotation = {
      enabled: data.rotation && data.rotation.enabled === true,
      mode: data.rotation && data.rotation.mode === 'random' ? 'random' : 'sequence',
      cursor: data.rotation && typeof data.rotation.cursor === 'number'
        ? data.rotation.cursor : -1
    };
    var selected = L.indexOf(oldFile);
    state.selected = selected >= 0 ? selected : L.indexOf(state.wallpaper.file);
    Media.apply(state.wallpaper);
    L.render();
    L.sync();
    L.preview();
  }

  /* ---------------- 实际背景的播放 ---------------- */

  /* 抽屉开着时背景要静音停住（省电，也免得两层视频同时解码）；
     恢复的调用不能提前 —— toggle 里等 hidden 落定才叫。 */
  function play() {
    var v = els.video;
    if (!v.getAttribute('src') || v.hidden) return;
    if (!Media || (Media.isAwake && !Media.isAwake()) || document.hidden || !els.pop.hidden || document.body.classList.contains('bm-open') || (reduced && reduced.matches)) { v.pause(); return; }
    var p = v.play();
    if (p && p.catch) p.catch(function () {});
  }

  function resetMedia() {
    Media.stopWatch();
    els.video.pause();
    els.video.removeAttribute('src');
    els.video.load();
    els.img.removeAttribute('src');
  }

  function onMediaError() {
    if (!state.wallpaper.file) return;
    Media.apply({ file: '', kind: 'none' });
    hint('壁纸加载失败，已回退纯色背景');
  }

  /* ---------------- 保存 ---------------- */

  function save(patch, message) {
    return api('startpage_set', { patch: patch }).then(function (data) {
      applyData(data, true);
      hint(message || '已保存');
    }).catch(function (err) { hint(err.message || '保存失败'); });
  }

  function queueSave() {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (!L.selected()) return;
      save({ backgrounds: state.backgrounds });
    }, 260);
  }

  function applySelected() {
    var item = L.selected();
    if (!item) return;
    save({ wallpaper: {
      file: item.file, kind: item.kind, dim: item.dim,
      blur: item.blur, ink: item.ink
    } }, '已设为当前背景');
  }

  function disableCurrent() {
    if (!state.wallpaper.file) return;
    save({ wallpaper: { file: '', kind: 'none', dim: state.wallpaper.dim,
                        blur: state.wallpaper.blur, ink: state.wallpaper.ink } },
      '已停用当前背景，列表已保留');
  }

  function setRotation(patch) {
    state.rotation = Object.assign({}, state.rotation, patch);
    L.sync();
    save({ rotation: state.rotation }, '轮换设置已保存');
  }

  function hint(text) { els.hint.textContent = text; }

  /* ---------------- 抽屉 ---------------- */

  /* 首开卡一下的根因：抽屉从 hidden（display:none）第一次显出来时，浏览器要把整套
     子树（毛玻璃 + 预览 + 列表）从头算一遍样式与布局，实测一次同步布局 74ms，
     全落在用户点按钮那一刻；之后同样的读只要 2ms。
     所以 boot 完先"空跑"一次：hidden 去掉 → 读一次 offsetWidth 逼出布局 →
     立刻设回 hidden。pop 仍在 translateX(104%) 视口外、没有 is-open，用户看不见；
     预热过的布局留在渲染树里，真点击就只剩过渡动画本身。
     必须在 render 之后跑（列表行也要算进去），所以挂在 startpage_get 回调里，且同步执行。
     ★ 不能用 requestIdleCallback / setTimeout：背景视频一直在播，页面没有 idle 窗口，
     定时器也会被视频帧挤后——用户第一下点照样卡。同步预热实测仅 10ms。 */
  function warmDrawer() {
    if (!els.pop || !els.pop.hidden || isOpen) return;
    els.pop.hidden = false;
    void els.pop.offsetWidth;
    els.pop.hidden = true;
  }

  /* 滑出期摘掉毛玻璃：动态视频 + blur 每帧重采样，帧间隔 26ms→44ms，到位再戴回。
     reduced-motion 没动画，不折腾。 */
  function slideBusy(on) {
    if (reduced && reduced.matches) return;
    els.pop.classList.toggle('slide-busy', on);
    els.scrim.classList.toggle('slide-busy', on);
  }

  /* 抽屉与遮罩改由 class 驱动、hidden 只做收尾，跟园丁抽屉（gardener.js 的 open/close）同口径：
     打开时先去掉 hidden、读一次布局让 translateX(104%) 落定，再切类——不然浏览器没算过
     关闭态，transition 会被整段跳过（首开没动画的老坑）。关闭则等滑出跑完再设 hidden，
     提前设等于把动画吃掉。 */
  function toggle(force) {
    var open = typeof force === 'boolean' ? force : !isOpen;
    if (open === isOpen) return;
    isOpen = open;
    clearTimeout(closeTimer);
    clearTimeout(slideTimer);

    if (open) {
      /* 打开时一律压住背景；关闭时一律叫 play()，由它自己按 src / hidden /
         抽屉 / 减少动效重判。不另存「我暂停过它」的标记——那是在开抽屉那一刻拍的
         快照，没壁纸时快照恒为 false，抽屉里新导入的视频就再没人叫醒（永久暂停）。 */
      els.video.pause();
      els.pop.hidden = false;
      els.scrim.hidden = false;
      void els.pop.offsetWidth;
      slideBusy(true);
      els.pop.classList.add('is-open');
      els.scrim.classList.add('is-open');
      L.syncPreview();
      slideTimer = setTimeout(function () { slideBusy(false); }, SLIDE_MS);
    } else {
      slideBusy(true);
      els.pop.classList.remove('is-open');
      els.scrim.classList.remove('is-open');
      L.stop();
      closeTimer = setTimeout(function () {
        if (isOpen) return;
        els.pop.hidden = true;
        els.scrim.hidden = true;
        slideBusy(false);
        /* 恢复背景视频必须等 hidden 落定：play() 里「抽屉开着就别播」的守卫读的就是 hidden，
           提前调用会被它自己 pause 掉，之后也没人再叫醒它（视频就此永久停住）。
           这里的 play() 无条件调用：没壁纸时它读到的是空 src 或 hidden，自己就退出；
           抽屉里刚导入的视频则正是靠这一下起来。 */
        play();
      }, SLIDE_MS);
    }
    els.btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    document.body.classList.toggle('wall-open', open);
  }

  /* 线束按「谁的事件」分五组；不拆的话这一段一百行，任何改动都要通读 */
  function bindDrawer() {
    els.btn.addEventListener('click', function (e) { e.stopPropagation(); toggle(); });
    els.close.addEventListener('click', function () { toggle(false); els.btn.focus(); });
    els.scrim.addEventListener('click', function () { toggle(false); });
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape' || els.pop.hidden) return;
      /* 右键菜单开着时 Esc 只收菜单（menu.js 自己处理，且已 stopPropagation）；
         这一层兜底再判一次，免得哪天菜单那边漏了就「按一下 Esc 连抽屉一起收起来」。 */
      if (window.DGStart && DGStart.menu && DGStart.menu.isOpen()) return;
      toggle(false);
    });
  }

  function bindPreview() {
    els.previewPlay.addEventListener('click', function () {
      if (els.previewVideo.paused) L.playPreview();
      else L.stop();
    });
    els.previewVideo.addEventListener('play', L.syncPreview);
    els.previewVideo.addEventListener('pause', L.syncPreview);
    els.previewVideo.addEventListener('error', function () {
      els.previewKind.textContent = '视频预览失败';
      els.previewPlay.hidden = true;
    });
    els.previewImg.addEventListener('error', function () {
      els.previewKind.textContent = '图片预览失败';
    });
  }

  /* 底栏两个按钮 + 轮换开关 / 分段器 + 三个滑杆：改的都是「选中项」 */
  function bindControls() {
    els.add.addEventListener('click', function () {
      els.file.value = '';
      els.file.click();
    });
    els.file.addEventListener('change', function () { L.add(els.file.files); });
    els.apply.addEventListener('click', applySelected);
    els.clear.addEventListener('click', disableCurrent);
    els.rotate.addEventListener('click', function () {
      setRotation({ enabled: !state.rotation.enabled });
    });
    els.rotateMode.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('button[data-mode]') : null;
      if (btn && state.rotation.enabled) setRotation({ mode: btn.dataset.mode });
    });
    if (els.ink) bindInk();
    els.dim.addEventListener('input', onDim);
    els.blur.addEventListener('input', onBlur);
  }

  /* 深浅字手选：改的是列表里的那一项，只有它正好是当前壁纸时才重判一次 */
  function bindInk() {
    els.ink.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('button[data-ink]') : null;
      var item = L.selected();
      if (!btn || !item) return;
      item.ink = btn.dataset.ink;
      if (state.wallpaper.file === item.file) {
        state.wallpaper.ink = item.ink;
        Media.tone();
      }
      L.sync();
      L.render();
      L.preview();
      queueSave();
    });
  }

  function onDim() {
    var item = L.selected();
    if (!item) return;
    item.dim = +els.dim.value / 100;
    if (state.wallpaper.file === item.file) {
      state.wallpaper.dim = item.dim;
      els.veil.style.opacity = String(item.dim);
      Media.tone();
    }
    els.previewShade.style.opacity = String(item.dim);
    queueSave();
  }

  function onBlur() {
    var item = L.selected();
    if (!item) return;
    item.blur = +els.blur.value;
    if (state.wallpaper.file === item.file) {
      state.wallpaper.blur = item.blur;
      Media.blur();
    }
    els.previewImg.style.filter = item.blur ? 'blur(' + item.blur + 'px)' : '';
    els.previewVideo.style.filter = item.blur ? 'blur(' + item.blur + 'px)' : '';
    queueSave();
  }

  /* 媒体层自己报的错 / 取亮度 / 可见性与减少动效 */
  function bindMedia() {
    els.video.addEventListener('error', onMediaError);
    els.img.addEventListener('error', onMediaError);
    els.img.addEventListener('load', function () {
      if (!els.img.hidden) Media.tone(Media.sample(els.img));
    });
    els.video.addEventListener('loadeddata', function () {
      if (!els.video.hidden) Media.tone(Media.sample(els.video));
    });
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) { L.stop(); els.video.pause(); } else play();   // 后台别解 4K
    });
    if (reduced && reduced.addEventListener) {
      reduced.addEventListener('change', function () {
        if (reduced.matches) L.stop();
        play();
      });
    }
  }

  /* 列表的两套手势都挂在容器上做委托：行是 render 重画的，逐行 bind 会随重画丢光 */
  function bindList() {
    els.list.addEventListener('contextmenu', L.onMenu);
    if (window.DGStart && DGStart.listDrag) {
      DGStart.listDrag.bind(els.list, { rowSelector: '.wall-row', onDrop: L.reorder });
    }
  }

  function bind() {
    bindDrawer();
    bindPreview();
    bindControls();
    bindMedia();
    bindList();
    new MutationObserver(play).observe(document.body, { attributes: true, attributeFilter: ['class'] });
  }

  function boot() {
    els = {
      wall: $('wall'), img: $('wall-img'), video: $('wall-video'), veil: $('veil'),
      btn: $('wall-btn'), pop: $('wall-pop'), scrim: $('wall-scrim'),
      close: $('wall-close'), count: $('wall-count'), list: $('wall-list'),
      empty: $('wall-empty'), add: $('wall-add'), file: $('wall-file'),
      preview: $('wall-preview'), previewImg: $('wall-preview-img'),
      previewVideo: $('wall-preview-video'), previewPlay: $('wall-preview-play'),
      previewShade: $('wall-preview-shade'),
      previewUi: document.querySelector('#wall-preview .wall-preview-ui'),
      previewName: $('wall-preview-name'), previewKind: $('wall-preview-kind'),
      rotate: $('wall-rotate'), rotateMode: $('wall-rotate-mode'),
      dim: $('wall-dim'), blur: $('wall-blur'), clear: $('wall-clear'),
      apply: $('wall-apply'), ink: $('wall-ink'), hint: $('wall-hint'), tip: $('wall-tip')
    };
    if (!els.wall || !els.pop) return;
    /* 两个子模块都要 els（行、预览、滑杆），只能等这里建；它们又都拿到同一个
       state 引用，所以谁改都是改同一份，不存在「两边各存一套」的漂移。 */
    if (!window.DGStart.wallpaperMedia || !window.DGStart.wallpaperList) {
      /* 少装一个脚本就别开机 —— 否则点开抽屉是「空的且永远不为所动」，最难查 */
      if (window.console) console.warn('[wallpaper] wallpaper-media / wallpaper-list 未加载');
      return;
    }
    Media = window.DGStart.wallpaperMedia;
    L = window.DGStart.wallpaperList;
    Media.init({ state: state, els: els, normalize: wallpaperOf, play: play, reset: resetMedia });
    L.init({ state: state, els: els, save: save, hint: hint, upload: upload,
             applySelected: applySelected, reduced: reduced });
    bind();
    api('startpage_get', { rotate: true }).then(function (data) {
      applyData(data);
      /* 同步预热（实测仅 10ms）：定时器/idle 在视频背景页都会被帧挤后，
         用户在 startpage_get 回来后立刻点就会撞上首次布局。这里同步做完再放手。 */
      warmDrawer();
    }).catch(function () {});
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
