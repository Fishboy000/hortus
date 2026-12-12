"""NDM 扩展接入：Edge 目录发现、垫片幂等、复制与启动参数。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.platform import ndm_extension


def make_manifest(root: Path, profile: str, ext_id: str, version: str,
                  name: str = "NeatDownloadManager Extension") -> Path:
    folder = root / profile / "Extensions" / ext_id / version
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({
        "name": name, "version": version,
    }), encoding="utf-8")
    (folder / "bg.js").write_text("var a=1;\n", encoding="utf-8")
    return folder


def run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("Node.js is required")
    result = subprocess.run([node, "-e", script], capture_output=True, text=True,
                            encoding="utf-8", timeout=20)
    if result.returncode:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout)


class TestFind(unittest.TestCase):
    def test_picks_newest_version_and_ignores_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_manifest(root, "Default", "aaa", "1.0")
            newest = make_manifest(root, "Profile 1", "bbb", "2.0")
            make_manifest(root, "Default", "ccc", "1.0", name="Something Else")
            self.assertEqual(ndm_extension.find_extension(root), newest)

    def test_missing_root_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(ndm_extension.find_extension(Path(tmp) / "nope"))


_BG_FIXTURE = r"""
(function(){
  var R=function(x){return x};
  function U(){}
  var W={g:{},j:{},i:null,F:'f'};
  W.I=async function(a){if(this.D){this.G.send(b)}};
  W.Y=function(a){this.G.send(b)};
  W.Z=function(a){var b=this.g[[a.tabId,a.frameId]];b&&b["2"]!=a.url&&this.G.send(b)};
  W.ba=function(a,b){switch(b[0]){case 6:c=b[1];a=(a=a.tabId)&&this.g[[a,0]];var e=new U;this.G.send(e)}};
  var w=W,ws=new WebSocket('ws://example');
  w.G={send:function(v){if(ws.ready)ws.send(v)}};
  ws.onopen=function(){ws.ready=true};
  chrome.runtime.onConnect.addListener(function(port){
    var a={id:0,tabId:7,frameId:0,"2":'https://example.com/',ja:true,gardenEnabled:false,
      postMessage:function(m){port.posted.push(m)}};
    w.g[[7,0]]=a;
    port.onMessage.addListener(function(m){w.ba(a,m)});
    port.onDisconnect.addListener(function(){w.g[[7,0]]=null});
  });
  chrome.webRequest.onBeforeRequest.addListener(function(a){w.Z(a)});
})();
"""


def patched_background() -> str:
    return ndm_extension.patch_background(_BG_FIXTURE)


class TestPatch(unittest.TestCase):
    def test_shim_is_idempotent(self):
        once = ndm_extension.patch_background("var x=1;\n")
        twice = ndm_extension.patch_background(once)
        self.assertEqual(once, twice)
        self.assertIn(ndm_extension.MARKER, once)
        self.assertIn(ndm_extension.RUNTIME_MARKER, once)
        self.assertIn("contextMenus", once)
        self.assertIn("try{", once)

    def test_generated_background_has_runtime_gate(self):
        bg = patched_background()
        self.assertIn("W.gardenOn=function", bg)
        self.assertIn("case 250", bg)
        self.assertEqual(bg.count("this.gardenOn(a)&&this.G.send(b)"), 3)

    def test_background_gate_blocks_tasks_until_enabled(self):
        bg = patched_background()
        script = "const BG=" + json.dumps(bg) + ";\n" + r"""
const vm=require('vm'),events={},sockets=[];
function event(name){return {addListener:fn=>{(events[name]||(events[name]=[])).push(fn)}}}
const chrome={
  runtime:{onConnect:event('connect')},
  webRequest:{onBeforeRequest:event('request')}
};
class FakeSocket{constructor(){this.sent=[];sockets.push(this)}send(v){this.sent.push(v)}}
vm.runInNewContext(BG,{chrome,WebSocket:FakeSocket,URL,Headers,setTimeout,clearTimeout,
  fetch:async()=>({ok:false}),console});
