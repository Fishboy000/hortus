#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Hortus（数字花园）—— 项目地图自检器（只读，不改业务代码）

用法：
    python tools/map_check.py            # 检查，不达标退出码 1
    python tools/map_check.py --baseline # 按 .github/map_check_baseline.txt 放行既存偏差
    python tools/map_check.py --fill     # 把实测行数回填进 PROJECT_MAP.md §三 表格
    python tools/map_check.py --verbose  # 打印全部 WARN 明细

九项检查：
    [体量] 文件/函数行数（文件按角色分档）、同行多语句、参数数、嵌套层级、圈复杂度
    [依赖] 分层方向、service 互引、循环依赖
    [漂移] PROJECT_MAP §三 登记 vs 实际文件树
    [接口] PROJECT_MAP §六 接口清单 vs app/api/calls/* 暴露的方法集合
    [索引] PROJECT_MAP §四 索引的「详见页 / 小节」是否存在；模块页是否被 README 收录
    [链接] docs/**/*.md 里的本地相对链接：文件、`#L行号`、`#小节` 是否存在
    [锚点] 文档中的 `路径::符号名` 是否在 AST 中真实存在（📋 态模块跳过）
    [代码块锚点] ``` 围栏块里的 `路径::符号`（无引号包裹）同样校验符号存在
    [禁区] print 残留、无语义文件名、硬编码绝对路径

两条防静默设计：
    1. 未登记的 kind 直接 fatal —— 杜绝"计入 fails 却不打印"的黑洞
    2. 范围类检查超界一律 FAIL —— 杜绝"超界即视为通过"的 vacuous pass
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP_FILE = ROOT / "PROJECT_MAP.md"

# ---------------------------------------------------------------- 阈值
# (warn, fail) —— 超过 warn 记 WARN 不阻断，超过 fail 记 FAIL 阻断
LIMITS = {
    "func_lines": (30, 50),
    "orchestrator_lines": (25, 30),   # 编排函数：只做"调谁"，应更薄
    "params": (4, 5),
    "nesting": (2, 3),
    "complexity": (8, 10),
}

# 文件行数按角色分档：只调 FAIL，WARN 统一 200 不动。
# 起因：8 个文件长期挤在 299–300，闸门在塑形代码（import 收成一行、整行替换塞逻辑），
# 而不是在测量代码；分档后同类文件有真正的伸展空间，仍由 WARN 提醒体量偏大。
FILE_LINE_TIERS = {
    "decl": (200, 500),     # A 类：纯声明 / 规格表（本质是数据表，拆开只增加跳转）
    "logic": (200, 400),    # B 类：业务逻辑
    "test": (200, 600),     # 测试：夹具与断言天然比业务代码长
}
# A 类清单集中在此，条目尽量少且必须写明豁免理由；判不准的按 B 类（更严）处理。
DECLARATION_FILES = {
    "web/js/components/pet-timing.js": "桌宠纯数据常量表：帧号 / 随机池 / 手感参数，零逻辑；拆开只增加跳转",
    "app/core/ai_tools.py": "工具返回规格表：READ_SPECS 与描述文案占八成，函数只有 3 个",
}

LAYERS = ["core", "data", "services", "api", "platform"]
# 基础设施模块：不属于任何分层，任何层都可以 import（config / errors / events / logging）
INFRA_MODULES = {"config", "errors", "events", "logging_setup", "bootstrap"}
# 允许的方向：key 可以 import value
# 注意：同层内部引用是正常的（core→core、data→data），但 services→services 仍禁止（R3 service 互引）
ALLOWED_EDGES = {
    "core": {"core"},
    "data": {"core", "data"},
    "services": {"core", "data"},
    "api": {"core", "data", "services", "api"},
    "platform": {"platform"},
    "main": {"core", "data", "services", "api", "platform", "app"},
    "app": {"app", "core", "data", "services", "api", "platform"},
    "tests": {"core", "data", "services", "api", "platform", "app", "tests"},
    "other": {"core", "data", "services", "api", "platform", "app", "tests", "other"},
}
BANNED_NAMES = {"utils", "helpers", "common", "misc", "tools", "manager"}

# 入口清单文件：体量按「有效行」判——剔除以 <link> / <script> 开头的单行标签。
# 这类行的增长来自「又多了一个模块」，不是「又一个文件塞满了逻辑」，正好是红线想防的反面；
# 拆它反而要动登录门禁的静态优先与脚本的同步顺序（见 PROJECT_MAP §九）。
# 白名单精确到完整相对路径：别的文件不适用，照着复制一个名字也不算。
MANIFEST_FILES = {"web/index.html"}
RES_TAG = re.compile(r"^<(?:link|script)\b.*>$")

# kind 登记清单：任何 add() 使用的 kind 必须在此登记，否则 fatal
RESULT_KINDS = {
    "体量", "体量-口径", "体量-压缩", "依赖", "漂移", "锚点-失效", "锚点-文件缺失", "禁区-print",
    "禁区-文件名", "禁区-硬编码", "锚点-状态未登记",
    "接口-文档多写", "接口-代码未登记", "索引-目标缺失", "索引-小节缺失",
    "索引-未收录", "链接-文件缺失", "链接-行号越界", "链接-小节缺失",
    "锚点-代码块",
}


# ---------------------------------------------------------------- 结果收集
class Results:
    def __init__(self, verbose: bool = False):
        self.items: list[tuple[str, str, str]] = []  # (kind, level, detail)
        self.verbose = verbose

    def add(self, kind: str, level: str, detail: str) -> None:
        if kind not in RESULT_KINDS:
            fatal(f"未登记的 kind: {kind!r}（详情：{detail}）—— 请补进 RESULT_KINDS")
        if level not in ("FAIL", "WARN"):
            fatal(f"未登记的 level: {level!r}")
        self.items.append((kind, level, detail))

    def count(self, level: str) -> int:
        return sum(1 for _, lv, _ in self.items if lv == level)

    def by_kind(self, kind: str, level: str | None = None) -> list[str]:
        return [d for k, lv, d in self.items if k == kind and (level is None or lv == level)]


def fatal(msg: str) -> None:
    print(f"[FATAL] {msg}", file=sys.stderr)
    sys.exit(2)


# ---------------------------------------------------------------- 体量
def _layer_of(path: Path) -> str:
    rel = path.relative_to(ROOT).as_posix()
    if rel == "main.py":
        return "main"
    parts = rel.split("/")
    if parts[0] == "tests":
        return "tests"
    if len(parts) >= 3 and parts[0] == "app":
        return parts[1]
    if parts[0] == "app":
        return "app"
    return "other"


def _file_limits(rel: str, layer: str) -> tuple[int, int]:
    """文件体量的 (warn, fail)：测试与声明档优先，其余按业务逻辑档。"""
    if layer == "tests":
        return FILE_LINE_TIERS["test"]
    if rel in DECLARATION_FILES:
        return FILE_LINE_TIERS["decl"]
    return FILE_LINE_TIERS["logic"]


def _nesting_depth(node: ast.AST) -> int:
    best = 0

    def walk(n: ast.AST, depth: int) -> None:
        nonlocal best
        for child in ast.iter_child_nodes(n):
            if isinstance(child, (ast.If, ast.For, ast.While, ast.Try, ast.With,
                                  ast.AsyncFor, ast.AsyncWith)):
                best = max(best, depth + 1)
                walk(child, depth + 1)
            else:
                walk(child, depth)

    walk(node, 0)
    return best


def _complexity(fn: ast.AST) -> int:
    score = 1
    for n in ast.walk(fn):
        if isinstance(n, (ast.If, ast.For, ast.While, ast.ExceptHandler,
                          ast.Assert, ast.IfExp, ast.comprehension)):
            score += 1
        elif isinstance(n, ast.BoolOp):
            score += len(n.values) - 1
    return score


_COMPOUND = (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.AsyncFor,
             ast.AsyncWith, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _packed_lines(tree: ast.AST) -> dict[int, int]:
    """一行里挤了多条语句的行号 → 条数（靠 `;` 或同行堆叠压行数）。

    单行复合语句不算：`for i in x: pass` / `def f(): return 1` 这类是头部与唯一
    语句同行的正常写法，减去它自己的那一份后只剩 1 条。判定用 AST 的 lineno，
    不碰字符串，避免把字符串里的 `;` 或注释误算进来。
    """
    counts: dict[int, int] = {}
    head_bonus: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        counts[node.lineno] = counts.get(node.lineno, 0) + 1
        body = getattr(node, "body", None)
        if isinstance(node, _COMPOUND) and isinstance(body, list) \
                and body and body[0].lineno == node.lineno:
            head_bonus.add(node.lineno)
    packed: dict[int, int] = {}
    for lineno, n in counts.items():
        left = n - 1 if lineno in head_bonus else n
        if left >= 2:
            packed[lineno] = left
    return packed


def _looks_like_orchestrator(fn: ast.AST) -> bool:
    """启发式：函数体里对≥3 个不同名字发起调用，且几乎没有分支 → 像编排函数。
    仅用于 WARN，不做 FAIL 判定，避免误报噪音。"""
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    calls = {n.func.id for n in ast.walk(fn)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    branches = sum(1 for n in ast.walk(fn)
                   if isinstance(n, (ast.If, ast.For, ast.While, ast.Try)))
    return len(calls) >= 3 and branches <= 1


def _js_block_span(src: str, start: int) -> int:
    """从 start 起做花括号配对，返回该函数块的行数。

    不能用 `\\n}` 找结束——嵌套函数的内层 `}` 带缩进，会一路算到文件末尾，
    把每个内层函数都误报成上百行（实测过）。
    """
    open_at = src.find("{", start)
    if open_at < 0:
        return 0
    depth = 0
    i = open_at
    n = len(src)
    quote = ""
    line_comment = False
    block_comment = False
    while i < n:
        ch = src[i]
        if line_comment:
            if ch == "\n":
                line_comment = False
        elif block_comment:
            if ch == "*" and i + 1 < n and src[i + 1] == "/":
                block_comment = False
                i += 1
        elif quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == "/" and i + 1 < n and src[i + 1] == "/":
            line_comment = True
            i += 1
        elif ch == "/" and i + 1 < n and src[i + 1] == "*":
            block_comment = True
            i += 1
        elif ch in "\"'`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start:i].count("\n") + 1
        i += 1
    return 0


