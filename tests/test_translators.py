"""内置浏览器翻译的注入契约（A 方案：xnx3/translate）。

这里只钉四件事，都是在 2026-11-17 的落地检查里实际踩到的：
1. 注入脚本里不能出现 `#region` 这类非 JS 注释（整段会 SyntaxError）；
2. 桥必须挂在 `tab.web` 上（`Tab` 本身没有 bindjs）；
3. 状态回传要能穿过 on_status 回调；
4. 页面控制器只经 eval 下发，不动应用页。
"""
from __future__ import annotations

import json
import unittest
from unittest import mock

from app.platform import translators


class FakeWeb:
    def __init__(self):
        self.inited = []
        self.bound = {}
        self.evaled = []

    def init(self, js):
        self.inited.append(js)

    def bindjs(self, name, fn, is_async_return=False):
        self.bound[name] = fn

    def eval(self, js):
        self.evaled.append(js)


class FakeTab:
    def __init__(self, web=None):
        self.id = 1
        self.web = web


class TestInjectScript(unittest.TestCase):
    def test_controller_is_valid_js_surface(self):
        js = translators.make_inject_script()
        self.assertNotIn("#region", js)
        self.assertNotIn("#endregion", js)
        for name in ("__gardenTranslate", "__gardenTranslateReset",
                     "__gardenSetIgnoredSelectors", "reportTranslatorStatus"):
            self.assertIn(name, js)

    def test_has_busy_state_and_dynamic_retranslate(self):
        js = translators.make_inject_script()
        self.assertIn("'translating'", js)
        self.assertIn("MutationObserver", js)
        self.assertIn("code", js)          # 默认忽略代码块
        # 失败自动重试：请求级 3 次机会 + 页面级 8 秒后再翻 + 切回前台 / 网络恢复补翻
        self.assertIn("MAX_RETRY", js)
        self.assertIn("retryOrFail", js)
        self.assertIn("scheduleRun(8000)", js)
        self.assertIn("visibilitychange", js)
        self.assertIn("addEventListener('online'", js)

    def test_local_lang_only_when_given(self):
        self.assertNotIn("setLocal", translators.make_inject_script())
        js = translators.make_inject_script("english")
        self.assertIn('translate.language.setLocal("english")', js)


class TestInstallOnTab(unittest.TestCase):
    def test_bridge_goes_on_web_and_forwards_status(self):
        web = FakeWeb()
        seen = []
        translators.install_on_tab(FakeTab(web), on_status=seen.append)

        self.assertEqual(len(web.inited), 1)
        self.assertIn("__gardenTranslate", web.inited[0])
        self.assertIn("reportTranslatorStatus", web.bound)

        payload = json.dumps({"status": "translated", "payload": "english"})
        web.bound["reportTranslatorStatus"](payload)
        self.assertEqual(seen, [payload])

    def test_request_bridge_is_optional_and_forwards(self):
        web = FakeWeb()
        seen = []
        translators.install_on_tab(FakeTab(web), on_request=lambda i, p: seen.append((i, p)))
        self.assertIn("hostTranslateRequest", web.bound)
        web.bound["hostTranslateRequest"]("g1", '{"url":"x"}')
        self.assertEqual(seen, [("g1", '{"url":"x"}')])


