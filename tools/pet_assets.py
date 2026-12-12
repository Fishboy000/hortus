"""桌宠可选素材包：安装 / 校验 / 打包。

桌宠素材是第三方 CC BY-NC-SA 4.0 资源，默认**不随公开仓库分发**。
这个脚本让作者和有素材包的用户把素材装回 `web/assets/pet/`，并生成
`manifest.json` 供前端判断「素材是否已安装」。

用法（在仓库根执行）：
    python tools/pet_assets.py status
    python tools/pet_assets.py verify
    python tools/pet_assets.py install --from C:\\path\\to\\pet-assets
    python tools/pet_assets.py install --zip C:\\path\\to\\hortus-pet-assets.zip --force
    python tools/pet_assets.py pack --out C:\\path\\to\\hortus-pet-assets.zip

`install` 会复制素材并重写 manifest；`verify` 只校验 manifest 和文件大小。
只依赖标准库。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = ROOT / "web" / "assets" / "pet"
MANIFEST_NAME = "manifest.json"

# 前端 pet-assets.js 的 A 表 + 敲击/音效/步态数据；缺这些时桌宠不能启动。
REQUIRED = [
    "idle.webm", "idle_stretch.webm", "idle_hum.webm", "busy_tap.webm",
    "coding.webm", "error.webm", "squat.webm", "run_left.webm",
    "run_float.webm", "run_crab.webm", "侧身急躁跑.webm", "tele_cast.webm",
    "tele_arrive.webm", "click_pout.webm", "click_shy.webm", "click_hop.webm",
    "click_tickle.webm", "click_wave.webm", "drag_hover.webm", "think_tail.webm",
    "碰撞回应-眩晕扶额.webm", "收好啦等夸.webm",
    "knock24.png", "click.wav", "move_strides.json",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _asset_files(root: Path) -> list[Path]:
    if not root.is_dir():
        raise SystemExit(f"目录不存在：{root}")
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.name not in {MANIFEST_NAME, "README.md"}
    )


def _is_pet_dir(path: Path) -> bool:
    return (path / "idle.webm").is_file()


def _locate_source(path: Path) -> Path:
    """在目录 / 解压目录里找到真正放素材的那一层。"""
    if _is_pet_dir(path):
        return path
    for child in sorted(p for p in path.rglob("*") if p.is_dir()):
        if _is_pet_dir(child):
            return child
    raise SystemExit(f"在 {path} 里没找到 idle.webm，无法识别为桌宠素材目录")


def _manifest(dest: Path) -> dict:
    files = _asset_files(dest)
    return {
        "schema": 1,
        "name": "Hortus pet assets",
        "version": "0.1.0",
        "license": "CC BY-NC-SA 4.0",
        "source": "https://github.com/PC2005-cloud/dsh-pet",
        "note": "第三方桌宠素材，仅限非商业使用；不适用 Hortus 代码许可。",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": {
            p.relative_to(dest).as_posix(): {"size": p.stat().st_size, "sha256": _sha256(p)}
            for p in files
        },
    }


def _write_manifest(dest: Path) -> dict:
    data = _manifest(dest)
    (dest / MANIFEST_NAME).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return data


def _check(dest: Path) -> tuple[bool, list[str]]:
    problems: list[str] = []
    manifest = dest / MANIFEST_NAME
    if not manifest.is_file():
        return False, ["缺少 manifest.json（先运行 install，或放入官方素材包）"]
    try:
        data = json.loads(manifest.read_text("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, [f"manifest.json 不是合法 JSON：{exc}"]
    files = data.get("files") or {}
    if not isinstance(files, dict) or not files:
        return False, ["manifest.json 没有 files 清单"]
    for name in REQUIRED:
        if not (dest / name).is_file():
            problems.append(f"缺少必需文件：{name}")
    for name, meta in files.items():
        p = dest / name
        if not p.is_file():
            problems.append(f"清单里的文件不存在：{name}")
            continue
        if isinstance(meta, dict) and meta.get("size") is not None and p.stat().st_size != meta["size"]:
            problems.append(f"文件大小不符：{name}")
    webm = sum(1 for p in dest.rglob("*.webm") if p.is_file())
    if webm < 100:
        problems.append(f"webm 数量只有 {webm}，官方素材包应有 128 段；自定义素材可忽略此项")
    return not problems, problems


def cmd_status(dest: Path) -> int:
    files = _asset_files(dest) if dest.is_dir() else []
    total = sum(p.stat().st_size for p in files)
    print(f"目录：{dest}")
    print(f"文件：{len(files)} 个，{total / 1024 / 1024:.2f} MB")
    manifest = dest / MANIFEST_NAME
    if manifest.is_file():
        print("manifest：已安装")
        ok, problems = _check(dest)
        print("校验：PASS" if ok else "校验：FAIL")
        for p in problems:
            print("  - " + p)
        return 0 if ok else 1
    print("manifest：未安装（前端会跳过桌宠，笔记功能不受影响）")
    return 1


def cmd_install(dest: Path, source: Path, force: bool) -> int:
    if dest.exists() and any(dest.iterdir()) and not force:
        raise SystemExit(f"{dest} 已有文件；确认覆盖请加 --force")
    src = _locate_source(source)
    files = _asset_files(src)
    if not files:
        raise SystemExit(f"源目录没有素材：{src}")
    dest.mkdir(parents=True, exist_ok=True)
    for p in files:
        target = dest / p.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
    data = _write_manifest(dest)
    ok, problems = _check(dest)
    print(f"已安装 {len(data['files'])} 个文件 → {dest}")
    print("校验：PASS" if ok else "校验：FAIL")
    for p in problems:
        print("  - " + p)
    return 0 if ok else 1


def cmd_verify(dest: Path) -> int:
    ok, problems = _check(dest)
    print("PASS" if ok else "FAIL")
    for p in problems:
        print("  - " + p)
    return 0 if ok else 1


def cmd_pack(dest: Path, out: Path, force: bool) -> int:
    ok, problems = _check(dest)
    if not ok:
        print("当前素材不完整，先修好再打包：")
        for p in problems:
            print("  - " + p)
        return 1
    if out.exists() and not force:
        raise SystemExit(f"{out} 已存在；确认覆盖请加 --force")
    out.parent.mkdir(parents=True, exist_ok=True)
    notice = (
        "Hortus pet assets\n"
        "Source: https://github.com/PC2005-cloud/dsh-pet\n"
        "License: CC BY-NC-SA 4.0 (Attribution-NonCommercial-ShareAlike 4.0 International)\n"
        "License text: https://creativecommons.org/licenses/by-nc-sa/4.0/\n"
        "Non-commercial only. Not covered by the Hortus code license.\n"
        "Character: community derivative of DeepSeek 'Big Fat Fish'; original by Bilibili @上善无形,\n"
        "DeepSeek version designed by Bilibili @ZipZipPipe. Keep the upstream repository link when\n"
        "redistributing or publishing a modified version.\n"
    )
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in _asset_files(dest) + [dest / MANIFEST_NAME]:
            if p.name == "NOTICE.txt":
                continue
            zf.write(p, (Path("pet") / p.relative_to(dest)).as_posix())
        zf.writestr("pet/NOTICE.txt", notice)
        readme = dest / "README.md"
        if readme.is_file():
            zf.write(readme, "pet/README.md")
    print(f"已打包：{out}（{out.stat().st_size / 1024 / 1024:.2f} MB）")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Hortus 桌宠可选素材包管理")
    ap.add_argument("command", choices=["status", "verify", "install", "pack"])
    ap.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="素材目标目录（默认 web/assets/pet）")
    ap.add_argument("--from", dest="source", type=Path, help="install：素材目录")
    ap.add_argument("--zip", dest="zip_path", type=Path, help="install：素材 zip")
    ap.add_argument("--out", type=Path, help="pack：输出 zip")
    ap.add_argument("--force", action="store_true", help="覆盖已有目标 / 输出")
    args = ap.parse_args(argv[1:])

    dest = args.dest.resolve()
    if args.command == "status":
        return cmd_status(dest)
    if args.command == "verify":
        return cmd_verify(dest)
    if args.command == "pack":
        if not args.out:
            raise SystemExit("pack 需要 --out")
        return cmd_pack(dest, args.out.resolve(), args.force)
    if args.zip_path:
        tmp = Path(tempfile.mkdtemp(prefix="hortus-pet-"))
        try:
            with zipfile.ZipFile(args.zip_path) as zf:
                zf.extractall(tmp)
            return cmd_install(dest, tmp, args.force)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if args.source:
        return cmd_install(dest, args.source.resolve(), args.force)
    raise SystemExit("install 需要 --from <目录> 或 --zip <zip>")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