def _effective_lines(rel: str, lines: list[str]) -> int:
    """入口清单文件的体量口径：剔除以 <link> / <script> 开头的单行标签行，其余照算。

    只对 MANIFEST_FILES 生效；注释与空行照样计入，不给自己多留缝。
    """
    if rel not in MANIFEST_FILES:
        return len(lines)
    return sum(1 for ln in lines if not RES_TAG.match(ln.strip()))


def _size_note(rel: str, total: int, due: int) -> str:
    if rel not in MANIFEST_FILES or due == total:
        return f"文件 {due} 行"
    return f"有效 {due} 行（总 {total}，剔除资源标签 {total - due} 行）"


def check_size(rs: Results, files: list[Path]) -> dict[str, int]:
    """Python 用 AST；JS 只测文件行数与函数近似行数。返回 {路径: 行数}。"""
    line_count: dict[str, int] = {}
    n_files = n_funcs = n_orch = n_packed = 0

    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        try:
            src = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            rs.add("禁区-硬编码", "WARN", f"{rel}：无法按 UTF-8 读取")
            continue
        lines = src.splitlines()
        due = _effective_lines(rel, lines)
        line_count[rel] = len(lines)
        n_files += 1

        w, f = _file_limits(rel, _layer_of(p))
        if due > f:
            rs.add("体量", "FAIL", f"{rel}：{_size_note(rel, len(lines), due)} > 红线 {f}")
        elif due > w:
            rs.add("体量", "WARN", f"{rel}：{_size_note(rel, len(lines), due)} > 建议 {w}")
        if due != len(lines):
            rs.add("体量-口径", "WARN",
                   f"{rel}：总 {len(lines)} 行，按有效 {due} 行判"
                   f"（剔除资源标签 {len(lines) - due} 行，见 PROJECT_MAP §九）")

        if p.suffix == ".js":
            for m in re.finditer(r"function\s+(\w+)\s*\(", src):
                span = _js_block_span(src, m.start())
                n_funcs += 1
                _judge_func(rs, f"{rel}::{m.group(1)}", span, 0, 0, False)
            continue

        if p.suffix != ".py":
            continue          # css / html 只统计文件行数，不走 AST（此前误报过语法错误）

        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            rs.add("体量", "FAIL", f"{rel}：语法错误 {e}")
            continue

        for lineno, n in _packed_lines(tree).items():
            n_packed += 1
            rs.add("体量-压缩", "WARN",
                   f"{rel}:{lineno}：一行 {n} 条语句（靠压行数过关），应拆成独立行")

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            n_funcs += 1
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            args = node.args
            n_params = len(args.posonlyargs) + len(args.args) + len(args.kwonlyargs)
            orch = _looks_like_orchestrator(node)
            if orch:
                n_orch += 1
            _judge_func(rs, f"{rel}::{node.name}", span, n_params,
                        _nesting_depth(node), orch)
            w, f = LIMITS["complexity"]
            cc = _complexity(node)
            if cc > f:
                rs.add("体量", "FAIL", f"{rel}::{node.name}：圈复杂度 {cc} > 红线 {f}")
            elif cc > w:
                rs.add("体量", "WARN", f"{rel}::{node.name}：圈复杂度 {cc} > 建议 {w}")

    return {"__files__": n_files, "__funcs__": n_funcs, "__orch__": n_orch,
            "__packed__": n_packed, "__lines__": line_count}


