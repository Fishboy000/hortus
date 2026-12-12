"""会话流水：一个会话一个 JSONL 文件，归档移到 archive/ 子目录。

为什么不像旧版那样全塞 ai_chat.jsonl：多对话分页要按会话打开 / 归档 / 删除，
一个会话一个文件才能做到「删除即不落数据、归档即落档」，读一段也不用扫全库。
文件只是缓存，不是资产——删除就是真删。
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

# 会话名：和梗概（role=summary）一样走 append-only 独立行，不新建索引文件，
# 归档 / 恢复 / 删除自动跟着会话文件走。读取时「手动」压过「自动」。
TITLE_ROLE = "title"
TITLE_LIMIT = 40                   # 手动改名上限；标签宽度靠 CSS 省略号收
TITLE_CHARS = 14                   # 没有名字时的临时标题长度
# 深聊按钮会把整段提示词塞进第一条消息，它当标题毫无信息量
_SKIP_TITLE_PREFIX = ("现在进入贤者时间",)


class AiConversationStore:
    """data/ai_conversations/<session>.jsonl，归档在 archive/ 下。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.archive = self.root / "archive"
        # Windows 上多个线程同时 open(..., "a") 同一文件会撞 PermissionError；
        # 一个 store 实例内串行追加，保证每行 JSONL 完整不交错。
        self._lock = threading.Lock()
        # 列表缓存：键是文件路径，值是 (mtime_ns, size, entry)。
        # 只为省掉「每开一次面板把每个会话重读一遍」——60 段对话实测 171ms。
        # 用 (mtime, size) 双条件校验：追加一定会改 size，所以不会读到旧内容；
        # 真读到过期值最多是标题晚一轮，不会写坏任何数据，因此不加锁。
        self._cache: dict[str, tuple[int, int, dict]] = {}

    # ---------------------------------------------------------------- 路径
    @staticmethod
    def valid(session: str) -> bool:
        return bool(ID_RE.match(str(session or "")))

    def _path(self, session: str, archived: bool = False) -> Path:
        sid = str(session or "")
        if not ID_RE.match(sid):
            raise ValueError("会话 id 不合法")
        return (self.archive if archived else self.root) / f"{sid}.jsonl"

    def exists(self, session: str, archived: bool = False) -> bool:
        try:
            return self._path(session, archived).exists()
        except ValueError:
            return False

    def create(self, session: str) -> dict:
        """新标签页先落一个空文件：列表立刻看得见，发第一条消息才有正文。"""
        path = self._path(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch()
        return self._entry(path, False)

    def append(self, session: str, record: dict) -> None:
        path = self._path(session)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    def read(self, session: str, archived: bool = False) -> list[dict]:
        try:
            path = self._path(session, archived)
        except ValueError:
            return []
        if not path.exists():
            return []
        rows: list[dict] = []
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(item, dict):
                    rows.append(item)
        return rows

    # ---------------------------------------------------------------- 列表
    def list(self, archived: bool = False) -> list[dict]:
        folder = self.archive if archived else self.root
        if not folder.is_dir():
            return []
        out: list[dict] = []
        for path in folder.glob("*.jsonl"):
            if not ID_RE.match(path.stem):
                continue                       # 手工放进来的脏文件名不算标签
            try:
                out.append(self._entry(path, archived))
            except OSError:
                continue                       # 扫描期间被归档/删掉，下一轮自愈
        return sorted(out, key=lambda item: item["updated"], reverse=True)

    def _entry(self, path: Path, archived: bool) -> dict:
        """列表项。文件没动过就复用上次的解析结果（见 __init__ 的缓存说明）。"""
        info = path.stat()
        key = str(path)
        hit = self._cache.get(key)
        if hit and hit[0] == info.st_mtime_ns and hit[1] == info.st_size:
            return dict(hit[2])                # 交副本：调用方改字段别污染缓存
        entry = self._build(path, self.read(path.stem, archived),
                            info.st_mtime, archived)
        self._cache[key] = (info.st_mtime_ns, info.st_size, entry)
        return dict(entry)

    @classmethod
    def _build(cls, path: Path, rows: list[dict], mtime: float,
               archived: bool) -> dict:
        manual, auto = cls.titles(rows)
        return {
            "id": path.stem,
            "title": manual or auto or cls._guess_title(rows),
            # 前端据此区分「用户改的」「AI 起的」「临时猜的」，只在展示上做区分
            "title_kind": "manual" if manual else ("auto" if auto else "guess"),
            "archived": bool(archived),
            "updated": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(mtime)),
            "messages": sum(1 for row in rows
                            if row.get("role") in ("user", "assistant")),
        }

    @staticmethod
    def titles(rows: list[dict]) -> tuple[str, str]:
        """(手动名, 自动名)。手动压过自动——自动起名写进来之后再怎么跑也不该顶掉它。"""
        manual = auto = ""
        for row in rows:
            if row.get("role") != TITLE_ROLE:
                continue
            text = " ".join(str(row.get("text") or "").split())
            if not text:
                continue
            # 只认 JSON 的真布尔：手改档里写成 "false" 的字符串会被当成真，
            # 把用户口述的名字误标成自动命名。宁可保守当成手动名（手动永远优先）。
            if row.get("auto") is True:
                auto = text
            else:
                manual = text
        return manual, auto

    @classmethod
    def _guess_title(cls, rows: list[dict]) -> str:
        """还没有名字时的临时标题：取第一条有信息量的用户消息。

        不能只看第一条：深聊按钮会把整段提示词当第一条发出去，真实对话里
        用户也常先回一句「我」「嗯」。所以跳过套路开场与过短的消息，
        全都不合格才退回最长的一条。AI 起名一到就盖掉它，这里不必精算。
        """
        users = [" ".join(str(row.get("text") or "").split())
                 for row in rows
                 if row.get("role") == "user" and row.get("text")]
        users = [text for text in users if text]   # 全空白的消息不能留空标题
        for text in users:
            if len(text) < 4 or text.startswith(_SKIP_TITLE_PREFIX):
                continue
            return cls._clip(text)
        return cls._clip(max(users, key=len)) if users else "新对话"

    @staticmethod
    def _clip(text: str, size: int = TITLE_CHARS) -> str:
        return text[:size] + ("…" if len(text) > size else "")

    def set_title(self, session: str, text: str, auto: bool = False) -> dict:
        """追加一行会话名。auto=True 是模型起的，用户手动改的永远优先。"""
        clean = " ".join(str(text or "").split())
        if not clean:
            raise ValueError("标题不能为空")
        path = self._path(session)
        if not path.exists():
            # append 会顺手建文件：会话被归档 / 删除之后再写，就在活动区
            # 凭空造出一个不属于任何标签的幽灵文件。
            raise ValueError("这段对话不在活动区，先恢复再改名")
        self.append(session, {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "session": session, "role": TITLE_ROLE,
            "text": clean[:TITLE_LIMIT], "auto": bool(auto),
        })
        return self._entry(path, False)

    def search(self, keyword: str, limit: int = 40) -> list[dict]:
        """跨活动区 / 归档区搜标题与正文，返回列表项 + 命中的一小段原文。

        只在打开面板或输入关键词时跑，不在每一次列表刷新里跑——一次要找
        就要把全部会话读一遍，60 段约 170ms，属于「用户主动触发才付」的账。
        """
        word = " ".join(str(keyword or "").split()).lower()
        if not word:
            return []
        out = self._search_zone(word, False) + self._search_zone(word, True)
        # 两区混在一起按最近使用排：搜索是「找最近提过的那段」，时间比区域重要
        out.sort(key=lambda item: item["updated"], reverse=True)
        # 负数不能直接切片：out[:-1] 会静默少给一条，看着像「搜不到最后一段」
        try:
            cap = max(0, int(limit))
        except (TypeError, ValueError):
            cap = 40
        return out[:cap]

    def _search_zone(self, word: str, archived: bool) -> list[dict]:
        folder = self.archive if archived else self.root
        if not folder.is_dir():
            return []
        found = []
        for path in sorted(folder.glob("*.jsonl")):
            item = self._search_one(path, word, archived)
            if item is not None:
                found.append(item)
        return found

    def _search_one(self, path: Path, word: str, archived: bool) -> dict | None:
        """单个会话：标题命中算命中，否则去正文里找，都没有就返回 None。"""
        if not ID_RE.match(path.stem):
            return None
        try:
            rows = self.read(path.stem, archived)
            entry = self._build(path, rows, path.stat().st_mtime, archived)
        except OSError:
            return None                        # 扫描期间被归档/删掉，跳过
        if word in entry["title"].lower():
            entry["snippet"] = ""
            return entry
        snippet = self._snippet(rows, word)
        if not snippet:
            return None
        entry["snippet"] = snippet
        return entry

    @staticmethod
    def _snippet(rows: list[dict], word: str, width: int = 26) -> str:
        """命中的那一小段原文；从最新往回找，优先显示最近提过的那次。

        只认 user / assistant 行：梗概是模型的转述，拿它当「你当时说过的话」
        摆给用户看就是失真；标题行也已经在 `_search_one` 里单独比对过。
        """
        for row in reversed(rows):
            if row.get("role") not in ("user", "assistant"):
                continue
            text = " ".join(str(row.get("text") or "").split())
            if not text:
                continue
            pos = text.lower().find(word)
            if pos < 0:
                continue
            start = max(0, pos - width // 2)
            end = start + width * 2
            return ("…" if start > 0 else "") + text[start:end] \
                + ("…" if end < len(text) else "")
        return ""

    # ---------------------------------------------------------------- 归档 / 删除
    def archive_session(self, session: str) -> bool:
        source = self._path(session)
        target = self._path(session, archived=True)
        try:
            if not source.exists() or target.exists():
                return False                  # 归档区已有同名：绝不覆盖，旧档优先
            self.archive.mkdir(parents=True, exist_ok=True)
            source.replace(target)
        except OSError:
            return False                      # 抢文件输了：不抛栈，交给下一次重试
        self._cache.pop(str(source), None)    # 换目录了，旧路径的缓存不会再被命中
        return True

    def restore(self, session: str) -> bool:
        source = self._path(session, archived=True)
        target = self._path(session)
        try:
            if not source.exists() or target.exists():
                return False                  # 活动区已有同名：不顶掉正在用的会话
            self.root.mkdir(parents=True, exist_ok=True)
            source.replace(target)
        except OSError:
            return False
        self._cache.pop(str(source), None)
        return True

    def delete(self, session: str, archived: bool = False) -> bool:
        path = self._path(session, archived)
        try:
            if not path.exists():
                return False
            path.unlink()
        except OSError:
            return False
        self._cache.pop(str(path), None)
        return True

    def clear(self) -> int:
        """删掉全部「活动」会话；归档区不动。"""
        if not self.root.is_dir():
            return 0
        count = 0
        for path in self.root.glob("*.jsonl"):
            path.unlink()
            self._cache.pop(str(path), None)
            count += 1
        return count
