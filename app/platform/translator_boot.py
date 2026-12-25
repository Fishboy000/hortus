"""翻译页面侧控制器（注入脚本）。

translate.js 本体之后拼接这段控制器：把网络层接到宿主桥、提供整页/还原入口、
按需补翻动态内容。单独成文件是因为 translators.py 已经贴着 400 行红线。
"""
from __future__ import annotations

import json


# 页面侧控制器。translate.js 本体在前，这里只做「取到 window.translate 之后的接线」。
#
# 为什么要把 translate.js 的网络层换掉：注入脚本跑在页面主世界，请求受站点 CSP 约束。
# GitHub 的 connect-src 不含任何翻译服务，页面内请求全部被拦，translate.js 只会静默
# 失败。这里把 translate.request.send 接到 Python 桥，由宿主去请求，再把结果喂回原
# 回调，扫描/替换/还原仍由 translate.js 自己做。
_CONTROLLER_JS = """
(function () {
  if (window.__gardenTranslator) { return; }
  window.__gardenTranslator = 1;

  var pending = {};
  var seq = 0;
  var inFlight = 0;      // 还在跑的翻译请求数（只算 translatetext / translate.json）
  var attempted = 0;     // 本轮发过几条翻译请求：为 0 说明页面本来就是目标语种
  var okCount = 0;       // 本轮成功的请求数
  var failCount = 0;     // 本轮失败的翻译请求数（部分失败也要报错，不能当整页成功）
  var activeTo = '';     // 当前目标语种，收尾回报用
  var lastRun = 0;       // 上次 execute 时间，防止动态内容把自己刷成死循环
  var retryTimer = 0;
  var statusTimer = 0;
  var lastFailed = false;    // 本轮失败过：等网络恢复 / 回到前台时自动重试
  var errorReported = false; // 同一轮持续失败只报一次错，避免提示刷屏

  function report(status, payload) {
    try {
      if (typeof window.reportTranslatorStatus === 'function') {
        window.reportTranslatorStatus(JSON.stringify({
          status: status, payload: payload == null ? '' : String(payload)
        }));
      }
    } catch (e) {}
  }

  function ready(fn) {
    if (!window.translate) { report('unavailable', ''); return; }
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', fn, { once: true });
    } else {
      fn();
    }
  }

  function isTranslateUrl(url) {
    return /translatetext|translate\\.json/i.test(url);
  }

  function scheduleRun(delay) {
    if (!window.__gardenAuto || retryTimer) { return; }
    retryTimer = setTimeout(function () {
      retryTimer = 0;
      if (!window.__gardenAuto || document.hidden || inFlight > 0) { return; }
      attempted = 0;
      okCount = 0;
      failCount = 0;
      lastRun = Date.now();
      try { window.translate.execute(); } catch (e) {}
      if (inFlight === 0) { done(); } else { watchRun(); }
    }, delay);
  }

  // 一轮跑完才回报：之前的实现是 execute 之后立刻报 translated，长页面还在请求
  function done() {
    if (!window.__gardenAuto) { return; }
    if (attempted === 0 && !lastFailed) { report('translated', activeTo); return; }
    if (failCount === 0 && okCount > 0) {
      lastFailed = false;
      errorReported = false;
      if (retryTimer) { clearTimeout(retryTimer); retryTimer = 0; }
      report('translated', activeTo);
      return;
    }
    lastFailed = true;
    if (!errorReported) {
      errorReported = true;
      report('error', okCount > 0 ? '部分内容翻译失败' : '翻译服务无响应');
    }
    // 网络 / 接口偶发失败：8 秒后自动再翻一轮；隐藏页不跑，等切回来再补
    scheduleRun(8000);
  }

  function watchRun() {
    clearInterval(statusTimer);
    statusTimer = setInterval(function () {
      if (inFlight > 0) { return; }
      clearInterval(statusTimer);
      done();
    }, 300);
  }

  function installTransport(translate) {
    if (window.__gardenTransport) { return; }
    window.__gardenTransport = 1;

    var MAX_RETRY = 2;   // 单条翻译请求失败后透明重试 2 次（共 3 次机会）

    function failJob(job, status, text) {
      if (job.abnormal) {
        job.abnormal({status: status, responseText: text,
                      data: job.append, requestURL: job.url});
      }
      if (job.isTranslate) {
        inFlight = Math.max(0, inFlight - 1);
        failCount += 1;
      }
    }

    function sendJob(id, job) {
      if (job.timer) { clearTimeout(job.timer); }
      job.timer = setTimeout(function () {
        delete pending[id];
        retryOrFail(id, job, 0, 'timeout');
      }, 30000);
      try {
        window.hostTranslateRequest(id, job.payload);
      } catch (e) {
        delete pending[id];
        if (job.timer) { clearTimeout(job.timer); }
        retryOrFail(id, job, 0, String(e));
      }
    }

    function retryOrFail(id, job, status, text) {
      if (job.isTranslate && job.attempt < MAX_RETRY) {
        job.attempt += 1;
        pending[id] = job;
        job.timer = setTimeout(function () { sendJob(id, job); }, 800 * job.attempt);
        return;
      }
      failJob(job, status, text);
    }

    window.__gardenResolveTranslate = function (id, payload) {
      var job = pending[id];
      if (!job) { return; }
      delete pending[id];
      if (job.timer) { clearTimeout(job.timer); }

      var res = {};
      try { res = JSON.parse(payload) || {}; } catch (e) { res = {}; }
      var text = res.text == null ? '' : String(res.text);
      if (res.status !== 200) {
        retryOrFail(id, job, res.status || 0, text);
        return;
      }

      if (job.isTranslate) { okCount += 1; }
      var json = null;
      if (text.indexOf('{') > -1 && text.indexOf('}') > -1) {
        try { json = JSON.parse(text); } catch (e) {}
      }
      var xhr = {data: job.append, status: 200, responseText: text};
      if (json === null) { job.func(text, job.append, xhr); }
      else { job.func(json, job.append, xhr); }
      if (job.isTranslate) { inFlight = Math.max(0, inFlight - 1); }
    };

    translate.request.send = function (url, data, append, func, method, isAsync,
                                       headers, abnormal) {
      var params = '';
      if (typeof data === 'string') {
        params = data;
      } else if (data) {
        var parts = [];
        for (var k in data) {
          if (data.hasOwnProperty(k)) { parts.push(k + '=' + data[k]); }
        }
        params = parts.join('&');
      }
      if (!/^https?:\\/\\//i.test(url)) { url = translate.request.getUrl(url); }
      var isTranslate = isTranslateUrl(url);
      if (isTranslate) { inFlight += 1; attempted += 1; }

      var id = 'g' + (++seq);
      var job = {func: func, abnormal: abnormal, append: append, url: url,
                 isTranslate: isTranslate, attempt: 0, timer: 0,
                 payload: JSON.stringify({
                   url: url,
                   method: String(method || 'get').toUpperCase(),
                   body: params,
                   headers: headers || {}
                 })};
      pending[id] = job;
      sendJob(id, job);
    };
  }

  function prepare(translate) {
__LOCAL_LANG__
    try { translate.service.use('client.edge'); } catch (e) {}
    // 不让 translate.js 往页面里插它自己的语种下拉框：语种由工具栏管
    try { translate.selectLanguageTag.show = false; } catch (e) {}
    // 代码块/表单不翻：译文进了代码只会让页面更难读
    try {
      ['code', 'pre', 'kbd', 'samp', 'textarea'].forEach(function (tag) {
        if (translate.ignore.tag.indexOf(tag) < 0) { translate.ignore.tag.push(tag); }
      });
      ['notranslate', 'translate-ignore', 'hljs'].forEach(function (name) {
        if (translate.ignore.class.indexOf(name) < 0) {
          translate.ignore.class.push(name);
        }
      });
    } catch (e) {}
    installTransport(translate);
    try {
      if (!window.__gardenListener) {
        translate.listener.start();   // 选中文字即出气泡（划词翻译）
        window.__gardenListener = 1;
      }
    } catch (e) {}
  }

  /* 动态内容：单页应用（GitHub 仪表盘、信息流）常在首屏之后追加正文。
     只盯 childList、忽略 translate.js 自己的文字替换；节流改成「补一次尾部执行」：
     原来 1200ms 内的变动直接丢掉，SPA 首屏渲染正好落在这个窗口里时整块漏翻。 */
  function scheduleRetranslate() {
    if (!window.__gardenAuto || retryTimer) { return; }
    scheduleRun(Math.max(400, 1400 - (Date.now() - lastRun)));
  }

  function watchDynamic() {
    if (window.__gardenWatching || !window.__gardenAuto) { return; }
    if (!window.MutationObserver) { return; }
    var root = document.documentElement || document.body;
    if (!root) { return; }
    window.__gardenWatching = 1;
    new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        if (records[i].addedNodes && records[i].addedNodes.length > 0) {
          scheduleRetranslate();
          return;
        }
      }
    }).observe(root, {childList: true, subtree: true});
  }

  window.__gardenTranslate = function (targetLang) {
    ready(function () {
      var translate = window.translate;
      prepare(translate);
      window.__gardenAuto = true;
      lastRun = Date.now();
      attempted = 0;
      okCount = 0;
      failCount = 0;
      lastFailed = false;
      errorReported = false;
      if (retryTimer) { clearTimeout(retryTimer); retryTimer = 0; }
      var to = String(targetLang || '');
      activeTo = to || translate.to || '';
      try {
        report('translating', activeTo);
        if (to) { translate.changeLanguage(to); } else { translate.execute(); }
        watchDynamic();
        if (inFlight === 0) { done(); } else { watchRun(); }
      } catch (e) {
        report('error', (e && e.message) || e);
      }
    });
  };

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && window.__gardenAuto && lastFailed) {
      lastFailed = false;
      errorReported = false;
      scheduleRun(400);
    }
  });
  window.addEventListener('online', function () {
    if (window.__gardenAuto && lastFailed) {
      lastFailed = false;
      errorReported = false;
      scheduleRun(400);
    }
  });

  window.__gardenTranslateReset = function () {
    ready(function () {
      window.__gardenAuto = false;
      activeTo = '';
      lastFailed = false;
      errorReported = false;
      if (retryTimer) { clearTimeout(retryTimer); retryTimer = 0; }
      clearInterval(statusTimer);
      try {
        window.translate.reset();
        report('reset', '');
      } catch (e) {
        report('error', (e && e.message) || e);
      }
    });
  };

  window.__gardenSetIgnoredSelectors = function (cfg) {
    ready(function () {
      var translate = window.translate, c = cfg || {};
      try {
        (c.ids || []).forEach(function (id) { translate.ignore.id.push(id); });
        (c.classes || []).forEach(function (name) { translate.ignore.class.push(name); });
        (c.tags || []).forEach(function (tag) { translate.ignore.tag.push(tag); });
        report('ignored_set', (c.ids || []).length + (c.classes || []).length
                              + (c.tags || []).length);
      } catch (e) {
        report('error', (e && e.message) || e);
      }
    });
  };

  // 新文档就绪后回报一次：宿主的「自动翻译」据此在每次导航后重新触发。
  // 只由主 frame 报，子 frame 不该驱动整页翻译。
  function announce() { report('page_ready', ''); }
  if (window.top === window.self) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', announce, { once: true });
    } else {
      announce();
    }
  }
})();
"""


def make_inject_script(local_lang: str | None = None) -> str:
    """生成页面侧控制器脚本（拼在 translate.js 之后注入）。

    Args:
        local_lang: 页面源语种；None 表示交给 translate.js 自动识别（默认）。
    """
    if local_lang:
        line = f"    translate.language.setLocal({json.dumps(local_lang)});"
    else:
        line = "    // 源语种交给 translate.js 自动识别"
    return _CONTROLLER_JS.replace("__LOCAL_LANG__", line)