def _judge_func(rs: Results, name: str, span: int, n_params: int,
                nesting: int, orch: bool) -> None:
    key = "orchestrator_lines" if orch else "func_lines"
    w, f = LIMITS[key]
    label = "编排函数" if orch else "函数"
    if span > f:
        rs.add("体量", "FAIL", f"{name}：{label} {span} 行 > 红线 {f}")
    elif span > w:
        rs.add("体量", "WARN", f"{name}：{label} {span} 行 > 建议 {w}")

    w, f = LIMITS["params"]
    if n_params > f:
        rs.add("体量", "FAIL", f"{name}：参数 {n_params} 个 > 红线 {f}")
    elif n_params > w:
        rs.add("体量", "WARN", f"{name}：参数 {n_params} 个 > 建议 {w}")

    w, f = LIMITS["nesting"]
    if nesting > f:
        rs.add("体量", "FAIL", f"{name}：嵌套 {nesting} 层 > 红线 {f}")
    elif nesting > w:
        rs.add("体量", "WARN", f"{name}：嵌套 {nesting} 层 > 建议 {w}")


# ---------------------------------------------------------------- 依赖
def _imported_layer(mod: str, cur_layer: str) -> str | None:
    """把 import 的模块名映射到本项目层；不属于本项目 / 不属于任何层返回 None。"""
    if not mod.startswith("app"):
        return None
    parts = mod.split(".")
    if len(parts) >= 2 and parts[1] in INFRA_MODULES:
        return None                    # 基础设施：跨层可用，不参与方向判定
    if len(parts) >= 2 and parts[1] in LAYERS:
        return parts[1]
    return "app"


