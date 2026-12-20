"""整库主密码：设置 / 解锁 / 锁定 / 单节点加密与解密。

状态只活在内存里：
- 磁盘上只有 garden.json 顶层 `encryption` 元数据（salt + 包裹后的数据密钥）；
- 派生出的数据密钥放在本对象，进程退出、窗口关闭、备份恢复 / 导回重读数据后
  一律回锁。**没有任何明文口令或密钥落盘**。

正文密文进 node_contents.json 的 `{"c": token, "e": 1}`；`Node.is_encrypted`
是给树 / 图谱 / 悬停卡看的标记。两处都写，任一处丢了都能从另一处发现不一致。

服务之间禁止互引（R3），所以本服务直接拿 NodeRepo / ContentRepo 干活；
节点读写侧的「加密节点保存前要重新加密」由 NodeService 注入本服务完成。
"""

from __future__ import annotations

import logging

from app.config import CONFIG
from app.core import crypto
from app.data.repository import ContentRepo, NodeRepo, now_str
from app.errors import (
    ENCRYPTION_BAD_PASSWORD,
    ENCRYPTION_CONFIGURED,
    ENCRYPTION_LOCKED,
    ENCRYPTION_NOT_CONFIGURED,
    AppError,
    invalid_arg,
)
from app.events import emit

logger = logging.getLogger(__name__)


