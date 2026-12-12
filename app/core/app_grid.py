"""图标盘的格子口径：12 列 × 无限行，冲突沿同列向下推。

为什么从一维 slot 换成 (x, y)：
1. 拖拽算出来的本来就是「列 / 行」，存序号回读还得再折一次，多一层换算多一处错位；
2. 空行是合法摆放目标——桌面式拖拽允许把图标拖到最下面，序号模型得先知道总格数；
3. 序号在列数变化时整盘重排，x/y 至少能保住列。

列数固定 12，与 CSS / 前端 apps.js、apps-drag.js 同一口径（三处必须一起改）；
图标盘铺满搜索框以下整窗，窄窗口下格子缩宽并允许横向滚动，不减列、不丢坐标。

三条规则：
1. x 必须 0..11、y 非负，非法与缺失都算「待安放」；
2. 同一格只容一张卡，按数组顺序先到先得，后来者沿同列向下找第一个空位；
3. 不做交换：拖到别人头上时那个人向下让位——互相换家会让连续拖动来回弹。
"""

from __future__ import annotations

from app.core import bookmark_rules as rules

COLS = 12
Y_MAX = 999
ICON_MODES = ("auto", "text", "url")      # 站点图标：自动抓取 / 文字色块 / 自定义地址


def cell_of(item) -> tuple[int, int] | None:
    """取 (x, y)；越界、小数、字符串、bool 一律当没填。"""
    if not isinstance(item, dict):
        return None
    x = _int(item.get("x"))
    y = _int(item.get("y"))
    if x is None or y is None or not 0 <= x < COLS or not 0 <= y <= Y_MAX:
        return None
    return x, y


def upgrade(items) -> list[dict]:
    """老数据只存了 slot：折成 x/y，之后不再写回 slot。"""
    out: list[dict] = []
    for item in items:
        row = dict(item)
        if cell_of(row) is None:
            slot = _int(row.get("slot"))
            if slot is not None and slot >= 0:
                row["x"], row["y"] = slot % COLS, slot // COLS
        row.pop("slot", None)
        out.append(row)
    return out


def normalize(items) -> list[dict]:
    """补全 x/y 并解冲突；返回新列表，数组顺序不变（前端按 id 对应）。"""
    used: set[tuple[int, int]] = set()
    out: list[dict] = []
    for row in upgrade(items):
        cell = cell_of(row)
        if cell is None or cell in used:
            cell = _free(used, cell)
        used.add(cell)
        out.append(dict(row, x=cell[0], y=cell[1]))
    return out


def _free(used: set[tuple[int, int]], near) -> tuple[int, int]:
    """有落点就沿同列往下找；没落点交给行优先填空。"""
    if near is None:
        return _first_hole(used)
    x, y = near
    while (x, y) in used:
        y += 1
    return x, y


def _first_hole(used: set[tuple[int, int]]) -> tuple[int, int]:
    y = 0
    while True:
        for x in range(COLS):
            if (x, y) not in used:
                return x, y
        y += 1


def _int(raw) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        # NaN / Infinity 也会走到 int()：必须一起兜住，否则脏坐标能让整个图标盘 500。
        if isinstance(raw, float) and raw != int(raw):
            return None
        return int(raw)
    except (TypeError, ValueError, OverflowError):
        return None


def clean_items(raw, limit: int) -> list[dict]:
    """图标条目清洗：基座 + 摆位 + 图标模式，最后统一解冲突。

    摆位与图标字段必须和基座一起清洗，不能事后按位次 zip——非法条目会被丢掉，
    位次一旦错开，x/y 就会安到别人身上。
    """
    if not isinstance(raw, (list, tuple)):
        raise ValueError("图标必须是数组")
    if len(raw) > limit:
        raise ValueError(f"图标最多 {limit} 个")
    out: list[dict] = []
    for item in raw:
        cleaned = rules.item(item, (("icon", 500),))
        if cleaned is None:
            continue
        cell = cell_of(item)
        if cell is not None:
            cleaned["x"], cleaned["y"] = cell
        mode = item.get("iconType")
        cleaned["iconType"] = mode if mode in ICON_MODES else "auto"
        cleaned["bg"] = color(item.get("bg"))
        out.append(cleaned)
    return normalize(out)


def color(raw) -> str:
    """只认 #rgb / #rrggbb；其余当空串，前端用默认底色。"""
    text = str(raw or "").strip()
    if not text.startswith("#") or len(text) not in (4, 7):
        return ""
    return text if all(c in "0123456789abcdefABCDEF" for c in text[1:]) else ""