def check_deps(rs: Results, py_files: list[Path]) -> None:
    graph: dict[str, set[str]] = {}
    bad_edges = 0
    svc_mutual = 0

    for p in py_files:
        rel = p.relative_to(ROOT).as_posix()
        cur = _layer_of(p)
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        deps: set[str] = set()
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            for m in mods:
                tgt = _imported_layer(m, cur)
                if tgt is None:
                    continue
                deps.add(tgt)
                if tgt not in ALLOWED_EDGES.get(cur, set()):
                    bad_edges += 1
                    rs.add("依赖", "FAIL", f"{rel}：{cur} 反向 import {tgt}（{m}）")
                if cur == "services" and tgt == "services":
                    svc_mutual += 1
        graph[rel] = deps

    # 循环依赖（层粒度）
    seen: set[frozenset[str]] = set()
    for src, targets in graph.items():
        for t in targets:
            pair = frozenset({_layer_of(ROOT / src), t})
            if pair in seen or len(pair) < 2:
                continue
            seen.add(pair)
            a, b = tuple(pair)
            if b in ALLOWED_EDGES.get(a, set()) and a in ALLOWED_EDGES.get(b, set()):
                rs.add("依赖", "FAIL", f"循环依赖：层 {a} ↔ {b}")


# ---------------------------------------------------------------- 漂移
FIRST_COL_RE = re.compile(r"\|\s*`([^`]+)`")


def _section_three_rows(map_text: str) -> list[str]:
    """只取 §三 模块索引区内的表格行。
    不这么限定会把 §十 禁区里举例的 utils.py、命令行片段误当登记项。"""
    rows: list[str] = []
    in_section = False
    for line in map_text.splitlines():
        if line.startswith("## §三"):
            in_section = True
            continue
        if in_section and line.startswith("## §四"):
            break
        if in_section and line.startswith("|"):
            rows.append(line)
    return rows


def _registered_paths(map_text: str) -> list[str]:
    """从 §三 表格第一列抽取文件路径。"""
    out: list[str] = []
    for line in _section_three_rows(map_text):
        m = FIRST_COL_RE.match(line)
        if m:
            out.append(m.group(1))
    return sorted(set(out))


def check_drift(rs: Results, map_text: str, actual: set[str],
                planned: set[str]) -> tuple[int, int]:
    """返回 (待建数, 失效数)。

    关键设计：登记为 📋（规划态）的模块文件尚不存在，属『待建』而非『漂移』。
    若一律判 FAIL，项目初期会长期全红，诱发"习惯性忽略报错"——与 §九 锚点跳过原则一致。
    """
    reg = _registered_paths(map_text)
    reg_set = set(reg)
    pending = 0
    broken = 0

    for p in reg:
        if p.endswith("/") or p in actual:
            continue  # 目录登记项不逐个比对
        if p in planned:
            pending += 1
            continue
        rs.add("漂移", "FAIL", f"登记但不存在（非规划态）：{p}")
        broken += 1

    for p in sorted(actual - reg_set):
        if p.endswith("/__init__.py") or p == "__init__.py":
            continue                   # 空的包标记文件不需要在地图里登记
        rs.add("漂移", "FAIL", f"实际存在但未登记：{p}")
        broken += 1

    return pending, broken


# ---------------------------------------------------------------- 锚点
ANCHOR_RE = re.compile(r"`([A-Za-z0-9_./\-]+\.(?:py|js|css))::([A-Za-z_][A-Za-z0-9_]*)`")


def _symbol_index(files: list[Path]) -> dict[str, set[str]]:
    """{相对路径: {顶层符号名, ...}}；类的方法名一并收录为 `Class.method`。"""
    idx: dict[str, set[str]] = {}
    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        syms: set[str] = set()
        try:
            src = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            idx[rel] = syms
            continue
        if p.suffix == ".py":
            try:
                tree = ast.parse(src)
            except SyntaxError:
                idx[rel] = syms
                continue
            for node in tree.body:
                # 模块级常量（CONFIG / PUSH_EVENTS 等）同样是文档可引用的符号
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            syms.add(target.id)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    syms.add(node.target.id)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    syms.add(node.name)
                if isinstance(node, ast.ClassDef):
                    for sub in node.body:
                        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            syms.add(f"{node.name}.{sub.name}")
        else:
            for m in re.finditer(r"(?:function|class)\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=",
                                 src):
                syms.add(m.group(1) or m.group(2))
            # 对象字面量里的方法 / 箭头属性（如 api.js 的 `graphData: (opts) => …`）。
            # 此前只认 function/const，导致文档引用这类符号会被误判为不存在。
            for m in re.finditer(r"\b(\w+)\s*:\s*(?:async\s+)?(?:function\b|\()", src):
                syms.add(m.group(1))
        idx[rel] = syms
    return idx


def _planned_modules(map_text: str) -> set[str]:
    """§三 中状态为 📋 的模块路径 —— 其锚点为规划值，跳过校验。"""
    planned: set[str] = set()
    for line in _section_three_rows(map_text):
        if "📋" not in line:
            continue
        m = FIRST_COL_RE.match(line)
        if m:
            planned.add(m.group(1))
    return planned


def check_anchors(rs: Results, md_files: list[Path], idx: dict[str, set[str]],
                  planned: set[str], files: list[Path]) -> tuple[int, int, int]:
    total = failed = skipped = 0
    known = {p.relative_to(ROOT).as_posix() for p in files}

    for md in md_files:
        rel_md = md.relative_to(ROOT).as_posix()
        try:
            text = md.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for m in ANCHOR_RE.finditer(text):
            path, sym = m.group(1), m.group(2)
            total += 1
            if path not in known:
                if path in planned:
                    skipped += 1
                    continue
                rs.add("锚点-文件缺失", "FAIL", f"{rel_md}：锚点指向不存在的文件 {path}::{sym}")
                failed += 1
                continue
            if path in planned and not idx.get(path):
                skipped += 1
                continue
            if sym not in idx.get(path, set()):
                # 超界/越界一律 FAIL，不做任何"视为通过"的兜底
                rs.add("锚点-失效", "FAIL", f"{rel_md}：{path}::{sym} 不存在（代码改了文档没跟）")
                failed += 1
    return total, failed, skipped


