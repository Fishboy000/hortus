"""起始页壁纸的「宿主说可见才放」：媒体层 setAwake 的开关语义。

真窗口里的完整链路（宿主 eval → 页面暂停）靠 `test_browser_media.py` 钉宿主侧，
这里只钉页面这一半：默认不播、唤醒才交回 play、再藏起来当场停帧。
"""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r"""
const fs = require('fs');
const vm = require('vm');
const played = [], paused = [];
const video = {
  hidden: false, paused: true, dataset: {}, style: {},
  getAttribute: () => 'wall.mp4', setAttribute() {}, removeAttribute() {},
  play() { played.push(1); this.paused = false; return Promise.resolve(); },
  pause() { paused.push(1); this.paused = true; },
  load() {}
};
const node = (extra) => Object.assign({hidden: false, dataset: {}, style: {},
  getAttribute: () => '', setAttribute() {}, removeAttribute() {}, load() {}}, extra || {});
const els = {wall: node(), veil: node(), img: node(), video: video};
const state = {wallpaper: {file: '', kind: 'none', dim: .35, blur: 0, ink: 'auto'}};
const context = {window: {DGStart: {}}, console,
  setInterval: () => 1, clearInterval: () => {},
  document: {documentElement: {classList: {toggle() {}, add() {}, remove() {},
    contains: () => false}}}};
vm.runInNewContext(fs.readFileSync('web/js/start/wallpaper-media.js', 'utf8'), context);
const M = context.window.DGStart.wallpaperMedia;
const normalize = (w) => Object.assign({file: '', kind: 'none', dim: .35, blur: 0,
  ink: 'auto'}, w || {});
M.init({state, els, normalize, play: () => played.push(1), reset: () => {}});
M.apply({file: 'a.mp4', kind: 'video', dim: .3, blur: 0});
if (M.isAwake() !== false) throw new Error('默认必须是「不播」');
if (paused.length !== 0) throw new Error('默认态不该先播再停');
const base = played.length;      // apply 时 paint 会调一次 playBg，由页面的 play() 守卫拦
M.setAwake(true);
if (!M.isAwake()) throw new Error('唤醒失败');
if (played.length !== base + 1) throw new Error('唤醒后应交回 playBg 一次，实际多 ' + (played.length - base));
M.setAwake(true);
if (played.length !== base + 1) throw new Error('重复唤醒不该再多播');
M.setAwake(false);
if (paused.length !== 1) throw new Error('不可见时必须当场停帧');
M.setAwake(false);
if (paused.length !== 1) throw new Error('重复暂停不该重复 pause');
console.log('ok');
"""


class TestWallpaperAwake(unittest.TestCase):
    def test_默认不播_唤醒才播_藏起来即停(self) -> None:
        run = subprocess.run(["node", "-e", SCRIPT], cwd=ROOT,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("ok", run.stdout)


if __name__ == "__main__":
    unittest.main()