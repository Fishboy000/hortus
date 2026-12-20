"""在桌面创建「Hortus」快捷方式：无控制台、带自己的图标。

创建成功后会顺手清掉旧的「数字花园」快捷方式，避免桌面上出现两个入口。

用法（在 garden_v2 目录下）：
    python tools/make_shortcut.py            # 建到桌面
    python tools/make_shortcut.py --remove   # 删掉桌面快捷方式

启动链路：快捷方式 → wscript.exe（GUI 宿主）→ launch.vbs → pythonw.exe → main.py。
launch.vbs 自己检查 / 重建 venv，然后直接启动 GUI 子系统的 pythonw；整条链路
没有 .bat、没有 cmd.exe，Win11 换成 Windows Terminal 也不会闪黑框。日志写文件，
关窗后主进程自行退出。run.bat 只保留给手动排查 / 重建环境，不再参与日常启动。

启动参数固定带 --window：走 pywebview 独立窗口（frameless，系统标题栏由前端自绘），
不再用 Edge --app 外壳。pywebview 不可用时 main.py 内部会自行回退到浏览器。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
from pathlib import Path

try:
    from win32com.client import Dispatch
except ImportError:                       # pragma: no cover - 环境缺失时给出可执行建议
    sys.exit("缺少 pywin32，先装：.venv\\Scripts\\python -m pip install pywin32")

ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "web" / "assets" / "app.ico"
ICON_CACHE = ROOT / "web" / "assets" / "_shortcut"
NAME = "Hortus.lnk"
LEGACY_NAMES = ("数字花园.lnk", "数字花园.exe.lnk")


def versioned_icon() -> Path:
    """返回一个带内容指纹的图标副本路径。

    Windows 资源管理器按**图标路径**缓存位图：原地重写 app.ico，缓存条目依然命中，
    桌面 / 任务栏长期显示旧图标（清 iconcache、ie4uinit -ClearIconCache 都不一定生效）。
    把图标复制成 app-<md5前8位>.ico，路径一变缓存必然重读；内容没变时指纹不变，
    反复跑脚本也不会制造垃圾。旧指纹文件顺手删掉，目录里只留当前这一份。
    """
    if not ICON.exists():
        sys.exit(f"找不到图标：{ICON}（先运行一次 tools/make_brand_icon.py）")

    digest = hashlib.md5(ICON.read_bytes()).hexdigest()[:8]
    dest = ICON_CACHE / f"app-{digest}.ico"
    if not dest.exists():
        ICON_CACHE.mkdir(parents=True, exist_ok=True)
        for old in ICON_CACHE.glob("app-*.ico"):
            try:
                old.unlink()
            except OSError:          # 被资源管理器占用时跳过，不影响新文件
                pass
        shutil.copyfile(ICON, dest)
    return dest


def launcher() -> tuple[Path, str]:
    """返回 (目标, 参数)：优先走 launch.vbs（wscript 宿主 + 直启 pythonw）。

    launch.vbs 内部完成 venv 检查 / 重建后直接启动 pythonw，不经过 .bat / cmd.exe；
    wscript 是 GUI 宿主，双击不会闪 cmd 黑框。
    文件缺失时逐级回退：run.bat（能跑但会闪）→ venv 里的 pythonw。
    """
    vbs = ROOT / "launch.vbs"
    host = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wscript.exe"
    if vbs.exists() and host.exists():
        return host, f'"{vbs}"'
    bat = ROOT / "run.bat"
    if bat.exists():
        return bat, ""
    # 兜底：vbs / bat 都不在时退回 venv 里的 pythonw（无控制台）→ python
    scripts = ROOT / ".venv" / "Scripts"
    for name in ("pythonw.exe", "python.exe"):
        exe = scripts / name
        if exe.exists():
            return exe, "main.py --window"
    return Path(sys.executable), "main.py --window"


def desktop() -> Path:
    return Path(Dispatch("WScript.Shell").SpecialFolders("Desktop"))


def create() -> int:
    target, args = launcher()
    if not (ROOT / "main.py").exists():
        sys.exit(f"找不到入口：{ROOT / 'main.py'}")
    icon = versioned_icon()

    shell = Dispatch("WScript.Shell")
    link_path = desktop() / NAME
    link = shell.CreateShortcut(str(link_path))
    link.TargetPath = str(target)
    link.Arguments = args
    link.WorkingDirectory = str(ROOT)
    link.IconLocation = f"{icon},0"
    link.Description = "Hortus（数字花园）· 本地知识库"
    link.WindowStyle = 1
    link.Save()

    for old_name in LEGACY_NAMES:
        old_path = desktop() / old_name
        if old_path.exists():
            try:
                old_path.unlink()
                print(f"已删除旧快捷方式：{old_path}")
            except OSError as exc:          # 被占用时别让新快捷方式白建
                print(f"旧快捷方式删不掉，请手动删除：{old_path}（{exc}）")

    check = shell.CreateShortcut(str(link_path))
    print(f"已创建：{link_path}")
    print(f"  目标  {check.TargetPath} {check.Arguments}")
    print(f"  目录  {check.WorkingDirectory}")
    print(f"  图标  {check.IconLocation}")
    return 0


def remove() -> int:
    removed = False
    for name in (NAME, *LEGACY_NAMES):
        path = desktop() / name
        if not path.exists():
            continue
        try:
            path.unlink()
            print(f"已删除：{path}")
            removed = True
        except OSError as exc:
            print(f"删除失败：{path}（{exc}）")
            return 1
    if not removed:
        print("桌面没有该快捷方式")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="创建/删除桌面快捷方式")
    ap.add_argument("--remove", action="store_true", help="删除桌面快捷方式")
    args = ap.parse_args(argv)
    return remove() if args.remove else create()


if __name__ == "__main__":
    sys.exit(main())
