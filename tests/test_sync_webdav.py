"""WebDAV 传输层（app/core/sync_webdav.py）对本地 WebDAV 替身的单测：基本操作、鉴权、重试、地址规范化。"""
from __future__ import annotations

import unittest
from unittest import mock

from app.core import sync_webdav as webdav_mod
from app.core.sync_webdav import (
    AUTH_FAILED, WebDAVClient, normalize_base_url, _parse_multistatus,
)
from app.errors import AppError
from tests.sync_fakes import LocalDavServer


class TestBaseUrl(unittest.TestCase):
    def test_normalize_adds_scheme_and_slash(self):
        self.assertEqual(normalize_base_url("dav.jianguoyun.com/dav"), "https://dav.jianguoyun.com/dav/")
        self.assertEqual(normalize_base_url(" http://127.0.0.1:8787/dav "), "http://127.0.0.1:8787/dav/")
        self.assertEqual(normalize_base_url("https://x.test"), "https://x.test/")

    def test_normalize_rejects_garbage(self):
        for bad in ("", "   ", "ftp://x/y", "not a url:::"):
            with self.assertRaises(AppError):
                normalize_base_url(bad)

    def test_normalize_percent_encodes_non_ascii_path(self):
        self.assertEqual(
            normalize_base_url("https://dav.jianguoyun.com/dav/我的坚果云"),
            "https://dav.jianguoyun.com/dav/%E6%88%91%E7%9A%84%E5%9D%9A%E6%9E%9C%E4%BA%91/")
        self.assertEqual(normalize_base_url("https://x.test/a%20b/"), "https://x.test/a%20b/")


class TestWebDAVAgainstLocalServer(unittest.TestCase):
    def setUp(self):
        self.dav = LocalDavServer(username="alice", password="app-pass")
        self.dav.start()
        self.client = WebDAVClient(self.dav.url, "alice", "app-pass")
        self.client.timeout = 5

    def tearDown(self):
        self.dav.stop()

    def test_put_get_list_delete_roundtrip(self):
        self.client.put("hortus-sync/devices/dev1/000000000001-abc.bin", b"hello-dav")
        self.assertEqual(self.client.get("hortus-sync/devices/dev1/000000000001-abc.bin"), b"hello-dav")
        entries = self.client.list_dir("hortus-sync/devices/dev1")
        self.assertIsNotNone(entries)
        self.assertEqual([(e.name, e.is_dir, e.size) for e in entries],
                         [("000000000001-abc.bin", False, 9)])
        top = self.client.list_dir("hortus-sync/devices")
        self.assertEqual([(e.name, e.is_dir) for e in top], [("dev1", True)])
        self.client.delete("hortus-sync/devices/dev1/000000000001-abc.bin")
        self.assertIsNone(self.client.get("hortus-sync/devices/dev1/000000000001-abc.bin"))
        self.assertEqual(self.client.list_dir("hortus-sync/devices/dev1"), [])
        self.assertIsNone(self.client.list_dir("no-such-dir"))

    def test_put_overwrites_and_ensure_dir_is_idempotent(self):
        self.client.put("a/b/c.bin", b"one")
        self.client.put("a/b/c.bin", b"two-longer")
        self.client.ensure_dir("a/b")
        self.assertEqual(self.client.get("a/b/c.bin"), b"two-longer")

    def test_delete_missing_is_noop(self):
        self.client.delete("never/existed.bin")

    def test_missing_parent_409_is_treated_as_missing(self):
        # 坚果云父目录不存在时 GET/PROPFIND 返回 409（而不是 404）
        self.assertIsNone(self.client.get("ghost-dir/meta.json"))
        self.assertIsNone(self.client.list_dir("ghost-dir/data/devices"))
        self.client.delete("ghost-dir/meta.json")

    def test_unicode_base_url_roundtrip(self):
        (self.dav.root / "我的坚果云").mkdir()
        client = WebDAVClient(self.dav.url + "我的坚果云/", "alice", "app-pass")
        client.timeout = 5
        client.put("hortus-sync/a.bin", b"ok")
        self.assertEqual(client.get("hortus-sync/a.bin"), b"ok")

    def test_wrong_password_raises_auth_failed_without_retry(self):
        bad = WebDAVClient(self.dav.url, "alice", "wrong")
        before = len(self.dav.log)
        with self.assertRaises(AppError) as ctx:
            bad.get("hortus-sync/meta.json")
        self.assertEqual(ctx.exception.code, AUTH_FAILED)
        kinds = [m for m, _p, _s in self.dav.log[before:]]
        self.assertEqual(kinds, ["GET"])

    def test_transient_503_is_retried(self):
        with mock.patch.object(webdav_mod, "RETRY_DELAYS", (0, 0, 0)):
            self.dav.failures["PUT"] = 2
            self.client.ensure_dir("d")
            self.dav.failures["PUT"] = 2
            self.client.put("d/x.bin", b"payload")
        self.assertEqual(self.client.get("d/x.bin"), b"payload")
        puts = [s for m, _p, s in self.dav.log if m == "PUT"]
        self.assertEqual(puts, [503, 503, 201])

    def test_persistent_503_gives_network_style_error(self):
        with mock.patch.object(webdav_mod, "RETRY_DELAYS", (0, 0, 0)):
            self.dav.failures["GET"] = 10
            with self.assertRaises(AppError) as ctx:
                self.client.get("x.bin")
        self.assertEqual(ctx.exception.code, "CLOUD_HTTP_FAILED")
        self.assertEqual(len([1 for m, _p, _s in self.dav.log if m == "GET"]), 4)

    def test_truncated_get_response_is_retried(self):
        self.client.put("x.bin", b"0123456789" * 100)
        self.dav.truncate_gets = 1
        with mock.patch.object(webdav_mod, "RETRY_DELAYS", (0, 0, 0)):
            self.assertEqual(self.client.get("x.bin"), b"0123456789" * 100)
        self.assertEqual(self.dav.truncate_gets, 0)
        self.assertEqual(len([1 for m, _p, _s in self.dav.log if m == "GET"]), 2)


class TestMultistatusParse(unittest.TestCase):
    def test_skips_self_and_non_200_propstat(self):
        xml = (
            '<d:multistatus xmlns:d="DAV:">'
            '<d:response><d:href>/dav/dir/</d:href><d:propstat><d:prop>'
            '<d:resourcetype><d:collection/></d:resourcetype></d:prop>'
            '<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>'
            '<d:response><d:href>/dav/dir/a%20b.bin</d:href><d:propstat><d:prop>'
            '<d:resourcetype/><d:getcontentlength>12</d:getcontentlength></d:prop>'
            '<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>'
            '<d:response><d:href>/dav/dir/ghost</d:href><d:propstat><d:prop/>'
            '<d:status>HTTP/1.1 404 Not Found</d:status></d:propstat></d:response>'
            '</d:multistatus>'
        ).encode("utf-8")

        entries = _parse_multistatus(xml, "/dav/dir")
        self.assertEqual([(e.name, e.is_dir, e.size) for e in entries],
                         [("a b.bin", False, 12), ("ghost", False, 0)])


if __name__ == "__main__":
    unittest.main()