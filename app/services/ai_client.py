"""OpenAI 兼容的对话客户端（DeepSeek 用这套协议）。

只用标准库：v2 的约定是"无第三方依赖"，urllib 足够，也省得为一次 HTTP 装机。
调用方式：`chat(messages, tools)` → 返回一条 assistant 消息（可能带 tool_calls）。

由 bootstrap 注入到 AIService（service 之间不互相 import，R3）。
"""

from __future__ import annotations

import http.client
import json
import logging
import socket
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from app.errors import (AI_BAD_RESPONSE, AI_BALANCE_UNSUPPORTED, AI_NOT_CONFIGURED,
                        AI_REQUEST_FAILED, AppError)

logger = logging.getLogger(__name__)
RETRY_TIMES = 2
RETRY_BACKOFF = 1.5
DEEPSEEK_HOST = "api.deepseek.com"   # 只有官方域名有 /user/balance，中转没有


class ChatClient:
    """creds 是 AIService.credentials() 的返回：base_url / api_key / model。"""

    def __init__(self, creds: dict, timeout: float = 60, retries: int = RETRY_TIMES):
        self.base_url = str(creds.get("base_url") or "").rstrip("/")
        self.api_key = str(creds.get("api_key") or "")
        self.model = str(creds.get("model") or "")
        self.timeout = timeout
        self.retries = retries

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             temperature: float = 0.2) -> dict:
        """temperature 默认 0.2：园丁要的是稳定复述节点名，不欢迎自由发挥。
        桌宠闲聊反过来要活人味，由 PetChatService 自己传高一点。"""
        if not self.configured:
            raise AppError(AI_NOT_CONFIGURED,
                           "还没配置 DeepSeek API Key",
                           "在园丁面板的「模型设置」里填 Key 后即可使用")
        payload: dict = {"model": self.model, "messages": messages,
                         "temperature": temperature, "stream": False}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return self._retry(payload)

    def balance(self) -> dict:
        """查 DeepSeek 账户余额（GET /user/balance，不在 /v1 下）。

        base_url 默认带版本前缀（https://api.deepseek.com/v1），余额接口在根域；
        中转 / 代理没有这接口，直接报 AI_BALANCE_UNSUPPORTED，让前端静默跳过。
        """
        if not self.configured:
            raise AppError(AI_NOT_CONFIGURED, "还没配置 DeepSeek API Key",
                           "在「模型设置」里填 Key 后即可使用")
        request = urllib.request.Request(
            _balance_url(self.base_url),
            headers={"Authorization": f"Bearer {self.api_key}"},
            method="GET")
        body = self._read(request)
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise AppError(AI_BAD_RESPONSE, "余额返回的不是 JSON", body[:200]) from exc
        return _balance_of(data)

    def _retry(self, payload: dict) -> dict:
        last_error: Exception | None = None
        for attempt in range(self.retries):
            try:
                return self._post(payload)
            except AppError:
                raise
            except (urllib.error.URLError, socket.timeout, TimeoutError,
                    OSError, http.client.HTTPException) as exc:
                last_error = exc
                logger.warning("模型请求失败（第 %s 次）：%s", attempt + 1, exc)
                if attempt + 1 < self.retries:
                    time.sleep(RETRY_BACKOFF * (attempt + 1))
        raise AppError(AI_REQUEST_FAILED, "连不上模型服务",
                       str(last_error) if last_error else "")

    def _post(self, payload: dict) -> dict:
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"},
            method="POST")
        body = self._read(request)
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise AppError(AI_BAD_RESPONSE, "模型返回的不是 JSON", body[:200]) from exc
        return _message_of(data)

    def _read(self, request) -> str:
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400]
            raise _http_error(exc.code, detail) from exc


def _http_error(code: int, detail: str) -> AppError:
    if code in (401, 403):
        return AppError(AI_REQUEST_FAILED, "API Key 无效或无权限",
                        f"HTTP {code}：{detail}")
    if code == 402:
        return AppError(AI_REQUEST_FAILED, "账户余额不足", detail)
    if code == 429:
        return AppError(AI_REQUEST_FAILED, "请求太频繁，稍后再试", detail)
    return AppError(AI_REQUEST_FAILED, f"模型服务返回 HTTP {code}", detail)


def _balance_url(base_url: str) -> str:
    """余额接口在根域，不在 /v1 下；只认 DeepSeek 官方域名。"""
    parts = urlsplit(base_url)
    if (parts.hostname or "").lower() != DEEPSEEK_HOST:
        raise AppError(AI_BALANCE_UNSUPPORTED,
                       "当前模型服务不支持余额查询", f"base_url={base_url}")
    return f"{parts.scheme or 'https'}://{parts.netloc}/user/balance"


def _pick_info(infos: list) -> object:
    """CNY 那条优先；没有就退回第一条（币种由调用方展示，不在这里猜）。"""
    for item in infos:
        if isinstance(item, dict) and item.get("currency") == "CNY":
            return item
    return infos[0]


def _balance_of(data: dict) -> dict:
    """取 CNY 那条（没有就取第一条），只回总数/赠金/充值三个可展示字段。"""
    infos = data.get("balance_infos") if isinstance(data, dict) else None
    if not isinstance(infos, list) or not infos:
        raise AppError(AI_BAD_RESPONSE, "余额返回里没有 balance_infos", str(data)[:200])
    info = _pick_info(infos)
    if not isinstance(info, dict):
        raise AppError(AI_BAD_RESPONSE, "余额条目格式不对", str(data)[:200])
    return {"available": bool(data.get("is_available")),
            "currency": str(info.get("currency") or ""),
            "total": str(info.get("total_balance") or ""),
            "granted": str(info.get("granted_balance") or ""),
            "topped_up": str(info.get("topped_up_balance") or "")}


def _message_of(data: dict) -> dict:
    """把 OpenAI 形状的响应压成一条消息：content + 归一化后的 tool_calls。"""
    message = _first_message(data)
    return {"content": message.get("content") or "",
            "tool_calls": _calls_of(message)}


def _first_message(data: dict) -> dict:
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        raise AppError(AI_BAD_RESPONSE, "模型返回里没有 choices", str(data)[:200])
    return choices[0].get("message") or {}


def _calls_of(message: dict) -> list[dict]:
    calls = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        calls.append({"id": call.get("id") or "", "name": fn.get("name") or "",
                      "arguments": fn.get("arguments") or "{}"})
    return calls
