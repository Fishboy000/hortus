# -*- coding: utf-8 -*-
"""附件压缩：纯口径 + 图片/视频压缩副本。

重点钉住四件事：只压值得压的、副本不覆盖原件、临时文件不残留、失败给可读原因。
视频压缩用合成高码率样本（>10MB 才过门槛），不碰真实库。
"""

from __future__ import annotations

import os
import random
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from app.core import media_compress as mc
from app.data.media_done import MediaDoneStore
from app.data.media_scan_cache import MediaScanCache
from app.services.media_compress_service import Job, MediaCompressService, Work
from app.services.media_probe_service import MediaProbeService


class FakeAtt:
    def __init__(self, root: Path):
        self.root = root
        self.data: dict[str, dict] = {}

    def entries(self):
        return list(self.data.values())

    def index_by_id(self):
        return self.data

    def file_for(self, ref: str):
        entry = self.data.get(ref)
        if not entry:
            return None, "missing"
        path = self.root / entry["relative_path"]
        return (path, "ok") if path.is_file() else (None, "missing")


class TestRules(unittest.TestCase):
    def test_suffix_and_kind(self):
        self.assertEqual(mc.suffix("a.JPG"), "jpg")
        self.assertEqual(mc.suffix("noext"), "")
        self.assertEqual(mc.media_kind("x.PNG"), "image")
        self.assertEqual(mc.media_kind("y.mp4"), "video")
        self.assertEqual(mc.media_kind("z.pdf"), "")

    def test_small_and_low_bitrate_are_skipped(self):
        self.assertFalse(mc.candidate("a.mp4", 3 << 20)[0])      # QQ 压过的
        self.assertFalse(mc.candidate("a.jpg", 100 << 10)[0])
        self.assertTrue(mc.candidate("a.mp4", 100 << 20)[0])
        skip, _ = mc.recommend("video", 100 << 20,
                               {"codec": "hevc", "kbps": 1300})
        self.assertFalse(skip)
        worth, _ = mc.recommend("video", 100 << 20,
                                {"codec": "h264", "kbps": 16000})
        self.assertTrue(worth)
        worth, _ = mc.recommend("video", 100 << 20, {"codec": "mjpeg", "kbps": 18000})
        self.assertTrue(worth)

    def test_parse_probe(self):
        text = ("Stream #0:0: Video: h264 (Main), 1920x1080, 16631 kb/s\n"
                "Duration: 00:04:57.70")
        out = mc.parse_probe(text)
        self.assertEqual(out["codec"], "h264")
        self.assertEqual(out["width"], 1920)
        self.assertEqual(out["height"], 1080)
        self.assertEqual(out["kbps"], 16631)
        self.assertEqual(out["duration"], 297.7)

    def test_progress_line_tolerates_na(self):
        """ffmpeg 没出帧时会打印 out_time_us=N/A，不能让它把任务带崩。"""
        pct = mc.line_percent
        self.assertIsNone(pct("out_time_us=N/A\n", 60))
        self.assertIsNone(pct("out_time_ms=N/A\n", 60))
        self.assertIsNone(pct("out_time_us=30000000\n", 0))     # 没时长只能走不确定态
        self.assertEqual(pct("out_time_us=30000000\n", 60), 50)
        self.assertEqual(pct("out_time_ms=60000000\n", 60), 100)
        self.assertEqual(pct("progress=continue\n", 60), None)

    def test_video_cmd_caps_bitrate(self):
        """MJPEG 老录像按 CRF18 会越压越大，靠 maxrate 兜住体积。"""
        cmd = mc.video_cmd("ffmpeg", Path("a.avi"), Path("b.tmp"), 24348)
        self.assertEqual(cmd[cmd.index("-maxrate") + 1], "14608k")
        self.assertEqual(cmd[cmd.index("-bufsize") + 1], "29216k")
        self.assertEqual(cmd[cmd.index("-crf") + 1], mc.VIDEO_CRF)
        low = mc.video_cmd("ffmpeg", Path("a.avi"), Path("b.tmp"), 500)
        self.assertNotIn("-maxrate", low)                      # 码率太低不设上限



