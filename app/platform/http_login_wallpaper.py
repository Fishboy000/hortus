"""登录背景图的上传通道：只收图片，落 data/login_wallpapers。

与起始页壁纸分开的理由：起始页上传会按 keep 淘汰旧文件，登录图不能被顺手清掉；
登录背景图最终以绝对路径写进 garden.json 顶层 login_background。
流式落盘沿用 http_wallpaper 的三个纯工具，不复制整套读写逻辑。
"""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.config import CONFIG, data_path
from app.errors import INVALID_ARG
from app.platform.http_wallpaper import _length, _read_body, _reply

logger = logging.getLogger(__name__)

UPLOAD_LOGIN_WALLPAPER_PATH = "/upload/login-background"


def _validated_upload(handler) -> tuple[str, int] | None:
    """校验后缀与长度；不合法时已回错误信封，返回 None 让调用方收手。"""
    name = (parse_qs(urlparse(handler.path).query).get("name") or [""])[0]
    suffix = Path(name).suffix.lower()
    if suffix not in CONFIG["login_wallpaper_suffixes"]:
        _reply(handler, INVALID_ARG, "只支持图片文件", 415)
        return None
    length = _length(handler)
    limit = int(CONFIG["login_wallpaper_max_mb"]) * 1024 * 1024
    if length <= 0:
        _reply(handler, INVALID_ARG, "上传内容为空或缺少长度", 400)
        return None
    if length > limit:
        _reply(handler, INVALID_ARG,
               f"图片不能超过 {CONFIG['login_wallpaper_max_mb']} MB", 413)
        return None
    return suffix, length


def receive_login_wallpaper_upload(handler) -> None:
    """收一张图片、落到专用目录，回绝对路径供 auth_set_background 写库。"""
    handler.close_connection = True
    checked = _validated_upload(handler)
    if checked is None:
        return
    suffix, length = checked
    base = data_path("login_wallpapers_dir")
    temp = base / f".upload-{uuid.uuid4().hex}{suffix}"
    target = base / f"login_{uuid.uuid4().hex[:8]}{suffix}"
    try:
        base.mkdir(parents=True, exist_ok=True)
        _read_body(handler, temp, length)
        os.replace(temp, target)
        payload = {"ok": True, "data": {"path": str(target.resolve())}}
    except Exception as exc:                       # noqa: BLE001 - 转统一错误信封
        logger.exception("登录壁纸上传失败：%s", handler.path)
        payload = {"ok": False, "error": {"code": "UPLOAD_FAILED", "message": str(exc)}}
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:                            # 杀毒软件短暂占住，不该盖掉结果
            pass
    handler._send_json(payload)
