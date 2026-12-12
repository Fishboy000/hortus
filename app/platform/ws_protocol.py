"""最小 RFC6455 服务端实现：握手 + 帧编解码。

为什么不引第三方库：
    1. 本项目传输层一直是 stdlib（`http.server`），不引 websockets/aiohttp 就不必把
       服务改成 asyncio 事件循环，主线程仍是"起服务 → 等信号 → 收尾"的老结构；
    2. 同端口升级（/ws 复用现有 HTTP 端口），前端用 `ws://location.host/ws` 即可，
       省掉"第二个随机端口怎么告诉前端"这一整类问题；
    3. 只实现服务端需要的子集：文本帧、分片累积、close/ping/pong。不做扩展协商。

边界（刻意不做）：不做 permessage-deflate；单帧与整条消息各有 8MB 上限
（本地回环 + 单用户，不再往下细做流控与背压）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import socket
import struct
import threading
from typing import Any

logger = logging.getLogger(__name__)

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_PATH = "/ws"
MAX_FRAME = 8 * 1024 * 1024
# 单帧上限挡不住「一个 8MB 分片接一个 8MB 分片」：`recv_message` 的 chunks 是
# 列表累积，没有总量上限就等于让对端堆爆内存。本协议的请求都是几十字节的 JSON，
# 一条消息给到 8MB 已经极宽松（留出「粘贴一大段正文」的余量）。
MAX_MESSAGE = 8 * 1024 * 1024

OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA

HANDSHAKE_OK = ("HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Accept: {key}\r\n\r\n")


def accept_key(client_key: str) -> str:
    """Sec-WebSocket-Accept = base64(sha1(key + GUID))。"""
    digest = hashlib.sha1((client_key.strip() + GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def is_upgrade(headers) -> bool:
    """判断是不是 WebSocket 升级请求。headers 要兼容 http.client 的 email.message.Message。"""
    upgrade = (headers.get("Upgrade") or "").lower()
    connection = (headers.get("Connection") or "").lower()
    return upgrade == "websocket" and "upgrade" in connection


def encode_frame(payload: bytes, opcode: int = OP_TEXT) -> bytes:
    """服务端 → 客户端：不掩码。payload 超过 64K 用 8 字节长度。"""
    head = bytes([0x80 | opcode])
    n = len(payload)
    if n < 126:
        return head + bytes([n]) + payload
    if n < 65536:
        return head + bytes([126]) + struct.pack(">H", n) + payload
    return head + bytes([127]) + struct.pack(">Q", n) + payload


def encode_text(text: str) -> bytes:
    return encode_frame(text.encode("utf-8"), OP_TEXT)


def encode_close(code: int = 1000) -> bytes:
    return encode_frame(struct.pack(">H", code), OP_CLOSE)


def _decode_text(chunks: list[bytes]) -> str:
    try:
        return b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WsError("文本帧不是合法 UTF-8") from exc


class WsError(Exception):
    """协议层错误：握手失败、帧非法、对端断开。"""


class WsConnection:
    """一条已升级的连接。

    读走 rfile（http.server 那个带缓冲的 reader，可能已经缓冲了握手后的字节），
    写走 socket.sendall（不做二次缓冲，避免半包）。
    """

    def __init__(self, sock: socket.socket, rfile):
        self._sock = sock
        self._rfile = rfile
        self._closed = False
        # 响应帧由读循环线程写，广播帧由任意后台线程写。sendall 不是原子操作，
        # 两帧同时写同一个 socket 会交错成对方看不懂的字节流（帧头被吃掉）。
        self._send_lock = threading.Lock()

    # -- 收 ---------------------------------------------------------------
    def _read(self, n: int) -> bytes:
        data = self._rfile.read(n)
        if not data or len(data) < n:
            raise WsError("连接已断开")
        return data

    def recv_frame(self) -> tuple[int, bytes, bool]:
        """读一帧，返回 (opcode, payload, fin)。分片累积在 read_message 里做。"""
        b1, b2 = self._read(2)
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._read(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._read(8))[0]
        if length > MAX_FRAME:
            raise WsError(f"帧过大 {length}")
        # RFC 6455 §5.1：客户端发来的帧必须掩码，未掩码的只能是服务端帧（我们这里
        # 是服务端，收到就是协议错）。不校验等于接受任意裸帧，缓存投毒那类工具
        # 正好靠这个骗过代理。
        if not masked:
            raise WsError("客户端帧必须掩码")
        mask = self._read(4)
        payload = self._read(length) if length else b""
        if payload:
            payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
        return opcode, payload, fin

    def recv_message(self) -> tuple[int, str | None]:
        """读一条完整消息。返回 (opcode, text)；close/ping/pong 的 text 为 None。

        控制帧交给 _handle_control（ping 回 pong、pong 忽略、close 收尾），
        主循环只积累文本分片，避免四种分支再套一层 try 把嵌套顶到红线外。
        """
        chunks: list[bytes] = []
        total = 0
        while True:
            opcode, payload, fin = self.recv_frame()
            if opcode in (OP_CLOSE, OP_PING, OP_PONG):
                if self._handle_control(opcode, payload):
                    return OP_CLOSE, None
                continue
            if opcode == OP_BIN:
                continue                    # 本协议只用文本帧，二进制帧丢弃
            if opcode not in (OP_CONT, OP_TEXT):
                raise WsError(f"未知 opcode {opcode}")
            total += len(payload)
            if total > MAX_MESSAGE:
                raise WsError(f"消息过大 {total}（上限 {MAX_MESSAGE}）")
            chunks.append(payload)
            if fin:
                return OP_TEXT, _decode_text(chunks)

    def _handle_control(self, opcode: int, payload: bytes) -> bool:
        """处理控制帧；返回 True 表示收到 close、调用方应结束。"""
        if opcode == OP_PING:
            self.send_raw(encode_frame(payload, OP_PONG))
        elif opcode == OP_CLOSE:
            self.send_raw(encode_close())
            self._closed = True
            return True
        return False

    # -- 发 ---------------------------------------------------------------
    def send_raw(self, frame: bytes) -> None:
        with self._send_lock:
            if self._closed:
                return
            try:
                self._sock.sendall(frame)
            except OSError as exc:
                self._closed = True
                raise WsError(f"写失败：{exc}") from exc

    def send_json(self, obj: dict[str, Any]) -> None:
        self.send_raw(encode_text(json.dumps(obj, ensure_ascii=False)))

    def close(self, code: int = 1000) -> None:
        try:
            self.send_raw(encode_close(code))
        except WsError:
            pass
        self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed
