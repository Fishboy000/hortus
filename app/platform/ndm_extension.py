"""把 Edge 里的 NeatDownloadManager 扩展接进内置浏览器。

WebView2 的扩展能力必须在建环境时打开，而 `tkwebview` 不暴露 environment options；
可用的旁路是 Chromium 启动参数 `--load-extension`（由
`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` 传给 loader），实测有效。

NDM 扩展直接加载会静默失败：它初始化时用了 WebView2 缺少的 `chrome.*`。
这里在启动时把它复制到 `data/extensions/ndm_extension`，给 `bg.js` 前缀一层
兼容垫片，再带参数加载。被垫掉的能力是空实现——右键菜单与下载接管不会生效，
媒体/附件气泡仍由扩展自己完成。

找不到 Edge 里的扩展（未安装 / 目录权限不足）时静默跳过，内置浏览器保留自己的
原生下载能力，不提供 NDM 气泡。
"""
from __future__ import annotations

import base64
import json
import logging
import os
import shutil
from pathlib import Path

from app.config import CONFIG

logger = logging.getLogger(__name__)

ENV_KEY = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
MARKER = "/*garden-shim*/"
SKIN_MARKER = "/*garden-skin*/"
GUARD_MARKER = "/*garden-appguard*/"
RUNTIME_MARKER = "/*garden-runtime-gate*/"
SKIN_REVISION = "+g8"          # 运行时开关补丁变了就重新复制扩展

_SHIM = """
(function(){try{
  function noop(){}
  function ensure(name,obj){ if(!chrome[name]){ try{ chrome[name]=obj; }catch(e){} } }
  ensure('contextMenus',{removeAll:noop,create:noop,onClicked:{addListener:noop}});
  ensure('action',{onClicked:{addListener:noop},setBadgeText:noop,
                   setBadgeBackgroundColor:noop,setTitle:noop});
  ensure('downloads',{onCreated:{addListener:noop},cancel:noop,erase:noop});
  ensure('tabs',{query:function(q,cb){cb&&cb([]);},remove:noop});
  ensure('cookies',{getAll:function(o,cb){cb&&cb([]);}});
  ensure('storage',{local:{get:function(k,cb){cb&&cb({});},set:function(o,cb){cb&&cb();}}});
  ensure('webNavigation',{onHistoryStateUpdated:{addListener:noop}});
}catch(e){}})();
"""

