"""给 NDM 气泡提供主题变量与运行时闸门。

气泡的玻璃样式在复制扩展时已经写进 `ct.js`（见 `ndm_extension.patch_content`），
这里只在页面根节点上维护 `--gdl-*` 变量并发布开关状态。扩展启动参数加载后不能
运行时卸载，因此补丁过的内容脚本与后台都监听这里的通知：关闭时停止嗅探和发送，
普通下载交回 WebView2 原生处理；重新开启无需重建标签页。
"""
from __future__ import annotations

_JS = r"""
(function () {
  if (window.__gardenSkin) { return; }

  var DEFAULTS = {
    '--gdl-panel': 'rgba(30,33,41,.72)',
    '--gdl-line': 'rgba(255,255,255,.14)',
    '--gdl-text': '#e6e6e3',
    '--gdl-hover': 'rgba(255,255,255,.08)',
    '--gdl-accent': '#8f83f8',
    '--gdl-icon-filter': 'invert(1) brightness(1.4)',
    '--gdl-font': 'system-ui, sans-serif'
  };

  function apply(colors) {
    var root = document.documentElement;
    var data = colors || {};
    var map = {
      '--gdl-panel': data.panel,
      '--gdl-line': data.line,
      '--gdl-text': data.text,
      '--gdl-hover': data.hover,
      '--gdl-accent': data.accent,
      '--gdl-icon-filter': data.theme === 'light' ? 'none' : DEFAULTS['--gdl-icon-filter']
    };
    for (var key in DEFAULTS) {
      var value = map[key] || DEFAULTS[key];
      try { root.style.setProperty(key, value); } catch (e) {}
    }
  }

  window.__gardenSetTheme = function (colors) {
    try {
      apply(typeof colors === 'string' ? JSON.parse(colors) : colors);
    } catch (e) {
      apply(null);
    }
  };

  // CSS 只负责藏气泡；真正的停用由补丁后的内容脚本与后台接收下面的事件。
  var enabled = false, gate = null, pending = false, initialized = false;
  function applyGate() {
    var root = document.documentElement;
    if (!root) { return; }
    root.setAttribute('data-garden-ndm', enabled ? '1' : '0');
    if (!initialized) {
      apply(null);
      gate = document.createElement('style');
      gate.textContent = 'html[data-garden-ndm="0"] [id^="neatDiv"]{display:none!important}';
      (document.head || root).appendChild(gate);
      initialized = true;
    }
    document.dispatchEvent(new Event('garden-ndm-change'));
  }
  window.__gardenSetPlugin = function (on) {
    enabled = !!on;
    if (document.documentElement) { applyGate(); return; }
    if (!pending) {
      pending = true;
      document.addEventListener('DOMContentLoaded', function () {
        pending = false;
        applyGate();
      }, { once: true });
    }
  };

  apply(null);          // 先给一套深色玻璃兜底，主题随后覆盖
  window.__gardenSetPlugin(false);
  window.__gardenSkin = 1;
})();
"""


def install(tab) -> None:
    """注入主题变量脚本（常驻，页面每次加载都可用）。"""
    tab.web.init(_JS)


def apply(tab, colors_json: str) -> bool:
    """把应用主题色写进页面变量；颜色变化时重复调用即可。"""
    try:
        tab.web.eval("window.__gardenSetTheme && window.__gardenSetTheme(%s);"
                     % (colors_json or "{}"))
        return True
    except Exception:                       # noqa: BLE001 - 页面刚关就静默
        return False


def apply_plugin(tab, enabled: bool) -> bool:
    """NDM 运行时闸门：同时停发内容脚本任务与后台嗅探。"""
    try:
        tab.web.eval("window.__gardenSetPlugin && window.__gardenSetPlugin(%s);"
                     % ("true" if enabled else "false"))
        return True
    except Exception:                       # noqa: BLE001 - 页面刚关就静默
        return False