class TestPerformRequest(unittest.TestCase):
    """代发网络只对翻译服务白名单开口，别的地址一律回 0。"""

    def test_unknown_host_is_rejected_without_network(self):
        result = json.loads(translators.perform_request(
            json.dumps({"url": "https://evil.example.com/x", "method": "POST"})))
        self.assertEqual(result["status"], 0)
        self.assertIn("not allowed", result["text"])

    def test_bad_payload_is_rejected(self):
        result = json.loads(translators.perform_request("not json"))
        self.assertEqual(result["status"], 0)

    def test_init_json_不触网也不计熔断(self):
        """translate.js 的 init.json 版本检查跟翻译无关，不许触网、不许喂熔断器。"""
        translators._FAILS = 0
        translators._COOLDOWN_UNTIL = 0.0
        translators._COOLDOWN_ROUND = 0
        translators._DISABLED = False
        url = "https://api.translate.zvo.cn/init.json?v=4.0.0"
        with mock.patch.object(translators.urllib.request, "urlopen") as opener:
            for _ in range(translators.FAIL_THRESHOLD + 1):
                result = json.loads(translators.perform_request(
                    json.dumps({"url": url, "method": "POST", "body": "{}"})))
        opener.assert_not_called()
        self.assertEqual(result["status"], 200)
        self.assertEqual(json.loads(result["text"])["result"], 0)
        self.assertEqual(translators._FAILS, 0)
        self.assertEqual(translators._COOLDOWN_UNTIL, 0.0)
        # 熔断器没被打满：真正的翻译请求照常放行
        with mock.patch.object(translators, "_translate_via_caiyun", return_value=None):
            with mock.patch.object(translators, "_fetch", return_value=(200, "[]")) as fetch:
                ok = json.loads(translators.perform_request(json.dumps({
                    "url": "https://edge.microsoft.com/translate/translatetext"
                           "?from=en&to=zh-Hans", "method": "POST", "body": '["hi"]'})))
        fetch.assert_called_once()
        self.assertEqual(ok["status"], 200)

    def test_edge请求优先走彩云并转回原响应形状(self):
        url = ("https://edge.microsoft.com/translate/translatetext"
               "?from=en&to=zh-Hans&isEnterpriseClient=false")
        with mock.patch.object(translators, "_caiyun_chunk",
                               return_value=["你好", "世界"]) as chunk:
            with mock.patch.object(translators, "_fetch") as fetch:
                res = json.loads(translators.perform_request(json.dumps({
                    "url": url, "method": "POST", "body": '["Hello","World"]'})))
        fetch.assert_not_called()
        self.assertEqual(res["status"], 200)
        items = json.loads(res["text"])
        self.assertEqual([x["translations"][0]["text"] for x in items], ["你好", "世界"])
        chunk.assert_called_once_with(["Hello", "World"], "auto2zh")

    def test_彩云失败时回落到edge(self):
        url = ("https://edge.microsoft.com/translate/translatetext"
               "?from=en&to=de")
        with mock.patch.object(translators, "_translate_via_caiyun", return_value=None):
            with mock.patch.object(translators, "_fetch",
                                   return_value=(200, "[]")) as fetch:
                res = json.loads(translators.perform_request(json.dumps({
                    "url": url, "method": "POST", "body": '["hi"]'})))
        fetch.assert_called_once()
        self.assertEqual(res, {"status": 200, "text": "[]"})

    def test_彩云不支持的目标语种直接回落(self):
        self.assertIsNone(translators._translate_via_caiyun(
            "https://edge.microsoft.com/translate/translatetext?to=nl", '["hi"]'))

    def test_彩云按字符数与条数拆小批量(self):
        texts = ["a" * 2500, "b" * 2500, "c" * 10]
        chunks = translators._chunk_texts(texts)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0], [texts[0]])
        many = ["x"] * (translators._CAIYUN_CHUNK_ITEMS + 1)
        self.assertEqual([len(c) for c in translators._chunk_texts(many)],
                         [translators._CAIYUN_CHUNK_ITEMS, 1])


class TestAutoTranslate(unittest.TestCase):
    """按钮是开关：开启后当前页立即翻，新文档就绪（page_ready）再自动翻一次。"""

    def setUp(self):
        from app.platform.browser_tabs import BrowserTabs, Tab

        self.web = FakeWeb()

        class Host:
            start = "about:blank"

        self.tabs = BrowserTabs(Host(), factory=lambda: Tab(1, None, self.web))
        self.tab = self.tabs._spawn()

    def translate_evals(self):
        """只数「翻译注入」那几条 eval。

        page_ready 除了重落自动翻译，还会顺带落插件皮肤与主题（`_page_ready`），
        拿 `len(self.web.evaled)` 当「翻了几遍」会把那些无关注入一起数进来——
        实测 2026-11-28 全量跑就是 3 != 2 卡在这里，产品侧行为是对的。
        """
        return [e for e in self.web.evaled if "__gardenTranslate" in e]

    def test_enable_translates_now_and_after_page_ready(self):
        hub = self.tabs.translator
        hub.enable("english")
        self.assertTrue(hub.auto_translate)
        self.assertEqual(hub.auto_lang, "english")
        self.assertEqual(len(self.translate_evals()), 1)

        hub.status(self.tab.id, '{"status":"page_ready"}')
        self.assertEqual(len(self.translate_evals()), 2)
        self.assertIn('"english"', self.translate_evals()[-1])

    def test_disable_resets_and_stops_auto(self):
        hub = self.tabs.translator
        hub.enable("english")
        hub.disable()
        self.assertFalse(hub.auto_translate)
        self.assertIn("__gardenTranslateReset", self.web.evaled[-1])

        before = len(self.translate_evals())
        hub.status(self.tab.id, '{"status":"page_ready"}')
        self.assertEqual(len(self.translate_evals()), before)


class TestTranslateTab(unittest.TestCase):
    def test_dispatch_evals_target_lang(self):
        web = FakeWeb()
        self.assertTrue(translators.translate_tab(FakeTab(web), "english"))
        self.assertEqual(len(web.evaled), 1)
        self.assertIn('window.__gardenTranslate', web.evaled[0])
        self.assertIn('"english"', web.evaled[0])

    def test_missing_web_is_silent(self):
        self.assertFalse(translators.translate_tab(FakeTab(None), "english"))
        self.assertFalse(translators.translate_tab(None, "english"))


