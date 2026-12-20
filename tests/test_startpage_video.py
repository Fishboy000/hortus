"""壁纸上传的转码接线：不需要 / 失败 / 更大都退回原片，图片不碰转码。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data import wallpaper_encode
from app.data.startpage_store import StartPageStore
from app.services.startpage_service import StartPageService


class TestUploadShrink(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.store = StartPageStore(self.root / "startpage.json")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _service(self, shrink):
        return StartPageService(self.store, self.wall, shrink=shrink)

    def _upload(self, name: str, payload: bytes = b"x" * 100) -> Path:
        temp = self.wall / f".upload-{name}"
        temp.write_bytes(payload)
        return temp

    @staticmethod
    def _product(src: Path, folder: Path, payload: bytes = b"tiny") -> Path:
        """假转码：按 data.compact 的契约落产物并删掉原片。"""
        out = folder / ".shrink-fake.mp4"
        out.write_bytes(payload)
        Path(src).unlink()
        return out

    def test_转码成功改用产物(self) -> None:
        temp = self._upload("4k.mp4", b"x" * 1000)
        data = self._service(self._product).save_upload(temp, "4k.mp4")
        self.assertTrue(data["file"].endswith(".mp4"))
        self.assertEqual(data["kind"], "video")
        self.assertEqual((self.wall / data["file"]).read_bytes(), b"tiny")
        self.assertFalse(temp.exists())                    # 原片用完就删
        self.assertEqual(list(self.wall.glob(".shrink-*")), [])

    def test_webm转码后按mp4记账(self) -> None:
        temp = self._upload("old.webm")
        data = self._service(self._product).save_upload(temp, "old.webm")
        self.assertTrue(data["file"].endswith(".mp4"))
        self.assertEqual(data["kind"], "video")

    def test_不需要转码保留原片(self) -> None:
        temp = self._upload("ok.mp4", b"original")
        data = self._service(lambda src, folder: src).save_upload(temp, "ok.mp4")
        self.assertTrue(data["file"].endswith(".mp4"))
        self.assertEqual((self.wall / data["file"]).read_bytes(), b"original")

    def test_图片不调用转码(self) -> None:
        def shrink(src, folder):                          # pragma: no cover - 不该被调
            raise AssertionError("图片不该走转码")

        temp = self._upload("pic.png", b"png")
        data = self._service(shrink).save_upload(temp, "pic.png")
        self.assertEqual(data["kind"], "image")
        self.assertTrue(data["file"].endswith(".png"))

    def test_进度回调透传给转码(self) -> None:
        seen = []

        def shrink(src, folder, progress=None):
            progress("probe", None)
            progress("encode", 42)
            progress("saving", 100)
            return self._product(src, folder)

        temp = self._upload("4k.mp4", b"x" * 1000)
        data = self._service(shrink).save_upload(
            temp, "4k.mp4", progress=lambda phase, pct=None: seen.append((phase, pct)))
        self.assertEqual(data["kind"], "video")
        self.assertEqual(seen, [("probe", None), ("encode", 42), ("saving", 100)])

    def test_超限原片先拒绝_不白跑转码(self) -> None:
        from app.config import CONFIG
        from app.errors import AppError

        def shrink(src, folder):                          # pragma: no cover - 不该被调
            raise AssertionError("超限的原片不该进转码")

        temp = self._upload("huge.mp4")
        with open(temp, "r+b") as fh:                     # 稀疏文件，不真占盘
            fh.truncate(int(CONFIG["startpage_wallpaper_max_mb"]) * 1024 * 1024 + 1)
        with self.assertRaises(AppError):
            self._service(shrink).save_upload(temp, "huge.mp4")

    def test_后缀白名单仍拦非媒体(self) -> None:
        from app.errors import AppError

        temp = self._upload("note.txt", b"text")
        with self.assertRaises(AppError):
            self._service(lambda s, d: s).save_upload(temp, "note.txt")


class TestCompact(unittest.TestCase):
    """data.compact 的兜底契约：转码失败不能把上传搞挂。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _src(self, payload: bytes = b"original") -> Path:
        path = self.root / ".upload-x.mp4"
        path.write_bytes(payload)
        return path

    def test_转码返回失败就留原片(self) -> None:
        src = self._src()
        with mock.patch.object(wallpaper_encode, "shrink_video", return_value=(False, "挂了")):
            out = wallpaper_encode.compact(src, self.root)
        self.assertEqual(out, src)
        self.assertEqual(src.read_bytes(), b"original")
        self.assertEqual(list(self.root.glob(".shrink-*")), [])

    def test_转码抛异常就留原片(self) -> None:
        src = self._src()
        with mock.patch.object(wallpaper_encode, "shrink_video",
                               side_effect=RuntimeError("boom")):
            out = wallpaper_encode.compact(src, self.root)
        self.assertEqual(out, src)

    def test_产出更大就丢产物(self) -> None:
        src = self._src(b"x" * 100)

        def fake(src_path, dst):
            dst.write_bytes(b"x" * 5000)
            return True, "转好了"

        with mock.patch.object(wallpaper_encode, "shrink_video", side_effect=fake):
            out = wallpaper_encode.compact(src, self.root)
        self.assertEqual(out, src)
        self.assertEqual(len(src.read_bytes()), 100)
        self.assertEqual(list(self.root.glob(".shrink-*")), [])

    def test_转码阶段回调依次上报(self) -> None:
        src = self._src(b"x" * 1000)
        seen = []

        def fake_encode(cmd, dst, duration, on_progress, timeout):
            on_progress(40)
            Path(dst).write_bytes(b"tiny")
            return True, ""

        probe = {"width": 3840, "height": 2160, "codec": "h264",
                 "kbps": 40000, "duration": 5.0}
        with mock.patch.object(wallpaper_encode, "probe_video", return_value=probe), \
                mock.patch.object(wallpaper_encode, "ffmpeg_exe", return_value="ffmpeg"), \
                mock.patch.object(wallpaper_encode, "encode", side_effect=fake_encode):
            out = wallpaper_encode.compact(
                src, self.root, lambda phase, pct=None: seen.append((phase, pct)))
        self.assertNotEqual(out, src)
        self.assertFalse(src.exists())
        self.assertEqual(seen[:1], [("probe", None)])
        self.assertEqual(seen[1], ("encode", 0))
        self.assertIn(("encode", 40), seen)
        self.assertEqual(seen[-1], ("saving", 100))


if __name__ == "__main__":
    unittest.main()