# ---------------------------------------------------------------- 接口清单 vs calls
def _section_six_names(map_text: str) -> list[str]:
    """§六 表格第一列的逻辑接口名（`域.动作` 或扁平名）。"""
    names: list[str] = []
    in_section = False
    for line in map_text.splitlines():
        if line.startswith("## §六"):
            in_section = True
            continue
        if in_section and line.startswith("## §七"):
            break
        if in_section:
            m = re.match(r"\| `([^`]+)`", line)
            if m:
                names.append(m.group(1))
    return names


def _calls_methods() -> set[str]:
    """app/api/calls/*.py 中 Api 多重继承暴露的公开方法（排除 `_` 开头）。"""
    out: set[str] = set()
    for p in sorted((ROOT / "app/api/calls").glob("*.py")):
        if p.name == "__init__.py":
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and not sub.name.startswith("_"):
                    out.add(sub.name)
    return out


def check_interfaces(rs: Results, map_text: str) -> tuple[int, int, list[str], list[str]]:
    """§六 登记 vs calls 实际暴露。扁平名口径：点号换下划线（现有 100=100 的既有约定）。"""
    doc = _section_six_names(map_text)
    code = _calls_methods()
    doc_bridge = {n.replace(".", "_") for n in doc}
    doc_only = sorted(doc_bridge - code)
    code_only = sorted(code - doc_bridge)
    for n in doc_only:
        rs.add("接口-文档多写", "FAIL", f"§六 登记 `{n}`，但 calls 未暴露同名方法")
    for n in code_only:
        rs.add("接口-代码未登记", "FAIL", f"calls 暴露 `{n}`，但 §六 未登记")
    return len(doc), len(code), doc_only, code_only


# ---------------------------------------------------------------- §四 索引 / README 收录
CN_NUM = "一二三四五六七八九十"
SECTION_TOKEN_RE = re.compile(rf"§([{CN_NUM}]+(?:之[{CN_NUM}]+)?)")
MODULE_EXEMPT = {"园丁与AI助手.md"}


def _module_heading_tokens(path: Path) -> set[str]:
    """模块页 `## 二、…` / `## 六之二、…` 形式的章节号。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return set()
    return {m.group(1) for m in re.finditer(
        rf"^#{{1,6}}\s*([{CN_NUM}]+(?:之[{CN_NUM}]+)?)、", text, re.M)}


def _section_four_rows(map_text: str) -> list[tuple[str, str]]:
    """§四 索引表的 (编号, "详见页"单元格)。"""
    rows: list[tuple[str, str]] = []
    in_section = False
    for line in map_text.splitlines():
        if line.startswith("## §四"):
            in_section = True
            continue
        if in_section and line.startswith("## §五"):
            break
        if in_section and line.startswith("|") and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5 and cells[0].isdigit():
                rows.append((cells[0], cells[-1]))
    return rows


def check_section_four(rs: Results, map_text: str) -> tuple[int, int, int]:
    """§四 每条索引的「详见页」必须存在，且该页确有对应小节。"""
    rows = _section_four_rows(map_text)
    target_missing = section_missing = 0
    for num, cell in rows:
        m = re.search(r"\]\(([^)]+)\)", cell)
        if not m:
            rs.add("索引-目标缺失", "FAIL", f"§四 第 {num} 条：找不到「详见页」链接")
            target_missing += 1
            continue
        target = (ROOT / m.group(1)).resolve()
        if not target.exists():
            rs.add("索引-目标缺失", "FAIL", f"§四 第 {num} 条：详见页 {m.group(1)} 不存在")
            target_missing += 1
            continue
        tokens = SECTION_TOKEN_RE.findall(cell)
        if not tokens:
            rs.add("索引-小节缺失", "FAIL", f"§四 第 {num} 条：详见页未写小节号")
            section_missing += 1
            continue
        nums = _module_heading_tokens(target)
        for tok in tokens:
            if tok not in nums:
                rs.add("索引-小节缺失", "FAIL",
                       f"§四 第 {num} 条：{m.group(1)} 无小节「§{tok}」")
                section_missing += 1
    return len(rows), target_missing, section_missing


def check_module_coverage(rs: Results, docs_root: Path) -> tuple[int, int, int, int]:
    """模块页 ↔ docs/README.md 双向收录；园丁页冻结，显式豁免。"""
    readme = docs_root / "README.md"
    if not readme.exists():
        rs.add("索引-未收录", "FAIL", "docs/README.md 不存在")
        return 0, 0, 0, 1

    text = readme.read_text(encoding="utf-8")
    tree_start = text.find("## 目录")
    fence_a = text.find("```", tree_start)
    fence_b = text.find("```", fence_a + 3)
    tree = text[fence_a:fence_b] if 0 <= fence_a < fence_b else ""
    table = text[text.find("## 模块手册"):]

    pages = sorted((docs_root / "04-模块手册").glob("*.md"))
    ok = exempt = bad = 0
    for p in pages:
        if p.name in MODULE_EXEMPT:
            exempt += 1
            continue
        in_tree = p.name in tree
        in_table = f"04-模块手册/{p.name}" in table
        if in_tree and in_table:
            ok += 1
            continue
        bad += 1
        where = "目录树" if not in_tree else "模块表"
        rs.add("索引-未收录", "FAIL", f"模块页 {p.name} 未被 README {where} 收录")

    for m in re.finditer(r"04-模块手册/([^\s`|)]+\.md)", text):
        if not (docs_root / "04-模块手册" / m.group(1)).exists():
            bad += 1
            rs.add("索引-未收录", "FAIL", f"README 指向不存在的模块页 {m.group(1)}")
    return len(pages), ok, exempt, bad


# ---------------------------------------------------------------- docs 相对链接
LINK_RE = re.compile(r"(!?)\[([^\]\n]*)\]\(([^)\n]*)\)")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
LINE_RANGE_RE = re.compile(r"L(\d+)(?:-L(\d+))?")


def _code_ranges(text: str) -> list[tuple[int, int]]:
    """``` 围栏块 + 行内代码的字符区间；其中的示例链接一律不参与链接校验。"""
    ranges: list[tuple[int, int]] = []
    lines = text.splitlines(True)
    offs = [0]
    for ln in lines:
        offs.append(offs[-1] + len(ln))
    inblock = False
    start = 0
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("```"):
            if not inblock:
                inblock = True
                start = offs[i]
            else:
                inblock = False
                ranges.append((start, offs[i] + len(ln)))
    if inblock:
        ranges.append((start, len(text)))
    for m in INLINE_CODE_RE.finditer(text):
        ranges.append((m.start(), m.end()))
    return ranges


