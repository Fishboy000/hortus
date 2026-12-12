"""登录门禁：密码校验 + 登录背景图。

存储优先级：`password_hash`（PBKDF2 串）→ `password`（旧软件明文）→ 初始密码。

旧库只有明文 `password`，一次成功登录后**尽量**升级成哈希并删除明文；写盘失败只
记警告、明文保留到下次登录（升级不是登录的前置条件）。登录门禁平时只读，这是它
唯一的写路径，且只在旧数据上触发。校验口径保持旧软件三处一致：
输入先 `.strip()`、存储的明文值不 strip（尊重改密时写进去的原值）、缺失 / 空串 /
非字符串按初始密码 "123456" 兜底（旧软件 AppConfig.DEFAULT_PASSWORD）。

DEFAULT_PASSWORD 是兼容值不是配置项：改了就等于把别人的初始密码改掉。

设置页「登录」的改密、换壁纸与门禁开关也落在这个域：写入统一经 NodeRepo
一次落盘，口令只写哈希、壁纸文件只认专用目录下的真实图片。门禁关掉时
顶层 login_disabled=true，启动直接放行；口令本体不删，随时能开回来。
"""

from __future__ import annotations

import base64
import io
import logging
from pathlib import Path

from app.config import CONFIG, data_path
from app.core import passwords
from app.errors import invalid_arg

logger = logging.getLogger(__name__)

DEFAULT_PASSWORD = "123456"
WALLPAPER_MAX_EDGE = 1920          # 传给前端的壁纸最长边，再大对登录窗没有意义
WALLPAPER_QUALITY = 85
WALLPAPER_RAW_BYTES = 6 * 1024 * 1024   # 没有 Pillow 时原样传的上限（本机壁纸 4.3MB）
WALLPAPER_MAX_CHARS = 8 * 1024 * 1024   # base64 后的上限，超了就退回渐变


def disable_login_for_unconfigured_library(store) -> None:
    """没有口令、也没有改过门禁的库默认免登录。

    早期 0.2.0 的空库也可能没有 password/password_hash，升级后不能被默认口令
    123456 再挡一次。用户后来在设置里启用门禁会删掉 login_disabled，但保留
    login_default_migrated，避免下一次启动又被这里自动关掉。
    """
    raw = store.raw
    if raw.get("login_disabled") is True or raw.get("login_default_migrated") is True:
        return
    hashed = raw.get("password_hash")
    saved = raw.get("password")
    if ((isinstance(hashed, str) and hashed)
            or (isinstance(saved, str) and saved)):
        return
    raw["login_disabled"] = True
    raw["login_default_migrated"] = True
    store.persist_nodes()


_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif"}


def _checked_new_password(value) -> str:
    """新密码的输入闸门：先过这一道，无效请求一个字节都不写。"""
    given = value.strip() if isinstance(value, str) else ""
    minimum = int(CONFIG["login_min_password"])
    if not given:
        raise invalid_arg("新密码不能为空")
    if len(given) < minimum:
        raise invalid_arg(f"新密码至少 {minimum} 位")
    return given


def _background_target(path) -> Path | None:
    """把前端给的路径锁在登录壁纸目录内；空串表示清除。"""
    if path is None:
        path = ""
    if not isinstance(path, str):
        raise invalid_arg("背景图路径必须是字符串")
    if not path:
        return None
    base = data_path("login_wallpapers_dir").resolve()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = base / candidate
    target = candidate.resolve()
    if base not in target.parents or not target.is_file():
        raise invalid_arg("背景图文件不存在")
    if target.suffix.lower() not in CONFIG["login_wallpaper_suffixes"]:
        raise invalid_arg("只支持图片文件")
    return target


