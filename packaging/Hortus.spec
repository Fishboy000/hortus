# -*- mode: python ; coding: utf-8 -*-
"""Hortus 的 PyInstaller one-folder 打包配置。

构建入口是 packaging/build_portable.ps1；不要直接双击本文件。
one-folder 而不是 one-file：本地应用每次启动都解压到临时目录会很慢，
也会让 data/ 的位置变得不可预期。
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent

datas = [(str(ROOT / "web"), "web")]
binaries = []
hiddenimports = []

# tkwebview 自带 platform/win32/x64/webview.dll；imageio-ffmpeg 自带 ffmpeg
# 静态二进制；pypinyin 有词库数据。三者都必须显式收集，不能只靠 import 分析。
for package in ("tkwebview", "imageio_ffmpeg", "pypinyin"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# PyInstaller 不分析条件导入；把运行时会走到的可选分支显式列出来，
# 缺依赖时应用自己会回退，不会因为打包漏项直接崩。
hiddenimports += [
    "tkinter",
    "tkinter.ttk",
    "tkinter.filedialog",
    "tkinter.messagebox",
    "tkinter.font",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Hortus",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ROOT / "web" / "assets" / "app.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="Hortus",
)
