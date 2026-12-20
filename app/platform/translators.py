"""内置浏览器翻译功能（A 方案：xnx3/translate）。

职责：
- 维护本地 translate.js（优先用 web/assets/translator.js，缺失时从 npm 镜像拉取）
- 生成注入脚本：translate.js 本体 + 页面侧控制器（首帧持久注入）
- 注册状态回传桥（页面 -> Python），以及供宿主调用的单标签页翻译入口

注意：应用页（web/index.html）与标签页是两块独立的 WebView2。页面侧控制器只存在于
标签页里，工具栏按钮必须先经 native_host 的桥回到主线程，再 eval 到当前标签页。
"""
from __future__ import annotations

import io
import json
import logging
import ssl
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

from app.platform.translator_boot import make_inject_script

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = PROJECT_ROOT / "web"
# 第三方产物放 vendor：不参与前端体量检查（map_check 的扫描范围排除 vendor）
VENDOR_DIR = WEB_DIR / "vendor"
TRANSLATE_JS_FILE = VENDOR_DIR / "translator.js"

# 分发源：GitHub releases 直连在当前环境不通（DNS/TLS 均失败），改用 npmmirror
# 上的 i18n-jsautotranslate@4.0.0 tarball（与 xnx3/translate 官方发布物同源）。
_NPM_TARBALL_URL = (
    "https://registry.npmmirror.com/"
    "i18n-jsautotranslate/-/i18n-jsautotranslate-4.0.0.tgz"
)
_NPM_MEMBER = "package/index.js"

# 网络侧收敛：单次 12s 超时碰上 WSA 10060（TCP 重传）会把页面卡十几秒。
# 失败按**轮**处理：连续 3 次连不上算一轮，一轮比一轮等得久；轮数用完就本次会话停用，
# 不再按固定 90 秒无限空转（实测断网环境下它每分钟都白试一次，日志一年能刷满）。
# HTTPError（服务端有响应）不算网络失败，不参与计数。
FETCH_TIMEOUT = 12
FAIL_THRESHOLD = 3
_COOLDOWN_STEPS = (90, 600, 3600)   # 第 1/2/3 轮冷却秒数；再失败就停用到进程重启
_FAILS = 0
_COOLDOWN_UNTIL = 0.0
_COOLDOWN_ROUND = 0
_DISABLED = False
_FAIL_LOCK = threading.Lock()
# 网络抖动时同一句失败能连续刷几十行，日志里全是它，真正要看的东西被埋掉。
# 只做减法：30 秒内第二次起降到 debug，不影响冷却与恢复的判定。
FAIL_LOG_GAP = 30.0
_LAST_FAIL_LOG = 0.0

def ensure_translate_js() -> Path:
    """保证本地 translate.js 存在；缺失则从 npm 镜像拉取并解出入口文件。"""
    if TRANSLATE_JS_FILE.exists():
        return TRANSLATE_JS_FILE

    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    # 校验证书链：这段代码下下来的文件会被注入到每一个标签页里执行，
    # 不校验等于把中间人投毒的口子开着。npmmirror 的证书是正规的。
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(_NPM_TARBALL_URL, timeout=60, context=ctx) as resp:
        data = resp.read()

    # 只取入口文件，不做 extractall：tarball 里还有 vue/arco/naiveUI 等演示文件
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        member = next((m for m in tf.getmembers() if m.name.endswith(_NPM_MEMBER)), None)
        if member is None:
            raise FileNotFoundError(f"tarball 中未找到 {_NPM_MEMBER}：{_NPM_TARBALL_URL}")
        src = tf.extractfile(member)
        if src is None:
            raise FileNotFoundError(f"无法读取 {_NPM_MEMBER}：{_NPM_TARBALL_URL}")
        with tempfile.NamedTemporaryFile(delete=False, dir=str(VENDOR_DIR),
                                         suffix=".js") as tmp:
            tmp.write(src.read())
            tmp_path = Path(tmp.name)
    tmp_path.replace(TRANSLATE_JS_FILE)
    return TRANSLATE_JS_FILE


def get_translator_js_content() -> str:
    """返回 translate.js 源码字符串（UTF-8）。"""
    return ensure_translate_js().read_text(encoding="utf-8")


def _build_inject(local_lang: str | None = None) -> str:
    """translate.js 本体 + 控制器，供 tab.web.init() 使用。"""
    return get_translator_js_content() + "\n" + make_inject_script(local_lang)


def install_on_tab(tab, on_status=None, on_request=None,
                   local_lang: str | None = None) -> None:
    """在单个标签页 WebView2 上安装翻译能力。

    Args:
        tab: Tab 实例（含 .web）。
        on_status: 状态回传回调，收到页面侧 report() 的 JSON 字符串。
        on_request: 翻译请求回调，参数 (请求 id, 请求 JSON)；宿主代发网络请求。
        local_lang: 页面源语种，None 交给自动识别。
    """
    web = tab.web
    web.init(_build_inject(local_lang))

    if on_status is not None:
        def _report(payload):
            on_status(str(payload or ""))

        web.bindjs("reportTranslatorStatus", _report)

    if on_request is not None:
        def _request(req_id, payload):
            on_request(str(req_id or ""), str(payload or ""))

        web.bindjs("hostTranslateRequest", _request)


