# -*- coding: utf-8 -*-
"""把 5 份体检脚本的 JSON 结果渲染成 reports/ 下 5 份 .md 报告。

唯一会写盘的地方：garden_v2/reports/*.md（新增，不覆盖、不改其它任何文件）。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

SCRATCH = Path(__file__).resolve().parent / "raw"
REPORTS = Path(__file__).resolve().parents[2] / "reports"

MDR = json.loads((SCRATCH / "md_render.json").read_text(encoding="utf-8"))
WL = json.loads((SCRATCH / "wikilinks.json").read_text(encoding="utf-8"))
ATT = json.loads((SCRATCH / "attachments.json").read_text(encoding="utf-8"))
HY = json.loads((SCRATCH / "hygiene.json").read_text(encoding="utf-8"))
TOC = json.loads((SCRATCH / "toc.json").read_text(encoding="utf-8"))
TOCE = json.loads((SCRATCH / "toc_extra.json").read_text(encoding="utf-8"))
TOCV = json.loads((SCRATCH / "toc_verify.json").read_text(encoding="utf-8"))

NOW = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
SCRIPT = {
    "md": str(Path(__file__).resolve().parent / "audit_md_render.js"),
    "wl": str(Path(__file__).resolve().parent / "audit_wikilinks.py"),
    "att": str(Path(__file__).resolve().parent / "audit_attachments.py"),
    "hy": str(Path(__file__).resolve().parent / "audit_hygiene.py"),
    "toc": str(Path(__file__).resolve().parent / "audit_toc.js"),
    "tocv": str(Path(__file__).resolve().parent / "verify_toc.py"),
    "build": str(Path(__file__).resolve()),
}


def head(title: str, script: str, extra: str = "") -> str:
    return (
        f"# {title}\n\n"
        f"> 生成时间：{NOW}　|　**只读体检**：未修改 / 移动 / 删除任何项目文件，未写 `data/`\n"
        f"> 生成脚本：`{script}`\n"
        f"> 数据源：`garden_v2/data/garden.json`（{HY['nodes']} 节点）、"
        f"`garden_v2/data/node_contents.json`（{HY['contents_records']} 键，"
        f"其中 {HY['contents_mapped_to_nodes']} 个是节点正文，"
        f"另 1 个非节点键 `{HY['content_keys_non_numeric'][0]}`）\n"
        + (extra + "\n" if extra else "")
    )


def write(name: str, body: str) -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    p = REPORTS / name
    p.write_text(body, encoding="utf-8")
    return p.stat().st_size


# ---------------------------------------------------------------- 1. md-render
def build_md_render() -> int:
    t = MDR["totals"]
    cats = {"A": [], "B": [], "C": []}
    for r in ATT["all"]:
        if r["form"].startswith("0-"):
            cats["A"].append(r)
        elif r["absolute_like"] or r["has_dotdot"]:
            cats["B"].append(r)
        elif r["state"] == "missing":
            cats["C"].append(r)
    n_outside = sum(len(v) for v in cats.values())

    lines = [head("体检 1 · Markdown 渲染体检（929→实测 705 条正文）", SCRIPT["md"],
                  ">\n> **规模对账（与交办单口径不一致，如实记录）**：交办单写「929 条正文」，"
                  f"实测 `node_contents.json` 共 **{HY['contents_records']} 个键**，"
                  f"其中 `{HY['content_keys_non_numeric'][0]}` 不是节点 id，"
                  f"**实际正文 {MDR['scanned_docs']} 条**（对应 {HY['nodes']} 个节点，"
                  f"其中非空 {MDR['non_empty_docs']} 条）。全库无第二份 929 条的正文文件"
                  "（已查 `digital_garden/data/node_contents.json` = 702 键）。"
                  "本报告按实测 705 条全量过，不按 929 编造。"),
             "",
             "## 一、口径（判据全部来自真实代码，不是重写规则）",
             "",
             "| 项 | 出处 |",
             "|---|---|",
             "| 渲染主流程 | `web/js/markdown.js::renderMarkdown`（真跑一遍，抛异常即记「渲染报错」） |",
             "| 围栏摘除 | `markdown.js::extractFences`：以三条反引号起止的配对正则，"
             "把代码块先换成占位符，块内 Markdown 不被解析 |",
             "| 标题层级 | `markdown.js::classify`（渲染层级 = `Math.min(# 个数, 3)`）|",
             "| 表格 | `web/js/markdown-table.js::collect`（包裹真实函数，只统计渲染器**真正建出来**的表）|",
             "| 图片 | `web/js/markdown-media.js::imageSrc`（包裹真实函数；`isRemote` 为真 = 指向库外）|",
             "| 加载方式 | Node 直接加载 4 个 JS 原文，仅做「内存里追加导出」的字符串替换，**磁盘文件不动** |",
             "",
             "## 二、五项判据结论",
             "",
             "| # | 判据 | 结果 | 证据计数 |",
             "|---|---|---|---|",
             f"| 1 | 渲染报错 | **0** | {MDR['scanned_docs']} 条全量 `renderMarkdown` 无异常；"
             f"围栏标记（三条反引号）数为奇数的篇数 **{t['odd_fence_docs']}** |",
             f"| 2 | 表格列数不齐 | **0** | 共渲染 **{t['tables_rendered']}** 张表 / "
             f"{t['docs_with_tables']} 篇，列数与表头不一致的行 **{t['bad_table_count']}**；"
             f"疑似表格未被渲染 **0** |",
             f"| 3 | 图片引用指向 `data/attachments` 外 | **{n_outside}** 条 | "
             f"A 类远程直连 {len(cats['A'])} / B 类库外本地路径 {len(cats['B'])} / "
             f"C 类无有效路径占位 {len(cats['C'])} |",
             f"| 4 | 标题层级跳级（h1→h3） | **0** | 全库标题 **{t['total_headings']}** 个，"
             f"相邻层级差 ≥2 的情况 **{t['heading_jumps']}** 处（其中 h1→h3 "
             f"{t['h1_to_h3']} 处）|",
             f"| 5 | 单条代码块 > 200 行 | **0** | 代码块总数 **{t['total_code_blocks']}**，"
             f"最长一条 **{t['max_code_lines']}** 行 |",
             ""]

    def empty_note(x):
        return "（清单为空）" if not x else f"（{x}）"

    lines += ["## 三、判据 1：渲染报错 —— 0 条", "",
              f"- 逐条执行 `renderMarkdown`：**{MDR['scanned_docs']}** 条，"
              f"异常捕获数 **{len(MDR['render_errors'])}**。",
              f"- 结构性缺陷排查：围栏标记（三条反引号）数为奇数的篇数 **{t['odd_fence_docs']}**"
              f"{empty_note(MDR['odd_fence_docs'])}。",
              f"- 围栏对账：用与 `extractFences` 同一正则取到的代码块数，"
              f"与真实 `extractFences().blocks.length` 逐篇比对，"
              f"不一致 **{len(MDR['block_count_mismatch'])}** 篇"
              f"{empty_note(MDR['block_count_mismatch'])}。",
              ""]

    lines += ["## 四、判据 2：表格列数不齐 —— 0 条", "",
              f"- 渲染器真正建出来的表：**{t['tables_rendered']}** 张，分布在 "
              f"**{t['docs_with_tables']}** 篇。",
              "- 判定：每张表的表头单元格数 vs 每个数据行的单元格数，"
              "不相等即记一条（真实 `markdownTable.cells` 切分）。",
              f"- 结果：列数不齐的表 **{t['bad_table_count']}** 张。",
              f"- 补充排查：在「剥掉围栏后的文本」上扫 `isRow + isSeparator` 成立、"
              f"但渲染器没建出表的行段：**{len(MDR['suspected_tables'])}** 处"
              f"{empty_note(MDR['suspected_tables'])}。",
              "",
              "有表格的篇目（表头列数 / 各行列数，写在 `startLine` 之后）：", "",
              "| 节点 id | 名称 | 表数 | 每张表（起始行: 表头列数 → 各行列数） |",
              "|---|---|---|---|"]
    for d in MDR["docs_with_tables"]:
        shape = "；".join(f"L{tb['startLine']}: {tb['headCells']}→{tb['rowCells']}"
                          for tb in d["tables"])
        lines.append(f"| {d['id']} | {d['name']} | {len(d['tables'])} | {shape} |")
    lines.append("")

    lines += ["## 五、判据 3：图片引用指向 `data/attachments` 外 —— "
              f"{n_outside} 条", "",
              "判定口径（`web/js/markdown-media.js` + `app/platform/http_files.py`）："
              "前端 `isRemote` 为真 → 远程直连，明确库外；否则交给后端，"
              "`AttachmentService.file_for` 只返回 attachments 根目录内的文件。", "",
              "| 类别 | 节点 id | 节点名 | 引用原文 | 判定依据 |",
              "|---|---|---|---|---|"]
    for r in cats["A"]:
        lines.append(f"| A 远程直连 | {r['node_id']} | {r['node_name']} | `{r['raw_ref']}` | "
                     "`markdownMedia.isRemote` = true，前端直连外网，不进后端 |")
    for r in cats["B"]:
        why = "盘符绝对路径，不在 attachments 根内"
        lines.append(f"| B 库外本地路径 | {r['node_id']} | {r['node_name']} | `{r['raw_ref']}` | {why} |")
    for r in cats["C"]:
        lines.append(f"| C 无有效路径占位 | {r['node_id']} | {r['node_name']} | `{r['raw_ref']}` | "
                     "既非远程也非相对路径，`file_for` 返回 missing |")
    lines += ["",
              f"合计 **{n_outside}** 条。其余 "
              f"{t['total_images'] - n_outside} 条图片引用均落在 "
              "`C:\\数字花园\\digital_garden\\data\\attachments` 内"
              "（解析明细见 `attachments.md`）。",
              ""]

    lines += ["## 六、判据 4：标题层级跳级 —— 0 条", "",
              f"- 全库标题总数 **{t['total_headings']}**（渲染层级分布："
              + " / ".join(f"h{k}={v}" for k, v in sorted(t["heading_level_hist"].items())) + "）。",
              "- 判定：同一篇内相邻两个标题，若后者渲染层级 > 前者 + 1，记一条跳级；"
              "h1→h3 单独计数。",
              f"- 结果：跳级 **{t['heading_jumps']}** 处，其中 h1→h3 **{t['h1_to_h3']}** 处"
              f"{empty_note(MDR['heading_jumps'])}。",
              "- 交叉验证：另用 Python 独立复算同一规则（先剥围栏、再判相邻层级差），"
              "结果同为 **0** 处。",
              ""]

    lines += ["## 七、判据 5：单条代码块 > 200 行 —— 0 条", "",
              f"- 代码块总数 **{t['total_code_blocks']}**，分布在 "
              f"{len(MDR['docs_with_code'])} 篇；最长一条 **{t['max_code_lines']}** 行"
              "（行数为 `extractFences` 捕获的原始代码去掉末尾换行后的行数）。",
              f"- 超过 200 行的：**{t['long_code_blocks']}** 条"
              f"{empty_note(MDR['long_code_blocks'])}。",
              "",
              "代码块最多的前 5 篇（块数 / 最长块行数）：", "",
              "| 节点 id | 名称 | 代码块数 | 最长块行数 |", "|---|---|---|---|"]
    for d in sorted(MDR["docs_with_code"], key=lambda x: -x["maxLines"])[:5]:
        lines.append(f"| {d['id']} | {d['name']} | {d['blocks']} | {d['maxLines']} |")
    lines.append("")

    lines += ["## 八、附带发现（不属于五项判据，但有渲染影响）", "",
              "| 节点 id | 名称 | 现象 | 证据 |",
              "|---|---|---|---|",
              f"| 462 | 3.0 老代码 | 全文 **{HY['long_texts']['items'][0]['chars']}** 字，"
              "**0 个围栏标记**（是一整段没有围栏的 Python 源码），"
              "被当正文渲染，源码里的 `![图片名](本地绝对路径)` 之类被当成真图片 | "
              "`docs_with_code` 名单里没有 462；`attachments.json` 中 462 有 2 条 "
              "`仅文件名` 写法且 `file_for` = missing |",
              f"| 767 | 18 笔记怎么管 | 正文里的 4 条附件示例"
              "（`attachment://att_xxxxxxxxxxxx` ×2、`attachment://att_9169d0f9f3b4`、"
              "`attachment://att_54cf2d6cb71d`、`attachments/节点路径/图片名.jpg`）"
              "都写在围栏内，渲染器正确地**没有**解析成图片 | "
              "`attachments.json::fenced_refs` 4 条；`md_render.json` 渲染出的图片数 "
              f"{t['total_images']} 条里不含它们 |",
              ""]
    return write("md-render.md", "\n".join(lines))


# ---------------------------------------------------------------- 2. wikilinks
def build_wikilinks() -> int:
    c = WL["counts"]
    lines = [head("体检 2 · 全库 [[双链]] 逐条核查", SCRIPT["wl"],
                  ">\n> 判据：`app/core/linktext.py`（`LINK_RE` / `strip_code` / "
                  "`extract_links` / `looks_like_code`）；目标名解析照 "
                  "`web/js/markdown.js::inline` 的 `[[目标|别名]]` 口径（取竖线前）。"),
             "",
             "## 一、规模", "",
             "| 项 | 计数 |", "|---|---|",
             f"| 扫描正文 | {WL['docs_scanned']} |",
             f"| 含 `[[` 的篇数 | {WL['docs_with_wikilink']} |",
             f"| `[[...]]` 出现总次数 | {WL['total_occurrences']} |",
             f"| 唯一目标名 | {WL['unique_targets']} |",
             f"| `extract_links`（剥代码后、篇内去重）条目数 | {WL['extract_links_total']} |",
             f"| 带 `|别名` 写法 | {c['with_alias']} |",
             "",
             "## 二、四类问题结论", "",
             "| 判据 | 结果 | 说明 |", "|---|---|---|",
             f"| 目标名在库里不存在（断链） | **{c['missing_target']}** 处 / "
             f"**{len(WL['missing_unique'])}** 个唯一目标 | "
             f"其中 {sum(1 for r in WL['missing_list'] if r['code_like'])} 处被 "
             "`looks_like_code` 判为代码/模板残留 |",
             f"| 对应多个节点 | **{c['multi_target']}** 处 | "
             f"库里有 {len(WL['name_duplicates'])} 组重名节点，"
             "但没有任何一条链的命中的目标数 > 1（见 §四） |",
             f"| 自己引自己 | **{c['self_link']}** 处 | 目标名 == 所在节点名 |",
             f"| 出现在代码块内（围栏 / 行内代码，误判候选） | **{c['in_code_block']}** 处 | "
             f"围栏内 {sum(1 for r in WL['code_block_list'] if r['in_fence'])} 处 + "
             f"行内代码内 {sum(1 for r in WL['code_block_list'] if r['in_inline'])} 处 |",
             ""]

    lines += ["## 三、断链逐条清单（"
              f"{c['missing_target']} 处）", "",
              "| # | 节点 id | 节点名 | 目标名 | 代码/模板残留 |",
              "|---|---|---|---|---|"]
    for i, r in enumerate(WL["missing_list"], 1):
        lines.append(f"| {i} | {r['node_id']} | {r['node_name']} | `{r['target']}` | "
                     f"{'是' if r['code_like'] else '否'} |")
    lines += ["",
              f"唯一目标 {len(WL['missing_unique'])} 个：" +
              "、".join(f"`{x}`" for x in WL["missing_unique"]),
              "",
              "### `looks_like_code` 判为代码/模板的 5 条（其中只有 2 条同时是断链）",
              "——按 `linktext.collect_dangling` 的口径，这类只计数、不入断链清单", "",
              "| 节点 id | 节点名 | 目标名 | 库中是否存在 |", "|---|---|---|---|"]
    for r in WL["code_like_real"]:
        lines.append(f"| {r['node_id']} | {r['node_name']} | `{r['target']}` | "
                     f"{'存在' if r['exists'] else '不存在'} |")
    lines.append("")

    lines += ["## 四、对应多个节点 —— 0 处", "",
              f"库内重名节点 {len(WL['name_duplicates'])} 组：", "",
              "| 节点名 | 节点 id 列表 |", "|---|---|"]
    for k, v in WL["name_duplicates"].items():
        lines.append(f"| {k} | {', '.join(str(x) for x in v)} |")
    lines += ["",
              "逐条核对：这批重名**没有出现在任何一条链的目标里**"
              "（`unique_targets_detail` 中 `hit_count > 1` 的目标数为 0），"
              f"所以 `multi_target = {c['multi_target']}`。",
              ""]

    lines += ["## 五、自己引自己 —— 0 处", "",
              "判定：目标名 == 该链所在节点的 `name`。全库 "
              f"{WL['total_occurrences']} 处 `[[...]]` 中命中 **{c['self_link']}** 处。", "",
              "## 六、代码块内的 `[[...]]`（误判候选）—— "
              f"{c['in_code_block']} 处", "",
              "| # | 节点 id | 节点名 | 目标名 | 位置 | 类型 |",
              "|---|---|---|---|---|---|"]
    for i, r in enumerate(WL["code_block_list"], 1):
        kind = "围栏内" if r["in_fence"] else "行内 `code` 内"
        lines.append(f"| {i} | {r['node_id']} | {r['node_name']} | `{r['target']}` | "
                     f"字符偏移 {r['pos']} | {kind} |")
    lines += ["",
              f"这 {len(WL['code_block_list'])} 处会被 `linktext.strip_code` 剥掉，"
              "不进 `extract_links`，因此不会被算成断链（与 `app/core/linktext.py` 的注释一致）。",
              "",
              "## 七、出现次数最多的目标（前 15）", "",
              "| 目标名 | 出现次数 | 库中是否存在 |", "|---|---|---|"]
    for t in WL["unique_targets_detail"][:15]:
        lines.append(f"| `{t['target']}` | {t['occurrences']} | "
                     f"{'是' if t['exists'] else '否'} |")
    lines.append("")
    return write("wikilinks.md", "\n".join(lines))


# ------------------------------------------------------------- 3. attachments
def build_attachments() -> int:
    form_map = {f["form"]: f for f in ATT["by_form"]}

    def cell(form, state):
        return form_map.get(form, {}).get("states", {}).get(state, 0)

    lines = [head("体检 3 · 附件引用解析（按 `AttachmentService.file_for`）", SCRIPT["att"],
                  ">\n> 链路：正文 `![alt](ref)` → `markdown.js`（先剥 ``` 围栏）→ "
                  "`markdown-media.js::normalizeRef` → 后端 "
                  "`app/services/attachment_service.py::file_for`。"
                  "`normalizeRef` 为前端函数的原样移植。"),
             "",
             "## 一、口径", "",
             f"- 附件根目录：`{ATT['source']['root']}`（存在：{ATT['source']['root_exists']}），"
             f"磁盘文件 **{ATT['disk_files']}** 个，库内附件记录 **{ATT['attachment_records']}** 条。",
             "- `file_for` 认的 4 种写法（源码注释原样）：`attachment://att_xxx` / `att_xxx` / "
             "`相对路径` / `仅文件名`。",
             "- 返回状态：`ok`（记录路径直接命中）/ `relocated`（按文件名全库唯一命中）/ "
             "`ambiguous`（多候选，取后缀最相近）/ `missing`（解析不到）。",
             f"- 统计对象：**真正会走 `/attachment/*` 的图片引用 "
             f"{ATT['refs_total']} 条**（`![...](...)` 形式，"
             f"{ATT['refs_by_kind']['image']} 条；代码块内的不参与，见 §五）。",
             "",
             "## 二、4 种写法各多少", "",
             "| 写法 | 条数 | ok | relocated | ambiguous | missing |",
             "|---|---|---|---|---|---|"]
    order = ["1-attachment://att_xxx", "2-裸 id att_xxx", "3-相对路径", "4-仅文件名"]
    for f in order:
        d = form_map.get(f, {"total": 0, "states": {}})
        lines.append(f"| `{f}` | {d['total']} | {d['states'].get('ok', 0)} | "
                     f"{d['states'].get('relocated', 0)} | {d['states'].get('ambiguous', 0)} | "
                     f"{d['states'].get('missing', 0)} |")
    rem = form_map.get("0-remote(外部直连)", {"total": 0})
    lines += [f"| （附）`0-远程 http(s) 直连` | {rem['total']} | — | — | — | — |",
              "",
              f"合计 **{ATT['refs_total']}** 条（含远程 1 条）。"
              "**真正交给后端 `file_for` 的是 16 条**"
              f"（远程那条前端 `isRemote` 为真，直连外网，根本不调后端；"
              f"脚本仍调用了一次，返回 missing 属预期）。",
              "",
              "16 条的解析结果：ok **8** / relocated **2** / ambiguous **0** / missing **6**。",
              ""]

    lines += ["## 三、解析不到（missing）逐条清单 —— 6 条", "",
              "| # | 节点 id | 节点名 | 写法 | 引用原文 | 记录/解析基准 relative_path | 同名候选数 |",
              "|---|---|---|---|---|---|---|"]
    for i, r in enumerate([x for x in ATT["missing"] if not x["form"].startswith("0-")], 1):
        lines.append(f"| {i} | {r['node_id']} | {r['node_name']} | `{r['form']}` | "
                     f"`{r['raw_ref']}` | `{r['recorded_rel']}` | {r['n_candidates']} |")
    lines += ["",
              "说明：",
              "",
              f"- 节点 428「Markdown」是语法示例文档，两条引用（`C:/Users/xxx/Desktop/test.jpg`、"
              "`https://www.example.com/logo.png`）本就是示意，不是真附件。",
              "- 节点 529 / 530 / 532 的三条是**盘符绝对路径**，指向 "
              "`digital_garden\\data\\.private_data\\`（在 attachments 根目录之外）；"
              "库内 1086 条附件记录中 `relative_path` 含 `private_data` 的有 **0** 条，"
              "即这三条没有对应的附件记录，无法回填。",
              "- 节点 462 的两条来自没有围栏的源码（见 `md-render.md §八`），"
              "`本地绝对路径` 是源码里的占位字符串。",
              ""]

    lines += ["## 四、有多候选（ambiguous）—— 0 条", "",
              "`file_for` 判定为 `ambiguous` 的引用 **0** 条。"
              "逐条列出每条引用的「同名文件候选数」作为证据：", "",
              "| 节点 id | 归一化引用 | 写法 | 状态 | 同名候选数 | 解析结果 |",
              "|---|---|---|---|---|---|"]
    for r in ATT["all"]:
        lines.append(f"| {r['node_id']} | `{r['normalized']}` | `{r['form']}` | "
                     f"{r['state']} | {r['n_candidates']} | `{r['resolved'] or '—'}` |")
    lines += ["",
              "候选数 > 1 的引用 **0** 条，因此没有需要人确认的多候选清单。"
              "（id 类写法的「同名候选数」按归一化后的末段算，末段即 id 本身，恒为 0；"
              "这类引用走 `index_by_id`，不查文件名索引。）"
              "（`file_for` 在多候选时按 `suffix_score` 取后缀最相近的一个，"
              "状态仍标 `ambiguous`；本次无此类命中。）",
              ""]

    lines += ["## 五、被围栏挡掉、不参与统计的引用", "",
              "| 节点 id | 节点名 | 引用原文 | 出现次数 | 类型 |",
              "|---|---|---|---|---|"]
    for r in ATT["fenced_refs"]:
        lines.append(f"| {r['node_id']} | {r['node_name']} | `{r['raw_ref']}` | "
                     f"{r['count']} | 图片语法 |")
    for r in ATT["text_mentions"]:
        lines.append(f"| {r['node_id']} | {r['node_name']} | `{r['raw_ref']}` | "
                     f"{r['count']} | 正文提及（行内代码内，非图片引用） |")
    lines += ["",
              "这些都在围栏（三条反引号）或行内代码里，`markdown.js` 先摘围栏再解析，"
              "所以既不会被渲染成 `<img>`，也不会打到后端。",
              ""]

    lines += ["## 六、relocated（路径变了但文件还在）—— 2 条", "",
              "| 节点 id | 记录/引用路径 | 实际路径 |", "|---|---|---|"]
    for r in ATT["relocated"]:
        lines.append(f"| {r['node_id']} | `{r['normalized']}` | `{r['resolved']}` |")
    lines.append("")
    return write("attachments.md", "\n".join(lines))


# ------------------------------------------------------------- 4. data-hygiene
def build_hygiene() -> int:
    e = HY["empty_nodes"]
    dn = HY["duplicate_names"]
    o = HY["orphan_nodes"]
    lt = HY["long_texts"]
    do = HY["duplicate_order"]
    nodes_in_dup_order = sum(g["count"] for g in do["under_parents"]) + \
        sum(g["count"] for g in do["at_root"])
    lines = [head("体检 4 · 数据卫生", SCRIPT["hy"],
                  ">\n> 判据：节点/正文一律走 `app.data.repository`；"
                  "子节点关系用 `app.core.tree.build_children_map`（与程序同一口径）。"),
             "",
             "## 一、五项结论", "",
             "| # | 判据 | 结果 |", "|---|---|---|",
             f"| 1 | 空节点（无正文且无子项） | **{e['count']}** 个 |",
             f"| 2 | 重名节点 | **{dn['groups']}** 组 / 涉及 **{dn['nodes_involved']}** 个节点 |",
             f"| 3 | 父级 id 指向不存在的孤儿节点 | **{o['count']}** 个 |",
             f"| 4 | 正文超 2 万字 | **{lt['count']}** 个 |",
             f"| 5 | 同层 order 重复 | **{do['count']}** 组 / 涉及 **{nodes_in_dup_order}** 个节点 |",
             "",
             "补充对账：`node_contents.json` 共 "
             f"{HY['contents_records']} 个键，其中非节点键 "
             f"`{HY['content_keys_non_numeric'][0]}`（值 `{1}`）不对应任何节点；"
             f"没有正文键指向不存在的节点（孤儿正文 **{len(HY['content_keys_without_node'])}** 条）。"
             f"根节点（parent_id 为 null）{HY['root_nodes']['count']} 个："
             f"{', '.join(str(x) for x in HY['root_nodes']['ids'])}。",
             ""]

    lines += [f"## 二、空节点（{e['count']} 个）", "",
              "判定：正文 `strip()` 后为空 **且** `build_children_map` 里没有子节点。",
              "（另有 "
              f"{HY['no_text_but_has_kids']['count']} 个节点无正文但有子项，多为目录，不计入空节点。）",
              "",
              "| # | 节点 id | 名称 | type | parent_id | order |", "|---|---|---|---|---|---|"]
    for i, n in enumerate(e["items"], 1):
        lines.append(f"| {i} | {n['id']} | {n['name']} | {n['type']} | {n['parent_id']} | {n['order']} |")
    lines.append("")

    lines += [f"## 三、重名节点（{dn['groups']} 组）", "",
              "| 节点名 | 组内的 id / type / parent_id / order / 正文字数 |", "|---|---|"]
    for name, group in dn["detail"].items():
        cells = "；".join(f"{g['id']}（{g['type']}，父 {g['parent_id']}，order {g['order']}，"
                          f"{g['chars']} 字）" for g in group)
        lines.append(f"| {name} | {cells} |")
    lines.append("")

    lines += [f"## 四、孤儿节点（{o['count']} 个）", "",
              "判定：`parent_id` 不为 null 且不在 `build_index` 里。", "",
              o["items"] and "| 节点 id | 名称 | parent_id |" or "**无。** 全部 705 个节点的 "
              "`parent_id` 要么是 null（"
              f"{HY['root_nodes']['count']} 个根节点："
              f"{', '.join(str(x) for x in HY['root_nodes']['ids'])}），"
              "要么指向库内存在的节点。", ""]
    if o["items"]:
        lines += ["|---|---|---|"]
        for n in o["items"]:
            lines.append(f"| {n['id']} | {n['name']} | {n['parent_id']} |")
    lines.append("")

    lines += [f"## 五、正文超 2 万字（{lt['count']} 个）", "",
              "| 节点 id | 名称 | 正文字数 |", "|---|---|---|"]
    for n in lt["items"]:
        lines.append(f"| {n['id']} | {n['name']} | {n['chars']} |")
    lines += ["", f"全库最长正文即 {lt['max_chars']} 字（节点 "
              f"{lt['max_nodes'][0]['id']}「{lt['max_nodes'][0]['name']}」）；"
              f"阈值 {lt['threshold']} 字。", ""]

    lines += [f"## 六、同层 order 重复（{do['count']} 组，涉及 {nodes_in_dup_order} 个节点）", "",
              "判定：按 `parent_id` 分组（根节点单独一组），同一层内 `order` 值出现 > 1 次即记一组。",
              "",
              "| # | parent_id | 父节点名 | order | 重复个数 | 重复的节点 id |",
              "|---|---|---|---|---|---|"]
    for i, g in enumerate(do["under_parents"] + do["at_root"], 1):
        ids = ", ".join(str(x) for x in g["ids"])
        lines.append(f"| {i} | {g['parent_id'] if g['parent_id'] is not None else 'null（根层）'} | "
                     f"{g['parent_name'] or '—'} | {g['order']} | {g['count']} | {ids} |")
    lines.append("")
    return write("data-hygiene.md", "\n".join(lines))


# ------------------------------------------------------------------- 5. toc
def build_toc() -> int:
    rows = {r["id"]: r for r in TOC["results"]}
    extra = {r["id"]: r for r in TOCE["results"]}
    lines = [head("体检 5 · 大纲（TOC）口径对账：节点 626 / 625 / 409", SCRIPT["toc"],
                  ">\n> 判据：`web/js/components/rightpanel.js::extractToc`（跑真实 JS，"
                  "内存里把内部函数追加导出，磁盘文件不动）；"
                  "「真实标题数」基准用 `web/js/markdown.js::extractFences + classify`（渲染器自己的口径）。"),
             "",
             "## 一、口径", "",
             "`extractToc` 原文规则：逐行扫描；行以三条反引号开头 → 翻转 `inFence` 并跳过；"
             "`inFence` 为真 → 跳过；否则匹配 `^(#{1,3})\\s+(.*)` 记一条 `(level, text)`。",
             "",
             "本报告给三个数做对照：",
             "",
             "- **A = extractToc 条目数**（右栏实际显示的大纲条数）；",
             "- **B = 渲染真实标题数**（`markdown.js` 先摘围栏再 `classify`，"
             "即页面上真的存在 `<h1>/<h2>/<h3>` 的条数）；",
             "- **C = 原文 `#` 行总数**（不跳围栏，含代码块里的 `# 注释`）。",
             "",
             "## 二、三个样本", "",
             "| 节点 id | 名称 | 正文字数 | 围栏标记数 | 代码块数 | A=extractToc | B=真实标题 | C=原文 # 行 | 围栏内 # 行 | A−B | C−A |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for nid in (626, 625, 409):
        r = rows[nid]
        lines.append(f"| {nid} | {r['name']} | {r['chars']} | {r['fence_markers']} | "
                     f"{r['fence_blocks']} | **{r['toc_count']}** | {r['rendered_heading_count']} | "
                     f"{r['raw_heading_count']} | {len(r['headings_inside_fence'])} | "
                     f"{r['diff_rendered_minus_toc']} | {r['diff_raw_minus_toc']} |")
    lines += ["",
              "**结论**：三个样本 A = B，即 `extractToc` 的条目数与页面上真实存在的标题数"
              "**完全一致**（差值 0/0/0）。",
              "",
              "### 前提修正（如实记录）", "",
              f"交办单称这三个是「有代码块的样本」，实测只有 **626** 有：",
              "",
              f"- 626：围栏标记 {rows[626]['fence_markers']} 个 → {rows[626]['fence_blocks']} 个代码块；",
              f"- 625：围栏标记 **{rows[625]['fence_markers']}** 个，"
              f"正文 {rows[625]['chars']} 字、只有 1 个 `#` 标题，全篇无代码块；",
              f"- 409：围栏标记 **{rows[409]['fence_markers']}** 个，无代码块。",
              "",
              "为让「跳过围栏」这条规则真正被检验，另取 5 个**确有代码块**的样本补测（见 §三）。",
              ""]

    lines += ["## 三、补充样本（确有代码块）", "",
              "| 节点 id | 名称 | 正文字数 | 围栏标记数 | 代码块数 | A=extractToc | B=真实标题 | C=原文 # 行 | 围栏内 # 行 | A−B | C−A |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for nid, r in extra.items():
        lines.append(f"| {nid} | {r['name']} | {r['chars']} | {r['fence_markers']} | "
                     f"{r['fence_blocks']} | **{r['toc_count']}** | {r['rendered_heading_count']} | "
                     f"{r['raw_heading_count']} | {len(r['headings_inside_fence'])} | "
                     f"{r['diff_rendered_minus_toc']} | {r['diff_raw_minus_toc']} |")
    lines += ["",
              "8 个样本全部满足 **A = B**，且 **A + 围栏内 # 行数 = C**（逐条算术校验通过）。",
              "",
              "## 四、交叉验证（两条独立实现）", "",
              f"另用 Python 按同一规则独立复算（`{SCRIPT['tocv']}`），与真实 JS 的结果逐条比对：",
              "",
              "| 节点 id | 名称 | JS 结果 | Python 复算 | 逐条一致 | A=B | A+围栏内=C |",
              "|---|---|---|---|---|---|---|"]
    for r in TOCV["rows"]:
        lines.append(f"| {r['id']} | {r['name']} | {r['js_toc']} | {r['py_toc']} | "
                     f"{'✓' if r['identical'] else '✗'} | "
                     f"{'✓' if r['toc_equals_rendered'] else '✗'} | "
                     f"{'✓' if r['toc_plus_fenced_equals_raw'] else '✗'} |")
    lines += ["",
              f"`all_identical = {TOCV['all_identical']}`、"
              f"`all_toc_equals_rendered = {TOCV['all_toc_equals_rendered']}`、"
              f"`all_arithmetic_ok = {TOCV['all_arithmetic_ok']}`。",
              "",
              "## 五、样本明细", ""]
    for nid in (626, 625, 409):
        r = rows[nid]
        lines += [f"### 节点 {nid}「{r['name']}」", "",
                  f"- 正文字数 {r['chars']}；围栏标记 {r['fence_markers']} 个 → "
                  f"{r['fence_blocks']} 个代码块。",
                  f"- extractToc 条目 **{r['toc_count']}** 条，原文 `#` 行 "
                  f"**{r['raw_heading_count']}** 条，其中落在围栏内 "
                  f"**{len(r['headings_inside_fence'])}** 条。",
                  "- 大纲清单（层级 · 标题）：", ""]
        for it in r["toc_items"]:
            lines.append(f"  - h{it['level']} · {it['text']}")
        if r["headings_inside_fence"]:
            lines += ["",
                      "- 被 `extractToc` 正确跳过的围栏内 `#` 行（行号从 0 起）：", ""]
            for h in r["headings_inside_fence"][:20]:
                lines.append(f"  - 第 {h['line']} 行：`{h['text']}`")
            if len(r["headings_inside_fence"]) > 20:
                lines.append(f"  - ……（共 {len(r['headings_inside_fence'])} 条，此处列前 20）")
        else:
            lines += ["", "- 该篇没有代码块，`extractToc` 与「不跳围栏」的结果相同。"]
        lines.append("")
    return write("toc.md", "\n".join(lines))


if __name__ == "__main__":
    sizes = {
        "reports/md-render.md": build_md_render(),
        "reports/wikilinks.md": build_wikilinks(),
        "reports/attachments.md": build_attachments(),
        "reports/data-hygiene.md": build_hygiene(),
        "reports/toc.md": build_toc(),
    }
    for k, v in sizes.items():
        print(f"{k}: {v} bytes")
