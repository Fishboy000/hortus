"""在线搜索记录的读写：最近搜过的词存在 data/music.json 的 history。

为什么不放浏览器的 localStorage：应用端口是启动时由系统分配的（config 里 port=0，
还要绕开一批浏览器封禁端口），每次重启 origin 都不一样，而 localStorage 按 origin
隔离——记录看起来就是「一重启全没了」。历史是跟着人走的，跟曲库放在一起才对得上
多窗口与重启。
"""

from __future__ import annotations

from app.core.music_rules import clean_history


def read(store) -> list[str]:
    return list(store.read()["history"])


def save(store, words) -> dict:
    """整表写回。最多 HISTORY_MAX 条，成本可以忽略；清洗在写盘前统一做，坏输入落不了盘。"""
    with store.transaction() as data:
        data["history"] = clean_history(words)
        saved = data["history"]
    return {"history": saved}