_BG_GATE_PATCHES = [
    ("W.I=async function(a){",
     "W.gardenOn=function(a){var b=a&&this.g[[a.tabId,a.frameId]]||"
     "a&&this.g[[a.tabId,0]];return!!(b&&b.gardenEnabled)};"
     "W.gardenAnyOn=function(){for(var k in this.g){var b=this.g[k];"
     "if(b&&b.ja&&b.gardenEnabled)return!0}return!1};"
     "W.I=async function(a){"),
    ("W.I=async function(a){if(this.D){",
     "W.I=async function(a){if(!this.gardenOn(a)){if(this.i===a)this.i=null;return}"
     "if(this.D){"),
    ("W.Y=function(a){", "W.Y=function(a){if(!this.gardenAnyOn())return;"),
    ("W.Z=function(a){var b=this.g[[a.tabId,a.frameId]];b&&b[\"2\"]!=a.url&&",
     "W.Z=function(a){var b=this.g[[a.tabId,a.frameId]];"
     "if(!b||!b.gardenEnabled)return;b[\"2\"]!=a.url&&"),
    ("W.X=function(a,b){var c=R(a.linkUrl);",
     "W.X=function(a,b){if(!this.gardenAnyOn())return;var c=R(a.linkUrl);"),
    ("c=new U,c[\"2\"]=a.linkUrl||a.srcUrl,c.pageUrl=a.pageUrl",
     "c=new U,c.tabId=b&&b.id,c.frameId=a.frameId||0,"
     "c[\"2\"]=a.linkUrl||a.srcUrl,c.pageUrl=a.pageUrl||b&&b.url"),
    ("W.A=function(a){var b=this.g[[a.tabId,a.frameId]];",
     "W.A=function(a){if(!this.gardenOn(a))return;var b=this.g[[a.tabId,a.frameId]];"),
    ("W.V=function(a){if(!(\"video/webm\"",
     "W.V=function(a){if(!this.gardenOn(a))return;if(!(\"video/webm\""),
    ("var A=M(new U,{2:b[\"2\"],1:b[\"1\"],",
     "var A=M(new U,{tabId:b.tabId,frameId:b.frameId,2:b[\"2\"],1:b[\"1\"],"),
    ("this.G.send(b)", "this.gardenOn(a)&&this.G.send(b)"),
    ("a.ja=0==c;", "a.ja=0==c;a.gardenEnabled=!1;"),
    ("W.ba=function(a,b){switch(b[0]){",
     "W.ba=function(a,b){switch(b[0]){case 250:if(0===a.frameId){"
     "a.gardenEnabled=!!b[1];if(!a.gardenEnabled){this.j={};this.i=null}"
     "a.postMessage([3,a.id]);a.postMessage([13,this.F])}break;"),
    ("case 6:c=b[1];a=(a=a.tabId)&&this.g[[a,0]];var e=new U;",
     "case 6:if(!this.gardenOn(a))break;c=b[1];"
     "a=(a=a.tabId)&&this.g[[a,0]];var e=new U;"
     "e.tabId=a&&a.tabId;e.frameId=a&&a.frameId;"),
    ("b[\"2\"]=a.url;this.I(b)",
     "b[\"2\"]=a.url;b.tabId=a.tabId;b.frameId=a.frameId;this.I(b)"),
    ("W.U=function(a){if(!(0>a.tabId||0>a.frameId))",
     "W.U=function(a){if(!this.gardenOn(a))return;if(!(0>a.tabId||0>a.frameId))"),
    ("W.T=function(a){if(!(0>a.tabId||0>a.frameId))",
     "W.T=function(a){if(!this.gardenOn(a))return;if(!(0>a.tabId||0>a.frameId))"),
    ("W.W=function(a){var b,c=a.requestId,d=this;",
     "W.W=function(a){if(!this.gardenOn(a))return;var b,c=a.requestId,d=this;"),
    ("delete this.H[a.id]};W.ma=",
     "delete this.H[a.id];if(!this.gardenAnyOn()){this.j={};this.i=null}};W.ma="),
]

_state: dict = {"done": False, "path": None}


def _edge_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "User Data"


