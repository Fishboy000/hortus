"""起始页多背景列表、启动轮换与旧配置迁移。"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.startpage_rules import blur_of, dim_of, rotation_block
from app.core.startpage_state import sync_background_state
from app.data.startpage_store import StartPageStore
from app.services.startpage_service import StartPageService


class TestBackgrounds(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.path = self.root / "startpage.json"
        self.service = StartPageService(StartPageStore(self.path), self.wall)
        self.files = []
        for index, suffix in enumerate((".png", ".mp4", ".webm")):
            name = f"bg_{index}{suffix}"
            (self.wall / name).write_bytes(b"media")
            self.files.append(name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _background(self, index: int, **extra) -> dict:
        return {"id": f"bg_{index}", "file": self.files[index],
                "kind": "video" if index else "image",
                "name": f"背景{index}", "dim": 0.2 + index * 0.1,
                "blur": index, "ink": "auto", **extra}

    def _seed(self, count: int = 3) -> None:
        items = [self._background(index) for index in range(count)]
        self.service.update({"backgrounds": items,
                             "wallpaper": {"file": items[0]["file"], "kind": "image"}})

    def test_旧单壁纸配置读取时迁移(self) -> None:
        self.path.write_text(json.dumps({"wallpaper": {
            "file": self.files[0], "kind": "image", "dim": 0.6,
            "blur": 4, "ink": "dark"}}), encoding="utf-8")
        data = self.service.read()
        self.assertEqual(len(data["backgrounds"]), 1)
        self.assertEqual(data["backgrounds"][0]["file"], self.files[0])
        self.assertEqual(data["backgrounds"][0]["dim"], 0.6)
        self.assertEqual(data["rotation"]["cursor"], 0)

    def test_列表保存顺序与每项参数(self) -> None:
        self._seed()
        data = self.service.read()
        self.assertEqual([item["file"] for item in data["backgrounds"]], self.files)
        self.assertEqual(data["backgrounds"][2]["blur"], 2)
        self.assertEqual(data["wallpaper"]["file"], self.files[0])

    def test_设为当前同步该背景参数(self) -> None:
        self._seed()
        item = self.service.read()["backgrounds"][2]
        data = self.service.update({"wallpaper": item})
        self.assertEqual(data["wallpaper"]["file"], self.files[2])
        self.assertEqual(data["wallpaper"]["dim"], item["dim"])
        self.assertEqual(data["rotation"]["cursor"], 2)

    def test_重排保留当前引用(self) -> None:
        self._seed()
        items = self.service.read()["backgrounds"]
        items = [items[2], items[0], items[1]]
        data = self.service.update({"backgrounds": items})
        self.assertEqual(data["wallpaper"]["file"], self.files[0])
        self.assertEqual(data["rotation"]["cursor"], 1)
        self.assertEqual([item["file"] for item in data["backgrounds"]],
                         [self.files[2], self.files[0], self.files[1]])

    def test_停用后添加与调参不会自动启用(self) -> None:
        self._seed()
        self.service.update({"wallpaper": {"file": "", "kind": "none"}})
        items = self.service.read()["backgrounds"]
        items[1]["dim"] = 0.7
        items.append(self._background(0, id="extra", file=self.files[1]))
        data = self.service.update({"backgrounds": items[:2]})
        self.assertEqual(data["wallpaper"]["file"], "")
        self.assertEqual(len(data["backgrounds"]), 2)
        self.assertEqual(data["rotation"]["cursor"], -1)

    def test_顺序轮换每次进程只执行一次(self) -> None:
        self._seed()
        self.service.update({"rotation": {"enabled": True, "mode": "sequence"}})
        first = self.service.read(rotate=True)
        second = self.service.read(rotate=True)
        self.assertEqual(first["wallpaper"]["file"], self.files[1])
        self.assertEqual(second["wallpaper"]["file"], self.files[1])
        restarted = StartPageService(StartPageStore(self.path), self.wall)
        self.assertEqual(restarted.read(rotate=True)["wallpaper"]["file"], self.files[2])

    def test_随机轮换不重复当前背景(self) -> None:
        self._seed()
        self.service.update({"rotation": {"enabled": True, "mode": "random"}})
        with mock.patch("app.services.startpage_service.random.choice",
                        side_effect=lambda choices: choices[0]) as choose:
            data = self.service.read(rotate=True)
        self.assertEqual(data["wallpaper"]["file"], self.files[1])
        self.assertEqual(choose.call_args.args[0], [1, 2])

    def test_少于两个背景或关闭时不轮换(self) -> None:
        self._seed(1)
        self.service.update({"rotation": {"enabled": True, "mode": "sequence"}})
        self.assertEqual(self.service.read(rotate=True)["wallpaper"]["file"], self.files[0])
        self._seed()
        data = self.service.read(rotate=True)
        self.assertEqual(data["wallpaper"]["file"], self.files[0])

    def test_导入导出保留列表和轮换设置(self) -> None:
        self._seed()
        self.service.update({"rotation": {"enabled": True, "mode": "random"}})
        exported = json.loads(json.dumps(self.service.read()))
        self.service.update({"backgrounds": [], "wallpaper": {"file": "", "kind": "none"}})
        data = self.service.import_config(exported)
        self.assertEqual([item["file"] for item in data["backgrounds"]], self.files)
        self.assertEqual(data["rotation"]["mode"], "random")
        self.assertTrue(data["rotation"]["enabled"])
        self.assertEqual(data["imported"]["backgrounds"], 3)

    def test_导入缺失背景会跳过该条(self) -> None:
        items = [self._background(0),
                 self._background(1, file="gone.mp4"),
                 self._background(2)]
        data = self.service.import_config({
            "apps": [], "bookmarks": [], "wallpaper": items[0],
            "backgrounds": items,
            "rotation": {"enabled": True, "mode": "sequence"}})
        self.assertTrue(data["missing_wallpaper"])
        self.assertEqual([item["file"] for item in data["backgrounds"]],
                         [self.files[0], self.files[2]])

    def test_清理保护列表中非当前背景(self) -> None:
        self._seed()
        old = 1_600_000_000_000_000_000
        for name in self.files:
            os.utime(self.wall / name, ns=(old, old))
        for index in range(5):
            path = self.wall / f"old_{index}.png"
            path.write_bytes(b"old")
            os.utime(path, ns=(old + index, old + index))
        temp = self.service.temp_path(".png")
        temp.write_bytes(b"new")
        with mock.patch.dict("app.services.startpage_service.CONFIG",
                             {"startpage_wallpaper_keep": 0}):
            uploaded = self.service.save_upload(temp, "new.png")["file"]
        left = {path.name for path in self.wall.iterdir()}
        self.assertTrue(set(self.files).issubset(left))
        self.assertIn(uploaded, left)
        self.assertEqual(left, set(self.files) | {uploaded})

    def test_批量上传部分失败仍保留成功项(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const el = () => ({value: '', disabled: false, querySelectorAll: () => [],
  setAttribute() {}, addEventListener() {}});
const els = new Proxy({}, {get: (t, k) => t[k] || (t[k] = el())});
const state = {backgrounds: [], selected: -1, wallpaper: {dim: .2, blur: 3, ink: 'auto'},
  rotation: {enabled: false, mode: 'sequence'}};
const hints = [], saved = [];
const upload = {
  task(file) {
    const bad = file.name === 'bad.png';
    return {
      name: file.name, video: false,
      run: () => bad ? Promise.reject(new Error('坏文件'))
        : Promise.resolve({file: file.name, kind: 'image'}),
      finish() {}, fail() {}, remove() {}
    };
  }
};
const context = {window: {DGStart: {wallpaperUpload: upload}}, Promise, console,
  document: {hidden: false}};
vm.runInNewContext(fs.readFileSync('web/js/start/wallpaper-list.js', 'utf8'), context);
context.window.DGStart.wallpaperList.init({state, els,
  save: patch => { saved.push(patch); return Promise.resolve(); },
  hint: text => hints.push(text),
  applySelected() {}, reduced: {matches: false}});
context.window.DGStart.wallpaperList.add([{name: 'a.png'}, {name: 'bad.png'}, {name: 'b.png'}]);
setTimeout(() => console.log(JSON.stringify({files: state.backgrounds.map(x => x.file),
  saved: saved.length, hint: hints[hints.length - 1]})), 0);
"""
        result = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8",
                                check=True, timeout=15)
        data = json.loads(result.stdout)
        self.assertEqual(data["files"], ["a.png", "b.png"])
        self.assertEqual(data["saved"], 1)
        self.assertIn("1 个上传失败", data["hint"])

    def test_收藏夹打开时暂停背景且关闭后恢复(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const classes = new Set();
const classList = {
  add(...names) { names.forEach(name => classes.add(name)); },
  remove(...names) { names.forEach(name => classes.delete(name)); },
  contains(name) { return classes.has(name); },
  toggle(name, on) { if (on) classes.add(name); else classes.delete(name); }
};
const nodes = new Map();
const node = () => ({hidden: true, paused: true, style: {}, classList,
  addEventListener() {}, setAttribute() {}, getAttribute() { return '/wallpaper/bg.mp4'; },
  removeAttribute() {}, load() {}, play() { this.paused = false; return Promise.resolve(); },
  pause() { this.paused = true; }});
let boot = null;
let observer = null;
const document = {hidden: false, readyState: 'loading', body: {classList},
  addEventListener(event, fn) { if (event === 'DOMContentLoaded') boot = fn; },
  getElementById(id) { if (!nodes.has(id)) nodes.set(id, node()); return nodes.get(id); },
  querySelector() { return node(); }};
class MutationObserver {
  constructor(fn) { this.fn = fn; }
  observe() { observer = this; }
}
const context = {window: {matchMedia: () => ({matches: false, addEventListener() {}}),
  DGStart: {api: () => new Promise(() => {}), check: value => value,
    wallpaperMedia: {init() {}}, wallpaperList: {init() {}}}},
  document, MutationObserver, Promise, console, setTimeout, clearTimeout};
context.DGStart = context.window.DGStart;
vm.runInNewContext(fs.readFileSync('web/js/start/wallpaper.js', 'utf8'), context);
boot();
const video = document.getElementById('wall-video');
video.hidden = false;
video.paused = false;
classes.add('bm-open'); observer.fn();
const pausedOpen = video.paused;
classes.delete('bm-open'); observer.fn();
const resumedClose = !video.paused;
document.getElementById('wall-pop').hidden = false; observer.fn();
const pausedDrawer = video.paused;
console.log(JSON.stringify({pausedOpen, resumedClose, pausedDrawer}));
"""
        result = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8",
                                check=True, timeout=15)
        data = json.loads(result.stdout)
        self.assertEqual(data, {"pausedOpen": True, "resumedClose": True,
                                "pausedDrawer": True})


class TestStateBoundary(unittest.TestCase):
    def test_游标超出缩短后的背景列表(self) -> None:
        """删背景 / 导入短列表时旧 cursor 可能还在，不能拿去 set_current。"""
        data = {
            "backgrounds": [{"file": "a.jpg", "kind": "image", "dim": 0.5,
                             "blur": 0, "ink": "auto"}],
            "wallpaper": {"file": "gone.jpg", "kind": "image", "dim": 0.5,
                          "blur": 0, "ink": "auto"},
            "rotation": {"enabled": True, "mode": "sequence", "cursor": 5},
        }
        sync_background_state(data, {"backgrounds", "rotation"},
                              lambda name: name, (".jpg",))
        self.assertEqual(data["wallpaper"]["file"], "a.jpg")
        self.assertEqual(data["rotation"]["cursor"], 0)

    def test_NaN_浓度回落默认值(self) -> None:
        self.assertEqual(dim_of(float("nan")), 0.35)
        self.assertEqual(dim_of(float("inf")), 0.85)

    def test_非有限模糊与游标不炸(self) -> None:
        self.assertEqual(blur_of(float("inf")), 0)
        self.assertEqual(rotation_block({"cursor": float("inf")}, 3)["cursor"], -1)

    def test_脏游标字符串不参与比较(self) -> None:
        data = {
            "backgrounds": [{"file": "a.jpg", "kind": "image", "dim": 0.5,
                             "blur": 0, "ink": "auto"}],
            "wallpaper": {"file": "a.jpg", "kind": "image", "dim": 0.5,
                          "blur": 0, "ink": "auto"},
            "rotation": {"enabled": True, "mode": "sequence", "cursor": "5"},
        }
        sync_background_state(data, {"rotation"}, lambda name: name, (".jpg",))
        self.assertEqual(data["rotation"]["cursor"], 0)


if __name__ == "__main__":
    unittest.main()
