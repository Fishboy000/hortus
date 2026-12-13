"""浏览器标签的注入脚本：每个新文档里跑一次，把页面里的事报回宿主。

搬出来是因为 `browser_tabs.py` 贴在 400 行红线上（见 PROJECT_MAP 的体量一节）；
注入脚本与标签集合的生命周期无关，单独一份更好改。

为什么不用 WebView2 的 COM 事件、以及四条上报纪律，见 `browser_tabs.USE_COM_EVENTS`
与 `docs/04-模块手册/内置浏览器.md` §四第 25 条。
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

# 每个新文档都执行一次：地址、标题、新窗口、加载完成四件事全从页面里报回来。
#
# 标题与新窗口原本走 WebView2 的 COM 事件（webview_events.py 直接摸虚表），
# 现在换掉的原因见 `browser_tabs.USE_COM_EVENTS` 的说明——那条路会把进程崩掉。
#
# 四个注意：① 脚本可能比 `bind` 的注入更早执行，所以首次发送要延后一次；
# ② 单页应用要额外盯 pushState/replaceState，否则地址栏停在首页；
# ③ **只在主 frame 报**——这段脚本每个 frame 都会跑一次，广告 iframe 自报地址会把
#    地址栏与标签标题改写成广告域名（连收藏星都会认错页）；
# ④ 值没变就不发：桥上每过一次都是 JS→Python 的一次切换，轮询必须廉价。
REPORT_JS = """
(function(){
  if (window.top !== window.self) return;      // 子 frame 一律闭嘴
  if (window.__gardenReport) return;
  window.__gardenReport = 1;
  var call = function(name, arg) {
    try { if (window[name]) { window[name](arg); return true; } } catch (e) {}
    return false;
  };
  var sendUrl = function(){
    var u = location.href;
    if (u === window.__gUrl) return;
    window.__gUrl = u;
    call('reportUrl', u);
  };
  var sendTitle = function(){
    var t = document.title || '';
    if (!t || t === window.__gTitle) return;
    window.__gTitle = t;
    call('reportTitle', t);
  };
  ['load','popstate','hashchange'].forEach(function(k){ addEventListener(k, sendUrl); });
  // 文档解析完就报（DOMContentLoaded）：宿主凭这条把新标签掀起来。别等 load——那要
  // 等图片 / 广告全下完，慢站能让加载页多顶好几秒；也别拿 reportUrl 顶替——文档刚建、
  // 页面还是空的，掀开就是一块底色。加载期间加载页顶前面（browser_loading.py）。
  //
  // 两条自保都为了同一件事：这条消息可能比 `reportLoaded` 这座桥先到，静默丢掉
  // （2026-12-13 B 站：标题一直在报、这条没回来）。① 发不出去就隔一会儿再试几次；
  // ② 有些页面 DOMContentLoaded 压根不派发（注入了扩展的页面 readyState 停在
  // interactive），那就自己盯 readyState，解析完就报。宿主 3 秒那声探问仍是最后一道。
  // 首帧体检：掀开两秒半后再从页面里看一眼「到底长全了没有」。
  //
  // 2026-12-13 那两次 B 站都是 `loaded` 按时回来、加载页正常收掉，可页面只剩服务端
  // 直出的骨架——顶栏（JS 渲染的）没了、推荐流只有第一批、文档高度等于视口、滚不动。
  // 光看加载链看不见这种「报了就绪但没水合」，得让页面把体量和资源情况报回来，
  // 下回再犯才有据可查。一条 JSON，宿主只记一行 INFO，不做任何动作。
  var healthDone = false;
  var scheduleHealth = function(){
    if (healthDone) return;
    healthDone = true;
    setTimeout(function(){
      try {
        var rs = performance.getEntriesByType('resource') || [], bad = 0;
        for (var i = 0; i < rs.length; i++) { if (rs[i].responseStatus >= 400) bad += 1; }
        call('reportHealth', JSON.stringify({
          w: innerWidth, h: innerHeight, dpr: devicePixelRatio,
          sh: document.documentElement.scrollHeight,
          ch: document.documentElement.clientHeight,
          rs: rs.length, bad: bad
        }));
      } catch (e) {}
    }, 2500);
  };
  var readySent = false, readyWatch = 0, readyTries = 0;
  var sendReady = function(){
    if (readySent) return;
    if (call('reportLoaded', location.href)) {
      readySent = true;
      scheduleHealth();                 // 从「掀开」那一刻起算两秒半，不是从文档创建起算
      return;
    }
    readyTries += 1;
    if (readyTries < 5) setTimeout(sendReady, 150 * readyTries);
  };
  if (document.readyState === 'loading') {
    addEventListener('DOMContentLoaded', sendReady);
    readyWatch = setInterval(function(){
      if (document.readyState === 'loading') return;
      clearInterval(readyWatch);
      sendReady();
    }, 150);
  } else sendReady();
  ['pushState','replaceState'].forEach(function(k){
    var f = history[k];
    history[k] = function(){ var r = f.apply(this, arguments); sendUrl(); return r; };
  });

  // 新窗口一律交回宿主：页面自己开窗等于把用户丢出应用（外面那个还带最大化）。
  // 报不上去（子 frame 没有桥）就放回默认行为，宁可跳外部也别「点了没反应」。
  // 协议相对地址（//host/path）必须在这里按当前页协议绝对化：B 站搜索框就是
  // window.open('//search.bilibili.com/all?keyword=…')，原样报回宿主会被当成
  // 「不是网页」丢掉，表现成搜索框按了没反应。空参数要原样退回 rawOpen——
  // new URL(undefined) 会解析成当前站点的 /undefined，凭空开出一个怪标签。
  var popup = function(url){
    if (!url) return false;
    var abs;
    try { abs = new URL(String(url), location.href).href; } catch (e) { return false; }
    return call('reportPopup', abs);
  };
  var onLink = function(e){
    if (e.button !== 0 && e.button !== 1) return;   // 右键在 Chromium 里也发 auxclick(button=2)
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!a || e.target.closest('button,input,textarea,select,label,[contenteditable],[role="button"],[role="menuitem"]')) return;
    if (a.target !== '_blank' && !(e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1)) return;
    var href = a.href || '';
    if (!/^https?:/i.test(href)) return;
    if (!popup(href)) return;
    e.preventDefault();
    e.stopPropagation();
  };
  // click 管左键（含 ctrl/shift），auxclick 管中键——中键在 Chromium 里不发 click。
  ['click','auxclick'].forEach(function(k){ document.addEventListener(k, onLink, true); });
  var rawOpen = window.open;
  window.open = function(url){
    if (!popup(url)) return rawOpen.apply(window, arguments);
    return null;
  };

  // 应用级快捷键（如 Ctrl+Tab 切顶部标签）绑在应用页的 window 上；焦点一旦落进
  // 网页这块 WebView2，键盘事件只到网页，应用页收不到。这里把组合键旁听一份、
  // 交给宿主转回应用页统一分派，焦点在网页时也能切标签。
  // 只上报带修饰键或 F1–F12 的组合：打字不产生桥流量；不 preventDefault / 不
  // stopPropagation，网页自己的快捷键照常工作。组合串口径与 keys-map.js 的
  // fromEvent 一致（修饰键顺序 Ctrl/Alt/Shift、单字符大写、Esc/方向键别名），
  // 但这里刻意不判断「命中哪个 action」——改键配置只在应用页一份，网页零配置。
  var ALIAS = {escape:'Esc', esc:'Esc', arrowleft:'←', arrowright:'→',
               arrowup:'↑', arrowdown:'↓', ' ':'Space', space:'Space'};
  var combo = function(e){
    if (e.metaKey) return '';          // Windows 上 metaKey = Win 键，系统键不旁听
    var key = e.key;
    if (!key || key === 'Control' || key === 'Alt' || key === 'Shift' || key === 'Meta') return '';
    var low = key.toLowerCase();
    var name = ALIAS[low] || (key.length === 1 ? key.toUpperCase() : key);
    var parts = [];
    if (e.ctrlKey || e.metaKey) parts.push('Ctrl');
    if (e.altKey) parts.push('Alt');
    if (e.shiftKey) parts.push('Shift');
    parts.push(name);
    return parts.join('+');
  };
  // 系统保留组合：不旁听、不转发。Alt+Tab 是最坏的一类——一半被 Windows 吃掉，
  // 漏进来的 Tab 会被浏览器当成焦点切换；转发到应用页又变成一次标签切换。
  // 长按的重复键也只算一次，别让宿主队列里堆出一串转发。
  var RESERVED = {'Alt+Tab':1,'Alt+Shift+Tab':1,'Shift+Tab':1,'Alt+F4':1,
                  'Alt+Space':1,'Alt+Esc':1,'Ctrl+Alt+Tab':1,
                  'Ctrl+Esc':1,'Ctrl+Shift+Esc':1};
  document.addEventListener('keydown', function(e){
    if (e.repeat) return;
    var text = combo(e);
    if (!text) return;
    if (RESERVED[text]) {
      if (e.altKey && e.key === 'Tab') e.preventDefault();   // 别让漏网的 Alt+Tab 挪焦点
      return;
    }
    if (!/^(Ctrl|Alt|Shift)\+/.test(text) && !/^F\d{1,2}$/.test(text)) return;
    call('reportKey', text);
  }, true);

  setTimeout(function(){ sendUrl(); sendTitle(); }, 0);
  setTimeout(function(){ sendUrl(); sendTitle(); }, 220);
  setInterval(sendUrl, 1500);
  setInterval(sendTitle, 700);
})();
"""


# 系统保留组合：注入脚本已经不再上报，这里再拦一道——旧页面（升级前注入的
# 文档）或别处误调 forward_key 时也不会把它们送进应用页。与 keys-map.js 的
# RESERVED 同一份口径；改一处必须改两处，测试会对着两份集合比对。
RESERVED_COMBOS = frozenset({
    "Alt+Tab", "Alt+Shift+Tab", "Shift+Tab", "Alt+F4",
    "Alt+Space", "Alt+Esc", "Ctrl+Alt+Tab",
    "Ctrl+Esc", "Ctrl+Shift+Esc",
})


def forward_action(app_web, api: str, text) -> None:
    """网页浮层（收藏夹 / 星标 / 历史）的动作 → 应用页 `Garden.<api>.onHostAction`。

    宿主只当 JSON 传声筒；应用页没起来时静默丢弃，坏 JSON 只记日志。
    """
    payload = str(text or "")
    try:
        data = json.loads(payload) if payload else {}
    except ValueError:
        logger.warning("浮层动作不是 JSON：%r", payload[:120])
        return
    if not isinstance(data, dict) or app_web is None:
        return
    app_web.eval("window.Garden && window.Garden.%s"
                 " && window.Garden.%s.onHostAction(%s);"
                 % (api, api, json.dumps(json.dumps(data, ensure_ascii=False))))


def forward_key(app_web, combo, hub=None) -> None:
    """网页旁听到的组合键 → 应用页分派。应用页没起来时静默丢弃。

    优先走 ws `host:key` 推送：`eval` 是同步 COM，应用页正在开图 / 重排时会
    把 Tk 主线程一起卡住（2026-12-11 的 AppHang 就是这条链）。连接池没连上
    才退回 eval——丢一次切标签好过卡死整个窗口。
    """
    text = str(combo or "").strip()
    if not text or text in RESERVED_COMBOS:
        return
    if hub is not None and hub.peers:
        try:
            hub.broadcast("host:key", {"combo": text})
            return
        except Exception:                              # noqa: BLE001 - 推送失败退回 eval
            logger.debug("按键推送失败，回退 eval", exc_info=True)
    if app_web is None:
        return
    app_web.eval("window.Garden && window.Garden.appkeys"
                 f" && window.Garden.appkeys.onHostKey({json.dumps(text)});")
