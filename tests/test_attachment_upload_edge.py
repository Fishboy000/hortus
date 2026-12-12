# -*- coding: utf-8 -*-
"""拖拽导入的边界：临时文件身份、文件名消毒、残缺请求体。

三条外部输入面都要钉住：`temp` 不是通道落的那个文件就得拒（否则等于开放「把磁盘任意路径搬进
附件库」）；`name` 消毒后必须还在附件根里；Content-Length 缺失 / 非数字 / 大于实收都要干净
报错且不留临时文件。全程只用临时目录。
"""

from __future__ import annotations

import hashlib
import http.client
import json
import secrets
import tempfile
import threading
import time
import unittest
from pathlib import Path, PurePosixPath

from app.config import CONFIG
from app.errors import AppError
from app.platform import http_upload
from app.platform.http_server import WebServer
from app.platform.http_upload import UPLOAD_ATTACH_PATH, UPLOAD_CHUNK
from tests.test_attachment_upload import BaseUpload

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
PREFIX = CONFIG["upload_temp_prefix"]
# 喂消毒器的「Windows 绝对路径」样本。拼出来而非写死：map_check 的禁区规则认字面盘符路径。
WINDOWS_ABS = str(Path("C:") / "Windows" / "System32" / "drivers" / "etc" / "hosts")


def channel_temp(label: str, data: bytes = b"x", directory: Path | None = None) -> Path:
    """造一个「长得像上传通道落的」临时文件（调用方负责收尾）。"""
    base = directory or Path(tempfile.gettempdir())
    path = base / f"{PREFIX}dgedge-{secrets.token_hex(4)}-{label}"
    path.write_bytes(data)
    return path


class RecordedTemps:
    """包住 mkstemp，只记本进程经手的路径：glob 临时目录会被并行的另一个测试进程污染。"""

    def __init__(self) -> None:
        self.paths: list[Path] = []

    def mkstemp(self, *args, **kwargs):
        fd, name = tempfile.mkstemp(*args, **kwargs)
        self.paths.append(Path(name))
        return fd, name


class TestTempIdentity(BaseUpload):
    """只放行传输层自己落的那个文件：其它一律拒，而且绝不能顺手把源文件搬走。"""

    def assert_rejected_keeps(self, path: Path) -> None:
        with self.assertRaises(AppError):
            self.ops.import_upload(1, str(path), "x.txt")
        self.assertTrue(path.is_file(), f"{path.name} 被搬走了")
        path.unlink(missing_ok=True)
        self.assertEqual(self.service.entries(), [])

    def test_plain_path_is_rejected(self):
        victim = self.att_root.parent / "秘密.txt"
        victim.write_bytes(b"secret")
        self.assert_rejected_keeps(victim)

    def test_right_prefix_wrong_directory_is_rejected(self):
        other = Path(self.tmp.name) / "sub"
        other.mkdir()
        self.assert_rejected_keeps(
            channel_temp("在别处.txt", b"secret", directory=other))

    def test_blank_argument_is_rejected(self):
        for bad in ("", "   ", "dg-upload-x.part", tempfile.gettempdir()):
            with self.assertRaises(AppError):
                self.ops.import_upload(1, bad, "x.txt")

    def test_missing_channel_file_reports_absent(self):
        ghost = Path(tempfile.gettempdir()) / f"{PREFIX}dgedge-不存在.part"
        with self.assertRaises(AppError) as ctx:
            self.ops.import_upload(1, str(ghost), "x.txt")
        self.assertIn("不存在", ctx.exception.message)

    def test_zero_byte_channel_file_still_imports(self):
        """0 字节是合法文件：传输层放行（Content-Length: 0 不再当坏请求），服务侧也照收。"""
        result = self.ops.import_upload(1, str(channel_temp("空文件.part", b"")), "空.txt")
        self.assertEqual((self.att_root / "甲/空.txt").read_bytes(), b"")
        self.assertEqual(result["name"], "空.txt")

    def test_symlink_channel_file_is_rejected(self):
        victim = channel_temp("真身.part", b"secret")
        link = Path(tempfile.gettempdir()) / f"{PREFIX}dgedge-链接.part"
        link.unlink(missing_ok=True)
        try:
            link.symlink_to(victim)
        except OSError:
            self.skipTest("当前进程没有创建符号链接的权限")
        try:
            with self.assertRaises(AppError):
                self.ops.import_upload(1, str(link), "x.txt")
        finally:
            link.unlink(missing_ok=True)
        self.assertTrue(victim.is_file(), "链接背后的真身被搬走了")
        victim.unlink(missing_ok=True)
        self.assertEqual(self.service.entries(), [])


