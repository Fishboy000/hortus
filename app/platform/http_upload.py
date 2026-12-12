"""浏览器拖入附件的上传通道。

浏览器只给 File 字节、拿不到真实路径，所以先流式落系统临时文件，再交给
attachments_import_upload 搬进节点附件目录（不用 base64 塞 JSON）。临时文件
由导入服务的 move_file 消化，跨盘时它会降级成「复制 + 校验 + 删原」。
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.config import CONFIG

logger = logging.getLogger(__name__)

UPLOAD_ATTACH_PATH = "/upload/attachment"
UPLOAD_CHUNK = 1 << 20


def _upload_error(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def _content_length(handler) -> int:
    """返回 -1 表示这条请求没有可用的长度；**0 是合法的空文件**。

    0 字节文件在笔记里是正常存在物（刚建的空文件、被清空过的日志）。以前把 0
    也当成「没带内容」拒掉，拖这种文件进来只会看到「上传内容为空」——而
    import_upload 本身完全接受空文件，卡在了这道门。
    """
    raw = handler.headers.get("Content-Length")
    if raw is None:
        return -1                                  # 分块传输 / 根本没写长度
    try:
        value = int(raw)
    except ValueError:
        return -1
    return value if value >= 0 else -1


def _reject_empty(handler, node_id: str, name: str) -> None:
    """以前这条是静默退回的：前端只看到一句空内容，后端一个字节不留，
    事后分不清「请求根本没发」和「发了但没带长度」。把原始头全记下来。"""
    logger.warning("附件上传被拒：请求没有可用长度（node=%s name=%s cl=%r te=%r ct=%r）",
                   node_id, name, handler.headers.get("Content-Length"),
                   handler.headers.get("Transfer-Encoding"),
                   handler.headers.get("Content-Type"))
    handler._send_json(_upload_error("BAD_REQUEST", "上传请求没有内容长度"))


def _log_result(label: str, node_id: str, size: int, payload) -> None:
    ok = isinstance(payload, dict) and payload.get("ok") is True
    logger.info("附件上传：%s → 节点 %s，%d 字节，%s",
                label, node_id, size, "成功" if ok else "被拒")


def _quiet_unlink(path: Path) -> None:
    """临时文件清不掉不该盖掉真正的结果（Windows 上被杀毒扫描短暂占住很常见）。"""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def receive_upload(handler) -> None:
    """在 HTTP 处理器的线程里收完一条上传请求并回信封。

    只依赖处理器的 headers/rfile/path/api/_send_json，不碰静态文件那套逻辑。
    """
    handler.close_connection = True
    query = parse_qs(urlparse(handler.path).query)
    node_id = (query.get("node_id") or [""])[0]
    name = (query.get("name") or [""])[0]
    length = _content_length(handler)
    if length < 0:
        _reject_empty(handler, node_id, name)
        return
    fd, temp_name = tempfile.mkstemp(prefix=CONFIG["upload_temp_prefix"],
                                     suffix=CONFIG["upload_temp_suffix"])
    os.close(fd)
    temp = Path(temp_name)
    try:
        _read_body(handler, temp, length)
        size = temp.stat().st_size
        payload = handler.api.invoke("attachments_import_upload",
                                     {"node_id": node_id, "temp": str(temp), "name": name})
        _log_result(name or temp.name, node_id, size, payload)
    except Exception as exc:                       # noqa: BLE001 - 转错误信封
        logger.exception("附件上传失败：%s", name)
        payload = _upload_error("UPLOAD_FAILED", str(exc))
    finally:
        _quiet_unlink(temp)
    handler._send_json(payload)


def _read_body(handler, temp: Path, length: int) -> None:
    with temp.open("wb") as out:
        left = length
        while left > 0:
            chunk = handler.rfile.read(min(left, UPLOAD_CHUNK))
            if not chunk:
                raise OSError("上传中断：收到的字节少于 Content-Length")
            out.write(chunk)
            left -= len(chunk)
