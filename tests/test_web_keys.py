"""网页旁听按键 → 宿主的边界（从 test_native_host 拆出，原文件已贴 600 行红线）。

钉四件事：注入脚本只报应用可能用到的组合、系统保留键与长按重复键不报；
forward_key 优先走 ws 推送（主线程不做同步 eval）、系统键在宿主层再拦一道；
两份保留键清单（keys-map.js / browser_report.py）必须一致；
应用页只放行 tabswitch、跟随改键、系统键永不命中。
"""

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

def _run_app_keys(extra: str) -> dict:
    """用 Node 跑 keys-map + app-keys；extra 往 `out` 上写字段。"""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node 不在 PATH")
    root = Path(__file__).resolve().parent.parent
    setup = (
        "globalThis.window = globalThis;"
        "globalThis.Garden = {};"
        "globalThis.persistRead = null;"
        "globalThis.G = Garden;"
        "G.persist = { readJSON: function(){ return persistRead; },"
        "  set: function(){}, get: function(){}, readStr: function(){ return null; } };"
        "globalThis.document = { activeElement: null,"
        "  querySelector: function(){ return null; },"
        "  querySelectorAll: function(){ return []; } };"
    )
    code = (setup
            + (root / "web/js/keys-map.js").read_text(encoding="utf-8")
            + (root / "web/js/app-keys.js").read_text(encoding="utf-8")
            + "var out = {};" + extra
            + "process.stdout.write(JSON.stringify(out));")
    result = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def _reported_combo_src(report_js: str) -> str:
    """从 REPORT_JS 里抠出 `var ALIAS` + `var combo = function(e){…};` 两段源码。

    combo 后面紧跟 document.addEventListener，不能整段截；按花括号配平找到
    combo 函数自己的闭合括号。测试里要在 Node 跑这段真源码，故单独成函数
    压低测试的嵌套层级。
    """
    start = report_js.index("var ALIAS =")
    head = report_js.index("var combo = function(e){", start)
    body = report_js[head:]
    # 从函数体第一个 `{` 起逐字符配平，遇到回到 0 的闭合括号就停
    opening = body.index("{")
    level = 0
    cut = len(body)
    for i in range(opening, len(body)):
        level += (body[i] == "{") - (body[i] == "}")
        if level == 0:
            cut = i + 1
            break
    if cut == len(body):
        raise AssertionError("REPORT_JS 里 combo 函数没有闭合")
    return report_js[start:head + cut] + ";"


