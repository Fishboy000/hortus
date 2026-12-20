/* 起始页背景上传：上传字节进度 + 服务端转码进度 + 列表顶部占位行。

   为什么单独成文件：wallpaper-list.js 已经贴着 400 行红线，上传又同时管 XHR、
   服务端进度轮询和占位行三件事，塞回列表会把「列表渲染」和「上传状态」搅在一起。
   服务端进度按 uid 轮询 /wallpaper/__progress；没轮询到也能看到「正在上传 /
   正在压缩 1080p · Ns」，不再出现导入后什么都没刷出来的真空期。 */

(function () {
  'use strict';

  var CONTAINER_ID = 'wall-pending';
  var PROGRESS_URL = '/wallpaper/__progress?uid=';
  var POLL_MS = 350;
  var TOAST_MS = 3400;
  var toastTimer = 0;

  function isVideo(file) {
    return /^video\//.test(file.type || '') || /\.(mp4|webm)$/i.test(file.name || '');
  }

  function sizeLabel(bytes) {
    if (typeof bytes !== 'number' || !isFinite(bytes)) return '';
    var mb = bytes / (1024 * 1024);
    if (mb >= 1024) return (mb / 1024).toFixed(1) + ' GB';
    if (mb >= 10) return Math.round(mb) + ' MB';
    if (mb >= 0.1) return mb.toFixed(1) + ' MB';
    return Math.max(1, Math.round(bytes / 1024)) + ' KB';
  }

  function newUid() {
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  }

  function makeNode(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  /* 导入失败的小气泡：借用抽屉底部的 #wall-toast，几秒后自动收起 */
  function toast(text) {
    var el = document.getElementById('wall-toast');
    if (!el) return;
    el.textContent = text;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, TOAST_MS);
  }

  function makeRow(file, video) {
    var nameText = file.name || '未命名';
    var meta = video ? '视频' : '图片';
    if (sizeLabel(file.size)) meta += ' · ' + sizeLabel(file.size);
    var row = makeNode('div', 'wall-row wall-task');
    row.setAttribute('role', 'status');
    var thumb = makeNode('div', 'wall-thumb ' + (video ? 'is-video ' : '') + 'is-busy');
    thumb.appendChild(makeNode('span', 'wall-spinner'));
    var copy = makeNode('div', 'wall-row-copy');
    var name = makeNode('b', '', nameText);
    name.title = nameText;
    var status = makeNode('small', 'wall-task-text');
    var phase = makeNode('span', 'wall-task-phase', '等待处理');
    phase.setAttribute('aria-live', 'polite');
    var detail = makeNode('span', 'wall-task-detail', ' · ' + meta);
    detail.setAttribute('aria-hidden', 'true');
    status.appendChild(phase);
    status.appendChild(detail);
    var bar = makeNode('div', 'wall-task-bar');
    bar.setAttribute('role', 'progressbar');
    bar.setAttribute('aria-label', nameText + ' 处理进度');
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', '100');
    var fill = makeNode('i');
    bar.appendChild(fill);
    copy.appendChild(name);
    copy.appendChild(status);
    copy.appendChild(bar);
    row.appendChild(thumb);
    row.appendChild(copy);
    return { row: row, phase: phase, detail: detail, bar: bar, fill: fill };
  }

  function say(refs, st, phase, detail) {
    if (!refs) return;
    if (phase !== st.phase) {
      refs.phase.textContent = phase;
      st.phase = phase;
    }
    if (detail !== st.detail) {
      refs.detail.textContent = detail || '';
      st.detail = detail || '';
    }
  }

  function paint(refs, pct) {
    if (!refs) return;
    var known = typeof pct === 'number' && isFinite(pct);
    refs.bar.classList.toggle('is-indet', !known);
    refs.fill.style.width = known ? Math.max(0, Math.min(100, pct)) + '%' : '';
    if (known) refs.bar.setAttribute('aria-valuenow', String(Math.round(pct)));
    else refs.bar.removeAttribute('aria-valuenow');
  }

  function elapsed(st) {
    if (!st.startedAt) return '';
    var sec = Math.max(0, Math.floor((Date.now() - st.startedAt) / 1000));
    return sec > 0 ? ' · ' + sec + 's' : '';
  }

  function showServer(refs, st, data) {
    var phase = data && data.phase || 'preparing';
    var pct = data && typeof data.percent === 'number' ? data.percent : null;
    if (phase === 'encode' && pct !== null) {
      say(refs, st, '正在压缩 1080p', ' · ' + Math.round(pct) + '%' + elapsed(st));
      paint(refs, pct);
    } else if (phase === 'probe') {
      say(refs, st, '正在读取视频信息', elapsed(st));
      paint(refs, null);
    } else if (phase === 'saving') {
      say(refs, st, '正在保存', elapsed(st));
      paint(refs, 100);
    } else if (phase === 'encode') {
      say(refs, st, '正在压缩 1080p', elapsed(st));
      paint(refs, null);
    } else {
      say(refs, st, '正在准备压缩', elapsed(st));
      paint(refs, null);
    }
  }

  function stopPoll(st) {
    if (!st.pollTimer) return;
    clearTimeout(st.pollTimer);
    st.pollTimer = 0;
  }

  function poll(refs, st) {
    if (st.done) return;
    var again = function () { if (!st.done) st.pollTimer = setTimeout(function () { poll(refs, st); }, POLL_MS); };
    var fetchFn = window.fetch;
    if (typeof fetchFn !== 'function') {
      showServer(refs, st, st.last);
      again();
      return;
    }
    fetchFn(PROGRESS_URL + encodeURIComponent(st.uid), { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (st.done) return;
        if (res && res.ok && res.data) st.last = res.data;
        showServer(refs, st, st.last);
      })
      .catch(function () { if (!st.done) showServer(refs, st, st.last); })
      .then(again);
  }

  function beginServer(refs, st, video) {
    if (st.uploaded || st.done) return;
    st.uploaded = true;
    st.startedAt = Date.now();
    if (video) {
      say(refs, st, '正在准备压缩', '');
      paint(refs, null);
      poll(refs, st);
    } else {
      say(refs, st, '正在保存', '');
      paint(refs, 100);
    }
  }

  function parseResponse(text) {
    try {
      return JSON.parse(text || '');
    } catch (e) {
      return null;
    }
  }

  function wireXhr(xhr, refs, st, video, resolve, reject) {
    if (xhr.upload) {
      xhr.upload.onprogress = function (ev) {
        if (st.uploaded || !ev.lengthComputable) return;
        var pct = Math.round(ev.loaded / ev.total * 100);
        say(refs, st, '正在上传', ' · ' + pct + '%');
        paint(refs, pct);
        if (ev.loaded >= ev.total) beginServer(refs, st, video);
      };
      xhr.upload.onload = function () { beginServer(refs, st, video); };
    }
    xhr.onload = function () {
      st.done = true;
      stopPoll(st);
      var res = parseResponse(xhr.responseText);
      if (res && res.ok && res.data) {
        resolve(res.data);
        return;
      }
      reject(new Error((res && res.error && res.error.message) || '上传失败'));
    };
    xhr.onerror = function () {
      st.done = true;
      stopPoll(st);
      reject(new Error('上传失败：网络错误'));
    };
    xhr.onabort = function () {
      st.done = true;
      stopPoll(st);
      reject(new Error('上传已取消'));
    };
  }

  function runTask(file, video, refs, st) {
    if (st.promise) return st.promise;
    st.promise = new Promise(function (resolve, reject) {
      say(refs, st, '正在上传', ' · 0%');
      paint(refs, 0);
      var xhr = new window.XMLHttpRequest();
      var url = '/upload/wallpaper?name=' + encodeURIComponent(file.name || '');
      if (video) url += '&uid=' + encodeURIComponent(st.uid);
      xhr.open('POST', url, true);
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      wireXhr(xhr, refs, st, video, resolve, reject);
      xhr.send(file);
    });
    return st.promise;
  }

  function finishTask(refs, st) {
    say(refs, st, '已加入背景列表', '');
    paint(refs, 100);
    if (refs) refs.row.classList.add('is-done');
  }

  function failTask(refs, st, message) {
    var reason = message || '上传失败';
    say(refs, st, '处理失败', ' · ' + reason);
    paint(refs, null);
    if (refs) refs.row.classList.add('is-error');
    toast(st.name + '：' + reason);
  }

  function removeTask(refs, st) {
    stopPoll(st);
    if (refs && refs.row.parentNode) refs.row.parentNode.removeChild(refs.row);
  }

  function task(file) {
    var video = isVideo(file);
    var name = file.name || '未命名';
    var box = document.getElementById(CONTAINER_ID);
    var refs = box ? makeRow(file, video) : null;
    if (refs) box.appendChild(refs.row);
    var st = { name: name, done: false, uploaded: false, startedAt: 0, pollTimer: 0,
      uid: newUid(), last: null, phase: '', detail: '', promise: null };
    return {
      name: name, video: video,
      run: function () { return runTask(file, video, refs, st); },
      finish: function () { finishTask(refs, st); },
      fail: function (message) { failTask(refs, st, message); },
      remove: function () { removeTask(refs, st); }
    };
  }

  window.DGStart = window.DGStart || {};
  window.DGStart.wallpaperUpload = { isVideo: isVideo, task: task };
})();