class AuthService:
    """garden.json 顶层的 password_hash / password / login_background 与
    login_disabled 是登录门禁的输入。写路径有四条：旧明文升级、设置页改密、
    设置页换壁纸、门禁开关；都经 NodeRepo 一次落盘，口令只写哈希。"""

    def __init__(self, repo):
        self._repo = repo

    def check(self, password) -> dict:
        # 门禁关掉时直接放行，也不走 _verify：别让一次校验顺带把旧明文升级写盘。
        if self._repo.raw.get("login_disabled") is True:
            logger.info("登录校验：门禁已关闭，直接放行")
            return {"accepted": True}
        given = password.strip() if isinstance(password, str) else ""
        accepted, source = self._verify(given)
        # 只记结论和来源，绝不落口令本身（旧实现把 repr 写进日志，等于明文留档）
        logger.info("登录校验：%s（口令来源 %s）", "通过" if accepted else "拒绝", source)
        return {"accepted": accepted}

    def background(self) -> dict:
        """登录背景图 → data URI。任何一步失败都返回空串，前端退回渐变，不报错。"""
        path = self._wallpaper_path()
        if path is None:
            return {"uri": ""}
        return {"uri": self._encode(path)}

    def status(self) -> dict:
        """设置页只读状态：不回口令，也不回口令哈希。"""
        raw = self._repo.raw
        hashed = raw.get("password_hash")
        saved = raw.get("password")
        configured = ((isinstance(hashed, str) and hashed != "")
                      or (isinstance(saved, str) and saved != ""))
        return {
            "password_configured": configured,
            "min_password": int(CONFIG["login_min_password"]),
            "has_background": self._wallpaper_path() is not None,
            "disabled": raw.get("login_disabled") is True,
        }

    def set_disabled(self, disabled) -> dict:
        """开 / 关登录门禁。口令本体保留，重新启用后还是原来那把锁。"""
        if not isinstance(disabled, bool):
            raise invalid_arg("门禁开关必须是布尔值")
        self._repo.set_login_disabled(disabled)
        logger.info("登录门禁已%s", "关闭" if disabled else "启用")
        return {"disabled": disabled}

    def change_password(self, old_password, new_password) -> dict:
        """改登录密码。旧口令校验复用 _verify，新口令只写哈希、不落明文。"""
        given_new = _checked_new_password(new_password)
        # _verify 命中旧明文会当场升级并删明文，所以先留下它给快照脱敏用。
        saved = self._repo.raw.get("password")
        plaintext = saved if isinstance(saved, str) and saved else None
        given_old = old_password.strip() if isinstance(old_password, str) else ""
        accepted, source = self._verify(given_old)
        if not accepted:
            raise invalid_arg("原密码不正确")
        self._commit_password(given_new, plaintext, source)
        logger.info("登录密码已修改（旧口令来源 %s）", source)
        return {"changed": True}

    def _commit_password(self, given_new: str, plaintext: str | None, source: str) -> None:
        """写新哈希并脱敏旧快照；快照失败只记警告，不回滚已经改好的口令。"""
        record = passwords.hash_password(given_new)
        self._repo.set_login_password_hash(record)
        if source == "stored" and plaintext:
            try:
                self._repo.scrub_login_password_snapshots(plaintext, record)
            except Exception:                  # noqa: BLE001 - 快照脱敏失败不影响改密
                logger.warning("改密后快照脱敏失败，请检查 .bak 文件", exc_info=True)

    def set_background(self, path) -> dict:
        """设置 / 清除登录背景图。只认专用目录下的真实图片，顺带清掉旧图。"""
        keep = _background_target(path)
        self._repo.set_login_background(str(keep) if keep else "")
        self._prune_backgrounds(keep)
        return {"path": str(keep) if keep else ""}

    def _prune_backgrounds(self, keep: Path | None) -> None:
        """登录壁纸只留当前引用的那张；清理失败只记警告，不回滚配置。"""
        base = data_path("login_wallpapers_dir")
        if not base.is_dir():
            return
        for item in base.iterdir():
            if keep is not None and item.resolve() == keep:
                continue
            try:
                item.unlink()
            except OSError as exc:
                logger.warning("清理旧登录壁纸失败：%s（%s）", item, exc)

    # ------------------------------------------------------------ 内部
    def _verify(self, given: str) -> tuple[bool, str]:
        hashed = self._repo.raw.get("password_hash")
        if isinstance(hashed, str) and hashed != "":
            return bool(given) and passwords.verify(hashed, given), "hash"
        return self._verify_plaintext(given)

    def _verify_plaintext(self, given: str) -> tuple[bool, str]:
        saved = self._repo.raw.get("password")
        if not (isinstance(saved, str) and saved != ""):
            return bool(given) and given == DEFAULT_PASSWORD, "default"
        accepted = bool(given) and given == saved
        if accepted:
            self._upgrade(saved)
        return accepted, "stored"

    def _upgrade(self, plaintext: str) -> None:
        """旧明文 → 哈希；升级失败只记警告，这一回登录照常通过，下次再试。"""
        try:
            record = passwords.hash_password(plaintext)
            self._repo.set_login_password_hash(record)
            self._repo.scrub_login_password_snapshots(plaintext, record)
            logger.info("登录口令已升级为哈希")
        except Exception:                     # noqa: BLE001 - 写盘失败不能挡住登录
            logger.warning("登录口令升级失败，明文保留到下次登录", exc_info=True)

    def _wallpaper_path(self) -> Path | None:
        """旧软件把背景图存成绝对路径；相对路径按 legacy_data_dir 的父目录解析。"""
        raw = self._repo.raw.get("login_background")
        if not isinstance(raw, str) or not raw:
            return None
        path = Path(raw)
        if not path.is_absolute():
            path = Path(CONFIG["legacy_data_dir"]).parent / path
        return path if path.is_file() else None

    def _encode(self, path: Path) -> str:
        """优先缩图转 JPEG；没有 Pillow 或缩图失败时原样传（限 6MB），再不行退回渐变。"""
        b64 = self._via_pil(path)
        mime = "image/jpeg"
        if not b64:
            b64 = self._raw(path)
            mime = _MIME.get(path.suffix.lower(), "image/png")
        if not b64:
            return ""
        if len(b64) > WALLPAPER_MAX_CHARS:
            logger.info("登录背景图过大（%d KB），退回渐变", len(b64) // 1024)
            return ""
        return f"data:{mime};base64,{b64}"

    def _via_pil(self, path: Path) -> str:
        try:
            from PIL import Image
        except ImportError:                      # 没装 Pillow 走原始文件，不该因此登不了
            return ""
        try:
            with Image.open(path) as img:
                img.thumbnail((WALLPAPER_MAX_EDGE, WALLPAPER_MAX_EDGE))
                rgb = img.convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, "JPEG", quality=WALLPAPER_QUALITY, optimize=True)
            return base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception as exc:                  # noqa: BLE001 - 坏图不阻塞登录
            logger.warning("登录背景图缩图失败，改传原图：%s（%s）", path, exc)
            return ""

    def _raw(self, path: Path) -> str:
        try:
            if path.stat().st_size > WALLPAPER_RAW_BYTES:
                logger.info("登录背景图超过 %d MB，退回渐变", WALLPAPER_RAW_BYTES // 1048576)
                return ""
            return base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError as exc:
            logger.warning("登录背景图读取失败，退回渐变：%s（%s）", path, exc)
            return ""
