# 便携版构建

面向普通用户的 Windows 免安装包：内置 Python 3.11 与运行依赖，双击 `Hortus.exe` 即可，不需要用户安装 Python。

## 构建

在仓库根目录执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_portable.ps1 -Version 0.2.3
```

脚本会：

1. 在 `packaging\.build\venv` 建独立构建环境（首次需要联网），并强制使用 Python 3.11 + tkinter；
2. 安装 `packaging\requirements-build.txt`（运行依赖 + 固定 PyInstaller 版本）；
3. 用 `packaging\Hortus.spec` 打出 one-folder 包；
4. 检查 `web/`、`app.ico`、`tkwebview` 的 `webview.dll` 是否进包；
5. 放入启动器、快捷方式脚本、使用说明、LICENSE 和第三方声明；
6. 生成 `packaging\dist\Hortus-<版本>-win64.zip`。

> 构建脚本必须保存为 **UTF-8 with BOM**；Windows PowerShell 5.1 会把无 BOM 的 UTF-8 按 ANSI 读取，导致中文文件名复制失败。

构建产物和构建环境都在 `packaging\.build` / `packaging\dist`，已加入 `.gitignore`，不进仓库。

正式发版通常不需要手动执行上面的命令：推送 `v*` tag 后，`.github/workflows/release.yml` 会在 GitHub 的 Windows runner 上自动构建 zip、创建 Release 并上传资产。本机命令保留给离线构建和发布前验收。

## 说明

- one-folder 而不是 one-file：本地应用不应每次启动都往临时目录解压，`data/` 也必须可预期。
- `app/config.py` 在冻结环境下把 `ROOT` 设为 exe 所在目录，`RESOURCE_ROOT` 设为 PyInstaller 的 `_internal`；`data/` 永远在 exe 同级。
- 没有代码签名时，Windows SmartScreen 可能拦截；发布说明里要写清校验和与“更多信息 → 仍要运行”。
- 仅支持 Windows；macOS / Linux 不在本项目范围。
