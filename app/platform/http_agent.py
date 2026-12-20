"""外部 agent 入口：`POST /agent/<接口名>`，比 `/api` 多一道口令。

为什么不直接用 `/api`：`/api` 的边界只有「Host 回环 + Origin 同站」（见 http_guard），
那是挡浏览器的；本机任意进程拿到 `127.0.0.1:<port>` 就能调。给 agent 的写入口必须
认口令，否则等于把写库权限开放给整台机器。

只放行白名单里的接口：
    agent_ping           连通性自检，不写盘
    agent_tree           读结构（先看清归到哪个 parent）：按层取，可按路径定位
    nodes_get            读单篇（写完回读确认）
    attachments_of       读某节点名下的附件（删附件前认 id）
    trash_list           读回收站（删完确认真进了回收站）
    notes_upsert         建一篇 + 写正文（一次调用，失败回滚）
    notes_attach         把一个本机文件导进指定节点的附件目录（可指定落地名）
    notes_delete         删节点：软删进回收站，可还原；dry_run 只报会删什么
    notes_detach         删附件：文件进系统回收站，记录与引用一并清

改名、移动、设置、批量、彻底删（purge）、清空回收站一律不在这里暴露——
外部调用只负责「加内容 / 删自己加错的东西」，删也只删到回收站为止。

请求体永远先读完再鉴权：HTTP/1.1 keep-alive 下留着未读的 body 会把下一条请求
解析成垃圾（同 _serve_api 的口径）。
"""

from __future__ import annotations

import json
import logging
from urllib.parse import urlparse

from app.config import CONFIG
from app.platform import agent_token

logger = logging.getLogger(__name__)

AGENT_PREFIX = "/agent/"

ALLOWED = frozenset({
    "agent_ping",
    "agent_tree",
    "nodes_get",
    "attachments_of",
    "trash_list",
    "notes_upsert",
    "notes_attach",
    "notes_delete",
    "notes_detach",
})


def serve_agent(handler) -> None:
    name = urlparse(handler.path).path[len(AGENT_PREFIX):].strip("/")
    raw = _read_body(handler)
    if raw is None:
        return                                   # 超限 / 读失败，已在内部回过错误
    if not _authorize(handler, name):
        return
    params = _parse_json(handler, raw)
    if params is None:
        return
    try:
        runner = getattr(handler.api, "invoke_agent", None)
        payload = (runner(name, params) if callable(runner)
                   else handler.api.invoke(name, params))
    except Exception as exc:                     # noqa: BLE001 - 兜底转信封
        logger.exception("agent 调用失败：%s", name)
        payload = {"ok": False, "error": {"code": "BAD_REQUEST", "message": str(exc)}}
    logger.info("agent 调用 %s → %s", name,
                "ok" if payload.get("ok") else payload.get("error", {}).get("code"))
    handler._send_json(payload)


def _authorize(handler, name: str) -> bool:
    """开关 → 口令 → 白名单；拒绝时已回信封，调用方只需 return。"""
    if not CONFIG.get("agent_enabled", True):
        _deny(handler, 403, "AGENT_DISABLED",
              "外部 agent 入口已关闭（config.agent_enabled = False）")
        return False
    if not agent_token.check(handler.headers.get(agent_token.HEADER)):
        logger.warning("agent 入口拒绝了无口令请求：%s", name or "(空接口名)")
        _deny(handler, 401, "AGENT_UNAUTHORIZED",
              f"缺少或错误的口令：请求头 {agent_token.HEADER}（见 data/agent_token.json）")
        return False
    if name not in ALLOWED:
        _deny(handler, 404, "NO_SUCH_AGENT_API", f"外部入口不开放的接口：{name or '(空)'}")
        return False
    return True


def _read_body(handler) -> bytes | None:
    ctype = (handler.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    if ctype != "application/json":
        _deny(handler, 415, "BAD_REQUEST", "接口请求必须使用 application/json")
        return None
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        _deny(handler, 400, "BAD_REQUEST", "Content-Length 不是整数")
        return None
    limit = CONFIG["agent_max_body_bytes"]
    if length < 0 or length > limit:
        handler.close_connection = True          # 不读这么大的 body，直接断开
        _deny(handler, 413, "PAYLOAD_TOO_LARGE", f"请求体超过 {limit} 字节")
        return None
    try:
        return handler.rfile.read(length) if length else b""
    except OSError as exc:
        logger.warning("agent 请求体读取失败：%s", exc)
        handler.close_connection = True
        return None


def _parse_json(handler, raw: bytes) -> dict | None:
    try:
        params = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError) as exc:
        _deny(handler, 400, "BAD_REQUEST", f"请求体不是合法 JSON：{exc}")
        return None
    if not isinstance(params, dict):
        _deny(handler, 400, "BAD_REQUEST", "请求体必须是 JSON 对象")
        return None
    return params


def _deny(handler, status: int, code: str, message: str) -> None:
    handler._send_json({"ok": False, "error": {"code": code, "message": message}}, status)