def _headings(text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^#{1,6}\s+(.+)$", text, re.M)]


def check_links(rs: Results, md_files: list[Path]) -> tuple[int, int, int]:
    """本地相对链接：目标文件 / `#L行号` / `#小节` 必须存在。"""
    total = frags = bad = 0
    for md in md_files:
        rel_md = md.relative_to(ROOT).as_posix()
        try:
            text = md.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        ranges = _code_ranges(text)
        for m in LINK_RE.finditer(text):
            if m.group(1) == "!":          # 图片链接不参与（目标多半是运行时资源）
                continue
            start = m.start()
            if any(a <= start < b for a, b in ranges):
                continue                    # 围栏 / 行内代码里的语法演示
            if start > 0 and text[start - 1] == "[":
                continue                    # [[显示名|att_id]] 这类 wiki 语法
            dest = m.group(3).strip()
            if not dest or dest.startswith(
                    ("http://", "https://", "file://", "mailto:", "#", "data:")):
                continue
            if dest.startswith("<") and dest.endswith(">"):
                dest = dest[1:-1].strip()
            line_no = text.count("\n", 0, start) + 1
            raw, sep, frag = dest.partition("#")
            raw = raw.replace("\\", "/").strip()
            if not raw:
                continue
            total += 1
            target = (md.parent / raw).resolve()
            if not target.exists():
                rs.add("链接-文件缺失", "FAIL", f"{rel_md}:{line_no}：{dest} 目标文件不存在")
                bad += 1
                continue
            if not sep or not frag:
                continue
            frags += 1
            lr = LINE_RANGE_RE.fullmatch(frag)
            if lr:
                try:
                    n = len(target.read_text(encoding="utf-8").splitlines())
                except (UnicodeDecodeError, OSError):
                    continue
                a = int(lr.group(1))
                b = int(lr.group(2) or a)
                if a < 1 or b < a or b > n:
                    rs.add("链接-行号越界", "FAIL",
                           f"{rel_md}:{line_no}：{dest} 行号越界（目标仅 {n} 行）")
                    bad += 1
            else:
                try:
                    heads = _headings(target.read_text(encoding="utf-8"))
                except (UnicodeDecodeError, OSError):
                    continue
                if not any(frag in h for h in heads):
                    rs.add("链接-小节缺失", "FAIL",
                           f"{rel_md}:{line_no}：{dest} 小节「{frag}」不存在")
                    bad += 1
    return total, frags, bad


# ---------------------------------------------------------------- 代码块内的锚点
CODEBLOCK_ANCHOR_RE = re.compile(
    r"([A-Za-z0-9_./\-]+\.(?:py|js|css))::([A-Za-z_][A-Za-z0-9_]*)")
# 存量已清零（知识图谱.md::graph_data 已改指真实定义处 content.py）→ 升 FAIL 阻断。
CODEBLOCK_LEVEL = "FAIL"


def _resolve_doc_path(path: str, known: set[str],
                      by_base: dict[str, list[str]]) -> str | None:
    """文档里的路径写法可能是全路径 / 裸文件名 / 局部路径，按唯一命中解析。"""
    if path in known:
        return path
    cands = by_base.get(path.rsplit("/", 1)[-1], [])
    if len(cands) == 1:
        return cands[0]
    cands = sorted(r for r in known if r == path or r.endswith("/" + path))
    return cands[0] if len(cands) == 1 else None


def check_codeblock_anchors(rs: Results, md_files: list[Path],
                            idx: dict[str, set[str]],
                            planned: set[str]) -> tuple[int, int]:
    """``` 围栏块内未加反引号的 `路径::符号` 也纳入符号存在性校验。"""
    known = set(idx)
    by_base: dict[str, list[str]] = {}
    for rel in known:
        by_base.setdefault(rel.rsplit("/", 1)[-1], []).append(rel)

    total = bad = 0
    for md in md_files:
        rel_md = md.relative_to(ROOT).as_posix()
        try:
            text = md.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        inblock = False
        for line_no, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("```"):
                inblock = not inblock
                continue
            if not inblock:
                continue
            # 反引号包裹的锚点已由 [锚点] 校验，这里只取裸写法，避免重复计数
            masked = INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), line)
            for m in CODEBLOCK_ANCHOR_RE.finditer(masked):
                path, sym = m.group(1), m.group(2)
                total += 1
                resolved = _resolve_doc_path(path, known, by_base)
                if resolved is None:
                    if path in planned:
                        continue
                    rs.add("锚点-代码块", CODEBLOCK_LEVEL,
                           f"{rel_md}:{line_no}：{path}::{sym} 文件不存在")
                    bad += 1
                    continue
                if resolved in planned and not idx.get(resolved):
                    continue
                if sym not in idx.get(resolved, set()):
                    rs.add("锚点-代码块", CODEBLOCK_LEVEL,
                           f"{rel_md}:{line_no}：{path}::{sym} 符号不存在"
                           f"（解析到 {resolved}）")
                    bad += 1
    return total, bad