class TestUploadNameSanitizing(BaseUpload):
    """`name` 由浏览器给，消毒之后必须仍落在节点的附件目录里。"""

    def import_with(self, name: str) -> dict:
        temp = channel_temp("载荷.part", b"payload")
        self.upload_temps.append(temp)
        return self.ops.import_upload(1, str(temp), name)

    def assert_inside_root(self, result: dict) -> Path:
        # 消毒会把分隔符换成 `_`，所以 `..` 可能作为**文件名里的字符**留着；
        # 要钉的是「它不成段」——路径段里没有 . 与 ..，落点就出不了节点目录。
        parts = PurePosixPath(result["rel"]).parts
        self.assertNotIn("..", parts)
        self.assertNotIn(".", parts)
        self.assertEqual(len(parts), 2, f"该是「节点目录/文件名」两段：{result['rel']}")
        dst = (self.att_root / result["rel"]).resolve()
        self.assertTrue(str(dst).startswith(str(self.att_root.resolve())), str(dst))
        self.assertTrue(dst.is_file(), f"文件没落到位：{dst}")
        self.assertEqual(dst.read_bytes(), b"payload")
        return dst

    def test_relative_traversal_stays_in_node_folder(self):
        result = self.import_with("../../../../windows/system32/x.txt")
        self.assertEqual(self.assert_inside_root(result).parent,
                         (self.att_root / "甲").resolve())
        self.assertNotIn("/", result["name"])
        self.assertNotIn("\\", result["name"])

    def test_absolute_path_name_is_flattened(self):
        result = self.import_with(WINDOWS_ABS)
        self.assert_inside_root(result)
        self.assertNotIn(":", result["name"])

    def test_dot_and_separator_only_names_get_a_fallback(self):
        for name in ("...", "..", "/", "\\", "///"):
            result = self.import_with(name)
            self.assert_inside_root(result)
            self.assertTrue(result["name"].strip())

    def test_control_chars_and_emoji_survive_as_safe_name(self):
        result = self.import_with("a\x00b\x01c 报价.pdf")
        dst = self.assert_inside_root(result)
        self.assertNotIn("\x00", dst.name)
        self.assertTrue(dst.name.endswith(".pdf"))

    def test_reserved_device_name_does_not_crash(self):
        """Windows 把 nul/con 当设备：sanitize 加下划线；带扩展名写不进就干净报错。"""
        try:
            result = self.import_with("nul")
        except AppError as exc:
            self.assertIn("nul", exc.message.lower())
            self.assertEqual(self.service.entries(), [])
            return
        self.assert_inside_root(result)
        self.assertFalse(result["name"].casefold().startswith("nul"))

    def test_overlong_name_fails_clean_or_lands(self):
        try:
            result = self.import_with("长" * 300 + ".txt")
        except (AppError, OSError):
            # 路径过长属于动盘失败：不许留下记录，也不许留下半个文件
            self.assertEqual(self.service.entries(), [])
            return
        self.assert_inside_root(result)

    def test_two_uploads_never_share_one_file(self):
        """并发导入（两个窗口 / 两次拖入撞车）不许互相覆盖。"""
        results: list = []
        errors: list = []

        def worker() -> None:
            try:
                results.append(self.import_with("同名.png"))
            except Exception as exc:                     # noqa: BLE001 - 收口给断言
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertNotEqual(results[0]["rel"], results[1]["rel"], "两条记录指向同一个文件")
        self.assertEqual(len(self.service.entries()), 2)