# 只代发翻译服务自己的地址：页面传什么就请求什么是很危险的入口
_ALLOWED_HOSTS = (
    "edge.microsoft.com",
    "api-edge.cognitive.microsofttranslator.com",
    "translate.zvo.cn",
    "api.translate.zvo.cn",
)


def _result(status: int, text: str) -> str:
    return json.dumps({"status": status, "text": text})


def _is_allowed(url: str) -> bool:
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https"):
        return False
    host = (parts.hostname or "").lower()
    return any(host == allowed or host.endswith("." + allowed)
               for allowed in _ALLOWED_HOSTS)


def _warming_down() -> float:
    """冷却剩余秒数；0 表示可用，`inf` 表示本次会话已停用。"""
    with _FAIL_LOCK:
        if _DISABLED:
            return float("inf")
        return max(0.0, _COOLDOWN_UNTIL - time.monotonic())


def _log_failure(exc: object) -> None:
    """失败日志按 30 秒一档收口：同一段时间内的重复失败降级到 debug。"""
    global _LAST_FAIL_LOG
    now = time.monotonic()
    if now - _LAST_FAIL_LOG < FAIL_LOG_GAP:
        logger.debug("翻译请求失败（紧随上一条）：%s", exc)
        return
    _LAST_FAIL_LOG = now
    logger.info("翻译请求失败：%s", exc)


def _note_failure() -> None:
    global _FAILS, _COOLDOWN_UNTIL, _COOLDOWN_ROUND, _DISABLED
    with _FAIL_LOCK:
        _FAILS += 1
        if _FAILS < FAIL_THRESHOLD:
            return
        _FAILS = 0
        now = time.monotonic()
        if _COOLDOWN_ROUND >= len(_COOLDOWN_STEPS):
            _DISABLED = True
            logger.warning("翻译接口多轮不可用，本次会话停用；重启软件后才会再试")
            return
        wait = _COOLDOWN_STEPS[_COOLDOWN_ROUND]
        _COOLDOWN_ROUND += 1
        _COOLDOWN_UNTIL = now + wait
        logger.warning("翻译接口连续 %d 次连不上，第 %d 轮冷却 %d 秒",
                       FAIL_THRESHOLD, _COOLDOWN_ROUND, wait)


def _note_ok() -> None:
    global _FAILS, _COOLDOWN_UNTIL, _COOLDOWN_ROUND, _DISABLED
    with _FAIL_LOCK:
        if _FAILS or _COOLDOWN_UNTIL or _DISABLED:
            logger.info("翻译接口恢复，失败计数与冷却清零")
        _FAILS, _COOLDOWN_UNTIL, _COOLDOWN_ROUND, _DISABLED = 0, 0.0, 0, False


def _fetch(url: str, method: str, body: str, headers: dict) -> tuple[int, str]:
    left = _warming_down()
    if left > 0:
        reason = "translator disabled" if left == float("inf") else "translator cooling down"
        logger.debug("翻译接口不可用（%s），本次不发起请求", reason)
        return 0, reason
    data = body.encode("utf-8") if (method != "GET" and body) else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    # 校验证书：代发的是页面里的翻译请求，结果会回灌进网页 DOM。
    # 目标域名在白名单里已经收死，这里再堵住「中间人替换译文」这条。
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT, context=ctx) as resp:
            _note_ok()
            return resp.status, resp.read(2_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        _note_ok()                                       # 服务端有响应，网络是通的
        text = exc.read(20000).decode("utf-8", "replace") if exc.fp else ""
        return exc.code, text
    except Exception as exc:                              # noqa: BLE001 - 网络失败交给页面兜底
        _note_failure()
        _log_failure(exc)
        return 0, str(exc)


def perform_request(payload: str) -> str:
    """代页面发一次翻译请求，返回 {"status": int, "text": str} 的 JSON。

    在后台线程调用（不能占主线程），结果回给页面由 translate.js 解析。
    """
    try:
        req = json.loads(payload or "{}")
    except (TypeError, ValueError):
        return _result(0, "bad payload")

    url = str(req.get("url") or "")
    if not _is_allowed(url):
        logger.warning("翻译请求目标不在白名单：%r", url)
        return _result(0, "host not allowed")

    headers = {str(k): str(v) for k, v in (req.get("headers") or {}).items()}
    headers.setdefault("Content-Type", "application/json")
    status, text = _fetch(url, str(req.get("method") or "GET").upper(),
                          str(req.get("body") or ""), headers)
    return _result(status, text)


def translate_tab(tab, lang: str = "") -> bool:
    """把目标语种下发到指定标签页（主线程调用）。"""
    web = getattr(tab, "web", None) if tab is not None else None
    if web is None:
        return False
    js = ("window.__gardenTranslate && window.__gardenTranslate(%s);"
          % json.dumps(str(lang or "")))
    try:
        web.eval(js)
        return True
    except Exception as exc:                           # noqa: BLE001 - 页面已关就静默
        logger.warning("翻译指令下发失败：%s", exc)
        return False
