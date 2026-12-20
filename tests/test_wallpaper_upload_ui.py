"""起始页壁纸上传占位行的前端单测（真跑 wallpaper-upload.js，假 DOM / XHR / fetch）。"""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


SCRIPT = r"""
const fs = require('fs');
const vm = require('vm');
const nodes = [];
function el(tag) {
  const node = {
    tag, className: '', textContent: '', title: '', style: {}, attrs: {}, children: [],
    parentNode: null,
    classList: {
      set: new Set(),
      add(c) { this.set.add(c); },
      remove(c) { this.set.delete(c); },
      contains(c) { return this.set.has(c); },
      toggle(c, on) { if (on) this.set.add(c); else this.set.delete(c); }
    },
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    removeChild(child) { this.children = this.children.filter(c => c !== child); child.parentNode = null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; }
  };
  nodes.push(node);
  return node;
}
const box = el('div');
box.id = 'wall-pending';
const toastEl = el('div');
toastEl.id = 'wall-toast';
toastEl.hidden = true;
const document = {
  createElement: tag => el(tag),
  getElementById: id => id === 'wall-pending' ? box : id === 'wall-toast' ? toastEl : null
};
class FakeXHR {
  constructor() { this.upload = {}; this.headers = {}; FakeXHR.last = this; }
  open(method, url) { this.method = method; this.url = url; }
  setRequestHeader(k, v) { this.headers[k] = v; }
  send(file) { this.file = file; }
  finish(status, payload, raw) {
    this.status = status;
    this.responseText = raw || JSON.stringify(payload);
    this.onload();
  }
}
FakeXHR.last = null;
const polls = [];
let pollData = [];
const context = {
  window: {
    XMLHttpRequest: FakeXHR,
    fetch: url => {
      polls.push(url);
      const data = pollData.length > 1 ? pollData.shift() : pollData[0];
      return Promise.resolve({json: () => Promise.resolve(data)});
    }
  },
  document, Promise, Date, Math, encodeURIComponent, setTimeout, clearTimeout, console
};
vm.runInNewContext(fs.readFileSync('web/js/start/wallpaper-upload.js', 'utf8'), context);
const mod = context.window.DGStart.wallpaperUpload;
const file = {name: '假期.mp4', type: 'video/mp4', size: 128 * 1024 * 1024};
const task = mod.task(file);
const row = box.children[0];
const copy = row.children[1];
const status = copy.children[1];
const phase = status.children[0];
const detail = status.children[1];
const bar = copy.children[2];
const out = {queued: phase.textContent, detail0: detail.textContent};
pollData = [
  {ok: true, data: {phase: 'probe'}},
  {ok: true, data: {phase: 'encode', percent: 37}}
];
const p = task.run();
FakeXHR.last.upload.onprogress({lengthComputable: true, loaded: 50, total: 100});
out.uploading = {phase: phase.textContent, detail: detail.textContent, width: bar.children[0].style.width};
FakeXHR.last.upload.onprogress({lengthComputable: true, loaded: 100, total: 100});
setTimeout(() => {
  out.afterProbe = {phase: phase.textContent, polls: polls.length};
}, 30);
setTimeout(() => {
  out.probeOrEncode = {phase: phase.textContent, detail: detail.textContent,
    width: bar.children[0].style.width, polls: polls.slice()};
  task.finish();
  out.finished = {phase: phase.textContent, done: row.classList.contains('is-done')};
  task.remove();
  out.removed = box.children.length === 0;
  FakeXHR.last.finish(200, {ok: true, data: {file: 'wp_1.mp4', kind: 'video'}});
  p.then(data => {
    out.resolved = data;
    const bad = mod.task({name: 'x.mp4', type: 'video/mp4', size: 1000});
    const q = bad.run();
    FakeXHR.last.finish(200, {ok: false, error: {message: '壁纸不能超过 200 MB'}});
    q.catch(err => {
      bad.fail(err.message);
      const badRow = box.children[box.children.length - 1];
      out.failed = {
        phase: badRow.children[1].children[1].children[0].textContent,
        error: badRow.classList.contains('is-error'),
        toast: toastEl.textContent,
        toastShown: toastEl.hidden === false
      };
      console.log(JSON.stringify(out));
    });
  });
}, 450);
"""


class TestWallpaperUploadUi(unittest.TestCase):
    def test_上传与转码占位行(self) -> None:
        result = subprocess.run(
            ["node", "-e", SCRIPT], cwd=ROOT, capture_output=True, text=True,
            encoding="utf-8", check=True, timeout=20)
        data = json.loads(result.stdout)
        self.assertEqual(data["queued"], "等待处理")
        self.assertIn("128 MB", data["detail0"])
        self.assertEqual(data["uploading"], {
            "phase": "正在上传", "detail": " · 50%", "width": "50%"})
        self.assertEqual(data["afterProbe"], {"phase": "正在读取视频信息", "polls": 1})
        self.assertTrue(data["probeOrEncode"]["polls"][0].startswith('/wallpaper/__progress?uid='))
        self.assertEqual(data["probeOrEncode"]["phase"], "正在压缩 1080p")
        self.assertIn("37%", data["probeOrEncode"]["detail"])
        self.assertEqual(data["probeOrEncode"]["width"], "37%")
        self.assertGreaterEqual(len(data["probeOrEncode"]["polls"]), 2)
        self.assertEqual(data["finished"], {
            "phase": "已加入背景列表", "done": True})
        self.assertTrue(data["removed"])
        self.assertEqual(data["resolved"], {"file": "wp_1.mp4", "kind": "video"})
        self.assertEqual(data["failed"], {
            "phase": "处理失败", "error": True,
            "toast": "x.mp4：壁纸不能超过 200 MB", "toastShown": True})


if __name__ == "__main__":
    unittest.main()