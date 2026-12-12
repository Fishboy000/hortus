#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI 隐私门禁：扫描已跟踪文件里是否出现真实知识库节点名。

设计要点：真实名的明文只存在于作者本机未跟踪的脱敏映射文件，
公开仓库拿不到也不该拿到。本脚本只读 `tools/privacy_digest.txt` 里的单向 SHA-256，
因此能安全地在 CI 里跑——命中时只报文件名、行号和哈希前缀，不回显真实名。

基线：`.github/privacy_baseline.txt`，每行 `文件<TAB>哈希前 12 位`。
基线内是已披露的既存命中；基线外出现新命中即 fail（exit 1）。
既存命中修掉后，从基线里删掉对应行即可（只减不增是安全方向）。

生成/更新数据由作者本机的脱敏工具完成（不随仓库分发）。
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIGEST = ROOT / "tools" / "privacy_digest.txt"
BASELINE = ROOT / ".github" / "privacy_baseline.txt"

# 第三方中文口令强度字典，命中纯属同名（见映射表反查注意段）
SKIP_NAMES = ("abracadabra-cn-DbuvXrrA.js",)
CJK = re.compile(r"[\u3400-\u9fff]+")


def load_digest() -> dict[int, set[str]]:
    """读哈希清单，返回 {长度: {sha256, ...}}。"""
    by_len: dict[int, set[str]] = {}
    for line in DIGEST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        length, digest = line.split("\t", 1)
        by_len.setdefault(int(length), set()).add(digest.strip())
    return by_len


def load_baseline() -> set[tuple[str, str]]:
    if not BASELINE.exists():
        return set()
    out = set()
    for line in BASELINE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t", 1)
        if len(parts) == 2:
            out.add((parts[0], parts[1].strip()))
    return out


def tracked_files() -> list[str]:
    raw = subprocess.check_output(
        ["git", "-c", "core.quotepath=false", "ls-files"], cwd=ROOT
    )
    return [f for f in raw.decode("utf-8").splitlines()
            if not any(s in f for s in SKIP_NAMES)]


def scan(by_len: dict[int, set[str]]) -> list[tuple[str, str, int]]:
    """返回 (文件, 哈希前12位, 行号) 列表；同一文件同一名字只报首次出现的行。"""
    lengths = sorted(by_len)
    found: list[tuple[str, str, int]] = []
    seen: set[tuple[str, str]] = set()
    for rel in tracked_files():
        path = ROOT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for run in CJK.findall(line):
                n = len(run)
                for size in lengths:
                    if size > n:
                        continue
                    targets = by_len[size]
                    for i in range(n - size + 1):
                        sub = run[i:i + size]
                        h = hashlib.sha256(sub.encode("utf-8")).hexdigest()
                        if h in targets:
                            key = (rel, h[:12])
                            if key not in seen:
                                seen.add(key)
                                found.append((rel, h[:12], lineno))
    return found


def main() -> int:
    if not DIGEST.exists():
        print("缺少 tools/privacy_digest.txt")
        return 2
    by_len = load_digest()
    baseline = load_baseline()
    hits = scan(by_len)
    new = [h for h in hits if (h[0], h[1]) not in baseline]
    gone = [(f, h) for f, h in baseline if (f, h) not in {(a, b) for a, b, _ in hits}]

    total_names = sum(len(v) for v in by_len.values())
    print("隐私门禁：%d 条哈希（长度 %d~%d）｜命中 %d 处｜基线 %d 条"
          % (total_names, min(by_len), max(by_len), len(hits), len(baseline)))
    if gone:
        print("已从文件中消失的基线项 %d 条（可从基线移除）" % len(gone))
    if new:
        print("**新增命中 %d 处（真实名不回显，仅列位置）：**" % len(new))
        for rel, h, lineno in sorted(new):
            print("  %s:%d  <%s>" % (rel, lineno, h))
        print("请按脱敏映射口径改用虚构名，或从基线移除已修项。")
        return 1
    print("新增命中 0 处，通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
