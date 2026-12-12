"""附件领域纯函数：路径归一、目录名清洗、归属反解、磁盘清单匹配。

纯计算，无 IO——磁盘清单由 data 层扫好传进来，保证可 100% 单测。
身份判据（见 docs/08-方案-附件系统重构.md §4.2）：
    ino 命中     → 同一个文件（改名 / 同盘移动都不变）
    ino 未命中   → 按 (name, size, mtime_ns) 找唯一候选
    全找不到     → missing
"""

from __future__ import annotations

from collections import defaultdict

from app.core.models import Node
from app.core.tree import build_children_map

STATE_OK = "ok"
STATE_RELOCATED = "relocated"
STATE_AMBIGUOUS = "ambiguous"
STATE_MISSING = "missing"
STATE_NEW = "new"
STATES = (STATE_OK, STATE_RELOCATED, STATE_AMBIGUOUS, STATE_MISSING, STATE_NEW)
MAX_CANDIDATES = 5

# Windows 文件名里不允许的字符；sanitize 后它们是目录路径的唯一映射依据
_ILLEGAL_FOLDER_CHARS = set('<>:"/\\|?*')
# Windows 保留设备名：目录能建成、往里面写文件却必失败，先一律加下划线。
# 现有库里没有这类节点名，所以补上不会改动已有目录映射。
_RESERVED_NAMES = frozenset(
    {*(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10)),
     "con", "prn", "aux", "nul"}
)


def normalize_rel(rel: str) -> str:
    """统一分隔符并去掉首尾斜杠。旧数据里有 9 条用反斜杠。"""
    return (rel or "").replace("\\", "/").strip().strip("/")


def base_name(rel: str) -> str:
    clean = normalize_rel(rel)
    return clean.rsplit("/", 1)[-1] if clean else ""


def suffix_score(recorded: str, candidate: str) -> int:
    """两条路径从尾部起有多少段相同（同名文件消歧时最可靠的信号）。"""
    left = recorded.split("/")[::-1]
    right = candidate.split("/")[::-1]
    score = 0
    for a, b in zip(left, right):
        if a != b:
            break
        score += 1
    return score


def sanitize_folder_name(name: str) -> str:
    """节点名 → 目录名：非法字符换 `_`、去首尾点、保留设备名加前缀、空名落到 `unnamed`。"""
    text = "".join(
        "_" if (ch in _ILLEGAL_FOLDER_CHARS or ord(ch) < 32) else ch
        for ch in str(name or "")
    )
    text = text.strip().strip(".")
    if text.casefold() in _RESERVED_NAMES:
        text = f"_{text}"
    return text or "unnamed"


def folder_segments(names: list[str]) -> tuple[str, ...]:
    """节点名链 → 目录段链（每段都过 sanitize）。"""
    return tuple(sanitize_folder_name(name) for name in names)


def node_folder_map(nodes: list[Node], dup: str = "({n})") -> dict[int, tuple[str, ...]]:
    """节点 id → 唯一目录段链。同层同名节点从第二个起追加 `(2)/(3)`。

    决策 7：同名节点不能共用一个目录，否则两边的附件会混在一起；
    后缀按 (order, id) 稳定分配，节点树变化时同一节点仍落在同一条链上。
    """
    groups = build_children_map(nodes)
    out: dict[int, tuple[str, ...]] = {}

    def walk(parent_id, parent_parts, seen: frozenset[int]) -> None:
        used: dict[str, int] = {}
        for node in groups.get(parent_id, ()):
            if node.id in seen:                  # 脏数据里的环不展开
                continue
            name = _unique_name(sanitize_folder_name(node.name), used, dup)
            out[node.id] = parent_parts + (name,)
            walk(node.id, out[node.id], seen | {node.id})

    walk(None, (), frozenset())
    for node in nodes:                          # 父节点不存在的孤儿也给它一条路径
        out.setdefault(node.id, (sanitize_folder_name(node.name),))
    return out


def _unique_name(base: str, used: dict[str, int], dup: str) -> str:
    key = base.casefold()
    if key not in used:
        used[key] = 1
        return base
    seq = used[key] + 1
    while True:
        name = f"{base} {dup_tag(dup, seq)}"
        if name.casefold() not in used:
            used[key] = seq
            used[name.casefold()] = 1
            return name
        seq += 1