const ws=sockets[0];ws.onopen();
const port={id:0,sender:{tab:{id:7,title:'Example',url:'https://example.com/'},frameId:0,url:'https://example.com/'},posted:[],
  onMessage:{addListener:fn=>port.msg=fn},onDisconnect:{addListener:fn=>port.disconnect=fn},postMessage:m=>port.posted.push(m)};
events.connect[0](port);
const task=()=>port.msg([6,{1:'GET',2:'https://example.com/file.zip',7:123,8:'application/zip'}]);
const request=()=>events.request[0]({tabId:7,frameId:0,requestId:'http',
  url:'https://example.com/auto.zip',method:'GET'});
const counts=[ws.sent.length];
port.msg([250,0]);task();request();counts.push(ws.sent.length);
port.msg([250,1]);task();request();counts.push(ws.sent.length);
port.msg([250,0]);task();request();counts.push(ws.sent.length);
port.disconnect();task();counts.push(ws.sent.length);
console.log(JSON.stringify({counts,sockets:sockets.length,gate:port.gardenEnabled}));
"""
        result = run_node(script)
        self.assertEqual(result["counts"], [0, 0, 2, 2, 2])
        self.assertEqual(result["sockets"], 1)


class TestContentPatch(unittest.TestCase):
    def test_runtime_gate_blocks_port_tasks(self):
        script = "const GATE=" + json.dumps(ndm_extension._CT_RUNTIME) + ";\n" + r"""
const vm=require('vm');let attr='0',change=null;const sent=[];
const port={postMessage:m=>sent.push(m)};
const chrome={runtime:{connect:()=>port}};
const document={documentElement:{getAttribute:()=>attr},
  addEventListener:(name,fn)=>{if(name==='garden-ndm-change')change=fn}};
