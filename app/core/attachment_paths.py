"""记录里的相对路径 → 根目录内的绝对路径（带缓存的越界检查）。

纯路径逻辑，不含任何附件业务。从 `attachment_service.py` 提出来有两个原因：
那个文件已经贴着 300 行红线，而这段恰好是「路径解析」而非「对账」；更重要的是
它带着性能上必须成立的两个缓存，独立成类之后能一眼看出它们只挂在 clear() 上。

为什么要缓存：全库列表有 1086 条，逐条 `resolve()` 实测 780ms（每次都把整条路径
逐级展开，含 readlink），占整个查询的 87%。同一批记录在一次请求里只会出现一次，
下一次请求还是同一条路径——按 rel 缓存解析结果，命中就只剩一次 dict 查找，
后续查询从 960ms 降到 6ms。
"""

from __future__ import annotations

from pathlib import Path


class PathCache:
    """root + rel → 根内绝对路径；越界、不存在都返回 None。"""

    def __init__(self, root: Path | str):
        self.root = Path(root)
        self._root_real: Path | None = None
        self._exists: dict[str, bool] = {}
        self._resolved: dict[str, Path | None] = {}

    def clear(self) -> None:
        """磁盘或索引变动后清空。调用方只该有一个：AttachmentService.refresh()。"""
        self._exists.clear()
        self._resolved.clear()

    def within(self, rel: str) -> Path | None:
        if rel in self._resolved:
            return self._resolved[rel]
        found = self._check(rel)
        self._resolved[rel] = found
        return found

    # ---------------- 内部 ----------------
    def _check(self, rel: str) -> Path | None:
        try:
            cand = (self.root / rel).resolve()
        except (OSError, ValueError):
            # Windows 上超过 MAX_PATH 的路径 resolve() 抛的是 ValueError（不是 OSError）：
            # 以前一路冒到 handler，连接直接断，客户端连 404 都收不到。
            return None
        if not cand.is_relative_to(self._real_root()):
            return None
        return cand if self._is_file(cand) else None

    def _real_root(self) -> Path:
        """根目录 resolve 一次就够：它不会中途变，而列表里每条都要比一遍。"""
        if self._root_real is None:
            self._root_real = self.root.resolve()
        return self._root_real

    def _is_file(self, path: Path) -> bool:
        """带缓存的 is_file：同一条记录不该被 stat 两次。缓存随 clear() 一起失效，
        即写操作收尾 / 目录同步 / 对账应用之后——磁盘变了要显式同步，这是既有口径。"""
        key = str(path)
        hit = self._exists.get(key)
        if hit is None:
            hit = path.is_file()
            self._exists[key] = hit
        return hit


def long_path(text: str) -> str:
    """把 Windows 的 8.3 短名展开成长名；文件已不存在时，展开最近的现存祖先。

    回收站条目记录的是删除前的原路径，叶子文件通常已经不在；但它的父目录
    （甚至盘符根）还在，逐级向上找现存祖先再拼回尾部即可。没有 `~` 的普通
    路径直接返回，避免给 8.9 万条扫描加不必要的 exists() 开销。
    """
    path = Path(text)
    if not path.is_absolute() or "~" not in text:
        return text
    tail = []
    cur = path
    while True:
        try:
            if cur.exists():
                base = cur.resolve()
                break
        except OSError:
            pass
        parent = cur.parent
        if parent == cur:
            return text
        tail.append(cur.name)
        cur = parent
    return str(base.joinpath(*reversed(tail)))


def path_prefix(root) -> str:
    """统一成「反斜杠结尾的小写绝对路径」，用于前缀比较。"""
    try:
        text = long_path(str(root))
    except (OSError, ValueError):
        return ""
    return text.rstrip("\\").lower() + "\\"


def path_under(orig: str, prefixes: list[str]) -> bool:
    """判断回收站原路径是否落在任一前缀之下，兼容 8.3 短名与长名。"""
    text = orig.rstrip("\\").lower()
    if any(text == p.rstrip("\\") or text.startswith(p) for p in prefixes):
        return True
    if "~" not in text:                       # 不是 8.3 短名，没必要再展开
        return False
    alt = long_path(orig).rstrip("\\").lower()
    return alt != text and any(alt == p.rstrip("\\") or alt.startswith(p) for p in prefixes)
