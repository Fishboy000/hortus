# 发布检查清单

这份清单给维护者用。每次对外发布前从头跑一遍；命令都在仓库根目录执行。

> 第 1 节假定已在仓库根创建 `.venv` 并装好依赖；第一次操作先做第 2 节的 1–3 步。

## 1. 发布前门禁

```bat
git status --short
.venv\Scripts\python.exe tools\privacy_check.py
.venv\Scripts\python.exe tools\run_tests.py
.venv\Scripts\python.exe tools\smoke_test.py
.venv\Scripts\python.exe tools\map_check.py --baseline
.venv\Scripts\python.exe tools\probes.py smoke
```

- `git status` 必须干净；`data/`、`backups/`、`logs/` 等运行时目录不应出现在跟踪列表。
- 隐私门禁命中数应为 0。
- 单测快组、冒烟、地图门禁按当前基线通过；地图门禁的既有偏差数记录在 `.github/map_check_baseline.txt`。
- `probes.py smoke` 的无头前端回归全过；需要 Edge / 真窗口的探针不在这一条里，按 `tools/probes/README.md` 单独跑。

## 2. 干净克隆验证

不要只在开发工作树里验证。另找一个空目录：

```bat
git clone --no-local <repo> hortus-clean
cd hortus-clean
python -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python.exe tools\smoke_test.py
.venv\Scripts\python.exe main.py --headless
```

确认首次启动会在仓库自己的 `data/` 下建库，附件目录落到 `data/attachments`，而不是作者机器上的旧库路径。
干净克隆里 `web/assets/pet/` 应只有 `README.md`；`python tools/pet_assets.py status` 返回 1
（未安装）是正常的，不要把它当发布失败。桌宠素材包单独验证：拿 `hortus-pet-assets-v0.2.0.zip`
在临时目录跑 `pet_assets.py install --zip ... --dest <临时目录>`，再 `verify`。

## 2.1 便携包构建与复验

便携版面向普通用户，发布前必须从 zip 重新解压验证，不能只测构建目录。

```powershell
# 在仓库根目录；需要可用的 Python 3.11（带 tkinter）
powershell -ExecutionPolicy Bypass -File packaging\build_portable.ps1

# 产物
# packaging\dist\Hortus-0.2.3-win64.zip
# packaging\dist\Hortus-0.2.3-win64\
```

复验步骤：

1. 把 zip 解压到一个全新目录，不要复用构建目录。
2. 在 PATH 中移除 Python，运行 `Hortus.exe --headless`，退出码应为 0。
3. 运行 `Hortus.exe --window`，确认窗口标题出现、日志无报错、WebSocket 已连接；关闭窗口。
4. 双击 `创建桌面快捷方式.bat`，确认 `Hortus.lnk` 的 target 指向解压目录的 `Hortus.exe`。
5. 计算 zip 的 SHA-256，记录到 Release 正文。
6. 确认 zip 内没有 `data/`、`logs/`、`backups/`、`.venv`、`packaging/.build`。

## 3. GitHub 仓库设置

建议值（可按实际调整）：

- 仓库名：`hortus`
- 描述：`Hortus（数字花园）— a local-first digital garden for notes, links and graphs. Source-available; commercial use requires permission.`
- Topics：`notes`、`knowledge-base`、`digital-garden`、`local-first`、`pywebview`、`source-available`、`windows`
- 开启 Issues；Wiki / Projects 可按需关闭。
- About 里的网址先留空，等有项目主页再填。
- Social preview 可用 `docs/assets/screenshots/03-editor.png`。

## 4. 发布

```bat
REM 本地已有 v0.2.3 时跳过 tag；没有则创建
git tag -a v0.2.3 -m "Hortus 0.2.3"
git push -u origin main
git push origin v0.2.3
```

- Release 标题：`Hortus 0.2.3 — Windows 免安装便携版`
- Release 正文：以 `docs/发布说明-v0.2.3.md` 为基础；发布到 GitHub Release 时，把文中的相对图片链接换成仓库的 raw 地址。
- **上传便携包** `Hortus-0.2.3-win64.zip` 作为 Release asset；同时保留源码 zip（GitHub 自动生成）。
- **单独上传桌宠可选素材包** `hortus-pet-assets-v0.2.0.zip`（Release asset，不进源码 zip）；包内保留
  `THIRD_PARTY_NOTICES` 的署名与 CC BY-NC-SA 条款，并在 Release 正文注明「素材禁止商用，商业许可不包含」。
  作者本地打包用 `python tools/pet_assets.py pack --out ...`。
- Release 正文记录便携包 SHA-256 与大小。
- 勾选 `Set as the latest release`。

## 5. 发布后核对

- GitHub Actions 的 Windows job 全绿。
- README 里的三张截图能正常显示。
- 从 GitHub 重新 clone 一次，按 README 的快速开始能启动。
- 从 Release 下载便携包，在干净目录解压并启动成功；不要只测本机构建目录。
- Release 页面上的许可说明没有把项目误称为 OSI 开源。
- 源码 zip / clone 里不含 `web/assets/pet/` 的 webm；桌宠素材包是独立 Release asset。
- 检查 `LICENSE`、`THIRD_PARTY_NOTICES.md`、`web/assets/pet/README.md` 的署名与许可边界仍然完整。
- 便携包内 `THIRD_PARTY_NOTICES.md` 含 Python / PyInstaller / Tcl-Tk 等运行时声明。

## 6. 版本与备份

- `CHANGELOG.md` 增加对应版本小节。
- 更新 `README.md` 的“版本与更新”。
- 打 tag 后把仓库 bundle 备份到仓库外；bundle 不应包含 `data/`、`packaging/dist/` 或任何密钥。

```bat
git bundle create ..\hortus-backup.bundle --all
git bundle verify ..\hortus-backup.bundle
```
