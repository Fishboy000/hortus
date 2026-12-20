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

日常发布只需打 tag 并推送，`.github/workflows/release.yml` 会自动完成 Windows 便携包构建与 Release 上传：

```bat
git tag -a v0.2.4 -m "Hortus 0.2.4"
git push -u origin main
git push origin v0.2.4
```

工作流会：

- 在 `windows-latest` 上安装 Python 3.11 与运行/构建依赖；
- 跑快组单测与 `tools/smoke_test.py`；
- 调用 `packaging/build_portable.ps1 -Version <tag去掉v>` 生成 `Hortus-x.y.z-win64.zip`；
- 创建或更新对应 tag 的 GitHub Release，上传便携包，并写入实际大小与 SHA-256；
- 自动设为 latest release。

本机仍可手动构建作为离线兜底或发布前验收；构建命令与产物路径见 `packaging/README.md`。桌宠可选素材包仍由维护者单独决定是否上传，工作流不会自动附带。

需要只验证构建、不创建 Release 时，在 GitHub Actions 里手动运行 `Release`，填入版本号即可；`workflow_dispatch` 路径只构建，不会上传或发布。

发布前仍需人工确认：

- `CHANGELOG.md` 有对应版本小节，`README.md` 的版本说明已更新；
- 若该版本新增 `docs/发布说明-v<version>.md`，内容与自动生成的 Release 正文不冲突；
- tag 名符合 `v<major>.<minor>.<patch>`，否则构建脚本会拒绝。

## 4.1 Android APK 与更新清单

Release 工作流与 Windows 便携包在同一个 tag 下自动构建 Android APK（`windows-latest` + JDK 17 + Android SDK 35 + Gradle 8.9）：

- 正式签名先在仓库 Secrets 配置 `HORTUS_KEYSTORE_BASE64`、`HORTUS_KEYSTORE_PASSWORD`、`HORTUS_KEY_ALIAS`、`HORTUS_KEY_PASSWORD`；未配置时只能得到 debug 签名 APK，仅用于验证构建，不建议作为正式覆盖升级包。
- 发版前同步 `android/app/build.gradle.kts` 的默认 `appVersionName` / `appVersionCode`（tag 去掉 `v` 必须等于 `appVersionName`，工作流会校验不一致即失败）。
- 产物：`Hortus-<version>-android-arm64.apk` 与 `latest-android.json`；后者固定可从
  `https://github.com/Fishboy000/hortus/releases/latest/download/latest-android.json` 访问，App 内更新默认读取它。
- 本地可先跑 `cd android && gradle --no-daemon --console=plain assembleRelease -PhortusAbi=arm64-v8a` 验证；详见 `android/README.md`。

## 5. 发布后核对

- GitHub Actions 的 CI 与 Release 两个 workflow 全绿。
- Release asset 的大小、SHA-256 与工作流日志/正文一致。
- README 里的三张截图能正常显示。
- 从 GitHub 重新 clone 一次，按 README 的快速开始能启动。
- 从 Release 下载便携包，在干净目录解压并启动成功；不要只测本机构建目录。
- Release 页面上的许可说明没有把项目误称为 OSI 开源。
- 源码 zip / clone 里不含 `web/assets/pet/` 的 webm；桌宠素材包是独立 Release asset。
- 检查 `LICENSE`、`THIRD_PARTY_NOTICES.md`、`web/assets/pet/README.md` 的署名与许可边界仍然完整。
- 便携包内 `THIRD_PARTY_NOTICES.md` 含 Python / PyInstaller / Tcl-Tk 等运行时声明。
- Android 资产包含 APK 与 `latest-android.json`；APK 的签名证书与上一个正式版一致，`versionCode` 严格递增。

## 6. 版本与备份

- `CHANGELOG.md` 增加对应版本小节。
- 更新 `README.md` 的“版本与更新”。
- 打 tag 后把仓库 bundle 备份到仓库外；bundle 不应包含 `data/`、`packaging/dist/` 或任何密钥。

```bat
git bundle create ..\hortus-backup.bundle --all
git bundle verify ..\hortus-backup.bundle
```
