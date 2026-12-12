"""模型行为护栏：收集本轮真实见过的 id，并把「没检索却声称查过」改写成诚实说法。"""

from __future__ import annotations

NODE_KEYS = {"id", "node_id", "parent_id", "source_id", "target_id", "to_node_id",
             "from_node_id", "excluded_node_id", "root_id"}
NODE_LIST_KEYS = {"node_ids", "target_ids"}
NO_RESULT_PHRASES = ("没查出", "没找到", "未找到", "没有找到", "查不到",
                     "没有结果", "没有检索到")


def collect_ids(value, nodes: set, atts: set) -> None:
    """递归扫描工具结果，记下真实出现过的节点 id 与附件 id。"""
    if isinstance(value, dict):
        for key, item in value.items():
            _take(key, item, nodes, atts)
            collect_ids(item, nodes, atts)
        return
    if isinstance(value, list):
        for item in value:
            collect_ids(item, nodes, atts)


def _take(key: str, value, nodes: set, atts: set) -> None:
    if key in NODE_LIST_KEYS and isinstance(value, list):
        _take_list(value, nodes)
        return
    if key == "attachment_id":
        _take_str(value, atts)
        return
    if key not in NODE_KEYS:
        return
    _take_scalar(value, nodes, atts)


def _take_list(value: list, nodes: set) -> None:
    nodes.update(item for item in value if isinstance(item, int) and item > 0)


def _take_str(value, atts: set) -> None:
    if isinstance(value, str) and value:
        atts.add(value)


def _take_scalar(value, nodes: set, atts: set) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, int) and value > 0:
        nodes.add(value)
    elif isinstance(value, str) and value.startswith("att_"):
        atts.add(value)


COMPANION_NO_RESULT = "这个我记不清了，你跟我说说。"
GARDENER_NO_RESULT = "这个我还没去翻，不好说有没有——要我找找吗？"

# 只有「说没结果」再叠上「我查过」才算冒充。单纯一句「没找到」在聊天里就是
# 「我不知道」，整段替换会把它变成一句自指的机械话（2026-11-17 用户遇到：
# 他只是在自述「不想干」，园丁回「这一轮我没有调用任何检索工具…请让我先检索」）。
CLAIM_PHRASES = ("我查了", "我查过", "我去查", "我翻了", "我翻过", "我去翻",
                 "记录里", "库里", "笔记里", "检索过", "查过库", "翻过库")

# 深聊状态不落任何字段：这轮历史里出现过那句暗号就一直算深聊（切标签即退出）。
DEEP_MARK = "贤者时间"


SUMMARY_HEAD = "【本会话前情梗概】"


def in_companion(messages: list) -> bool:
    """本轮历史里有没有贤者时间那句暗号（前端 DEEP_PROMPT 的起点就是它）。

    梗概里也算：暗号本身会先被压缩进前情梗概（原话落在那之前），只认 user 行的话，
    聊过几千字之后深聊状态就凭空消失——2026-11-19 用户报「深聊下也不主动检索」，
    其中一段就是压缩之后判定成普通对话。压缩提示词已单独留了【当前模式】一节。
    """
    for msg in messages or []:
        content = str(msg.get("content") or "")
        if DEEP_MARK not in content:
            continue
        if msg.get("role") == "user" or content.startswith(SUMMARY_HEAD):
            return True
    return False


# 直角引号靠提示词禁不掉（提示词自己就满篇「」），发送前强制替换才是硬保证。
_QUOTE_PLAIN = str.maketrans({"「": "“", "」": "”", "『": "‘", "』": "’"})


def plain_quotes(text: str) -> str:
    """「」→“”、『』→‘’，其余字符（含 [[]] 链接）一律不动。"""
    return (text or "").translate(_QUOTE_PLAIN)


def plain_history(rows: list) -> list:
    """只洗助手行的展示文本：用户原话不动；调用方读的是磁盘新解析的行，原文不落盘改写。"""
    for row in rows:
        if row.get("role") == "assistant":
            row["text"] = plain_quotes(row.get("text"))
    return rows


def honest_final(text: str, read_calls: int, companion: bool = False) -> str:
    """没检索却声称查过：换成一句对用户说的话，而不是自指的命令句。

    两个条件同时成立才改写——① 有「没找到 / 查不到」这类结论；② 又暗示自己检索过
    （「记录里」「我翻了」）。只满足①的多半是聊天里的「我不知道」，改写反而误伤：
    说了「请让我先检索…」之后，用户回「继续吧」，模型仍没关键词可查，于是同一句
    再回一遍——截图里那两条一模一样的回复就是这么来的。
    """
    if read_calls > 0 or not text:
        return text
    if not any(phrase in text for phrase in NO_RESULT_PHRASES):
        return text
    if not any(phrase in text for phrase in CLAIM_PHRASES):
        return text
    return COMPANION_NO_RESULT if companion else GARDENER_NO_RESULT