class TestImageCompress(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_dir = root / "att"
        self.att_dir.mkdir()
        self.out = root / "compressed"
        self.att = FakeAtt(self.att_dir)
        self.svc = MediaCompressService(self.att, self.out)
        random.seed(11)

    def tearDown(self):
        self.tmp.cleanup()

    def _noise(self, name: str, kind: str):
        size = (1200, 900) if kind == "JPEG" else (700, 500)
        raw = bytes(random.randrange(256) for _ in range(size[0] * size[1] * 3))
        Image.frombytes("RGB", size, raw).save(
            self.att_dir / name, format=kind, **({"quality": 98} if kind == "JPEG" else {}))
        self.att.data[f"att_{name}"] = {
            "id": f"att_{name}", "original_name": name, "relative_path": name}

    def test_jpeg_copy_smaller_and_original_untouched(self):
        self._noise("big.jpg", "JPEG")
        before = (self.att_dir / "big.jpg").stat().st_size
        r = self.svc.compress("att_big.jpg")
        self.assertTrue(r["ok"], r)
        self.assertLess(r["after"], r["before"])
        self.assertEqual(r["before"], before)
        self.assertEqual((self.att_dir / "big.jpg").stat().st_size, before)  # 原件没被覆盖
        self.assertFalse(r["overwrote"])
        self.assertTrue(Path(r["path"]).is_file())

    def test_second_run_does_not_overwrite_first_copy(self):
        self._noise("big.jpg", "JPEG")
        self.svc.compress("att_big.jpg")
        second = self.svc.compress("att_big.jpg")
        self.assertTrue(second["ok"], second)
        self.assertIn("(2)", second["name"])
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_small_image_rejected_with_reason(self):
        Image.new("RGB", (10, 10)).save(self.att_dir / "tiny.jpg", format="JPEG")
        self.att.data["att_x"] = {"id": "att_x", "original_name": "tiny.jpg",
                                  "relative_path": "tiny.jpg"}
        r = self.svc.compress("att_x")
        self.assertFalse(r["ok"])
        self.assertIn("1MB", r["error"])

    def test_unknown_and_missing(self):
        self.assertIn("没有这个附件", self.svc.compress("nope")["error"])
        self.att.data["att_gone"] = {"id": "att_gone", "original_name": "gone.jpg",
                                     "relative_path": "gone.jpg"}
        self.assertIn("不在了", self.svc.compress("att_gone")["error"])

    def test_probe_detail_worth(self):
        self._noise("big.jpg", "JPEG")
        d = MediaProbeService(self.att).detail("att_big.jpg")
        self.assertTrue(d["found"])
        self.assertEqual(d["kind"], "image")
        self.assertTrue(d["worth"])


class TestVideoCompress(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_dir = root / "att"
        self.att_dir.mkdir()
        self.out = root / "compressed"
        self.att = FakeAtt(self.att_dir)
        self.svc = MediaCompressService(self.att, self.out)

    def tearDown(self):
        self.tmp.cleanup()

    def _sample(self) -> Path:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        src = self.att_dir / "raw.mp4"
        subprocess.run([exe, "-v", "error", "-y", "-f", "lavfi",
                        "-i", "testsrc2=size=1280x720:rate=25", "-t", "18",
                        "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(src)],
                       check=True, creationflags=flags)
        self.att.data["att_v"] = {"id": "att_v", "original_name": "raw.mp4",
                                  "relative_path": "raw.mp4"}
        return src

    @unittest.skipUnless(__import__("shutil").which("ffmpeg")
                         or __import__("importlib").util.find_spec("imageio_ffmpeg"),
                         "需要 ffmpeg")
    def test_video_copy_is_mp4_and_smaller(self):
        src = self._sample()
        before = src.stat().st_size
        self.assertGreater(before, 10 << 20)
        r = self.svc.compress("att_v")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["name"].endswith(".mp4"))
        self.assertLess(r["after"], r["before"])
        self.assertEqual(src.stat().st_size, before)      # 原件未动

    def test_low_bitrate_video_rejected(self):
        self._sample()
        with mock.patch("app.services.media_compress_service.probe_video",
                        return_value={"codec": "hevc", "kbps": 1300,
                                      "width": 720, "height": 1280, "duration": 18}):
            r = self.svc.compress("att_v")
        self.assertFalse(r["ok"])
        self.assertIn("低码率", r["error"])

    def test_encode_exception_cleans_partial_file(self):
        """进度解析抛错（真库上的 ValueError）不能留下半成品，也不能留活着的 ffmpeg。"""
        import imageio_ffmpeg
        src = self._sample()
        self.out.mkdir(parents=True, exist_ok=True)
        tmp = self.out / ".raw-压缩.mp4.deadbeef.tmp"
        job = Job(src, self.out / "raw.mp4", tmp,
                  mc.video_cmd(imageio_ffmpeg.get_ffmpeg_exe(), src, tmp, 0))
        work = Work(src, "raw.mp4", self.att.data["att_v"], False, lambda *_: None)
        with mock.patch("app.core.media_compress.line_percent",
                        side_effect=ValueError("could not convert string to float")):
            r = self.svc._run_encode(job, work, 18)
        self.assertFalse(r["ok"])
        self.assertIn("中断", r["error"])
        self.assertFalse(tmp.exists())

    def test_sweep_removes_only_stale_tmp(self):
        """异常退出留下的半成品靠启动清理，正在写的（新 mtime）不能动。"""
        self.out.mkdir(parents=True, exist_ok=True)
        stale = self.out / ".old.mp4.aaaa.tmp"
        fresh = self.out / ".new.mp4.bbbb.tmp"
        stale.write_bytes(b"x")
        fresh.write_bytes(b"x")
        os.utime(stale, (0, 0))
        self.assertEqual(self.svc.sweep_stale(), 1)
        self.assertFalse(stale.exists())
        self.assertTrue(fresh.exists())


class TestReplace(unittest.TestCase):
    """替换模式：写回原路径、同步改名、校验失败回滚，绝不留下半成品。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_dir = root / "att"
        self.att_dir.mkdir()
        self.out = root / "compressed"
        self.att = FakeAtt(self.att_dir)
        self.svc = MediaCompressService(self.att, self.out)
        self.maint = mock.Mock()
        self.renames: list[tuple[str, str]] = []
        self.svc.with_deps(self.maint, self._rename, threading.RLock())
        random.seed(31)

    def tearDown(self):
        self.tmp.cleanup()

    def _rename(self, att_id: str, name: str) -> dict:
        self.renames.append((att_id, name))
        entry = self.att.data[att_id]
        old = self.att_dir / entry["relative_path"]
        new = old.with_name(name)
        if old.exists() and old.resolve() != new.resolve():
            os.replace(old, new)
        entry["relative_path"] = new.relative_to(self.att_dir).as_posix()
        entry["original_name"] = name
        return {"changed": True, "name": name, "old_rel": entry["relative_path"]}

    def _noise(self, name: str = "big.jpg") -> Path:
        size = (1000, 800)
        raw = bytes(random.randrange(256) for _ in range(size[0] * size[1] * 3))
        path = self.att_dir / name
        Image.frombytes("RGB", size, raw).save(path, format="JPEG", quality=98)
        self.att.data[f"att_{name}"] = {
            "id": f"att_{name}", "original_name": name, "relative_path": name}
        return path

    def test_same_name_replaces_original_and_refreshes_index(self):
        src = self._noise()
        before = src.stat().st_size
        result = self.svc.compress("att_big.jpg", replace=True)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["replaced"])
        self.assertFalse(result["renamed"])
        self.assertEqual(src.stat().st_size, result["after"])
        self.assertLess(src.stat().st_size, before)
        self.assertEqual(self.maint.rebuild.call_count, 1)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual([p.name for p in self.att_dir.iterdir()], ["big.jpg"])

    def test_verify_failure_rolls_back_original(self):
        src = self._noise()
        before = src.read_bytes()
        with mock.patch.object(self.svc, "_verify", return_value=False):
            result = self.svc.compress("att_big.jpg", replace=True)
        self.assertFalse(result["ok"])
        self.assertIn("回滚", result["error"])
        self.assertEqual(src.read_bytes(), before)
        self.assertEqual(self.maint.rebuild.call_count, 0)
        self.assertEqual([p.name for p in self.att_dir.iterdir()], ["big.jpg"])

    def test_video_suffix_change_renames_records_and_writes_mp4(self):
        src = self.att_dir / "clip.MOV"
        src.write_bytes(b"x" * (11 << 20))
        self.att.data["att_clip"] = {
            "id": "att_clip", "original_name": "clip.MOV", "relative_path": "clip.MOV"}
        tmp = self.out / "candidate.tmp"
        self.out.mkdir()
        tmp.write_bytes(b"y" * (2 << 20))
        work = Work(src, "clip.MOV", self.att.data["att_clip"], True, lambda *_: None)
        job = Job(src, self.out / "candidate.mp4", tmp)
        with mock.patch.object(self.svc, "_verify", return_value=True):
            result = self.svc._replace(job, work, (11 << 20, 2 << 20))
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["renamed"])
        self.assertEqual(result["name"], "clip.mp4")
        self.assertTrue((self.att_dir / "clip.mp4").is_file())
        self.assertFalse((self.att_dir / "clip.MOV").exists())
        self.assertIn(("att_clip", "clip.mp4"), self.renames)
        self.assertEqual(self.maint.rebuild.call_count, 1)

    def test_replace_without_write_deps_is_rejected(self):
        src = self._noise()
        svc = MediaCompressService(self.att, self.out)
        result = svc.compress("att_big.jpg", replace=True)
        self.assertFalse(result["ok"])
        self.assertIn("未装配", result["error"])
        self.assertEqual(src.stat().st_size, (self.att_dir / "big.jpg").stat().st_size)


class TestDoneLedger(unittest.TestCase):
    """已压台账：压过的标记下来，扫描不再推荐，也不能从后台再压一遍。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_dir = root / "att"
        self.att_dir.mkdir()
        self.out = root / "compressed"
        self.ledger = root / "media_done.json"
        self.att = FakeAtt(self.att_dir)
        self.store = MediaDoneStore(self.ledger)
        self.svc = MediaCompressService(self.att, self.out, self.store)
        random.seed(7)
        self._noise("big.jpg")

    def tearDown(self):
        self.tmp.cleanup()

    def _noise(self, name: str = "big.jpg"):
        size = (1100, 900)
        raw = bytes(random.randrange(256) for _ in range(size[0] * size[1] * 3))
        Image.frombytes("RGB", size, raw).save(
            self.att_dir / name, format="JPEG", quality=98)
        self.att.data[f"att_{name}"] = {
            "id": f"att_{name}", "original_name": name, "relative_path": name}

    def test_refusal_table(self):
        """已有副本仍放行「替换原件」；已替换过的两种模式都不再压。"""
        self.assertEqual(mc.done_refusal(None, False), "")
        self.assertEqual(mc.done_refusal({}, True), "")
        copy = {"mode": "copy"}
        self.assertIn("已经压过", mc.done_refusal(copy, False))
        self.assertEqual(mc.done_refusal(copy, True), "")
        replaced = {"mode": "replace"}
        self.assertIn("替换", mc.done_refusal(replaced, True))
        self.assertIn("替换", mc.done_refusal(replaced, False))

    def test_second_compress_is_refused(self):
        first = self.svc.compress("att_big.jpg")
        self.assertTrue(first["ok"], first)
        second = self.svc.compress("att_big.jpg")
        self.assertFalse(second["ok"])
        self.assertIn("已经压过", second["error"])
        self.assertEqual(len(list(self.out.iterdir())), 1)      # 没再生成第二份

    def test_original_change_invalidates_mark(self):
        """原件换了（体积/mtime 变）就不再算「压过」，允许重压。"""
        self.assertTrue(self.svc.compress("att_big.jpg")["ok"])
        path = self.att_dir / "big.jpg"
        path.write_bytes(path.read_bytes() + b"\x00")
        again = self.svc.compress("att_big.jpg")
        self.assertTrue(again["ok"], again)
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_deleted_copy_invalidates_mark(self):
        """副本被手动删掉，台账不能继续拦着，否则这个附件永远压不了。"""
        first = self.svc.compress("att_big.jpg")
        Path(first["path"]).unlink()
        again = self.svc.compress("att_big.jpg")
        self.assertTrue(again["ok"], again)

    def test_scan_moves_done_out_of_candidates(self):
        self.assertTrue(self.svc.compress("att_big.jpg")["ok"])
        probe = MediaProbeService(self.att, MediaDoneStore(self.ledger))
        out = probe.scan()
        self.assertEqual(out["candidate_count"], 0)
        self.assertEqual(out["done_count"], 1)
        self.assertEqual(out["skipped_count"], 0)
        row = out["done"][0]
        self.assertTrue(row["done"])
        self.assertEqual(row["done_mode"], "copy")
        self.assertLess(row["after"], row["before"])
        self.assertIn("已压过", row["reason"])
        self.assertEqual(out["done_saved"], row["before"] - row["after"])

    def test_scan_splits_pending_and_replaced(self):
        """已压的按「还没替换 / 已替换」分开：前者是待办（能换回原件），后者只是历史。"""
        self.assertTrue(self.svc.compress("att_big.jpg")["ok"])          # 副本模式
        self._noise("shot.jpg")
        path = self.att_dir / "shot.jpg"
        before = path.stat().st_size
        self.store.record("att_shot.jpg", path,
                          {"ok": True, "path": str(path), "before": before,
                           "after": before // 2, "replaced": True})       # 已替换模式
        out = MediaProbeService(self.att, MediaDoneStore(self.ledger)).scan()
        self.assertEqual(out["done_count"], 2)
        self.assertEqual(out["pending_count"], 1)
        self.assertEqual(out["replaced_count"], 1)
        self.assertEqual([r["done_mode"] for r in out["done"]], ["copy"])
        self.assertEqual([r["done_mode"] for r in out["replaced"]], ["replace"])
        self.assertEqual(out["skipped_count"], 0)

    def test_replaced_row_shows_true_before_size(self):
        """替换过后原件已是压缩版：显示「压前 → 压后」要用台账里的压前体积。

        照 row["size"] 显示会变成「同 → 同」，用户看不出到底省了多少。
        """
        path = self.att_dir / "big.jpg"
        full = path.stat().st_size
        Image.new("RGB", (400, 300), (10, 20, 30)).save(path, format="JPEG", quality=80)
        small = path.stat().st_size
        self.assertLess(small, full)
        self.store.record("att_big.jpg", path,
                          {"ok": True, "path": str(path), "before": full,
                           "after": small, "replaced": True})       # 原件已被换小
        out = MediaProbeService(self.att, MediaDoneStore(self.ledger)).scan()
        row = out["replaced"][0]
        self.assertEqual(row["before"], full)
        self.assertEqual(row["after"], small)
        self.assertEqual(out["done_saved"], full - small)

    def test_scan_cache_hit_still_marks_done(self):
        """缓存命中的行也要打标——否则第二次扫描又把压过的推荐出来。"""
        cache = MediaScanCache(Path(self.tmp.name) / "scan.json")
        probe = MediaProbeService(self.att, MediaDoneStore(self.ledger))
        from app.core.media_compress import ScanOptions
        probe.scan(ScanOptions(cache=cache))
        self.assertTrue(self.svc.compress("att_big.jpg")["ok"])
        out = probe.scan(ScanOptions(cache=cache))
        self.assertGreaterEqual(out["cache_hits"], 1)
        self.assertEqual(out["candidate_count"], 0)
        self.assertEqual(out["done_count"], 1)


class TestAdopt(unittest.TestCase):
    """用已压副本替换原件：不重新编码，失败也不能把那份副本弄没。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_dir = root / "att"
        self.att_dir.mkdir()
        self.out = root / "compressed"
        self.ledger = root / "media_done.json"
        self.att = FakeAtt(self.att_dir)
        self.store = MediaDoneStore(self.ledger)
        self.svc = MediaCompressService(self.att, self.out, self.store)
        self.maint = mock.Mock()
        self.renames: list[tuple[str, str]] = []
        self.svc.with_deps(self.maint, self._rename, threading.RLock())
        random.seed(11)
        self._noise("big.jpg")

    def tearDown(self):
        self.tmp.cleanup()

    def _rename(self, att_id: str, name: str) -> dict:
        self.renames.append((att_id, name))
        entry = self.att.data[att_id]
        old = self.att_dir / entry["relative_path"]
        new = old.with_name(name)
        if old.exists() and old.resolve() != new.resolve():
            os.replace(old, new)
        entry["relative_path"] = new.relative_to(self.att_dir).as_posix()
        entry["original_name"] = name
        return {"changed": True, "name": name}

    def _noise(self, name: str = "big.jpg") -> Path:
        size = (1100, 900)
        raw = bytes(random.randrange(256) for _ in range(size[0] * size[1] * 3))
        path = self.att_dir / name
        Image.frombytes("RGB", size, raw).save(path, format="JPEG", quality=98)
        self.att.data[f"att_{name}"] = {
            "id": f"att_{name}", "original_name": name, "relative_path": name}
        return path

    def test_refusal_table(self):
        self.assertIn("没有", mc.adopt_refusal(None, True))
        self.assertIn("已经是", mc.adopt_refusal({"mode": "replace"}, True))
        self.assertIn("不在了", mc.adopt_refusal({"mode": "copy"}, False))
        self.assertEqual(mc.adopt_refusal({"mode": "copy"}, True), "")

    def test_adopt_swaps_in_copy_and_clears_it(self):
        first = self.svc.compress("att_big.jpg")
        self.assertTrue(first["ok"], first)
        copy = Path(first["path"])
        before = (self.att_dir / "big.jpg").stat().st_size
        result = self.svc.adopt("att_big.jpg")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["replaced"])
        self.assertEqual((self.att_dir / "big.jpg").stat().st_size, first["after"])
        self.assertLess((self.att_dir / "big.jpg").stat().st_size, before)
        self.assertFalse(copy.exists())              # 内容已进原件，不留两份
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(self.maint.rebuild.call_count, 1)
        self.assertEqual(self.store.lookup("att_big.jpg")["mode"], "replace")

    def test_verify_failure_keeps_original_and_copy(self):
        first = self.svc.compress("att_big.jpg")
        original = (self.att_dir / "big.jpg").read_bytes()
        with mock.patch.object(self.svc, "_verify", return_value=False):
            result = self.svc.adopt("att_big.jpg")
        self.assertFalse(result["ok"])
        self.assertIn("回滚", result["error"])
        self.assertEqual((self.att_dir / "big.jpg").read_bytes(), original)
        self.assertTrue(Path(first["path"]).is_file())      # 副本还在，能重来
        self.assertEqual(self.store.lookup("att_big.jpg")["mode"], "copy")

    def test_missing_copy_is_refused(self):
        first = self.svc.compress("att_big.jpg")
        Path(first["path"]).unlink()
        result = self.svc.adopt("att_big.jpg")
        self.assertFalse(result["ok"])
        self.assertIn("不在了", result["error"])

    def test_changed_original_is_refused(self):
        """原件被改过，副本代表的是旧内容，不能拿它顶上去。"""
        self.assertTrue(self.svc.compress("att_big.jpg")["ok"])
        path = self.att_dir / "big.jpg"
        path.write_bytes(path.read_bytes() + b"\x00")
        result = self.svc.adopt("att_big.jpg")
        self.assertFalse(result["ok"])
        self.assertIn("改动", result["error"])

    def test_video_suffix_change_renames_and_swaps(self):
        src = self.att_dir / "clip.MOV"
        src.write_bytes(b"x" * (11 << 20))
        self.att.data["att_clip"] = {"id": "att_clip", "original_name": "clip.MOV",
                                     "relative_path": "clip.MOV"}
        self.out.mkdir(exist_ok=True)
        copy = self.out / "clip-压缩.mp4"
        copy.write_bytes(b"y" * (2 << 20))
        self.store.record("att_clip", src, {"ok": True, "path": str(copy),
                                            "before": 11 << 20, "after": 2 << 20,
                                            "replaced": False})
        with mock.patch.object(self.svc, "_verify", return_value=True):
            result = self.svc.adopt("att_clip")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["renamed"])
        self.assertEqual(result["name"], "clip.mp4")
        self.assertTrue((self.att_dir / "clip.mp4").is_file())
        self.assertFalse(src.exists())
        self.assertFalse(copy.exists())
        self.assertIn(("att_clip", "clip.mp4"), self.renames)

    def test_reveal_copy_without_ledger_raises(self):
        from app.errors import AppError
        with self.assertRaises(AppError):
            self.svc.reveal_copy("att_big.jpg")


if __name__ == "__main__":
    unittest.main()