class EncryptionService:
    def __init__(self, node_repo: NodeRepo, content_repo: ContentRepo,
                 iterations: int | None = None, min_password: int | None = None):
        self.nodes = node_repo
        self.contents = content_repo
        self.iterations = int(iterations or CONFIG["encryption_kdf_iterations"])
        self.min_password = int(min_password or CONFIG["encryption_min_password"])
        self._data_key: bytes | None = None
        self._via_recovery = False

    # ---------------- 状态 ----------------
    @property
    def configured(self) -> bool:
        return self._meta() is not None

    @property
    def unlocked(self) -> bool:
        return self._data_key is not None

    def status(self) -> dict:
        meta = self._meta() or {}
        return {
            "configured": self.configured,
            "unlocked": self.unlocked,
            "encrypted_nodes": sum(1 for n in self.nodes.all() if n.is_encrypted),
            "min_password": self.min_password,
            "hint": str(meta.get("hint") or ""),
            "has_recovery": bool(meta.get("wrapped_key_recovery")),
            "recovery_pending": self._via_recovery,
        }

    # ---------------- 主密码 ----------------
    def setup(self, password, hint: str = "", with_recovery: bool = False) -> dict:
        """首次设置主密码。已设置过时拒绝——换密码走 change_password。"""
        if self.configured:
            raise AppError(ENCRYPTION_CONFIGURED, "主密码已设置，如需更换请使用“修改主密码”")
        clean = self._clean_password(password)
        data_key = crypto.generate_data_key()
        meta = crypto.make_metadata(clean, data_key, self.iterations)
        hint = self._clean_hint(hint)
        if hint:
            meta["hint"] = hint
        code = ""
        if with_recovery:
            code = crypto.generate_recovery_code()
            salt, iterations, _ = crypto.parse_metadata(meta)
            meta["wrapped_key_recovery"] = crypto.wrap_recovery(
                data_key, code, salt, iterations)
        self._save_meta(meta)
        self._data_key = data_key
        self._via_recovery = False
        logger.info("已设置主密码，加密元数据写入 garden.json")
        self._changed()
        out = self.status()
        if code:
            out["recovery_code"] = code          # 只在生成这一次回传，落盘的只有包裹
        return out

    def unlock(self, password) -> dict:
        """校验主密码并把数据密钥装进内存。"""
        meta = self._require_meta()
        given = password.strip() if isinstance(password, str) else ""
        data_key = crypto.unwrap_data_key(given, meta)
        if data_key is None:
            logger.info("主密码解锁失败")
            raise AppError(ENCRYPTION_BAD_PASSWORD, "主密码不正确")
        self._data_key = data_key
        self._via_recovery = False
        logger.info("主密码已解锁")
        self._changed()
        return self.status()

    def unlock_recovery(self, code) -> dict:
        """恢复码解锁：忘密码时的救援通道。解开后必须重设主密码（reset_password）。"""
        meta = self._require_meta()
        data_key = crypto.unwrap_recovery(code, meta)
        if data_key is None:
            logger.info("恢复码解锁失败")
            raise AppError(ENCRYPTION_BAD_PASSWORD, "恢复密钥不正确")
        self._data_key = data_key
        self._via_recovery = True
        logger.info("已用恢复密钥解锁，等待重设主密码")
        self._changed()
        return self.status()

    def lock(self) -> dict:
        """丢弃内存里的数据密钥。重复调用无副作用。"""
        had_key = self._data_key is not None
        self._data_key = None
        self._via_recovery = False
        if had_key:
            logger.info("已锁定加密内容")
            self._changed()
        return self.status()

    def change_password(self, old_password, new_password) -> dict:
        """换主密码：只重新包裹数据密钥，不重写任何正文。

        必须沿用旧 salt：恢复码的包裹是用旧 salt 派生的 KEK 包的，
        换 salt 会让恢复码静默失效。提示语与恢复包裹原样保留。
        """
        meta = self._require_meta()
        old = old_password.strip() if isinstance(old_password, str) else ""
        data_key = crypto.unwrap_data_key(old, meta)
        if data_key is None:
            raise AppError(ENCRYPTION_BAD_PASSWORD, "原主密码不正确")
        clean = self._clean_password(new_password)
        salt, iterations, _ = crypto.parse_metadata(meta)
        fresh = crypto.make_metadata(clean, data_key, iterations, salt=salt)
        for key in ("hint", "wrapped_key_recovery"):
            if meta.get(key):
                fresh[key] = meta[key]
        self._save_meta(fresh)
        self._data_key = data_key
        logger.info("主密码已更换（正文未重写）")
        self._changed()
        return self.status()

    def reset_password(self, new_password) -> dict:
        """恢复码解锁后的重设：旧密码与旧恢复码一起作废，并发一把新恢复码。"""
        if not self._via_recovery:
            raise AppError(ENCRYPTION_LOCKED, "只有恢复密钥解锁后才能重设主密码")
        self._require_key()
        meta = self._require_meta()
        clean = self._clean_password(new_password)
        salt, iterations, _ = crypto.parse_metadata(meta)
        fresh = crypto.make_metadata(clean, self._data_key, iterations, salt=salt)
        if meta.get("hint"):
            fresh["hint"] = meta["hint"]
        code = crypto.generate_recovery_code()
        fresh["wrapped_key_recovery"] = crypto.wrap_recovery(
            self._data_key, code, salt, iterations)
        self._save_meta(fresh)
        self._via_recovery = False
        logger.info("恢复后已重设主密码，旧恢复码作废")
        self._changed()
        return {**self.status(), "recovery_code": code}

    def new_recovery(self) -> dict:
        """为已解锁的库补发 / 轮换恢复码；旧恢复码立即失效，正文不重写。"""
        self._require_key()
        meta = self._require_meta()
        salt, iterations, _ = crypto.parse_metadata(meta)
        code = crypto.generate_recovery_code()
        meta["wrapped_key_recovery"] = crypto.wrap_recovery(
            self._data_key, code, salt, iterations)
        self._save_meta(meta)
        logger.info("已生成新的恢复码")
        self._changed()
        return {**self.status(), "recovery_code": code}

    def discard_unused(self) -> dict:
        """清除没有任何加密内容时留下的主密码元数据。

        典型场景：测试或旧版本留下了一段 `encryption` 元数据，但全库没有
        加密节点；用户并不知道这串密码，设置页就会卡在「已设置」。
        只要还有任何密文就拒绝，避免把真正受保护的库清空。
        """
        has_cipher = any(
            isinstance(rec, dict) and str(rec.get("e")) in ("1", "True", "true")
            for rec in (self.contents.store.contents or {}).values()
        )
        if has_cipher or any(node.is_encrypted for node in self.nodes.all()):
            raise invalid_arg("还有加密内容，不能清除主密码")
        raw = self.nodes.store.raw
        if raw.pop("encryption", None) is None:
            return self.status()
        self.nodes.store.persist_nodes()
        self._data_key = None
        self._via_recovery = False
        logger.info("已清除未使用的加密设置")
        self._changed()
        return self.status()

    def set_hint(self, hint) -> dict:
        """改提示语：明文存元数据，只帮记忆不泄密，须解锁态。"""
        self._require_key()
        meta = self._require_meta()
        meta["hint"] = self._clean_hint(hint)
        self._save_meta(meta)
        self._changed()
        return self.status()

    # ---------------- 正文加解密 ----------------
    def encrypt(self, text: str) -> str:
        return crypto.encrypt_text(self._require_key(), text)

    def decrypt(self, token: str) -> str:
        return crypto.decrypt_text(self._require_key(), token)

    def encrypt_node(self, node_id: int) -> dict:
        """把节点的正文转成密文。只加密这个节点自己的正文，不递归子节点。"""
        self._require_key()
        node = self.nodes.get(node_id)
        if node.is_encrypted:
            return {"id": node.id, "changed": False}
        token = self.encrypt(self.contents.get(node.id))
        self.contents.save(node.id, token, encrypted=True)
        try:
            self.contents.scrub_encrypted_snapshots(node.id, {"c": token, "e": 1})
        except Exception:                     # noqa: BLE001 - 快照清理失败不挡加密本身
            logger.warning("加密后清理旧快照失败：节点 %s", node.id, exc_info=True)
        self._flag(node, True)
        logger.info("节点 %s 已加密", node.id)
        return {"id": node.id, "changed": True}

    def decrypt_node(self, node_id: int) -> dict:
        """把一个节点恢复成明文。标记与数据不一致时只修标记，不动正文。"""
        self._require_key()
        node = self.nodes.get(node_id)
        if not node.is_encrypted:
            return {"id": node.id, "changed": False}
        token, is_cipher = self.contents.get_record(node.id)
        text = self.decrypt(token) if is_cipher else token
        self.contents.save(node.id, text, encrypted=False)
        self._flag(node, False)
        logger.info("节点 %s 已解密", node.id)
        return {"id": node.id, "changed": True}

    # ---------------- 内部 ----------------
    def _meta(self) -> dict | None:
        meta = self.nodes.raw.get("encryption")
        return meta if isinstance(meta, dict) and meta else None

    def _require_meta(self) -> dict:
        meta = self._meta()
        if meta is None:
            raise AppError(ENCRYPTION_NOT_CONFIGURED, "还没有设置主密码")
        return meta

    def _save_meta(self, meta: dict) -> None:
        self.nodes.store.raw["encryption"] = meta
        self.nodes.store.persist_nodes()

    def _require_key(self) -> bytes:
        self._require_meta()
        if self._data_key is None:
            raise AppError(ENCRYPTION_LOCKED, "加密内容已锁定，请先输入主密码解锁")
        return self._data_key

    def _flag(self, node, encrypted: bool) -> None:
        node.is_encrypted = encrypted
        node.updated_at = now_str()
        self.nodes.store.persist_nodes()
        emit("node:updated", {"id": node.id})
        emit("tree:reloaded", {})
        self._changed()

    def _changed(self) -> None:
        emit("encryption:changed", self.status())

    def _clean_password(self, password) -> str:
        value = password.strip() if isinstance(password, str) else ""
        if len(value) < self.min_password:
            raise invalid_arg(f"主密码至少 {self.min_password} 位")
        return value

    @staticmethod
    def _clean_hint(hint) -> str:
        value = hint.strip() if isinstance(hint, str) else ""
        if len(value) > 100:
            raise invalid_arg("密码提示语最多 100 字")
        return value
