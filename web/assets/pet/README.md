# 桌宠素材（可选，不随公开仓库分发）

这个目录默认只有这份说明。桌宠「大肥鱼」的动画、形象、提示词素材来自
[`PC2005-cloud/dsh-pet`](https://github.com/PC2005-cloud/dsh-pet)，采用
**CC BY-NC-SA 4.0（署名 · 非商业 · 相同方式共享）**，不属于 Hortus 代码许可。

公开仓库不带这批素材，原因有三条：

1. **许可不同**：Hortus 代码是「源码可见 + 非商业主授权 + 商业使用单独许可」；
   桌宠素材是 CC BY-NC-SA 4.0，任何商业许可都不包含它，混在同一个 clone 里会让
   下游误以为可以随代码一起商用。
2. **体积**：约 62 MB、131 个文件，占公开快照的绝大部分；笔记功能不需要它。
3. **形象权利**：这是社区二创的 DeepSeek「大肥鱼」形象，不是官方形象；再分发要
   保留原作者、原画师和上游仓库的署名，并继续以 CC BY-NC-SA 4.0 共享改编部分。

没有素材时，前端会跳过桌宠初始化，**笔记、附件、图谱、AI 园丁都不受影响**。

## 安装官方可选素材包

发布仓库的 Releases 页会提供 `hortus-pet-assets-v0.1.0.zip`。下载后从仓库根执行：

```bash
python tools/pet_assets.py install --zip C:\path\to\hortus-pet-assets-v0.1.0.zip
python tools/pet_assets.py verify
```

也可以指向已经解压的素材目录：

```bash
python tools/pet_assets.py install --from C:\path\to\pet-assets
```

安装会复制到本目录并生成 `manifest.json`；刷新页面即可看到桌宠。覆盖已有素材要加
`--force`。作者本地打包用：

```bash
python tools/pet_assets.py pack --out C:\path\to\hortus-pet-assets-v0.1.0.zip
```

## 换成自己的桌宠素材

前端按文件名取素材，动作表在 `web/js/components/pet-assets.js` 的 `A` 表，
随机动作池在 `web/js/components/pet-timing.js` 的 `ACTS_POOL`。最小可运行集合是
`tools/pet_assets.py` 里的 `REQUIRED`（22 段基础 webm + `knock24.png`、`click.wav`、
`move_strides.json`）；官方包另有 100 多段随机动作。

替换时保持文件名不变最省事；如果要新增动作，同时改 `A` 表或 `ACTS_POOL`，再重新生成
`manifest.json`。素材必须是带 alpha 的透明 webm（VP9-alpha），否则桌宠背景会变黑。

## 许可与署名

- 上游代码：MIT；**形象 / 动画 / 提示词素材：CC BY-NC-SA 4.0**，禁止商业使用。
- 形象出处：宠物形象为社区二创的 DeepSeek「大肥鱼」（鲸鱼娘），非 DeepSeek 官方形象；
  原型「溟月」出自 B 站 @上善无形，DeepSeek 版设计出自 B 站 @ZipZipPipe。
- 二创约定：基于该形象的衍生 / 改版 / 换皮作品，在 GitHub 仓库、产品官网等公开渠道
  必须附上原作者仓库地址：<https://github.com/PC2005-cloud/dsh-pet>。
- 本项目已对部分素材做切段改编（如 `drag_hover.webm`），改编段同样以 CC BY-NC-SA 4.0 共享。
- 许可全文：<https://creativecommons.org/licenses/by-nc-sa/4.0/>

商业使用 Hortus 代码需要作者书面许可，但该许可**不包含**本目录素材；商用者须自行向
权利人取得授权或替换素材。不要把这批素材重新提交回公开仓库。
