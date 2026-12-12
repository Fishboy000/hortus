"""气泡换肤：注入契约、主题下发、宿主路由。"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from unittest import mock

from app.platform import page_skin


class FakeWeb:
    def __init__(self):
        self.inited = []
        self.evaled = []
        self.bound = {}

    def init(self, js):
        self.inited.append(js)

    def eval(self, js):
        self.evaled.append(js)

    def bindjs(self, name, callback):
        self.bound[name] = callback


class FakeTab:
    def __init__(self, web):
        self.id = 1
        self.web = web


class TestInstall(unittest.TestCase):
    def test_injects_skin(self):
        web = FakeWeb()
        page_skin.install(FakeTab(web))
        self.assertEqual(len(web.inited), 1)
        js = web.inited[0]
        self.assertIn("__gardenSetTheme", js)
        self.assertIn("--gdl-panel", js)
        self.assertIn("--gdl-icon-filter", js)
        self.assertIn("__gardenSetPlugin", js)
        self.assertIn('data-garden-ndm="0"', js)
        self.assertIn("garden-ndm-change", js)
        self.assertIn("window.__gardenSetPlugin(false)", js)
        self.assertIn('[id^="neatDiv"]', js)

    def test_gate_survives_document_start_without_root(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH")
        script = "const JS=" + json.dumps(page_skin._JS) + ";\n" + r"""
const vm=require('vm');let ready=null,events=0,styles=0;const attrs={};
const root={style:{setProperty(){}},setAttribute:(k,v)=>attrs[k]=v,getAttribute:k=>attrs[k],
  appendChild:()=>styles++};
const document={documentElement:null,head:null,
  addEventListener:(name,fn)=>{if(name==='DOMContentLoaded')ready=fn},
  dispatchEvent:()=>events++,createElement:()=>({textContent:''}),
  body:null};
const window={};
vm.runInNewContext(JS,{window,document,Event:function(){}});
const setter=typeof window.__gardenSetPlugin;
document.documentElement=root;document.head=root;ready();
const initial=attrs['data-garden-ndm'];window.__gardenSetPlugin(true);
const enabled=attrs['data-garden-ndm'];
console.log(JSON.stringify({setter,initial,enabled,events,styles}));
"""
        result = subprocess.run([node, "-e", script], capture_output=True, text=True,
                                encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "setter": "function", "initial": "0", "enabled": "1", "events": 2, "styles": 1,
        })


class TestApply(unittest.TestCase):
    def test_theme_json_is_forwarded(self):
        web = FakeWeb()
        colors = '{"theme":"dark","panel":"rgba(30,33,41,.72)"}'
        self.assertTrue(page_skin.apply(FakeTab(web), colors))
        self.assertIn("__gardenSetTheme", web.evaled[0])
        self.assertIn("rgba(30,33,41,.72)", web.evaled[0])

    def test_plugin_gate_eval_flag(self):
        web = FakeWeb()
        tab = FakeTab(web)
        self.assertTrue(page_skin.apply_plugin(tab, True))
        self.assertTrue(page_skin.apply_plugin(tab, False))
        self.assertIn("__gardenSetPlugin(true)", web.evaled[0])
        self.assertIn("__gardenSetPlugin(false)", web.evaled[1])

    def test_missing_web_is_silent(self):
        self.assertFalse(page_skin.apply(FakeTab(None), "{}"))
        self.assertFalse(page_skin.apply_plugin(FakeTab(None), True))


class TestHubRoute(unittest.TestCase):
    def test_theme_updates_every_tab(self):
        from app.platform.browser_tabs import BrowserTabs, Tab

        web = FakeWeb()

        class Host:
            start = "about:blank"
            app_web = None

            def post(self, kind, value):
                return "ok"

        tabs = BrowserTabs(Host(), factory=lambda: Tab(1, None, web))
        tabs._spawn()
        tabs.translator.route(("theme", '{"theme":"light","text":"#1f1f1f"}'))
        self.assertIn("light", tabs.translator.theme)
        self.assertTrue(any("__gardenSetTheme" in js for js in web.evaled))


class TestPluginsRoute(unittest.TestCase):
    def test_reports_extension_and_switch(self):
        from app.platform.browser_tabs import BrowserTabs, Tab

        page = FakeWeb()

        class Host:
            start = "about:blank"
            app_web = FakeWeb()

            def post(self, kind, value):
                return "ok"

        tabs = BrowserTabs(Host(), factory=lambda: Tab(1, None, page))
        tabs._spawn()
        prefs = '{"ndm":{"enabled":true,"shown":true}}'
        with mock.patch("app.platform.translator_hub.ndm_extension.status",
                        return_value={"found": True, "version": "1.9.91", "path": "x"}):
            tabs.translator.route(("plugins", prefs))
        # 面板画在网页里：状态要打到当前标签的 web，而不是应用页（否则压层挤掉网页）
        self.assertTrue(any("__gardenPlugin.open" in js for js in page.evaled))
        self.assertTrue(any("1.9.91" in js for js in page.evaled))
        self.assertFalse(any('"downloader"' in js for js in page.evaled))
        self.assertTrue(any('"shown": true' in js for js in page.evaled))
        self.assertFalse(any("pluginmgr" in js for js in tabs.host.app_web.evaled))

    def test_pref_change_only_repaints_open_panel(self):
        from app.platform.browser_tabs import BrowserTabs, Tab

        web = FakeWeb()

        class Host:
            start = "about:blank"
            app_web = FakeWeb()

            def post(self, kind, value):
                return "ok"

        tabs = BrowserTabs(Host(), factory=lambda: Tab(1, None, web))
        tabs._spawn()
        tabs.translator.route(("pstate", '{"ndm":{"enabled":true,"shown":true}}'))
        self.assertTrue(any("__gardenPlugin.state" in js for js in web.evaled))
        self.assertFalse(any("__gardenPlugin.open" in js for js in web.evaled))

    def test_ndm_gate_applies_to_every_tab(self):
        from app.platform.browser_tabs import BrowserTabs, Tab

        web = FakeWeb()

        class Host:
            start = "about:blank"
            app_web = None

            def post(self, kind, value):
                return "ok"

        tabs = BrowserTabs(Host(), factory=lambda: Tab(1, None, web))
        tabs._spawn()
        tabs.translator.route(("pgate", ("ndm", False)))
        self.assertFalse(tabs.translator.ndm_enabled)
        self.assertTrue(any("__gardenSetPlugin(false)" in js for js in web.evaled))
        tabs.translator.route(("pgate", ("ndm", True)))
        self.assertTrue(tabs.translator.ndm_enabled)
        self.assertTrue(any("__gardenSetPlugin(true)" in js for js in web.evaled))

    def test_removed_downloader_routes_are_inactive(self):
        from app.platform.browser_tabs import BrowserTabs, Tab

        web = FakeWeb()

        class Host:
            start = "about:blank"
            app_web = FakeWeb()

            def post(self, kind, value):
                return "ok"

        tabs = BrowserTabs(Host(), factory=lambda: Tab(1, None, web))
        tabs._spawn()
        self.assertNotIn("hostDownloader", tabs.host.app_web.bound)
        self.assertFalse(hasattr(tabs.translator, "downloader"))
        with mock.patch("app.platform.translator_hub.threading.Thread") as thread:
            tabs.translator.route(("dl", True))
            tabs.translator.route(("send", (1, '[{"url":"https://example.com/a.zip"}]')))
        thread.assert_not_called()
        self.assertFalse(any("__gardenDL" in js for js in web.evaled))


if __name__ == "__main__":
    unittest.main()