class TestWebKeydownForward(unittest.TestCase):
    """焦点在内置浏览器网页时，应用页 window 收不到 Ctrl+Tab。

    网页注入脚本旁听 keydown → reportKey → 宿主 forward_key → 应用页 onHostKey。
    这里钉三件事：注入脚本只报组合键（打字零流量、不拦网页默认行为）、
    forward_key 把组合串送进 app_web.eval、应用页只放行切标签且跟随改键。
    """

    def test_report_js_parrots_combos_without_blocking_page(self):
        from app.platform.browser_report import REPORT_JS
        self.assertIn("addEventListener('keydown'", REPORT_JS)
        self.assertIn("call('reportKey', text)", REPORT_JS)
        # 修饰键顺序与 keys-map.fromEvent 一致，单字符大写、Esc/方向键别名
        self.assertIn("if (e.ctrlKey || e.metaKey) parts.push('Ctrl')", REPORT_JS)
        self.assertIn("if (e.altKey) parts.push('Alt')", REPORT_JS)
        self.assertIn("if (e.shiftKey) parts.push('Shift')", REPORT_JS)
        self.assertIn("arrowleft:'←'", REPORT_JS)
        # 只放行带修饰键或 F1–F12
        self.assertIn("/^(Ctrl|Alt|Shift)\\+/.test(text)", REPORT_JS)
        self.assertIn("/^F\\d{1,2}$/.test(text)", REPORT_JS)
        keydown_block = REPORT_JS.split("document.addEventListener('keydown'", 1)[1].split("}, true);", 1)[0]
        # 唯一允许的 preventDefault 是漏进网页的 Alt+Tab：Windows 的切窗键，不能让它
        # 顺手挪焦点。Shift+Tab 是网页里正常的反向焦点键，必须放行默认动作。
        self.assertEqual(keydown_block.count("preventDefault"), 1)
        self.assertIn("if (e.altKey && e.key === 'Tab') e.preventDefault();", keydown_block)
        self.assertNotIn("stopPropagation", keydown_block)

    def test_report_js_skips_system_combos_and_repeats(self):
        """Alt+Tab 这类系统键不旁听；长按重复键只算一次；Win 键不并进 Ctrl。"""
        from app.platform.browser_report import REPORT_JS
        self.assertIn("if (e.repeat) return;", REPORT_JS)
        self.assertIn("var RESERVED = {'Alt+Tab':1,'Alt+Shift+Tab':1,'Shift+Tab':1", REPORT_JS)
        self.assertIn("'Alt+Esc':1", REPORT_JS)
        self.assertIn("'Ctrl+Alt+Tab':1", REPORT_JS)
        self.assertIn("if (RESERVED[text]) {", REPORT_JS)
        self.assertIn("if (e.metaKey) return '';", REPORT_JS)

    def test_reserved_sets_match_between_python_and_js(self):
        """两份系统保留键清单必须一致：一份在 keys-map.js，一份在 browser_report.py。"""
        import re
        from app.platform.browser_report import RESERVED_COMBOS
        js = (Path(__file__).resolve().parent.parent / "web/js/keys-map.js").read_text(encoding="utf-8")
        block = js.split("const RESERVED = {", 1)[1].split("};", 1)[0]
        js_keys = set(re.findall(r"'([^']+)':", block))
        self.assertEqual(js_keys, set(RESERVED_COMBOS))

    def test_forward_key_sends_combo_to_app_web(self):
        from app.platform.browser_report import forward_key

        class App:
            def __init__(self):
                self.scripts = []

            def eval(self, script):
                self.scripts.append(script)

        app = App()
        forward_key(app, "Ctrl+Tab")
        self.assertEqual(len(app.scripts), 1)
        self.assertIn("Garden.appkeys.onHostKey", app.scripts[0])
        self.assertIn('"Ctrl+Tab"', app.scripts[0])

    def test_forward_action_rejects_bad_json_and_missing_app(self):
        from app.platform.browser_report import forward_action

        class App:
            def __init__(self):
                self.scripts = []

            def eval(self, script):
                self.scripts.append(script)

        forward_action(None, "bm", '{"x":1}')       # 应用页还没起来
        app = App()
        forward_action(app, "bm", "not json")      # 坏 JSON 只记日志
        self.assertEqual(app.scripts, [])
        forward_action(app, "bm", '{"x":1}')
        self.assertEqual(len(app.scripts), 1)
        self.assertIn("Garden.bm.onHostAction", app.scripts[0])

    def test_forward_key_drops_system_combos(self):
        from app.platform.browser_report import forward_key

        class App:
            def __init__(self):
                self.scripts = []

            def eval(self, script):
                self.scripts.append(script)

        app = App()
        for combo in ("Alt+Tab", "Alt+Shift+Tab", "Shift+Tab", "Alt+F4",
                      "Alt+Space", "Ctrl+Esc", "Ctrl+Shift+Esc"):
            forward_key(app, combo)
        self.assertEqual(app.scripts, [])

    def test_combo_matches_keys_map_contract(self):
        """REPORT_JS 的 combo() 必须与 keys-map.fromEvent 产出同一个串。"""
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH")
        from app.platform.browser_report import REPORT_JS
        code = (
            _reported_combo_src(REPORT_JS) +
            "function fromEvent(e){return combo(e);}"
            "process.stdout.write(JSON.stringify(["
            "fromEvent({key:'Tab',ctrlKey:true}),"
            "fromEvent({key:'f',ctrlKey:true,shiftKey:true}),"
            "fromEvent({key:'ArrowLeft',altKey:true}),"
            "fromEvent({key:'Escape'})]));"
        )
        result = subprocess.run([node, "-e", code], capture_output=True, text=True,
                                encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         ["Ctrl+Tab", "Ctrl+Shift+F", "Alt+←", "Esc"])

    def test_forward_key_sends_combo_to_app_web(self):
        from app.platform.browser_report import forward_key

        class App:
            def __init__(self):
                self.scripts = []

            def eval(self, script):
                self.scripts.append(script)

        app = App()
        forward_key(app, "Ctrl+Tab")
        self.assertEqual(len(app.scripts), 1)
        self.assertIn("Garden.appkeys.onHostKey", app.scripts[0])
        self.assertIn('"Ctrl+Tab"', app.scripts[0])

    def test_forward_key_prefers_ws_and_drops_reserved(self):
        """有 ws 就走推送（主线程不做同步 eval），系统键在宿主层再拦一道。"""
        from app.platform.browser_report import forward_key

        class Hub:
            peers = 1

            def __init__(self):
                self.events = []

            def broadcast(self, name, payload):
                self.events.append((name, payload))

        class App:
            def eval(self, script):
                raise AssertionError("有 ws 时不该 eval")

        hub = Hub()
        forward_key(App(), "Ctrl+Tab", hub)
        forward_key(App(), "Alt+Tab", hub)
        self.assertEqual(hub.events, [("host:key", {"combo": "Ctrl+Tab"})])

    def test_forward_key_falls_back_to_eval_without_ws(self):
        from app.platform.browser_report import forward_key

        class App:
            def __init__(self):
                self.scripts = []

            def eval(self, script):
                self.scripts.append(script)

        app = App()
        forward_key(app, "Ctrl+Tab", None)
        self.assertEqual(len(app.scripts), 1)
        self.assertIn("onHostKey", app.scripts[0])

    def test_pump_marks_main_thread_heartbeat(self):
        from app.platform.native_host import NativeHost

        host = NativeHost(None)
        host.pending.put(("tab", "edit"))
        host.tabs.sync = mock.Mock()
        host.root = mock.Mock()
        before = host._beat_at
        host.pump()
        self.assertGreaterEqual(host._beat_at, before)

    def test_pump_survives_one_bad_host_message(self):
        """单条宿主消息抛错不能让 pump 停摆，否则后续指令全静默。"""
        from app.platform.native_host import NativeHost

        host = NativeHost(None)
        host.pending.put(("bad", {}))
        host.pending.put(("tab", "edit"))
        host.handle = mock.Mock(side_effect=[RuntimeError("坏消息"), None])
        host.tabs.sync = mock.Mock()
        host.root = mock.Mock()
        with self.assertLogs("app.platform.native_host", level="ERROR"):
            host.pump()
        self.assertEqual(host.handle.call_count, 2)
        host.tabs.sync.assert_called_once()
        host.root.after.assert_called_once()

    def test_forward_key_quiet_on_empty_or_no_app(self):
        from app.platform.browser_report import forward_key
        forward_key(None, "Ctrl+Tab")          # 应用页还没起来
        forward_key(object(), "")              # 空组合键
        forward_key(object(), "   ")

    def test_app_keys_only_allows_tabswitch_and_follows_remap(self):
        got = _run_app_keys(
            "G.apptab = { cycleTab: function(){ globalThis.cycles=(globalThis.cycles||0)+1; } };"
            "G.appkeys.onHostKey('Ctrl+Tab'); out.def = globalThis.cycles||0;"
            "G.appkeys.onHostKey('Ctrl+F'); out.other = globalThis.cycles||0;"
            "persistRead = { tabswitch: 'Alt+T' };"
            "G.keys.setRecording(false);"
            "G.appkeys.onHostKey('Alt+T'); out.remap = globalThis.cycles||0;"
            "G.keys.setRecording(true);"
            "G.appkeys.onHostKey('Alt+T'); out.recording = globalThis.cycles||0;"
            "G.keys.setRecording(false);"
            "persistRead = { tabswitch: 'Alt+Tab' };"
            "out.sanitized = G.keys.comboOf('tabswitch');"
            "G.appkeys.onHostKey('Alt+Tab'); out.reserved = globalThis.cycles||0;"
            "out.setReserved = G.keys.set('tabswitch', 'Alt+Tab').ok;"
            "out.shiftTab = G.keys.set('tabswitch', 'Shift+Tab').ok;"
            "out.meta = G.keys.fromEvent({ key: 'd', metaKey: true });"
        )
        self.assertEqual(got, {"def": 1, "other": 1, "remap": 2, "recording": 2,
                               "sanitized": "Ctrl+Tab", "reserved": 2,
                               "setReserved": False, "shiftTab": False, "meta": ""})

    def test_alt_tab_is_blocked_even_in_whiteboard_and_recording(self):
        """Alt+Tab 的默认动作必须在所有早退分支之前吃掉。"""
        got = _run_app_keys(
            "var prevented = 0;"
            "function altTab(){ return {key:'Tab', altKey:true, target:{tagName:'BODY'},"
            "  preventDefault:function(){ prevented += 1; }}; }"
            "G.whiteboard = {isActive:function(){ return true; }};"
            "G.appkeys.onGlobalKey(altTab()); out.whiteboard = prevented;"
            "G.whiteboard = {isActive:function(){ return false; }};"
            "G.keys.setRecording(true);"
            "G.appkeys.onGlobalKey(altTab()); out.recording = prevented;"
            "G.keys.setRecording(false);"
        )
        self.assertEqual(got, {"whiteboard": 1, "recording": 2})

    def test_keys_reject_bad_input_and_fixed_delete_is_bare(self):
        got = _run_app_keys(
            "G.appnode = { deleteSelected: function(){ globalThis.dels=(globalThis.dels||0)+1; } };"
            "function del(extra){ return Object.assign({key:'Delete', target:{tagName:'BODY'}, preventDefault:function(){}}, extra); }"
            "G.appkeys.onGlobalKey(del({})); out.plainDel = globalThis.dels||0;"
            "G.appkeys.onGlobalKey(del({ctrlKey:true})); out.ctrlDel = globalThis.dels||0;"
            "G.appkeys.onGlobalKey(del({altKey:true})); out.altDel = globalThis.dels||0;"
            "G.appkeys.onGlobalKey(del({shiftKey:true})); out.shiftDel = globalThis.dels||0;"
            "persistRead = { tabswitch: 'Tab' };"
            "out.legacyTab = G.keys.comboOf('tabswitch');"
            "out.legacyHit = !!G.keys.find({key:'Tab'});"
            "persistRead = { tabswitch: 'Ctrl' };"
            "out.legacyCtrl = G.keys.comboOf('tabswitch');"
            "persistRead = { leftpanel: 'Ctrl+N' };"
            "out.dupNew = G.keys.comboOf('new');"
            "out.dupLeft = G.keys.comboOf('leftpanel');"
            "persistRead = null;"
            "out.ctrlOnly = G.keys.set('new', 'Ctrl').ok;"
            "out.twoKeys = G.keys.set('new', 'Ctrl+A+B').ok;"
            "out.emptyKey = G.keys.set('new', 'Ctrl+').ok;"
            "out.altEsc = G.keys.set('new', 'Alt+Esc').ok;"
            "out.sticky = G.keys.set('new', 'Ctrl+Alt+Tab').ok;"
        )
        self.assertEqual(got, {"plainDel": 1, "ctrlDel": 1, "altDel": 1, "shiftDel": 1,
                               "legacyTab": "Ctrl+Tab", "legacyHit": False,
                               "legacyCtrl": "Ctrl+Tab",
                               "dupNew": "Ctrl+N", "dupLeft": "Ctrl+B",
                               "ctrlOnly": False, "twoKeys": False, "emptyKey": False,
                               "altEsc": False, "sticky": False})

