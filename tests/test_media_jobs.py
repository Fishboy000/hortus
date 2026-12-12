# -*- coding: utf-8 -*-
"""扫描缓存与后台任务：缓存命中/失效/强制重扫，job 状态与进度。"""

from __future__ import annotations

import random
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from app.core.media_compress import ScanOptions
from app.data.media_jobs import Registry
from app.data.media_scan_cache import MediaScanCache
from app.services.media_job_service import JobDeps, MediaJobService
from app.services.media_probe_service import MediaProbeService


class FakeAtt:
    def __init__(self, root: Path):
        self.root = root
        self.data: dict[str, dict] = {}

    def entries(self) -> list[dict]:
        return list(self.data.values())

    def index_by_id(self) -> dict[str, dict]:
        return self.data

    def file_for(self, ref: str):
        entry = self.data.get(ref)
        if not entry:
            return None, "missing"
        path = self.root / entry["relative_path"]
        return (path, "ok") if path.is_file() else (None, "missing")

    def refresh(self) -> None:
        return None


class TestScanCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_dir = root / "att"
        self.att_dir.mkdir()
        self.att = FakeAtt(self.att_dir)
        self.cache = MediaScanCache(root / "cache.json")
        self.probe = MediaProbeService(self.att)
        random.seed(23)
        for name in ("a.jpg", "b.jpg"):
            size = (1600, 1200)
            raw = bytes(random.randrange(256) for _ in range(size[0] * size[1] * 3))
            Image.frombytes("RGB", size, raw).save(
                self.att_dir / name, format="JPEG", quality=98)
            self.att.data[f"att_{name}"] = {
                "id": f"att_{name}", "original_name": name, "relative_path": name}

    def tearDown(self):
        self.tmp.cleanup()

    def _scan(self, **kw):
        fake = {"codec": "jpeg", "width": 1600, "height": 1200, "kbps": 0, "duration": 0}
        progress = kw.pop("progress", None)
        opts = ScanOptions(cache=self.cache, progress=progress, **kw)
        with mock.patch("app.services.media_probe_service.probe_image",
                        return_value=fake) as probe:
            result = self.probe.scan(opts)
        return result, probe.call_count

    def test_second_scan_hits_cache_and_changed_file_reprobes(self):
        first, n1 = self._scan()
        self.assertEqual((n1, first["probed"], first["cache_hits"]), (2, 2, 0))
        second, n2 = self._scan()
        self.assertEqual(n2, 0)
        self.assertEqual((second["probed"], second["cache_hits"]), (0, 2))
        with (self.att_dir / "a.jpg").open("ab") as fh:
            fh.write(b"x" * 2048)
        third, n3 = self._scan()
        self.assertEqual((n3, third["probed"], third["cache_hits"]), (1, 1, 1))

    def test_force_ignores_cache_and_progress_reports(self):
        self._scan()
        seen: list[tuple[int, int, int, int]] = []
        result, calls = self._scan(force=True, progress=lambda *a: seen.append(a))
        self.assertEqual(calls, 2)
        self.assertEqual(result["cache_hits"], 0)
        self.assertEqual(seen[-1][0], 2)
        self.assertEqual(seen[-1][1], 2)

    def test_delete_cache_falls_back_to_full_scan(self):
        self._scan()
        (Path(self.tmp.name) / "cache.json").unlink()
        _, calls = self._scan()
        self.assertEqual(calls, 2)


class TestRegistry(unittest.TestCase):
    def test_create_patch_get_and_ttl_prune(self):
        reg = Registry(ttl=1)
        job = reg.create("scan", total=3)
        self.assertEqual(reg.get(job["id"])["state"], "running")
        reg.patch(job["id"], state="done", percent=100)
        self.assertEqual(reg.get(job["id"])["percent"], 100)
        self.assertEqual(reg.patch("nope", state="done"), {})
        reg._jobs[job["id"]]["updated_at"] -= 5
        reg.create("scan")                    # 触发一次清理
        self.assertEqual(reg.get(job["id"]), {})


class TestJobService(unittest.TestCase):
    def test_background_scan_reaches_done_with_result(self):
        probe = mock.Mock()
        probe.attachments = FakeAtt(Path("."))
        probe.scan.return_value = {"total": 1, "items": [], "cache_hits": 1}
        service = MediaJobService(JobDeps(probe, None, None, threading.RLock()))
        started = service.start_scan(entries=[{"id": "att_a"}])
        deadline = time.time() + 3
        while time.time() < deadline:
            job = service.status(started["job_id"])
            if job.get("state") != "running":
                break
            time.sleep(0.02)
        self.assertEqual(job["state"], "done")
        self.assertEqual(job["percent"], 100)
        self.assertEqual(job["result"]["total"], 1)
        probe.scan.assert_called_once()
        service._scans.shutdown(wait=True)

    def test_error_is_reported_instead_of_crashing(self):
        probe = mock.Mock()
        probe.scan.side_effect = RuntimeError("boom")
        service = MediaJobService(JobDeps(probe, None, None, threading.RLock()))
        with mock.patch("app.services.media_job_service.logger.warning"):
            started = service.start_scan(entries=[{"id": "att_a"}])
        deadline = time.time() + 3
        while time.time() < deadline:
            job = service.status(started["job_id"])
            if job.get("state") != "running":
                break
            time.sleep(0.02)
        self.assertEqual(job["state"], "error")
        self.assertIn("boom", job["error"])
        service._scans.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()