def dup_tag(dup: str, seq: int) -> str:
    """把 `({n})` 模板填成第 seq 号。模板不含 {n} 或写坏了就退化成 `(seq)`，防死循环。"""
    tmpl = dup or "({n})"
    if "{n}" not in tmpl:
        return f"{tmpl} ({seq})"
    try:
        return tmpl.format(n=seq)
    except (KeyError, IndexError):
        return f"({seq})"


def build_folder_map(nodes: list[Node]) -> dict[tuple[str, ...], list[int]]:
    """目录段链 → 节点 id 列表（node_folder_map 的反向表）。"""
    out: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for node_id, parts in node_folder_map(nodes).items():
        out[parts].append(node_id)
    return dict(out)


def resolve_dir_node(dir_parts, folder_map) -> tuple[int | None, list[int]]:
    """目录路径反解节点：先整段精确匹配，再逐段缩短尾部；唯一命中才算认领。

    返回 (节点 id | None, 候选 id 列表)。多个候选时交人工认领，不自动建节点。
    """
    parts = tuple(part for part in dir_parts if part)
    if not parts:
        return None, []
    for size in range(len(parts), 0, -1):
        hits = folder_map.get(parts[-size:]) or []
        if len(hits) == 1:
            return hits[0], hits
        if len(hits) > 1:
            return None, hits
    return None, []


def disk_lookup(disk: dict) -> dict:
    """把 `{rel: {name, fingerprint}}` 整理成身份比对要用的三张表。"""
    by_name: dict[str, list[str]] = defaultdict(list)
    by_ino: dict[tuple, str] = {}
    by_sig: dict[tuple, list[str]] = defaultdict(list)
    for rel, meta in disk.items():
        fp = meta["fingerprint"]
        name = meta["name"]
        by_name[name].append(rel)
        # FAT / exFAT / 网络盘上 st_ino 恒为 0：全库都挤在 (dev,0) 这一个键上，
        # 任何记录都能「命中」第一个扫到的文件，所以 ino 为 0 时不参与认领。
        if fp.get("ino"):
            by_ino.setdefault((fp.get("dev"), fp.get("ino")), rel)
        by_sig[(name, fp.get("size"), fp.get("mtime_ns"))].append(rel)
    return {"disk": disk, "by_name": dict(by_name),
            "by_ino": by_ino, "by_sig": dict(by_sig)}


def classify(entry: dict, lookups: dict, prev_fp: dict | None = None) -> dict:
    """判一条附件记录：ok / relocated / ambiguous / missing。

    认领顺序：路径原样命中 → 指纹 ino 命中 → （其余线索只列候选）。
    只有前两条会自动判定；ino 变了、或索引里根本没这条记录的历史指纹（首次扫盘 /
    索引被删）时，同名同大小同时间戳都只算线索，一律降级成 ambiguous 交人工点——
    自动认错的代价是把两条记录绑到同一个文件上，删一条带走另一条。
    """
    rel = normalize_rel(entry.get("relative_path"))
    name = entry.get("original_name") or base_name(rel)
    item = {"id": entry.get("id"), "name": name, "recorded": rel,
            "actual": "", "state": STATE_MISSING}
    if not rel:
        return item
    if rel in lookups["disk"]:
        return {**item, "state": STATE_OK, "actual": rel}
    known = _match_known(rel, name, lookups, prev_fp) or _match_by_name(rel, name, lookups, prev_fp)
    return {**item, **known} if known else item


def _match_by_name(rel: str, name: str, lookups: dict, prev_fp: dict | None) -> dict | None:
    """纯按文件名兜底：只有「索引里没这条记录的历史指纹」时才自动认领，其余列候选。"""
    hits = lookups["by_name"].get(name) or []
    if not hits:
        return None
    if len(hits) > 1 or prev_fp:
        # 有多个同名候选、或者指纹都对不上（说明这个物理文件确实没了）时，
        # 同名只当线索交人工确认：自动认领可能认到兄弟节点的同名文件上，
        # 把两条记录绑成同一个文件，删一条会带走另一条。
        return _pick(rel, hits, STATE_AMBIGUOUS)
    return {"state": STATE_RELOCATED, "actual": hits[0]}


