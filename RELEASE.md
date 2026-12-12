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
（未安装）是正常的，不要把它当发布失败。桌宠素材包单独验证：拿 `hortus-pet-assets-v0.1.0.zip`
在临时目录跑 `pet_assets.py install --zip ... --dest <临时目录>`，再 `verify`。

## 3. GitHub 仓库设置

建议值（可按实际调整）：

- 仓库名：`hortus`
- 描述：`Hortus（数字花园）— a local-first digital garden for notes, links and graphs. Source-available; commercial use requires permission.`
- Topics：`notes`、`knowledge-base`、`digital-garden`、`local-first`、`pywebview`、`source-available`、`windows`
- 开启 Issues；Wiki / Projects 可按需关闭。
- About 里的网址先留空，等有项目主页再填。
- Social preview 可用 `docs/assets/screenshots/03-editor.png`。

## 4. 首次发布

```bat
REM 本地已有 v0.1.0 时跳过 tag；没有则创建
git tag -a v0.1.0 -m "Hortus 0.1.0"
git push -u origin main
git push origin v0.1.0
```

- Release 标题：`Hortus 0.1.0 — 首个公开源码快照`
- Release 正文：以 `docs/发布说明-v0.1.0.md` 为基础；发布到 GitHub Release 时，把文中的相对图片链接换成仓库的 raw 地址。
- **单独上传桌宠可选素材包** `hortus-pet-assets-v0.1.0.zip`（Release asset，不进源码 zip）；包内保留
  `THIRD_PARTY_NOTICES` 的署名与 CC BY-NC-SA 条款，并在 Release 正文注明「素材禁止商用，商业许可不包含」。
  作者本地打包用 `python tools/pet_assets.py pack --out ...`。
- 不附 exe / 安装包；当前只提供源码。
- 勾选 `Set as the latest release`。

## 5. 发布后核对

- GitHub Actions 的 Windows job 全绿。
- README 里的三张截图能正常显示。
- 从 GitHub 重新 clone 一次，按 README 的快速开始能启动。
- Release 页面上的许可说明没有把项目误称为 OSI 开源。
- 源码 zip / clone 里不含 `web/assets/pet/` 的 webm；桌宠素材包是独立 Release asset。
- 检查 `LICENSE`、`THIRD_PARTY_NOTICES.md`、`web/assets/pet/README.md` 的署名与许可边界仍然完整。

## 6. 版本与备份

- `CHANGELOG.md` 增加对应版本小节。
- 更新 `README.md` 的“版本与更新”。
- 打 tag 后把仓库 bundle 备份到仓库外；bundle 不应包含 `data/` 或任何密钥。

```bat
git bundle create ..\hortus-backup.bundle --all
git bundle verify ..\hortus-backup.bundle
```