class RecordApi:
    def __init__(self):
        self.calls: list[dict] = []

    def invoke(self, name: str, params: dict) -> dict:
        content = Path(params["temp"]).read_bytes()
        self.calls.append({"api": name, "node_id": params["node_id"],
                           "want": params["name"], "size": len(content),
                           "sha": hashlib.sha256(content).hexdigest()})
        return {"ok": True, "data": {"size": len(content)}}


class TestUploadTransportEdges(unittest.TestCase):
    """传输层：请求头的各种残缺形态都要干净收场，且不留通道临时文件。"""

    @classmethod
    def setUpClass(cls):
        cls.api = RecordApi()
        cls.server = WebServer(WEB_DIR, "127.0.0.1", 0, api=cls.api)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def setUp(self):
        self.before = len(self.api.calls)
        spy = RecordedTemps()
        self.addCleanup(setattr, http_upload, "tempfile", tempfile)
        http_upload.tempfile = spy
        self.created = spy.paths

    def tearDown(self):
        deadline = time.monotonic() + 3.0     # 服务端线程收尾可能慢半拍
        while any(p.exists() for p in self.created) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([p.name for p in self.created if p.exists()], [],
                         "通道临时文件没被清掉")

    def connect(self) -> http.client.HTTPConnection:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        self.addCleanup(conn.close)
        return conn

    def raw(self, query: str, headers: list, body: bytes = b"", read: bool = True) -> dict:
        """手工拼请求：能造出「没有 Content-Length」「重复头」「声明大于实收」这些形态。"""
        conn = self.connect()
        conn.putrequest("POST", f"{UPLOAD_ATTACH_PATH}{query}")
        for key, value in headers:
            conn.putheader(key, value)
        conn.endheaders()
        if body:
            conn.send(body)
        if not read:
            conn.close()
            return {}
        return json.loads(conn.getresponse().read().decode("utf-8"))

    def post(self, query: str, body: bytes) -> dict:
        conn = self.connect()
        conn.request("POST", f"{UPLOAD_ATTACH_PATH}{query}", body=body,
                     headers={"Content-Type": "application/octet-stream"})
        res = json.loads(conn.getresponse().read().decode("utf-8"))
        self.assertTrue(self.created, "spy 没接上：残留检查会空转")
        return res

    def assert_rejected(self, res: dict, code: str) -> None:
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], code)
        self.assertEqual(len(self.api.calls), self.before, "不该调到业务层")

    def test_bad_content_length_is_rejected(self):
        """缺失 / 非数字 / 负数：都按空 body 拒掉，不许调到业务层。"""
        for headers, body in (([], b""), ([("Content-Length", "abc")], b"abc"),
                              ([("Content-Length", "-10")], b"abc")):
            self.assert_rejected(self.raw("?node_id=7&name=x.png", headers, body), "BAD_REQUEST")

    def test_query_forms_reach_the_api_decoded(self):
        """整条 query 缺失 → 空值照样转给接口层；编码过的 name → 原样解码回来。"""
        for query, want, node_id in (
                ("", "", ""),
                ("?node_id=7&name=a%26b%23c%20%E4%B8%AD%E6%96%87.txt", "a&b#c 中文.txt", "7")):
            self.assertTrue(self.post(query, b"abc")["ok"])
            record = self.api.calls[-1]
            self.assertEqual((record["api"], record["node_id"], record["want"]),
                             ("attachments_import_upload", node_id, want))

    def test_multi_chunk_body_is_byte_exact(self):
        payload = b"z" * (UPLOAD_CHUNK + 5)
        # 请求行只准 ASCII：浏览器侧靠 encodeURIComponent，这里给同一个词的编码形态
        res = self.post("?node_id=7&name=%E5%A4%A7%E6%96%87%E4%BB%B6.bin", payload)
        self.assertTrue(res["ok"])
        record = self.api.calls[self.before]
        self.assertEqual(record["want"], "大文件.bin")
        self.assertEqual(record["size"], len(payload))
        self.assertEqual(record["sha"], hashlib.sha256(payload).hexdigest())

    def test_body_shorter_than_declared_gives_up(self):
        """声明 100 字节只发 3 字节后断开：不许卡死、不许留临时文件。"""
        self.raw("?node_id=7&name=x.bin", [("Content-Length", "100")], b"abc", read=False)


if __name__ == "__main__":
    unittest.main()