vm.runInNewContext(GATE,{chrome,document});
const p=chrome.runtime.connect();p.postMessage([6,{2:'https://example.com/a.zip'}]);
attr='1';change();p.postMessage([6,{2:'https://example.com/a.zip'}]);
attr='0';change();p.postMessage([6,{2:'https://example.com/a.zip'}]);
console.log(JSON.stringify(sent));
"""
        self.assertEqual(run_node(script), [
            [250, 0], [250, 1], [6, {"2": "https://example.com/a.zip"}], [250, 0],
        ])

    def test_replaces_hardcoded_look(self):
        src = ('a.style.cssText="background:#c9dff2 !important;color:black !important;'
               'font-family:tahoma !important;font-size:7pt !important;'
               'border:dotted 1px black;height:19px !important";'
               'this.style.background="white";this.style.color="red";'
               'x="background:#c9dff2 !important;line-height:100% !important;",this.h.id="neatDiv";'
               'a.style.paddingLeft="0px";'
               'h.src=k;h.onclick=x;f.src=w;f.onclick=y;')
        out = ndm_extension.patch_content(src)
        for gone in ("#c9dff2", "tahoma", "7pt", "dotted 1px", "color:black"):
            self.assertNotIn(gone, out)
        self.assertIn("var(--gdl-panel", out)
        self.assertIn("var(--gdl-hover", out)
        self.assertIn('paddingLeft="10px"', out)
        self.assertIn("var(--gdl-text", out)
        self.assertIn("font-size:12px", out)
        self.assertIn("filter:var(--gdl-icon-filter", out)
        self.assertIn(ndm_extension.SKIN_MARKER, out)

    def test_patch_is_idempotent(self):
        once = ndm_extension.patch_content("var a=1;")
        self.assertEqual(ndm_extension.patch_content(once), once)
        self.assertIn(ndm_extension.RUNTIME_MARKER, once)
        self.assertIn("garden-ndm-change", once)

    def test_skips_app_shell(self):
        """应用页与标签页共用环境：内容脚本在本机应用壳上必须整段跳过。"""
        out = ndm_extension.patch_content("var a=1;\nnew P;\n")
        self.assertIn(ndm_extension.GUARD_MARKER, out)
        self.assertIn("127.0.0.1", out)
        self.assertIn("index\\.html", out)
        self.assertTrue(out.rstrip().endswith("}"))
        self.assertLess(out.index(ndm_extension.GUARD_MARKER), out.index("var a=1;"))

    def test_old_copy_gains_guard(self):
        """上一版只换过肤的副本，升级后也要补上应用页闸门。"""
        old = ndm_extension.SKIN_MARKER + "\nvar a=1;"
        out = ndm_extension.patch_content(old)
        self.assertEqual(out.count(ndm_extension.SKIN_MARKER), 1)
        self.assertIn(ndm_extension.GUARD_MARKER, out)
        self.assertIn(ndm_extension.RUNTIME_MARKER, out)


class TestPrepare(unittest.TestCase):
    def test_copies_and_patches_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "manifest.json").write_text(json.dumps({
                "name": "NeatDownloadManager Extension", "version": "1.9.91",
            }), encoding="utf-8")
            (src / "bg.js").write_text(_BG_FIXTURE, encoding="utf-8")
            dest = Path(tmp) / "dest"

            ndm_extension.prepare(src, dest)
            self.assertTrue((dest / "bg.js").exists())
            self.assertEqual(
                (dest / "bg.js").read_text(encoding="utf-8").count(ndm_extension.MARKER), 1)

            ndm_extension.prepare(src, dest)          # 版本没变：复用，不叠加垫片
            self.assertEqual(
                (dest / "bg.js").read_text(encoding="utf-8").count(ndm_extension.MARKER), 1)

    def test_version_change_recopies(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            dest = Path(tmp) / "dest"
            manifest = src / "manifest.json"
            bg = src / "bg.js"

            manifest.write_text(json.dumps({"version": "1.0"}), encoding="utf-8")
            bg.write_text(_BG_FIXTURE, encoding="utf-8")
            ndm_extension.prepare(src, dest)

            manifest.write_text(json.dumps({"version": "2.0"}), encoding="utf-8")
            bg.write_text(_BG_FIXTURE.replace("ws://example", "ws://v2"), encoding="utf-8")
            ndm_extension.prepare(src, dest)
            self.assertIn("ws://v2", (dest / "bg.js").read_text(encoding="utf-8"))

    def test_incompatible_background_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "manifest.json").write_text(json.dumps({"version": "1.0"}),
                                               encoding="utf-8")
            (src / "bg.js").write_text("var changed=1;\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "运行时闸门未命中"):
                ndm_extension.prepare(src, Path(tmp) / "dest")


class TestStatus(unittest.TestCase):
    def test_reports_version_and_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = make_manifest(Path(tmp), "Default", "aaa", "1.9.91")
            with mock.patch.object(ndm_extension, "find_extension", return_value=src):
                info = ndm_extension.status()
        self.assertTrue(info["found"])
        self.assertEqual(info["version"], "1.9.91")
        self.assertIn("aaa", info["path"])

    def test_missing_extension(self):
        with mock.patch.object(ndm_extension, "find_extension", return_value=None):
            info = ndm_extension.status()
        self.assertFalse(info["found"])


class TestEnv(unittest.TestCase):
    def test_sets_load_extension_and_keeps_user_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with mock.patch.dict(os.environ, {ndm_extension.ENV_KEY: "--flag=1"}, clear=False):
                self.assertTrue(ndm_extension._set_env(dest))
                value = os.environ[ndm_extension.ENV_KEY]
                self.assertIn("--flag=1", value)
                self.assertIn("--load-extension=", value)

    def test_existing_load_extension_is_respected(self):
        with tempfile.TemporaryDirectory() as tmp:
            value = f'--load-extension="{tmp}"'
            with mock.patch.dict(os.environ, {ndm_extension.ENV_KEY: value}, clear=False):
                ndm_extension._set_env(Path(tmp))
                self.assertEqual(os.environ[ndm_extension.ENV_KEY], value)


if __name__ == "__main__":
    unittest.main()