def _match_known(rel: str, name: str, lookups: dict, prev_fp: dict | None) -> dict | None:
    """ino 命中是唯一能自动认领的证据；ino 变了（另存为 / 跨盘）只按 (name,size,mtime) 找候选。"""
    if not prev_fp:
        return None
    if prev_fp.get("ino"):
        ino_hit = lookups["by_ino"].get((prev_fp.get("dev"), prev_fp.get("ino")))
        if ino_hit:
            state = STATE_OK if ino_hit == rel else STATE_RELOCATED
            return {"state": state, "actual": ino_hit}
    sig = (name, prev_fp.get("size"), prev_fp.get("mtime_ns"))
    sig_hits = lookups["by_sig"].get(sig) or []
    if sig_hits:
        # 同名同大小同时间戳 ≠ 同一个文件：批量导出的同名图片三个值全一样。
        # 指纹里唯一能证明身份的是 ino，它没命中就说明这个物理文件已经不在盘上，
        # 候选列出来交人工点，不自动改记录。
        return _pick(rel, sig_hits, STATE_AMBIGUOUS)
    return None


def _pick(rel: str, hits: list[str], state: str) -> dict:
    ranked = sorted(hits, key=lambda path: (-suffix_score(rel, path), path))
    return {"state": state, "actual": ranked[0], "candidates": ranked[:MAX_CANDIDATES]}


def refs_by_node(nodes: list[Node]) -> dict[int, set[str]]:
    """节点 id → 它在 attachment_ids 里引用的附件 id。

    老数据只把归属写在这里、记录 node_id 为空；读侧判「归谁」都得算上这份引用。
    """
    out: dict[int, set[str]] = defaultdict(set)
    for node in nodes:
        out[node.id].update(node.attachment_ids or ())
    return out


def count_by_node(entries: list[dict],
                  node_refs: dict[int, set[str]] | None = None) -> dict[str, int]:
    """节点 id（字符串键，便于 JSON）→ 名下附件条数。

    两种归属都算：记录里的 node_id，以及节点的 attachment_ids 引用（node_refs）。
    口径必须与 node_attachments() 一致——只数 node_id 的话，引用型记录会让
    「正文预览区有 4 个附件、左树说此文件夹为空」同时成立。
    悬挂引用（attachment_ids 指向不存在的记录）不算数，那样才和列表条数对得上。
    """
    known = {e.get("id") for e in entries}
    counts: dict[str, set] = defaultdict(set)
    for entry in entries:
        if entry.get("node_id") is not None:
            counts[str(entry["node_id"])].add(entry["id"])
    for node_id, ids in (node_refs or {}).items():
        counts[str(node_id)].update(known.intersection(ids))
    return {k: len(v) for k, v in counts.items() if v}


def in_scope(entry: dict, scope: set[int] | None, refs: set[str] | None = None) -> bool:
    """这条附件是否落在节点范围内：记录 node_id 命中，或范围内某个节点引用了它。"""
    if scope is None:
        return True
    if entry.get("node_id") in scope:
        return True
    return bool(refs) and entry.get("id") in refs


def refs_of_scope(node_refs: dict[int, set[str]], scope: set[int] | None) -> set[str] | None:
    """范围内各节点引用的附件 id 并集；scope 为 None 表示不筛，直接给 None。"""
    if scope is None:
        return None
    return {aid for nid, ids in node_refs.items() if nid in scope for aid in ids}


def cross_check(nodes: list[Node], entries: list[dict]) -> dict:
    """节点 ↔ 附件的双向引用体检：谁引用了不存在的附件，谁成了孤儿。"""
    node_ids = {n.id for n in nodes}
    att_ids = {e.get("id") for e in entries}
    used: set = set()
    dangling: list[dict] = []
    for node in nodes:
        used.update(node.attachment_ids or [])
        dangling.extend(_dangling_of(node, att_ids))
    return {
        "dangling_refs": dangling,
        "ghost_attachments": _ghosts(entries, node_ids),
        "orphan_attachments": [e.get("id") for e in entries if e.get("id") not in used],
    }


def _dangling_of(node: Node, att_ids: set) -> list[dict]:
    return [
        {"node_id": node.id, "node_name": node.name, "attachment_id": aid}
        for aid in (node.attachment_ids or []) if aid not in att_ids
    ]


def _ghosts(entries: list[dict], node_ids: set) -> list[dict]:
    out: list[dict] = []
    for entry in entries:
        nid = entry.get("node_id") or entry.get("source_node_id")
        if nid not in node_ids:
            out.append({"id": entry.get("id"), "node_id": nid})
    return out
