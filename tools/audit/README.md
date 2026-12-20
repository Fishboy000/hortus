# 全库体检流水线

5 份只读体检报告 + 交叉验证。**不写 `data/`，不改任何项目文件**，只往 `reports/` 和 `tools/audit/raw/` 落产物。

数据源一律是 `data/garden.json` + `data/node_contents.json`；口径全部取真实代码（`app/core/tree.py`、
`app/core/linktext.py`、`app/services/attachment_service.py`、`web/js/markdown*.js`、
`web/js/components/rightpanel.js`），不在这里另写一套规则。

## 一条命令跑完

在仓库根目录（`garden_v2/`）下依次执行，`.venv` 的 python 或系统 python 都行（只用标准库）：

```bash
# 1) 五个体检脚本 → tools/audit/raw/*.json
python tools/audit/audit_hygiene.py     --out tools/audit/raw/hygiene.json
python tools/audit/audit_wikilinks.py   --out tools/audit/raw/wikilinks.json
python tools/audit/audit_attachments.py --out tools/audit/raw/attachments.json
node   tools/audit/audit_md_render.js      tools/audit/raw/md_render.json
node   tools/audit/audit_toc.js            tools/audit/raw/toc.json       626,625,409
node   tools/audit/audit_toc.js            tools/audit/raw/toc_extra.json 683,647,629,767,666

# 2) 用 Python 独立复算一遍 extractToc，和真实 JS 结果比对
python tools/audit/verify_toc.py --js tools/audit/raw/toc.json tools/audit/raw/toc_extra.json \
                                 --out tools/audit/raw/toc_verify.json

# 3) 渲染成 reports/*.md
python tools/audit/build_reports.py
```

跑完 `git status` 应该只多出 `reports/` 下的 5 个 md（`tools/audit/raw/` 已 gitignore）。
**如果不是这样，说明脚本越界了，直接当 bug 修。**

## 产物

| 文件 | 内容 |
|---|---|
| `reports/md-render.md` | 渲染报错、表格列数、图片指向库外、标题跳级、超长代码块 |
| `reports/wikilinks.md` | `[[…]]` 断链 / 歧义 / 自引 / 代码块误判 |
| `reports/attachments.md` | 4 种引用写法分布 + 解析不到明细 + 多候选 |
| `reports/data-hygiene.md` | 空节点、重名、孤儿、超长正文、同层 order 冲突 |
| `reports/toc.md` | 大纲条数 vs 真实标题数（含围栏内 `#` 注释的对照） |

> `reports/` 由真实私库生成，**不入主仓库**（报告里有笔记标题）。因此
> `tests/test_audit_report.py` 的报告交付组在缺报告时跳过；本地跑完流水线后会把五份报告全量校验一遍。

## 数字怎么对账

**别把数字写进单测**。库每天在变，写死 `705 / 119 / 81` 第二天就红，红了就会有人去放宽断言，
体检就白做了。

正确做法：重跑流水线，`diff` 新旧报告。除「生成时间」和「生成脚本」两行外应当完全一致；
不一致的地方就是这段时间数据或口径变了，逐条看。

`tests/test_audit_report.py` 锁的是另外两件事：
- **口径**：拿一份手算得出的 fixture 跑 `audit_hygiene`，四种判定必须算出预期值；
- **可移植性**：脚本里不能再出现 `%TEMP%` 路径或某台机器的绝对仓库路径。

## 已知口径细节（容易看错的地方）

- **空节点** = 无正文 **且** 无子项。"有子项但没正文"另计（`no_text_but_has_kids`），那是目录。
- **孤儿节点** 同时也会出现在空节点里（父级没了、自己又没内容，两边都算）。
- **`duplicate_order.count`** 会把根层那组算两遍（`under_parents` 和 `at_root` 各一次），
  看组数请用 `len(under_parents)`；`at_root` 是同一组的根层视图，不含父级失效的节点。
- **双链计数**：`233` 是剥离代码块之前的总出现次数，`extract_links` 的 `215` 是剥离后篇内去重。
  断链里被 `looks_like_code` 判为模板残留的（如 `{current_name}`）不算真断链。
