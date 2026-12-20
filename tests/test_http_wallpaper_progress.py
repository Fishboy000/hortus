"""壁纸上传进度轮询：同步 POST 转码期间，GET /wallpaper/__progress 能读到阶段与百分比。"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from app.data.startpage_store import StartPageStore
from app.platform.http_server import WebServer
from app.services.startpage_service import StartPageService

ROOT = Path(__file__).resolve().parents[1]


class TestWallpaperProgress(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.entered = threading.Event()
        self.release = threading.Event()

        def slow_shrink(src, folder, progress=None):
            progress("probe", None)
            progress("encode", 42)
            self.entered.set()
            self.release.wait(5)
            out = folder / ".shrink-slow.mp4"
            out.write_bytes(b"tiny")
            Path(src).unlink()
            return out

        self.service = StartPageService(StartPageStore(self.root / "startpage.json"),
                                        self.wall, shrink=slow_shrink)
        self.server = WebServer(ROOT / "web", "127.0.0.1", 0, startpage=self.service)
        self.base = self.server.start().rsplit("/", 1)[0]
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self) -> None:
        self.release.set()
        self.server.stop()
        self._tmp.cleanup()

    def _progress(self, uid: str) -> dict:
        url = f"{self.base}/wallpaper/__progress?uid={uid}"
        with self.opener.open(url, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_转码中能轮询到阶段与百分比并自动清理(self) -> None:
        before = self._progress("nobody")
        self.assertEqual(before["data"]["phase"], "preparing")
        box = {}

        def post():
            req = urllib.request.Request(
                f"{self.base}/upload/wallpaper?name=big.mp4&uid=u-1",
                data=b"x" * 4096, method="POST",
                headers={"Content-Type": "application/octet-stream"})
            with self.opener.open(req, timeout=10) as resp:
                box["payload"] = json.loads(resp.read().decode("utf-8"))

        thread = threading.Thread(target=post)
        thread.start()
        self.assertTrue(self.entered.wait(5))
        mid = self._progress("u-1")
        self.assertEqual(mid["data"], {"phase": "encode", "percent": 42})
        self.release.set()
        thread.join(timeout=10)
        payload = box.get("payload") or {}
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload["data"]["kind"], "video")
        self.assertTrue(payload["data"]["file"].endswith(".mp4"))
        self.assertEqual(self._progress("u-1")["data"]["phase"], "preparing")
        self.assertEqual(list(self.wall.glob(".upload-*")), [])
        self.assertEqual(list(self.wall.glob(".shrink-*")), [])


if __name__ == "__main__":
    unittest.main()