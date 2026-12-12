"""入参校验 + 出参序列化。

R4：api 层只做三件事——校验入参 → 调 service → 序列化出参。业务规则一律不在这里。

统一信封：{ok:true, data} | {ok:false, error:{code,message}}
"""

from __future__ import annotations

import functools
import logging
from typing import Any, Callable

from app.errors import AppError, invalid_arg

logger = logging.getLogger(__name__)
INTERNAL = "INTERNAL"


def ok(data: Any = None) -> dict:
    return {"ok": True, "data": data}


def fail(err: AppError) -> dict:
    return {"ok": False, "error": err.to_dict()}


def envelope(fn: Callable) -> Callable:
    """把 handler 的返回值 / 异常统一包成信封。前端 api.js 只需处理一种形状。

    注意签名必须是 (self, params)：装饰器作用在类方法上，wrapper 会成为描述符，
    若写成 (params=None) 会把 self 当成 params 传进来。
    """

    @functools.wraps(fn)
    def wrapper(self, params: dict | None = None):
        try:
            return ok(fn(self, params or {}))
        except AppError as exc:
            logger.warning("%s 业务失败 [%s] %s", fn.__name__, exc.code, exc.message)
            return fail(exc)
        except Exception as exc:                       # noqa: BLE001 - 兜底转信封
            logger.exception("%s 未预期异常", fn.__name__)
            return fail(AppError(INTERNAL, "服务内部错误", str(exc)))

    return wrapper


def as_int(params: dict, key: str, required: bool = True) -> int | None:
    """取整数参数。缺失必填时抛 AppError，不返回 None 让调用方猜。

    布尔和带小数的浮点都不收：JSON 里 `true` 会被 `int()` 悄悄当成 1、`1.9` 被截成 1，
    调用方的意图与执行结果就对不上了（2026-11-28 体检 P2-24）。整数值的浮点仍放行，
    因为浏览器侧 `Number()` 出来的 43.0 并不少见。
    """
    raw = params.get(key)
    if raw is None or raw == "":
        if required:
            raise invalid_arg(f"缺少参数 {key}")
        return None
    if isinstance(raw, bool):
        raise invalid_arg(f"参数 {key} 必须是整数，收到布尔 {raw!r}")
    if isinstance(raw, float):
        if not raw.is_integer():
            raise invalid_arg(f"参数 {key} 必须是整数，收到 {raw!r}")
        return int(raw)
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise invalid_arg(f"参数 {key} 必须是整数，收到 {raw!r}") from exc


def as_str(params: dict, key: str, default: str = "") -> str:
    raw = params.get(key)
    return default if raw is None else str(raw)


_BOOL_TEXT = {"true": True, "1": True, "yes": True, "on": True,
              "false": False, "0": False, "no": False, "off": False}


def as_bool(params: dict, key: str, default: bool = False) -> bool:
    """取布尔参数。别用 `bool(raw)`：Python 里字符串 `"false"` 是真值，
    前端传 `{move_files:"false"}` 会被判成「要移动」，意图正好反过来（体检 P2-24）。"""
    raw = params.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)) and raw in (0, 1):
        return bool(raw)
    if isinstance(raw, str) and raw.strip().lower() in _BOOL_TEXT:
        return _BOOL_TEXT[raw.strip().lower()]
    raise invalid_arg(f"参数 {key} 必须是布尔值，收到 {raw!r}")


def as_list(params: dict, key: str) -> list:
    raw = params.get(key)
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    return [raw]