# ---------------------------------------------------------------- 禁区
ABS_PATH_RE = re.compile(r"""["'](?:[A-Za-z]:[\\/]|/(?:Users|home|mnt)/)[^"']{3,}["']""")
# 集中配置处的显式白名单：config.py 本就是放路径的地方（规范要求"显式登记，不许悄悄绕过"）
HARDCODE_WHITELIST = {"app/config.py"}


def check_forbidden(rs: Results, files: list[Path]) -> None:
    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        stem = p.stem.lower()
        if stem in BANNED_NAMES:
            rs.add("禁区-文件名", "FAIL", f"{rel}：无语义文件名（{p.stem}）应改名")
        try:
            src = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if p.suffix == ".py":
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                        and node.func.id == "print":
                    rs.add("禁区-print", "FAIL",
                           f"{rel}：第 {node.lineno} 行 print 调试残留，改用 logging")
        if rel in HARDCODE_WHITELIST:
            continue
        for m in ABS_PATH_RE.finditer(src):
            frag = m.group(0)[:40]
            rs.add("禁区-硬编码", "FAIL", f"{rel}：硬编码路径 {frag}… 应进 config.py")


# ---------------------------------------------------------------- 回填
def fill_line_counts(map_text: str, line_count: dict[str, int]) -> str:
    """把 §三 表格的『行数』列回填为实测值（C2：文档不写动态计数，由脚本生成）。"""
    out: list[str] = []
    for line in map_text.splitlines():
        if line.startswith("| `") and line.count("|") >= 6:
            cells = line.split("|")
            path_m = re.search(r"`([^`]+)`", cells[1])
            if path_m and len(cells) >= 6:
                rel = path_m.group(1)
                if rel in line_count:
                    cells[-3] = f" {line_count[rel]} "
                    line = "|".join(cells)
        out.append(line)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- 主流程
