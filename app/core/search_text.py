"""检索的纯口径：归一 / 分词 / 精确 / 近似 / 拼音首字母。

放在 core 是因为「什么算命中」是排序的唯一依据：services 只负责遍历数据、
拼 DTO，测试要能直接钉住规则。园丁的 `search_notes` 与顶栏搜索共用这一份，
两边不许各写一套字符串判断。

三级降级（严格 → 近似 → 拼音）的触发条件在 services：只有严格命中为零才往下走，
正常搜索不会被模糊结果稀释。
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

NAME_EXACT = 100
NAME_PREFIX = 92
NAME_CONTAINS = 84
NAME_FUZZY = 66
NAME_PINYIN = 72
BODY_BASE = 40
FUZZY_RATIO = 0.75

_WS = re.compile(r"\s+")
_NOISE = re.compile(r"[\s\-_·•]+")


NORMALIZE_CACHE_MAX = 16384


@lru_cache(maxsize=NORMALIZE_CACHE_MAX)
def normalize(text: str, case_sensitive: bool = False) -> str:
    """NFKC（全角→半角）+ 压空白 + 去零宽；默认小写。

    缓存键是原文，正文也会进缓存；加密 / 重载 / 节点变更时由搜索服务清空，
    不能把明文长期留在内存里。
    """
    if not text:
        return ""
    out = unicodedata.normalize("NFKC", text)
    out = out.replace("\u200b", "").replace("\ufeff", "")
    out = _WS.sub(" ", out).strip()
    return out if case_sensitive else out.lower()


def clear_normalize_cache() -> None:
    """清空归一化缓存；锁屏、换库、节点变更后必须调用。"""
    clear = getattr(normalize, "cache_clear", None)
    if clear is not None:
        clear()


def compact(text: str) -> str:
    """去掉空白与连接符，给拼音 / 近似匹配用。"""
    return _NOISE.sub("", text or "")


def terms_of(text: str, case_sensitive: bool = False) -> tuple[str, ...]:
    """按空白分词；空词丢掉。多词之间是 AND，由调用方保证全部命中。"""
    norm = normalize(text, case_sensitive)
    return tuple(word for word in norm.split(" ") if word)


def name_score_norm(hay: str, terms: tuple[str, ...]) -> int | None:
    """名称精度：输入必须已归一；同一口径给预索引与即时判定共用。"""
    if not (hay and terms):
        return None
    if not all(term in hay for term in terms):
        return None
    if len(terms) > 1:
        return NAME_EXACT if hay == " ".join(terms) else NAME_CONTAINS
    if hay == terms[0]:
        return NAME_EXACT
    return NAME_PREFIX if hay.startswith(terms[0]) else NAME_CONTAINS


def name_score(name: str, terms: tuple[str, ...], case_sensitive: bool = False) -> int | None:
    """名称精度：整名相等 > 前缀 > 包含；多词要求全部落在名称里。"""
    return name_score_norm(normalize(name, case_sensitive), terms)


def body_score_norm(hay: str, terms: tuple[str, ...]) -> tuple[int, str] | None:
    """正文命中：输入必须已归一；按词频与首次位置加权，给出最稀有的词。"""
    if not hay or not terms:
        return None
    counts = [hay.count(term) for term in terms]
    if not all(counts):
        return None
    weight = min(sum(min(count, 3) for count in counts), 5) * 2
    early = 4 if min(hay.find(term) for term in terms) < 200 else 0
    return BODY_BASE + weight + early, terms[counts.index(min(counts))]


def body_score(body: str, terms: tuple[str, ...],
               case_sensitive: bool = False) -> tuple[int, str] | None:
    """正文命中：全部词都要出现；按词频与首次位置加权，并给出最稀有的词。"""
    return body_score_norm(normalize(body, case_sensitive), terms)


def judge_prepared(name_norm: str, hay_norm: str, terms: tuple[str, ...]
                   ) -> tuple[int, str, str] | None:
    """已归一名称 / 名称+正文的判定；预索引查询走这里。"""
    score = name_score_norm(name_norm, terms)
    if score is not None:
        return score, "name", ""
    found = body_score_norm(hay_norm, terms)
    if found is None:
        return None
    return found[0], "content", found[1]


def judge(name: str, body: str, terms: tuple[str, ...],
          case_sensitive: bool = False) -> tuple[int, str, str] | None:
    """(分数, 命中部位, 片段用词)；名称优先，其次「名称 + 正文」合并判定。

    合并判定是为了让「净化 超滤」这种跨标题与正文的查询也能命中；
    片段仍只在正文里找，找不到就由 `make_snippet` 回落成开头一段。
    """
    return judge_prepared(
        normalize(name, case_sensitive),
        normalize(name + "\n" + body, case_sensitive),
        terms,
    )


def prepare(name: str, body: str) -> tuple[str, str]:
    """预归一化名称与「名称+正文」；只在大小写不敏感检索中使用。"""
    return (normalize(name), normalize(name + "\n" + body))


def fuzzy_score(name: str, key: str) -> int | None:
    """名称近似：字符覆盖率 ≥ 0.75 且按顺序出现——容忍错字漏字，不容忍乱序。

    覆盖率和顺序分开判，是为了让「净化留程」命中、而「流程净化」不命中；
    三字以内的词不给近似，短词模糊的误报远大于收益。
    """
    if len(key) < 3:
        return None
    hay = compact(normalize(name))
    if not _in_order(key, hay):
        return None
    ratio = sum(1 for char in key if char in hay) / len(key)
    if ratio < FUZZY_RATIO:
        return None
    return NAME_FUZZY + int(ratio * 8)


def _in_order(key: str, hay: str) -> bool:
    """key 里**确实存在**的字符必须按顺序出现；漏掉的字跳过，乱序直接否。

    漏字与乱序要分开：用 `char in hay` 判漏字，用「从上一个位置往后找不到」判乱序，
    否则「流程净化」会被当成「漏了中间几个字」的近似命中。
    """
    pos = 0
    for char in key:
        if char not in hay:
            continue
        found = hay.find(char, pos)
        if found < 0:
            return False
        pos = found + 1
    return True


@lru_cache(maxsize=1)
def _pinyin_api():
    """按需加载 pypinyin，避免启动时为一个兜底功能付出导入成本。"""
    try:
        from pypinyin import Style, lazy_pinyin
    except Exception:                   # noqa: BLE001 - 依赖缺失只退化拼音匹配
        return None
    return lazy_pinyin, Style


@lru_cache(maxsize=4096)
def pinyin_key(text: str) -> str:
    """名称的拼音首字母串（小写）；没装 pypinyin 时返回空串。"""
    if not text:
        return ""
    api = _pinyin_api()
    if api is None:
        return ""
    lazy_pinyin, style = api
    return "".join(lazy_pinyin(text, style=style.FIRST_LETTER,
                              errors="default")).lower()


def pinyin_score(name: str, key: str) -> int | None:
    """拼音首字母：`jhll` 找「净化流程」。只认完整首字母串的相等 / 前缀 / 包含。"""
    if len(key) < 2:
        return None
    initials = compact(pinyin_key(name))
    if not initials:
        return None
    if initials == key:
        return NAME_PINYIN + 8
    if initials.startswith(key):
        return NAME_PINYIN + 4
    return NAME_PINYIN if key in initials else None
