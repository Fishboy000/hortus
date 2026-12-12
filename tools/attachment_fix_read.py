"""把「文件在、但 open 被拒」的附件补上读取权限（只改 ACL，不动文件内容）。

为什么不直接给一句 icacls：`/f`、`/grant` 这类开关在 Git Bash / MSYS 里会被当成
路径改写（`/f` → `F:/`、`/grant` → `.../PortableGit/grant`），报的是「无效参数」；
在没提权的 cmd / PowerShell 里则报「拒绝访问」。两种错都和权限本身无关，很容易
让人误判成「ACL 改不了」。这里用参数列表直接 CreateProcess（不经 shell），
并自己请求 UAC。

每一步只做两件事：
  takeown /f <文件> /a            属主改为 Administrators（不夺到个人头上）
  icacls  <文件> /grant *S-1-5-32-545:(R)   给 BUILTIN\\Users 读权限
`*S-1-5-32-545` 是 SID 写法，不随系统语言变（中文系统上 BUILTIN\\Users 也认）。

用法：
  python tools/attachment_fix_read.py            # 只体检 + 打印将执行的命令（默认不动盘）
  python tools/attachment_fix_read.py --apply    # 真改，需要管理员；不是管理员会自动弹 UAC

退出码：0 = 全部可读 / 修复成功，1 = 仍有不可读文件。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "logs" / "attachment_fix_read.log"
FALLBACK = Path(os.environ.get("TEMP", str(ROOT))) / "attachment_fix_read.log"


def say(msg: str = "") -> None:
    """同时打到控制台和日志：提权窗口一闪而过也能事后回看。"""
    print(msg)
    for target in (LOG, FALLBACK):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as fh:
                fh.write(msg + "\n")
            return
        except OSError:
            continue


def reset_log(header: str) -> None:
    for target in (LOG, FALLBACK):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(header + "\n", encoding="utf-8")
            return
        except OSError:
            continue


sys.path.insert(0, str(ROOT))
try:
    from app.config import CONFIG, data_path            # noqa: E402
except Exception:                    # 提权环境里不能静默退出，否则外面只看到窗口一闪
    import traceback
    say("!!! 导入 app.config 失败 !!!\n" + traceback.format_exc())
    raise SystemExit(2)

USERS_SID = "*S-1-5-32-545"          # BUILTIN\Users
PROBE_BYTES = 4
NO_WINDOW = 0x08000000


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:                 # 非 Windows 或极度受限环境
        return False


def elevate() -> bool:
    """用同一套参数重新拉起自己（UAC）。成功返回 True。

    脚本路径必须用绝对路径 + 显式工作目录：提权后新进程的 cwd 常落在 System32，
    相对路径会直接「找不到文件」——又是一个看起来像权限问题的假警报。
    """
    script = Path(__file__).resolve()
    exe = sys.executable
    params = subprocess.list2cmdline([str(script), *sys.argv[1:], "--pause"])
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params,
                                                 str(script.parent.parent), 1)
    except Exception as exc:
        say(f"提权失败：{exc}")
        return False
    say(f"ShellExecuteW 返回 {rc}（>32 表示已拉起提权进程）")
    if rc <= 32:                      # <=32 = ShellExecute 的失败码（5=用户拒绝）
        say("提权未完成，可能点了「否」，或这台机器的账户不在管理员组。")
        return False
    return True


def run(args: list[str]) -> tuple[int, str]:
    """跑一个控制台程序，不解码成乱码：优先 OEM 代码页（GBK 控制台输出）。"""
    proc = subprocess.run(args, capture_output=True, creationflags=NO_WINDOW,
                          check=False)
    raw = (proc.stdout or b"") + (proc.stderr or b"")
    for enc in ("oem", "mbcs", "utf-8"):
        try:
            text = raw.decode(enc)
            break
        except (LookupError, UnicodeDecodeError):
            continue
    else:
        text = raw.decode("utf-8", "replace")
    return proc.returncode, text.strip()


def probe(path: Path) -> str:
    if not path.exists():
        return "文件不存在"
    try:
        with open(path, "rb") as fh:
            fh.read(PROBE_BYTES)
        return ""
    except PermissionError:
        return "无读取权限（NTFS ACL 拒绝当前账户）"
    except OSError as exc:
        return f"打不开：{exc}"


def collect(root: Path, index: Path) -> list[tuple[str, Path]]:
    if not index.exists():
        return []
    raw = json.loads(index.read_text(encoding="utf-8")).get("entries") or {}
    out = []
    for att_id, entry in raw.items():
        rel = entry.get("rel") or entry.get("relative_path") or ""
        if rel and probe(root / rel):
            out.append((att_id, root / rel))
    return out


def fix_one(path: Path) -> tuple[bool, list[str]]:
    """两步改 ACL，返回 (是否修好, 命令输出行)。"""
    steps = [
        ["takeown", "/f", str(path), "/a"],
        ["icacls", str(path), "/grant", f"{USERS_SID}:(R)"],
    ]
    log = []
    for args in steps:
        code, text = run(args)
        label = args[0]
        if code != 0:
            log.append(f"{label} 失败（{code}）：{text.replace(chr(10), ' / ')[:160]}")
            return False, log
        log.append(f"{label} ok")
    return probe(path) == "", log


def main() -> int:
    ap = argparse.ArgumentParser(description="修复附件的 NTFS 读取权限")
    ap.add_argument("--root", default=str(CONFIG["attachments_dir"]))
    ap.add_argument("--index", default=str(data_path("attachments_index_json")))
    ap.add_argument("--apply", action="store_true", help="真正改 ACL（默认只打印）")
    ap.add_argument("--no-elevate", action="store_true", help="不自动请求管理员，只提示")
    ap.add_argument("--pause", action="store_true", help="结束前等一下回车（提权窗口用）")
    args = ap.parse_args()

    stamp = f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()} admin={is_admin()} ==="
    if args.apply and is_admin():
        reset_log(stamp)              # 提权后的子进程重新开一份干净的记录
    else:
        say(stamp)                    # 父进程只追加：万一子进程根本没起来，这条就是证据

    root = Path(args.root)
    bad = collect(root, Path(args.index))
    say(f"\n附件根目录：{root}")
    if not bad:
        say("全部可读，不需要修。")
        return 0

    say(f"不可读：{len(bad)} 条")
    for att_id, path in bad:
        say(f"  {att_id}  {path}")

    if not args.apply:
        say("\n以下是将要执行的命令（加 --apply 才真改）：")
        for _, path in bad:
            say(f'  takeown /f "{path}" /a')
            say(f'  icacls "{path}" /grant {USERS_SID}:(R)')
        say("\n注意：别把上面两行粘进 Git Bash —— `/f`、`/grant` 会被当成路径改写。")
        return 1

    if not is_admin():
        if args.no_elevate:
            say("\n需要管理员权限。请用「以管理员身份运行」的终端执行：")
            say(f'  "{sys.executable}" "{Path(__file__).resolve()}" --apply')
            return 1
        say("\n当前不是管理员，正在请求提权（会弹 UAC）…")
        return 0 if elevate() else 1

    failed = 0
    for att_id, path in bad:
        ok, lines = fix_one(path)
        say(f"  [{'修好' if ok else '仍不可读'}] {att_id}  {path.name}")
        for line in lines:
            say(f"      {line}")
        failed += 0 if ok else 1
    say(f"\n结果：可读 {len(bad) - failed} / {len(bad)}")
    if args.pause:
        input("按回车关闭…")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