def collect_files() -> tuple[list[Path], list[Path]]:
    """扫描范围：app/**、main.py、tests/**（Python + Node 测试）；web/** 排除 vendor（前端）。
    tools/ 下的 checker 自身不参与业务检查。"""
    py: list[Path] = []
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if ".venv" in rel.parts or "tools" in rel.parts:
            continue
        posix = rel.as_posix()
        if posix.startswith("app/") or posix.startswith("tests/") or posix == "main.py":
            py.append(p)

    web: list[Path] = [p for p in (ROOT / "tests").rglob("*.js")]
    if (ROOT / "web").exists():
        for p in (ROOT / "web").rglob("*"):
            rel = p.relative_to(ROOT)
            # vendor/ 与 ext/ 都是外挂包（第三方或独立页面），不参与本项目代码体量统计。
            # ext/ 下的工具是整包塞进来的打包产物，扫进来只会刷出成百条行数 WARN。
            if "vendor" in rel.parts or rel.parts[:2] == ("web", "ext"):
                continue
            if p.suffix in (".js", ".css", ".html"):
                web.append(p)
    return sorted(set(py)), sorted(set(web))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fill", action="store_true", help="回填 §三 行数")
    ap.add_argument("--verbose", action="store_true", help="打印全部 WARN")
    ap.add_argument("--baseline", action="store_true",
                    help="按 .github/map_check_baseline.txt 放行既存偏差；只拦新增 FAIL")
    args = ap.parse_args()

    if not MAP_FILE.exists():
        fatal(f"找不到 {MAP_FILE}")
    map_text = MAP_FILE.read_text(encoding="utf-8")

    py_files, web_files = collect_files()
    all_files = py_files + web_files
    indexable = {
        p.relative_to(ROOT).as_posix()
        for p in all_files
        if not (p.as_posix().endswith("/__init__.py") or p.as_posix() == "__init__.py")
    }
    rs = Results(verbose=args.verbose)

    for rel in sorted(MANIFEST_FILES - {p.relative_to(ROOT).as_posix() for p in all_files}):
        rs.add("体量-口径", "WARN",
               f"白名单里的 {rel} 不在扫描范围（改名或移走了？）——口径已不再命中，别以为还豁免着")

    stats = check_size(rs, all_files)
    line_count = stats["__lines__"]
    check_deps(rs, py_files)
    planned = _planned_modules(map_text)
    pending, broken = check_drift(
        rs, map_text, {p.relative_to(ROOT).as_posix() for p in all_files}, planned)
    idx = _symbol_index(all_files)
    md_files = sorted([MAP_FILE] + list((ROOT / "docs").rglob("*.md")))
    total, failed, skipped = check_anchors(rs, md_files, idx, planned, all_files)
    i_doc, i_code, doc_only, code_only = check_interfaces(rs, map_text)
    s4_rows, s4_missing, s4_sec = check_section_four(rs, map_text)
    m_pages, m_ok, m_exempt, _ = check_module_coverage(rs, ROOT / "docs")
    cb_total, cb_bad = check_codeblock_anchors(rs, md_files, idx, planned)
    l_total, l_frag, l_bad = check_links(rs, md_files)
    check_forbidden(rs, py_files)

    if args.fill:
        MAP_FILE.write_text(fill_line_counts(map_text, line_count), encoding="utf-8")
        print(f"[回填] PROJECT_MAP.md §三 行数已更新（{len(line_count)} 个文件）")
        return 0

    # -------- 输出（三段式）--------
    def dump(kind: str, limit: int = 6) -> None:
        items = rs.by_kind(kind)
        for d in (items if args.verbose else items[:limit]):
            print(f"    - {d}")
        if not args.verbose and len(items) > limit:
            print(f"    … 还有 {len(items) - limit} 条（--verbose 查看全部）")

    print(f"[体量]  文件 {stats['__files__']} 个，超标 {len(rs.by_kind('体量', 'FAIL'))} 处"
          f"；函数 {stats['__funcs__']} 个（其中编排 {stats['__orch__']}）"
          f"；同行多语句 {stats['__packed__']} 处")
    dump("体量")
    dump("体量-口径")
    dump("体量-压缩")
    print(f"[依赖]  违规 {len(rs.by_kind('依赖'))} 处")
    dump("依赖")
    print(f"[漂移]  登记 {len(_registered_paths(map_text))} / 可比 {len(indexable)}"
          f" → 失效 {broken}，待建 {pending}（📋 规划态；__init__.py 包标记不计）")
    dump("漂移")
    print(f"[接口]  §六 登记 {i_doc} 条 / calls 暴露 {i_code} 个"
          f" → 文档多写 {len(doc_only)}，代码未登记 {len(code_only)}")
    dump("接口-文档多写")
    dump("接口-代码未登记")
    print(f"[索引]  §四 {s4_rows} 条 → 目标缺失 {s4_missing}，小节缺失 {s4_sec}"
          f"；模块页 {m_pages} 页，README 收录 {m_ok}"
          f"（豁免 {m_exempt}：{'、'.join(sorted(MODULE_EXEMPT))}）")
    dump("索引-目标缺失")
    dump("索引-小节缺失")
    dump("索引-未收录")
    print(f"[锚点]  校验 {total} 个，失效 {failed}，跳过 {skipped}（📋 规划态）")
    dump("锚点-失效")
    dump("锚点-文件缺失")
    cb_note = (f"违规 {cb_bad} 条，先按 WARN 输出，修完再升 FAIL"
               if cb_bad else "无违规")
    print(f"[代码块锚点]  校验 {cb_total} 个 → 失效 {cb_bad}（{cb_note}）")
    dump("锚点-代码块")
    print(f"[链接]  本地相对链接 {l_total} 条（带片段 {l_frag}）→ 失效 {l_bad}")
    dump("链接-文件缺失")
    dump("链接-行号越界")
    dump("链接-小节缺失")
    nforb = sum(len(rs.by_kind(k)) for k in ("禁区-print", "禁区-文件名", "禁区-硬编码"))
    print(f"[禁区]  {nforb} 处"
          f"（print {len(rs.by_kind('禁区-print'))} / 文件名 {len(rs.by_kind('禁区-文件名'))}"
          f" / 硬编码 {len(rs.by_kind('禁区-硬编码'))}）")
    dump("禁区-print")
    dump("禁区-硬编码")

    fails, warns = rs.count("FAIL"), rs.count("WARN")
    if fails and args.baseline:
        baseline_file = ROOT / ".github" / "map_check_baseline.txt"
        try:
            baseline = int(baseline_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            print(f"\n结论：FAIL —— 无法读取基线文件 {baseline_file}，请检查 .github/map_check_baseline.txt")
            return 1
        if fails <= baseline:
            print(f"\n结论：PASS（基线模式） —— {fails} 项既存不达标（基线 {baseline}），未新增；WARN {warns} 项")
            return 0
        print(f"\n结论：FAIL —— {fails} 项不达标（基线 {baseline}，新增 {fails - baseline} 项），需修复后再交付")
        return 1
    if fails:
        print(f"\n结论：FAIL —— {fails} 项不达标（WARN {warns} 项），需修复后再交付")
        return 1
    print(f"\n结论：PASS（WARN {warns} 项，建议整改但不阻断）")
    return 0


if __name__ == "__main__":
    # Windows 控制台默认 GBK，[漂移]/[锚点] 两行里的 📋 会让 print 抛 UnicodeEncodeError，
    # 检查全跑完了却拿不到结论（2026-11-01 并仓后首次实测复现）。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