def _version_key(version: str) -> tuple:
    out = []
    for part in str(version).split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def find_extension(edge_root: Path | None = None) -> Path | None:
    """在 Edge 各 Profile 里找 NDM 扩展目录，取版本最新的一个。"""
    root = edge_root or _edge_root()
    if not root.exists():
        return None
    best: tuple | None = None
    found: Path | None = None
    for manifest in root.glob("*/Extensions/*/*/manifest.json"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        name = str(data.get("name") or "").lower()
        if "neatdownloadmanager" not in name:
            continue
        key = (_version_key(str(data.get("version") or "")), manifest.stat().st_mtime)
        if best is None or key > best:
            best = key
            found = manifest.parent
    return found


def patch_background(bg_text: str) -> str:
    """加兼容垫片与运行时闸门；重复执行不叠加。"""
    out = bg_text
    if MARKER not in out:
        out = _SHIM + MARKER + "\ntry{\n" + out + "\n}catch(e){}\n"
    if RUNTIME_MARKER not in out:
        for old, new in _BG_GATE_PATCHES:
            out = out.replace(old, new)
        out = RUNTIME_MARKER + "\n" + out
    return out


# 气泡的样式全写死在 ct.js 里；这里把色值/字体/尺寸换成主题变量，
# 让扩展从生成 DOM 的那一刻就是玻璃质感，而不是先画原版再改写。
_CT_PATCHES = [
    ("h.src=k;h.onclick=",
     'h.src=k;h.style.cssText="width:14px;height:14px;object-fit:contain;'
     'opacity:.75;filter:var(--gdl-icon-filter,none)";h.onclick='),
    ("f.src=w;f.onclick=",
     'f.src=w;f.style.cssText="width:12px;height:12px;object-fit:contain;'
     'opacity:.6;filter:var(--gdl-icon-filter,none);cursor:pointer";'
     'f.onmouseover=function(){f.style.opacity="1"};'
     'f.onmouseout=function(){f.style.opacity=".6"};f.onclick='),
    ('this.style.background="white";this.style.color="red"',
     'this.style.background="var(--gdl-hover,rgba(255,255,255,.08))";'
     'this.style.color="var(--gdl-text,#e6e6e3)"'),
    ('this.style.background="#c9dff2";this.style.color="black"',
     'this.style.background="transparent";'
     'this.style.color="var(--gdl-text,#e6e6e3)"'),
    ('this.style.color="red"', 'this.style.color="var(--gdl-accent,#8f83f8)"'),
    ('this.style.color="black"', 'this.style.color="var(--gdl-text,#e6e6e3)"'),
    # 外层容器 neatDiv：整块玻璃面板
    ('background:#c9dff2 !important;line-height:100% !important;",this.h.id="neatDiv"',
     'background:var(--gdl-panel,rgba(30,33,41,.72)) !important;'
     'border:1px solid var(--gdl-line,rgba(255,255,255,.14));'
     'border-radius:12px;overflow:hidden;'
     'backdrop-filter:blur(16px) saturate(150%);'
     'box-shadow:0 8px 28px rgba(0,0,0,.35);'
     'line-height:1.5 !important;",this.h.id="neatDiv"'),
    ("background:#c9dff2 !important", "background:transparent !important"),
    ("color:black !important", "color:var(--gdl-text,#e6e6e3) !important"),
    ('a.style.paddingLeft="0px"', 'a.style.paddingLeft="10px"'),
    ("border:dotted 1px black", "border:0"),
    ("border:solid 1px black",
     "border:1px solid var(--gdl-line,rgba(255,255,255,.14));"
     "border-radius:8px;overflow:hidden"),
    ("font-family:tahoma !important",
     "font-family:var(--gdl-font,system-ui,sans-serif) !important"),
    ("font-size:7pt !important", "font-size:12px !important"),
    ("height:19px !important", "height:auto !important"),
    ("line-height:100% !important", "line-height:1.5 !important"),
    ("padding:0px;padding-left:5px", "padding:6px 10px"),
]

_CT_RUNTIME = r"""/*garden-runtime-gate*/
function __gardenNdmOn(){return!!document.documentElement&&document.documentElement.getAttribute('data-garden-ndm')==='1'}
(function(){
  var connect=chrome.runtime.connect;
  chrome.runtime.connect=function(){
    var port=connect.apply(chrome.runtime,arguments),post=port.postMessage;
    var sync=function(){try{post.call(port,[250,__gardenNdmOn()?1:0])}catch(e){}};
    port.postMessage=function(msg){
      if(msg&&msg[0]===250)return post.call(port,msg);
      if(!__gardenNdmOn())return;
      return post.call(port,msg);
    };
    document.addEventListener('garden-ndm-change',sync);
    sync();
    return port;
  };
})();
"""

_CT_GATE_PATCHES = [
    ("O.B=function(a,b,c,f){", "O.B=function(a,b,c,f){if(!__gardenNdmOn())return;"),
    ("O.oa=function(a){", "O.oa=function(a){if(!__gardenNdmOn())return;"),
    ("O.da=function(a){", "O.da=function(a){if(!__gardenNdmOn())return;"),
    ("O.pa=function(a){", "O.pa=function(a){if(!__gardenNdmOn())return;"),
    ("O.aa=function(a){", "O.aa=function(a){if(!__gardenNdmOn())return;"),
]

# 应用页（笔记编辑器）和浏览器标签共用同一个 WebView2 环境，扩展的内容脚本会被
# 一并注入进去，附件气泡于是跑到笔记编辑页上。内容脚本没有顶层 return，这里把
# 整段包进一个分支：只有本机应用壳（`/` 或 `/index.html`）跳过，其余页面照旧。
_GUARD_HEAD = (
    "/*garden-appguard*/if((function(){var h=location.hostname;"
    "return(h===\"127.0.0.1\"||h===\"localhost\")&&"
    "(location.pathname===\"/\"||/\\/index\\.html$/.test(location.pathname));"
    "})()){}else{\n"
)
_GUARD_TAIL = "\n}\n"


def patch_content(text: str) -> str:
    """给内容脚本换皮、加运行时闸门并挡掉应用页；重复执行不叠加。"""
    out = text
    if SKIN_MARKER not in out:
        for old, new in _CT_PATCHES:
            out = out.replace(old, new)
        out = SKIN_MARKER + "\n" + out
    if RUNTIME_MARKER not in out:
        for old, new in _CT_GATE_PATCHES:
            out = out.replace(old, new)
        if _GUARD_HEAD in out:
            out = out.replace(_GUARD_HEAD, _GUARD_HEAD + _CT_RUNTIME, 1)
        else:
            out = _CT_RUNTIME + out
    if GUARD_MARKER not in out:
        out = _GUARD_HEAD + out + _GUARD_TAIL
    return out


def _validate_background(text: str) -> None:
    if not all(token in text for token in (
            "W.gardenOn=function", "W.gardenAnyOn=function", "case 250")):
        raise ValueError("NDM 背景脚本结构已变化，运行时闸门未命中")


def prepare(source: Path, dest: Path) -> Path:
    """复制扩展并打补丁。版本没变时复用上次的副本。"""
    try:
        version = str(json.loads((source / "manifest.json").read_text(encoding="utf-8"))
                      .get("version") or "")
    except (OSError, ValueError):
        version = ""
    stamp = dest / ".garden_version"
    signature = version + SKIN_REVISION
    if stamp.exists() and stamp.read_text(encoding="utf-8").strip() == signature:
        bg = dest / "bg.js"
        if bg.exists():
            _validate_background(bg.read_text(encoding="utf-8"))
            return dest

    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(source, dest)
    bg = dest / "bg.js"
    if not bg.exists():
        raise ValueError("NDM 扩展缺少 bg.js")
    patched = patch_background(bg.read_text(encoding="utf-8"))
    _validate_background(patched)
    bg.write_text(patched, encoding="utf-8")
    ct = dest / "ct.js"
    if ct.exists():
        ct.write_text(patch_content(ct.read_text(encoding="utf-8")), encoding="utf-8")
    stamp.write_text(signature, encoding="utf-8")
    return dest


def status() -> dict:
    """插件管理面板用：是否找到扩展、版本、实际加载路径。"""
    source = find_extension()
    if source is None:
        return {"found": False, "version": "", "path": ""}
    try:
        version = str(json.loads((source / "manifest.json").read_text(encoding="utf-8"))
                      .get("version") or "")
    except (OSError, ValueError):
        version = ""
    return {"found": True, "version": version,
            "path": str(_state.get("path") or source)}


def icon_data_url() -> str:
    """NDM 扩展图标的 data URL：给网页里的插件面板用（它跑在真实网页 origin 下，
    访问不到应用壳的静态资源目录）。找不到图标返回空串，前端有文字兜底。"""
    for path in (_state.get("path"), Path(CONFIG["data_dir"]) / "extensions" / "ndm_extension"):
        if not path:
            continue
        png = Path(path) / "img" / "icon48.png"
        if png.exists():
            try:
                data = base64.b64encode(png.read_bytes()).decode("ascii")
                return f"data:image/png;base64,{data}"
            except OSError:
                continue
    return ""


def _set_env(dest: Path) -> bool:
    current = os.environ.get(ENV_KEY, "")
    if "--load-extension" in current:
        return True                 # 用户自己指定过，别覆盖
    arg = f'--load-extension="{dest}" --disable-extensions-except="{dest}"'
    os.environ[ENV_KEY] = (current + " " + arg).strip()
    return True


def install(project_root: Path | None = None, edge_root: Path | None = None) -> Path | None:
    """启动时调用一次：找扩展 → 复制打补丁 → 设环境变量。失败只记日志。"""
    if _state["done"]:
        return _state["path"]
    _state["done"] = True
    source = find_extension(edge_root)
    if source is None:
        logger.info("未找到 Edge 里的 NeatDownloadManager 扩展，保留原生下载")
        return None
    base = Path(project_root) / "data" if project_root else Path(CONFIG["data_dir"])
    dest = base / "extensions" / "ndm_extension"
    try:
        prepare(source, dest)
        _set_env(dest)
        _state["path"] = dest
        logger.info("已接入 NDM 扩展：%s", dest)
        return dest
    except Exception as exc:                       # noqa: BLE001 - 扩展不可用不影响浏览
        logger.warning("接入 NDM 扩展失败：%s", exc)
        return None