class CooldownTest(unittest.TestCase):
    """连续连不上要熔断：不能让每次翻页都白等一轮超时（线上实测 116 次失败）。"""

    def setUp(self) -> None:
        self._reset()

    def tearDown(self) -> None:
        self._reset()

    @staticmethod
    def _reset() -> None:
        translators._FAILS = 0
        translators._COOLDOWN_UNTIL = 0.0
        translators._COOLDOWN_ROUND = 0
        translators._DISABLED = False
        translators._LAST_FAIL_LOG = 0.0

    def test_失败日志三十秒内只记一条(self) -> None:
        """网络抖动时同一句失败会连刷几十行；30 秒内只留第一条，其余降 debug。"""
        with mock.patch.object(translators.time, "monotonic", return_value=1000.0):
            with self.assertLogs("app.platform.translators", level="INFO") as logs:
                translators._log_failure("boom")
                translators._log_failure("boom")
                translators._log_failure("boom")
        self.assertEqual(len(logs.records), 1)
        self.assertIn("翻译请求失败", logs.output[0])

    def test_失败日志过了三十秒再记一条(self) -> None:
        with mock.patch.object(translators.time, "monotonic", return_value=1000.0):
            with self.assertLogs("app.platform.translators", level="INFO"):
                translators._log_failure("boom")
        with mock.patch.object(translators.time, "monotonic",
                               return_value=1000.0 + translators.FAIL_LOG_GAP + 1):
            with self.assertLogs("app.platform.translators", level="INFO") as logs:
                translators._log_failure("boom")
        self.assertEqual(len(logs.records), 1)

    def _ask(self):
        return json.loads(translators.perform_request(json.dumps(
            {"url": "https://translate.zvo.cn/translate.json", "method": "GET"})))

    def test_连续失败后冷却期不发请求(self) -> None:
        for _ in range(translators.FAIL_THRESHOLD):
            translators._note_failure()
        with mock.patch.object(translators.urllib.request, "urlopen") as opener:
            result = self._ask()
        opener.assert_not_called()                       # 冷却期一次网络都不发
        self.assertEqual(result, {"status": 0, "text": "translator cooling down"})

    def test_冷却期结束恢复请求(self) -> None:
        for _ in range(translators.FAIL_THRESHOLD):
            translators._note_failure()
        translators._COOLDOWN_UNTIL = 0.0
        with mock.patch.object(translators, "_fetch", return_value=(200, "ok")):
            self.assertEqual(self._ask(), {"status": 200, "text": "ok"})

    def test_成功一次就清零(self) -> None:
        for _ in range(translators.FAIL_THRESHOLD - 1):
            translators._note_failure()
        translators._note_ok()
        with mock.patch.object(translators, "_fetch", return_value=(200, "ok")):
            self.assertEqual(self._ask()["status"], 200)
        self.assertEqual(translators._FAILS, 0)

    def test_HTTP错误不算网络失败(self) -> None:
        from urllib.error import HTTPError

        err = HTTPError("https://translate.zvo.cn/x", 500, "boom", {}, None)
        with mock.patch.object(translators.urllib.request, "urlopen", side_effect=err):
            status, _ = translators._fetch("https://translate.zvo.cn/x", "GET", "", {})
        self.assertEqual(status, 500)
        self.assertEqual(translators._FAILS, 0)

    def test_多轮失败后本次会话停用(self) -> None:
        """断网环境不该每 90 秒无限白试一轮：冷却一轮比一轮长，轮数用完就停到重启。"""
        for _ in range(len(translators._COOLDOWN_STEPS)):
            for _ in range(translators.FAIL_THRESHOLD):
                translators._note_failure()
            translators._COOLDOWN_UNTIL = 0.0          # 模拟这一轮冷却已经跑完
        self.assertFalse(translators._DISABLED)        # 走完预设轮数还没到停用

        for _ in range(translators.FAIL_THRESHOLD):
            translators._note_failure()
        self.assertTrue(translators._DISABLED)

        with mock.patch.object(translators.urllib.request, "urlopen") as opener:
            result = self._ask()
        opener.assert_not_called()
        self.assertEqual(result, {"status": 0, "text": "translator disabled"})

    def test_停用后一次成功就解封(self) -> None:
        translators._DISABLED = True
        translators._note_ok()
        self.assertFalse(translators._DISABLED)
        self.assertEqual(translators._COOLDOWN_ROUND, 0)


if __name__ == "__main__":
    unittest.main()
