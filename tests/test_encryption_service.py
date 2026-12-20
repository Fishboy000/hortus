"""整库加密的服务层验收：设置 / 解锁 / 换密 / 单篇加密，以及各读写链路对密文的处理。

密码学本身在 test_crypto.py；这里守的是行为边界：锁定态不交密文、保存加密笔记重新加密、
搜索 / 统计 / 反链 / 图谱看不到密文、回收站快照保留密文、store.load 让数据密钥立刻作废。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.api.handlers.encryption import EncryptionApi
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import (
    ENCRYPTION_BAD_PASSWORD,
    ENCRYPTION_CONFIGURED,
    ENCRYPTION_LOCKED,
    ENCRYPTION_NOT_CONFIGURED,
    INVALID_ARG,
    AppError,
)
from app.services.encryption_service import EncryptionService
from app.services.graph_service import GraphService
from app.services.node_service import NodeService
from app.services.reference_service import ReferenceService
from app.services.search_service import SearchService
from app.services.trash_service import TrashService

PASSWORD = "主密码123"
GARDEN = {"nodes": [
    {"id": 1, "name": "隐私笔记", "type": "note", "order": 1},
    {"id": 2, "name": "公开笔记", "type": "note", "order": 2},
]}
CONTENTS = {"1": {"c": "机密内容，引用 [[公开笔记]]", "e": 0}, "2": {"c": "普通正文", "e": 0}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents_path = root / "node_contents.json"
        atomic_write(self.garden, json.loads(json.dumps(GARDEN)))
        atomic_write(self.contents_path, json.loads(json.dumps(CONTENTS)))
        self.store = GardenStore(self.garden, self.contents_path)
        self.store.load()
        self.node_repo = NodeRepo(self.store)
        self.content_repo = ContentRepo(self.store)
        self.enc = EncryptionService(self.node_repo, self.content_repo,
                                      iterations=500, min_password=6)
        self.store.on_reload = self.enc.lock          # 与 bootstrap 一致
        self.nodes = NodeService(self.node_repo, self.content_repo, None, self.enc)
        self.search = SearchService(self.node_repo, self.content_repo)
        self.refs = ReferenceService(self.node_repo, self.content_repo)
        self.graph = GraphService(self.node_repo, self.content_repo)
        self.trash = TrashService(self.node_repo, self.content_repo)

    def tearDown(self):
        self.tmp.cleanup()

    def raw_contents(self) -> dict:
        return json.loads(self.contents_path.read_text("utf-8"))

    def raw_garden(self) -> dict:
        return json.loads(self.garden.read_text("utf-8"))

    def disk_text(self, node_id: int) -> str:
        return self.raw_contents()[str(node_id)]["c"]


class TestPassword(Base):
    def test_status_before_setup(self):
        status = self.enc.status()
        self.assertFalse(status["configured"])
        self.assertFalse(status["unlocked"])
        self.assertEqual(status["encrypted_nodes"], 0)
        self.assertEqual(status["min_password"], 6)

    def test_setup_rejects_short_or_non_string(self):
        for bad in ("", "12345", None, 123):
            with self.assertRaises(AppError) as ctx:
                self.enc.setup(bad)
            self.assertEqual(ctx.exception.code, INVALID_ARG)

    def test_setup_writes_metadata_not_password(self):
        status = self.enc.setup("  " + PASSWORD + "  ")
        self.assertTrue(status["configured"])
        self.assertTrue(status["unlocked"])
        meta = self.raw_garden()["encryption"]
        self.assertEqual(meta["kdf"], "pbkdf2-sha256")
        self.assertNotIn(PASSWORD, self.garden.read_text("utf-8"))
        self.assertNotIn(PASSWORD, self.contents_path.read_text("utf-8"))

    def test_setup_twice_rejected(self):
        self.enc.setup(PASSWORD)
        with self.assertRaises(AppError) as ctx:
            self.enc.setup("另一个密码")
        self.assertEqual(ctx.exception.code, ENCRYPTION_CONFIGURED)

    def test_discard_unused_clears_only_empty_metadata(self):
        self.enc.setup(PASSWORD, with_recovery=True)
        self.assertIn("encryption", self.raw_garden())
        status = self.enc.discard_unused()
        self.assertFalse(status["configured"])
        self.assertFalse(status["unlocked"])
        self.assertNotIn("encryption", self.raw_garden())
        self.assertFalse(self.enc.status()["configured"])

    def test_discard_unused_rejects_any_cipher(self):
        self.enc.setup(PASSWORD)
        self.enc.encrypt_node(1)
        with self.assertRaises(AppError) as ctx:
            self.enc.discard_unused()
        self.assertEqual(ctx.exception.code, INVALID_ARG)
        self.assertTrue(self.enc.configured)

    def test_discard_unused_sees_orphan_content_record(self):
        self.enc.setup(PASSWORD)
        self.content_repo.save(2, "孤立密文", encrypted=True)
        with self.assertRaises(AppError) as ctx:
            self.enc.discard_unused()
        self.assertEqual(ctx.exception.code, INVALID_ARG)
        self.assertTrue(self.enc.configured)

    def test_unlock_and_lock(self):
        self.enc.setup(PASSWORD)
        self.enc.lock()
        self.assertFalse(self.enc.status()["unlocked"])
        with self.assertRaises(AppError) as ctx:
            self.enc.unlock("错的")
        self.assertEqual(ctx.exception.code, ENCRYPTION_BAD_PASSWORD)
        self.assertTrue(self.enc.unlock(PASSWORD)["unlocked"])

    def test_unlock_without_setup(self):
        with self.assertRaises(AppError) as ctx:
            self.enc.unlock(PASSWORD)
        self.assertEqual(ctx.exception.code, ENCRYPTION_NOT_CONFIGURED)

    def test_change_password_only_re_wraps_key(self):
        self.enc.setup(PASSWORD)
        token = self.content_repo.get(1)
        with self.assertRaises(AppError) as ctx:
            self.enc.change_password("错的", "新密码456")
        self.assertEqual(ctx.exception.code, ENCRYPTION_BAD_PASSWORD)
        self.enc.change_password(PASSWORD, "新密码456")
        self.assertEqual(self.content_repo.get(1), token)      # 正文一个字节都没动
        self.enc.lock()
        with self.assertRaises(AppError):
            self.enc.unlock(PASSWORD)                          # 旧密码失效
        self.assertTrue(self.enc.unlock("新密码456")["unlocked"])

    def test_store_reload_locks_session(self):
        self.enc.setup(PASSWORD)
        self.assertTrue(self.enc.unlocked)
        self.store.load()                    # 备份恢复 / 导回后的真实动作
        self.assertFalse(self.enc.unlocked)


class TestEncryptNode(Base):
    def setUp(self):
        super().setUp()
        self.enc.setup(PASSWORD)

    def test_encrypt_marks_node_and_ciphertext(self):
        result = self.enc.encrypt_node(1)
        self.assertTrue(result["changed"])
        node = self.node_repo.get(1)
        self.assertTrue(node.is_encrypted)
        self.assertEqual(self.raw_contents()["1"]["e"], 1)
        self.assertNotIn("机密内容", self.disk_text(1))
        self.assertTrue(self.raw_garden()["nodes"][0]["is_encrypted"])
        tree = {n["id"]: n for n in self.nodes.get_tree()}
        self.assertTrue(tree[1]["is_encrypted"])

    def test_encrypt_is_idempotent(self):
        self.enc.encrypt_node(1)
        self.assertFalse(self.enc.encrypt_node(1)["changed"])

    def test_encrypt_folder_allowed(self):
        # 这个库不分文件夹和笔记：文件夹也可以有自己的正文；加密只作用于这个节点，不递归子节点
        folder = self.nodes.create_node("文件夹", None, "folder")
        result = self.enc.encrypt_node(folder["id"])
        self.assertTrue(result["changed"])
        self.assertTrue(self.node_repo.get(folder["id"]).is_encrypted)
        self.assertIn(str(folder["id"]), self.raw_contents())

    def test_locked_detail_hides_content(self):
        self.enc.encrypt_node(1)
        self.enc.lock()
        detail = self.nodes.get_detail(1)
        self.assertTrue(detail["locked"])
        self.assertEqual(detail["content"], "")
        self.assertTrue(detail["node"]["is_encrypted"])

    def test_unlocked_detail_returns_plaintext(self):
        self.enc.encrypt_node(1)
        detail = self.nodes.get_detail(1)
        self.assertFalse(detail["locked"])
        self.assertEqual(detail["content"], CONTENTS["1"]["c"])

    def test_save_while_locked_rejected(self):
        self.enc.encrypt_node(1)
        self.enc.lock()
        before = self.disk_text(1)
        with self.assertRaises(AppError) as ctx:
            self.nodes.save_content(1, "偷偷改成明文")
        self.assertEqual(ctx.exception.code, ENCRYPTION_LOCKED)
        self.assertEqual(self.disk_text(1), before)

    def test_save_while_unlocked_stays_ciphertext(self):
        self.enc.encrypt_node(1)
        self.nodes.save_content(1, "新的机密内容")
        self.assertEqual(self.raw_contents()["1"]["e"], 1)
        self.assertNotIn("新的机密内容", self.disk_text(1))
        self.enc.lock()
        self.enc.unlock(PASSWORD)
        self.assertEqual(self.nodes.get_detail(1)["content"], "新的机密内容")

    def test_decrypt_restores_plaintext(self):
        self.enc.encrypt_node(1)
        self.assertTrue(self.enc.decrypt_node(1)["changed"])
        self.assertFalse(self.node_repo.get(1).is_encrypted)
        self.assertEqual(self.raw_contents()["1"]["e"], 0)
        self.assertEqual(self.content_repo.get(1), CONTENTS["1"]["c"])
        self.assertFalse(self.enc.decrypt_node(1)["changed"])

    def test_decrypt_repairs_flag_when_body_not_ciphertext(self):
        # 标记为加密、正文其实是明文（旧数据 / 中途崩溃）：只清标记，不毁正文
        self.node_repo.get(1).is_encrypted = True
        self.store.persist_nodes()
        self.assertTrue(self.enc.decrypt_node(1)["changed"])
        self.assertFalse(self.node_repo.get(1).is_encrypted)
        self.assertEqual(self.content_repo.get(1), CONTENTS["1"]["c"])


class TestEncryptSnapshots(Base):
    """加密前的滚动 .bak 里躺着明文，加密时必须一并换成密文。"""

    def setUp(self):
        super().setUp()
        self.enc.setup(PASSWORD)
        self.content_repo.save(2, "普通正文")           # 覆盖一次，留下含明文的 .bak

    def baks(self) -> list[Path]:
        return sorted(self.contents_path.parent.glob("node_contents.json.bak-*"))

    def test_encrypt_scrubs_plaintext_from_snapshots(self):
        self.assertTrue(self.baks())                    # 前置：写盘确实留了快照
        self.enc.encrypt_node(1)
        self.assertTrue(self.baks())                    # 清理不产生新快照、也不删快照
        for bak in self.baks():
            data = json.loads(bak.read_text("utf-8"))
            self.assertNotIn("机密内容", bak.read_text("utf-8"))
            self.assertEqual(data["1"]["e"], 1)
            self.assertEqual(data["2"]["c"], "普通正文")   # 别的节点不动

    def test_scrub_skips_missing_and_encrypted_records(self):
        self.enc.encrypt_node(1)
        token = self.disk_text(1)
        record = {"c": token, "e": 1}
        again = self.content_repo.scrub_encrypted_snapshots(1, record)
        self.assertEqual(again, 0)                      # 已是密文：无需写回
        self.assertEqual(self.content_repo.scrub_encrypted_snapshots(999, record), 0)

    def test_decrypt_after_scrub_still_readable(self):
        self.enc.encrypt_node(1)
        self.enc.decrypt_node(1)
        self.assertEqual(self.content_repo.get(1), CONTENTS["1"]["c"])


class TestHintAndRecovery(Base):
    """P1：提示语 + 恢复密钥（设置 / 救援 / 重设 / 换密保留）。"""

    def test_setup_with_hint_and_recovery(self):
        out = self.enc.setup(PASSWORD, hint="  老地方  ", with_recovery=True)
        code = out["recovery_code"]
        self.assertTrue(code)
        self.assertEqual(out["hint"], "老地方")
        self.assertTrue(out["has_recovery"])
        meta = self.raw_garden()["encryption"]
        self.assertEqual(meta["hint"], "老地方")
        self.assertIn("wrapped_key_recovery", meta)
        self.assertNotIn(code, self.garden.read_text("utf-8"))   # 明文码不落盘
        self.assertNotIn(code, self.enc.status().get("recovery_code", ""))

    def test_setup_without_recovery_has_no_code(self):
        out = self.enc.setup(PASSWORD)
        self.assertNotIn("recovery_code", out)
        self.assertFalse(out["has_recovery"])

    def test_hint_too_long_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.enc.setup(PASSWORD, hint="长" * 101)
        self.assertEqual(ctx.exception.code, INVALID_ARG)

    def test_recovery_unlock_and_reset(self):
        code = self.enc.setup(PASSWORD, with_recovery=True)["recovery_code"]
        self.enc.encrypt_node(1)
        self.enc.lock()
        with self.assertRaises(AppError) as ctx:
            self.enc.unlock_recovery("AAAA-BBBB-CCCC-DDDD-EEEE-FF")
        self.assertEqual(ctx.exception.code, ENCRYPTION_BAD_PASSWORD)
        out = self.enc.unlock_recovery(code.lower())             # 大小写 / 连字符归一
        self.assertTrue(out["unlocked"])
        self.assertTrue(out["recovery_pending"])
        self.assertEqual(self.nodes.get_detail(1)["content"], CONTENTS["1"]["c"])
        reset = self.enc.reset_password("新密码456")
        self.assertFalse(reset["recovery_pending"])
        new_code = reset["recovery_code"]
        self.assertNotEqual(new_code, code)
        self.enc.lock()
        with self.assertRaises(AppError):
            self.enc.unlock(PASSWORD)                            # 旧密码作废
        with self.assertRaises(AppError):
            self.enc.unlock_recovery(code)                       # 旧恢复码作废
        self.assertTrue(self.enc.unlock("新密码456")["unlocked"])
        self.assertTrue(self.enc.unlock_recovery(new_code)["unlocked"])

    def test_reset_requires_recovery_session(self):
        self.enc.setup(PASSWORD, with_recovery=True)
        with self.assertRaises(AppError) as ctx:
            self.enc.reset_password("新密码456")                 # 正常解锁态不许走重设
        self.assertEqual(ctx.exception.code, ENCRYPTION_LOCKED)

    def test_new_recovery_rotates_code_without_rewriting_content(self):
        code = self.enc.setup(PASSWORD, with_recovery=True)["recovery_code"]
        self.enc.encrypt_node(1)
        before = self.disk_text(1)                               # 密文
        out = self.enc.new_recovery()
        self.assertTrue(out["has_recovery"])
        self.assertNotEqual(out["recovery_code"], code)
        self.assertEqual(self.disk_text(1), before)              # 正文没有被重写
        self.enc.lock()
        with self.assertRaises(AppError):
            self.enc.unlock_recovery(code)                       # 旧码立即失效
        self.assertTrue(self.enc.unlock_recovery(out["recovery_code"])["unlocked"])

    def test_new_recovery_can_create_first_code(self):
        self.enc.setup(PASSWORD)                                 # 设置时没生成恢复码
        self.assertFalse(self.enc.status()["has_recovery"])
        out = self.enc.new_recovery()
        self.assertTrue(out["has_recovery"])
        self.enc.lock()
        self.assertTrue(self.enc.unlock_recovery(out["recovery_code"])["unlocked"])

    def test_new_recovery_requires_unlocked(self):
        self.enc.setup(PASSWORD, with_recovery=True)
        self.enc.lock()
        with self.assertRaises(AppError) as ctx:
            self.enc.new_recovery()
        self.assertEqual(ctx.exception.code, ENCRYPTION_LOCKED)

    def test_unlock_recovery_without_config(self):
        with self.assertRaises(AppError) as ctx:
            self.enc.unlock_recovery("whatever")
        self.assertEqual(ctx.exception.code, ENCRYPTION_NOT_CONFIGURED)

    def test_recovery_not_configured_rejected(self):
        self.enc.setup(PASSWORD)                                 # 没生成恢复码
        with self.assertRaises(AppError) as ctx:
            self.enc.unlock_recovery("AAAA-BBBB-CCCC-DDDD-EEEE-FF")
        self.assertEqual(ctx.exception.code, ENCRYPTION_BAD_PASSWORD)

    def test_change_password_keeps_hint_and_recovery(self):
        code = self.enc.setup(PASSWORD, hint="提示", with_recovery=True)["recovery_code"]
        self.enc.change_password(PASSWORD, "新密码456")
        status = self.enc.status()
        self.assertEqual(status["hint"], "提示")
        self.assertTrue(status["has_recovery"])
        self.enc.lock()
        self.assertTrue(self.enc.unlock_recovery(code)["unlocked"])   # 换密后恢复码仍有效

    def test_set_hint_requires_unlock(self):
        self.enc.setup(PASSWORD)
        self.enc.lock()
        with self.assertRaises(AppError) as ctx:
            self.enc.set_hint("偷偷改")
        self.assertEqual(ctx.exception.code, ENCRYPTION_LOCKED)
        self.enc.unlock(PASSWORD)
        self.assertEqual(self.enc.set_hint("新提示")["hint"], "新提示")
        self.assertEqual(self.enc.set_hint("")["hint"], "")


class TestIndexesExcludeCiphertext(Base):
    def setUp(self):
        super().setUp()
        self.enc.setup(PASSWORD)
        self.enc.encrypt_node(1)

    def test_all_texts_skips_ciphertext(self):
        texts = self.content_repo.all_texts()
        self.assertNotIn(1, texts)
        self.assertEqual(texts[2], "普通正文")

    def test_search_by_name_still_works(self):
        hits = self.search.query("隐私")
        self.assertEqual([h["id"] for h in hits], [1])
        self.assertEqual(hits[0]["matched_in"], "name")

    def test_search_does_not_match_ciphertext(self):
        self.assertEqual(self.search.query("机密内容"), [])
        # 密文里的 [[公开笔记]] 不算正文命中；节点 2 自己按名字命中仍在
        hits = self.search.query("公开笔记")
        self.assertEqual([(h["id"], h["matched_in"]) for h in hits], [(2, "name")])

    def test_stats_ignore_encrypted_body(self):
        stats = self.nodes.get_stats()
        self.assertEqual(stats["content_nodes"], 1)
        self.assertEqual(stats["chars"], len("普通正文"))

    def test_outlinks_and_backlinks_skip_ciphertext(self):
        self.assertEqual(self.refs.outlinks(1)["total"], 0)
        backlinks = self.refs.backlinks(2)
        self.assertEqual(backlinks["total"], 0)

    def test_graph_marks_encrypted_without_content(self):
        data = self.graph.build()
        item = next(n for n in data["nodes"] if n["id"] == 1)
        self.assertTrue(item["is_encrypted"])
        self.assertTrue(item["has_content"])
        self.assertNotIn("content", item)
        self.assertEqual(data["stats"]["reference"], 0)     # 密文里的 [[链接]] 不计


class TestTrash(Base):
    def setUp(self):
        super().setUp()
        self.enc.setup(PASSWORD)
        self.enc.encrypt_node(1)
        self.token = self.disk_text(1)

    def test_snapshot_keeps_ciphertext_and_list_hides_it(self):
        self.nodes.delete_node(1)
        snapshot = self.raw_garden()["trash"][0]
        self.assertEqual(snapshot["items"][0]["content"], self.token)
        listed = self.trash.list_entries()["items"][0]
        self.assertTrue(listed["is_encrypted"])
        self.assertEqual(listed["snippet"], "")
        self.assertEqual(listed["content_len"], 0)
        self.assertEqual(self.trash.detail(0)["content"], "")

    def test_restore_keeps_encrypted_flag(self):
        self.nodes.delete_node(1)
        self.trash.restore(0)
        self.assertTrue(self.node_repo.get(1).is_encrypted)
        self.assertEqual(self.raw_contents()["1"]["e"], 1)
        self.assertEqual(self.disk_text(1), self.token)
        self.enc.lock()
        self.assertTrue(self.nodes.get_detail(1)["locked"])
        self.enc.unlock(PASSWORD)
        self.assertEqual(self.nodes.get_detail(1)["content"], CONTENTS["1"]["c"])


class TestHandler(Base):
    def test_envelope(self):
        api = EncryptionApi(self.enc)
        self.assertEqual(api.status({}), {"ok": True, "data": {
            "configured": False, "unlocked": False,
            "encrypted_nodes": 0, "min_password": 6,
            "hint": "", "has_recovery": False, "recovery_pending": False}})
        bad = api.encrypt_node({"id": 1})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], ENCRYPTION_NOT_CONFIGURED)
        self.assertTrue(api.setup({"password": PASSWORD})["ok"])
        wrong = api.unlock({"password": "错的"})
        self.assertEqual(wrong["error"]["code"], ENCRYPTION_BAD_PASSWORD)
        fresh = api.new_recovery({})
        self.assertTrue(fresh["ok"])
        self.assertTrue(fresh["data"]["recovery_code"])


if __name__ == "__main__":
    unittest.main()
