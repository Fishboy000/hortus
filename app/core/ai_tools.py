"""工具声明：给模型的 function calling 清单。

这些声明是「能力」的对外合同，必须和 GardenerService 的实现一一对应。
新增工具的顺序：先在这里声明 → GardenerService 实现 → core/agent.py 的 TOOL_LABELS
补一行（否则能力面板会漏说）。
"""

from __future__ import annotations

import json
import logging

from app.core.agent import BOARD_TOOLS
from app.core.board_edit import SPEC as BOARD_SPEC
from app.core.tool_guides import TOOL_USAGE

logger = logging.getLogger(__name__)

_OPS_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string",
                 "enum": ["move_node", "move_attachment", "add_tag", "remove_tag",
                          "rename_node", "rename_attachment", "append_content",
                          "replace_content", "patch_content", "fix_link", "add_link",
                          "remove_link", "create_node", "delete_node",
                          "add_node_ref", "add_att_ref", "add_att_refs"]},
        "node_id": {"type": "integer", "description": "节点 id"},
        "source_id": {"type": "integer",
                      "description": "被引用源节点 id；add_att_refs 时为附件所在节点"},
        "target_id": {"type": "integer", "description": "引用要挂到的目标节点 id"},
        "target_ids": {"type": "array", "items": {"type": "integer"},
                       "description": "把同一来源引用到多个目标"},
        "parent_id": {"type": ["integer", "string", "null"],
                      "description": "父节点：真实节点 id，或同计划里更早新建节点的名字；null 为根目录"},
        "type": {"type": "string", "enum": ["folder", "note"],
                 "description": "新建节点类型，默认 folder；folder 不能带正文，要写入内容请传 note"},
        "to_parent_id": {"type": ["integer", "string", "null"],
                         "description": "移动到的目标节点 id；也可写同批更早新建的节点名，"
                                        "或全库唯一的节点名；null 表示根目录"},
        "attachment_id": {"type": "string", "description": "附件 id（att_ 开头）"},
        "to_node_id": {"type": "integer", "description": "附件要挂到的节点 id"},
        "tag": {"type": "string", "description": "标签路径，如 情绪/正面/愉悦"},
        "name": {"type": "string",
                 "description": "改名类操作的新名字；附件改名要保留原扩展名"},
        "update_backlinks": {"type": "boolean",
                             "description": "rename_node 专用：是否同步改写正文 [[旧名]]；"
                                            "默认 false 只预警断链；true 仅改范围内，"
                                            "范围外只计数；范围内有加密笔记会拒绝"},
        "name_prefix": {"type": "string",
                        "description": "批量改名：加在原名字前面的前缀"},
        "name_suffix": {"type": "string",
                        "description": "批量改名：加在原名字后面的后缀"},
        "text": {"type": "string",
                 "description": "create_node 时作为新笔记的初始正文（仅 type=note，最多 20000 字）；"
                                "append_content 追加到末尾；replace_content 整段替换"},
        "old_text": {"type": "string",
                     "description": "定点改写：要精确定位并替换的原文片段；"
                                    "按原文匹配（不 trim、不换行），必须非空"},
        "new_text": {"type": "string",
                     "description": "定点改写：替换后的内容；允许空串，表示删除该片段"},
        "occurrence": {"type": ["integer", "string"],
                       "description": "定点改写：改第几处（1 起算）；用户明说「全部 / 都改 / 每一处」才传 \"all\"；"
                                      "没说第几处且命中多处时先追问，或指定单处（不传要求全文唯一，多处命中报歧义）；remove_link 不传则全删"},
        "from_target": {"type": "string",
                        "description": "修链接：正文里现有的 [[名字]] 内部文本（只匹配双链，不匹配裸文本）"},
        "to_target": {"type": "string",
                      "description": "修链接：要改成哪个节点的名字；必须是全库唯一存在的节点名"},
        "target": {"type": "string",
                   "description": "插入 / 移除链接的目标节点名；remove_link 只删 [[名字]]，不删正文"},
        "anchor_text": {"type": "string",
                        "description": "插入链接：正文里唯一的上下文片段，链接插在它后面；"
                                       "省略则追加到正文末尾"},
        "node_ids": {"type": "array", "items": {"type": "integer"},
                     "description": "批量移动 / 加摘标签 / 改名的节点 id 列表；会展开成逐条计划项"},
        "attachment_ids": {"type": "array", "items": {"type": "string"},
                           "description": "批量移动附件时的附件 id 列表"},
        "new_names": {"type": "array", "items": {"type": "string"},
                      "description": "批量改名：与 node_ids 一一对应的新名字，优先于前后缀" },
        "reason": {"type": "string", "description": "一句话依据，给用户判断用"},
    },
    "required": ["kind", "reason"],
}

READ_SPECS = {
    "search_notes": {
        "description": "按关键词检索范围内节点的标题与正文（文件夹、笔记都查，不支持正则）。"
                       "空格分词、多个词必须全部命中；严格命中为零时会自动尝试"
                       "近似名（错字 / 漏字）与拼音首字母，结果带 approx 标记。"
                       "每行带 path / snippet / content_len / child_count / ref_count / "
                       "attachment_count / tags（最多 8 个，其余条数见 tag_more），"
                       "可先筛出正文或子项为空的命中，不必逐篇 get_note。"
                       "分页用 offset / next_offset；超预算时尾部少给几行，"
                       "returned / dropped 说明实际返回与被收条数。",
        "parameters": {"type": "object", "properties": {
            "q": {"type": "string", "description": "关键词"},
            "literal": {"type": "boolean",
                        "description": "按字面子串匹配，默认 true；暂不支持正则，"
                                       "传 false 会被拒绝而不是降级"},
            "case_sensitive": {"type": "boolean",
                               "description": "区分大小写，默认 false"},
            "tags": {"type": "array", "items": {"type": "string"},
                     "description": "同时带有的全部标签；按标签子树匹配，与 find_by_tag 同口径"},
            "type": {"type": "string", "enum": ["note", "folder"],
                     "description": "按界面类型过滤；两类记录口径一致，默认不限"},
            "updated_after": {"type": "string",
                              "description": "更新日期下限，YYYY-MM-DD"},
            "updated_before": {"type": "string",
                               "description": "更新日期上限，YYYY-MM-DD"},
            "limit": {"type": "integer", "description": "每页默认 10，最多 15"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"}},
            "required": ["q"]}},
    "get_note": {
        "description": "读一个节点的正文片段与元信息：type / content_len / child_count / "
                       "attachment_count / ref_count / refs / links。"
                       "refs 的 state 为 ok、ambiguous 或 dangling；ref_more 是目标存在但未列出的"
                       "引用数，ref_dangling 是目标已删或自引的数；links 只算代码块外的 [[名字]]，"
                       "引用与链接都是别的节点、不是子项。默认前 5000 字，limit 最多 6000，"
                       "带 truncated / next_offset；另附前 5 个附件名。超预算时依次收 links、refs、"
                       "附件名与正文尾部，被收部件与数量见 trimmed。",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "integer"},
            "offset": {"type": "integer", "description": "起始字符位（0 起），默认 0"},
            "limit": {"type": "integer",
                      "description": "本次最多读多少字，默认服务端上限；长文请分段"}},
            "required": ["id"]}},
    "list_tree": {
        "description": "列节点层级：depth 0–2（默认 0，只列直接子项；省略 parent_id 列根层），"
                       "limit 最多 25，按 next_offset 翻页。每行带 content_len / attachment_count / "
                       "ref_count / refs（前 3 个）/ tags；引用节点作为 via=ref 的虚拟子行挂在"
                       "引用方名下，不展开其子树。total_rows 含因 depth 未展开的行，"
                       "available_rows 是当前 depth 可取的行数，omitted = total_rows - returned。"
                       "仅列范围内节点。",
        "parameters": {"type": "object", "properties": {
            "parent_id": {"type": ["integer", "null"]},
            "depth": {"type": "integer"},
            "limit": {"type": "integer", "description": "每页默认 25，最多 25"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"}}}},
    "list_tags": {
        "description": "列全库标签与使用次数（不随范围变化），可按 prefix 前缀筛；"
                       "分页 limit 最多 60，带 total / has_more。",
        "parameters": {"type": "object", "properties": {
            "prefix": {"type": "string"},
            "limit": {"type": "integer", "description": "每页默认 30，最多 60"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"}}}},
    "find_by_tag": {
        "description": "取范围内同时带全部指定标签的节点；excluded 按标签子树否定"
                       "（排除「情绪/负面」也会排除它的子标签）。每行指标同 search_notes，"
                       "分页与预算处理也相同。",
        "parameters": {"type": "object", "properties": {
            "tags": {"type": "array", "items": {"type": "string"}},
            "excluded": {"type": "array", "items": {"type": "string"},
                         "description": "要排除的标签子树根（可多个，任一命中即排除）"},
            "limit": {"type": "integer",
                      "description": "每页默认 25，最多 25；取更多用 offset 翻页，或换更精确的标签"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"}},
            "required": ["tags"]}},
    "list_attachments": {
        "description": "查附件：按 node_id 或名称 keyword 筛，返回 att id / 名称 / 归属 / exists。"
                       "按 node_id 查时 via=owner 是原件、via=ref 是引用（node_id / node_name "
                       "指原件归属）；orphan_only 只列两个归属字段都为空的游离附件。"
                       "被其它节点引用时带 ref_node_ids / ref_count（最多 5 个，其余见 ref_more）；"
                       "没有这个字段表示没有其它引用，加引用前先看它。"
                       "分页 limit 最多 25；仅列范围内（含范围内节点引用的原件）。",
        "parameters": {"type": "object", "properties": {
            "node_id": {"type": ["integer", "null"]},
            "keyword": {"type": "string"},
            "orphan_only": {"type": "boolean",
                            "description": "只列两个归属字段都为空的游离附件"},
            "limit": {"type": "integer", "description": "每页默认 25"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"}}}},
    "read_attachment": {
        "description": "读一个 .md / .txt 附件的正文片段。只在任务确需或用户明确要求时读："
                       "不要预读、不要逐个读完，一次一个附件、只取与当前任务相关的部分。"
                       "attachment_id 取自 list_attachments；PDF / 图片 / Office 等格式直接报错。"
                       "默认前 4000 字，limit 最多 6000，带 content_len / truncated / next_offset，"
                       "长文用 offset 续读；单文件最多读前 2MB，超出时另带 file_truncated。",
        "parameters": {"type": "object", "properties": {
            "attachment_id": {"type": "string",
                              "description": "附件 id（att_ 开头，从 list_attachments 取）"},
            "offset": {"type": "integer", "description": "起始字符位（0 起），默认 0"},
            "limit": {"type": "integer", "description": "本次最多读多少字，默认 4000，最多 6000"}},
            "required": ["attachment_id"]}},
    "attachment_overview": {
        "description": "附件分布总览：按节点统计附件数（主归属按 node_id 优先、缺失回退 "
                       "source_node_id，引用不算），可用 exclude_node_id 排除子树；"
                       "只列条数不超过 max_per_node 的节点。total_attachments 是全库总数"
                       "（含游离），nodes_over_limit 是被上限挡掉的节点数；orphans / "
                       "multi_referenced 各自分页，恒为全库口径。",
        "parameters": {"type": "object", "properties": {
            "exclude_node_id": {"type": ["integer", "null"],
                                "description": "要排除的节点子树根 id"},
            "max_per_node": {"type": "integer",
                             "description": "每个节点最多几个附件，默认 2"},
            "limit": {"type": "integer", "description": "节点列表每页默认 20"},
            "offset": {"type": "integer", "description": "节点列表起始偏移，默认 0"},
            "orphan_limit": {"type": "integer",
                             "description": "游离附件每页默认 20，最多 50"},
            "orphan_offset": {"type": "integer",
                              "description": "游离附件起始偏移，默认 0"},
            "multi_limit": {"type": "integer",
                            "description": "多处引用附件每页默认 20，最多 50"},
            "multi_offset": {"type": "integer",
                             "description": "多处引用附件起始偏移，默认 0"}}}},
    "find_duplicate_attachments": {
        "description": "只读查重复候选，不删除。默认按同名 + 同字节数零成本分组；"
                       "deep=true 才读内容算 sha256，受单文件 20MB / 单次 200MB 预算约束，"
                       "超限计入 skipped_large 或 truncated；只统计范围内附件，"
                       "重复对手也在范围内。",
        "parameters": {"type": "object", "properties": {
            "deep": {"type": "boolean",
                     "description": "是否读文件内容算哈希，默认 false；大库会慢，建议先不传"}}}},
    "get_links": {
        "description": "查一个节点的反链与出链：出链含正文 [[链接]]（via=link）与节点引用"
                       "（via=ref）。两侧各默认前 25 条、独立分页（backlinks_* / outlinks_*），"
                       "带 backlinks_total / outlinks_total 与各自的 _has_more / _next_offset。"
                       "行上 refs 被截断或只有 ref_count 时用它取全。",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "integer"},
            "backlinks_offset": {"type": "integer", "description": "反链起始偏移，默认 0"},
            "backlinks_limit": {"type": "integer",
                                "description": "反链每页默认 25，最多 25"},
            "outlinks_offset": {"type": "integer", "description": "出链起始偏移，默认 0"},
            "outlinks_limit": {"type": "integer",
                               "description": "出链每页默认 25，最多 25"}},
            "required": ["id"]}},
    "library_stats": {
        "description": "全库规模数字（不随范围变化）：nodes 节点数；content_nodes 是去空白后"
                       "正文非空的节点数；content_records 是正文记录条数（含空串）。",
        "parameters": {"type": "object", "properties": {}}},
    "find_nodes": {
        "description": "按属性区间组合筛范围内节点：content_* 正文长度、attachment_* 附件数、"
                       "child_* 子节点数、ref_* 引用数，全部可省略；empty=true 等价于前三项全为 0。"
                       "分页 limit 最多 50，带 total / has_more。",
        "parameters": {"type": "object", "properties": {
            "content_min": {"type": "integer", "description": "正文长度下限（去空白后）"},
            "content_max": {"type": "integer", "description": "正文长度上限"},
            "attachment_min": {"type": "integer", "description": "名下附件数下限"},
            "attachment_max": {"type": "integer", "description": "名下附件数上限"},
            "child_min": {"type": "integer", "description": "子节点数下限"},
            "child_max": {"type": "integer", "description": "子节点数上限"},
            "ref_min": {"type": "integer", "description": "引用数下限"},
            "ref_max": {"type": "integer", "description": "引用数上限"},
            "empty": {"type": "boolean",
                      "description": "只列正文 / 附件 / 子节点全为 0 的空节点"},
            "limit": {"type": "integer", "description": "每页默认 25，最多 50"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"}}}},
    "list_descendants": {
        "description": "不限深度扁平列出某节点的全部后代：每行带 level / path / content_len / "
                       "attachment_count / child_count / ref_count / tags；引用节点作为 via=ref "
                       "虚拟行。分页 limit 最多 50，带 total / has_more。",
        "parameters": {"type": "object", "properties": {
            "node_id": {"type": "integer", "description": "根节点 id"},
            "limit": {"type": "integer", "description": "每页默认 25，最多 50"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"}},
            "required": ["node_id"]}},
    "scope_overview": {
        "description": "当前范围内总览：各层节点数、正文长度与附件数分布、子项最多的 Top N"
                       "（默认 10，最多 30）、空节点数。统计只算范围内节点。",
        "parameters": {"type": "object", "properties": {
            "top": {"type": "integer", "description": "子项 Top N，默认 10，最多 30"}}}},
    "link_health": {
        "description": "范围内链接体检：断链数、重名歧义数、孤立节点清单（无入链也无出链，分页）、"
                       "被引用最多的 top_linked（前 10）与 referenced 节点数。断链明细 locations "
                       "给 source_node_id / offset（0 基字符）/ line（1 基行号）/ snippet，"
                       "可直接定位原文。",
        "parameters": {"type": "object", "properties": {
            "limit": {"type": "integer", "description": "孤立节点每页默认 20，最多 50"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0"},
            "dangling_limit": {"type": "integer",
                               "description": "断链明细返回几个目标，默认 10，最多 20"}}}},
    "check_scope": {
        "description": "批量校验节点 id 是否存在、是否在当前范围内。"
                       "提议前对不确定的 id 先查，避免把范围外节点写进计划。",
        "parameters": {"type": "object", "properties": {
            "ids": {"type": "array", "items": {"type": "integer"},
                    "description": "要检查的节点 id 列表"}},
            "required": ["ids"]}},
    "recall_history": {
        "description": "翻这段对话自己的原文（不读知识库）：注入上下文只带最近一段，"
                       "更早的压成了梗概。想核实「你上次原话怎么说的」「那个名字是第几轮提的」"
                       "就用它，别凭梗概推断，也别假装记得。q 省略则按时间倒序给最近几条；"
                       "n 是这段对话里的第几条，可直接用来说「第 12 条」。只读本会话，"
                       "不跨会话、不搜库。",
        "parameters": {"type": "object", "properties": {
            "q": {"type": "string", "description": "关键词（人名 / 说法 / 时间都行），可省略"},
            "limit": {"type": "integer", "description": "每页默认 6，最多 10"},
            "offset": {"type": "integer", "description": "起始偏移，默认 0，按新到旧排"}}}},
    "board_read": {
        "description": "读「用户此刻开着的那块白板」的只读快照（不是磁盘上的 .canvas，"
                       "未存盘的改动也算在内）。mode=outline 给卡片清单（id / 标签 / 出入度 / "
                       "引用状态）与前 40 条连线（from-to / dir / label）；mode=cards 按 ids "
                       "取正文（每张最多 300 字，一次最多 5 张）；mode=links 给单卡的出链入链；"
                       "mode=refs 给引用断了或没法核对的卡。"
                       "回答关系时只按 dir 说方向（forward 才是单向 from→to，both 双向，"
                       "none 无向），不要拿 from/to 当箭头；连线没有语义类型，只有 label，"
                       "不能据此推断「支持 / 反对 / 属于」；分组是矩形包含的派生关系，不是连线。"
                       "卡 id 只能来自 outline，别编。",
        "parameters": {"type": "object", "properties": {
            "mode": {"type": "string", "enum": ["outline", "cards", "links", "refs"],
                     "description": "默认 outline"},
            "ids": {"type": "array", "items": {"type": "string"},
                    "description": "mode=cards 时最多 5 个卡片 id"},
            "id": {"type": "string", "description": "mode=links 时的卡片 id"},
            "offset": {"type": "integer", "description": "outline 卡片列表起始偏移"},
            "limit": {"type": "integer", "description": "outline 每页默认 20，最多 50"},
            "broken_only": {"type": "boolean",
                            "description": "refs 默认 true，只看断掉/不能核对的；"
                                           "传 false 连 ok 的一起列"}}}},
}

PLAN_SPEC = {
    "propose_plan": {
        "description": (
            "提交一份变更计划（不立即执行，等用户逐条勾选确认）：移动节点 / 附件、加摘标签、"
            "改名、追加或改写正文、定点改写、修 / 插 / 删正文链接、新建节点、"
            "删除节点（进回收站）、把节点或附件作为引用挂到目标节点（可批量）。"
            "每条给 reason 说明依据；只问「有哪些」时不要调用这个工具。"
            "条数超过单次上限也照常提交：保留可执行部分并标出「另有 N 项未纳入」及原因，"
            "不要反问要不要分批（条数多不算歧义），只有操作本身说不清才反问。"),
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string", "description": "计划标题，简短"},
            "summary": {"type": "string", "description": "一句话说明这次整理的目的"},
            "dry_run": {"type": "boolean",
                        "description": "只预览不落盘：不生成 plan_id、不写入计划列表，"
                                       "返回逐条 before/after 片段。结果可能较大，"
                                       "建议先小批量试探；确认后去掉 dry_run 再提交。"},
            "ops": {"type": "array", "items": _OPS_SCHEMA}},
            "required": ["title", "ops"]}},
    "discard_plan": {
        "description": (
            "丢弃一份**待执行**计划（不执行其中的任何动作，直接从计划列表移除）："
            "用户说「这份计划不要了 / 删掉那个废案」时用它。"
            "只对还没执行过的计划有效；已经执行过的要回退请让用户在卡片上点「撤销」，"
            "不要用这个工具。plan_id 从计划回执里抄，不要编。"),
        "parameters": {"type": "object", "properties": {
            "plan_id": {"type": "string", "description": "计划编号，形如 gp-xxxxxxxxxxxx"}},
            "required": ["plan_id"]}},
}


PLAN_SPEC["board_propose"] = BOARD_SPEC


def tool_specs(profile, has_board: bool = True) -> list[dict]:
    """只声明这个档案拥有的工具：只读档案根本看不到 propose_plan。
    白板工具只在打开白板时注入（has_board=False 时 board_read / board_propose 整段不发，
    不常驻占提示词预算）；默认 True 保持既有调用方与测试拿到全量声明。"""
    specs: list[dict] = []
    for tool_id in profile.tools:
        if not has_board and tool_id in BOARD_TOOLS:
            continue
        spec = READ_SPECS.get(tool_id) or PLAN_SPEC.get(tool_id)
        if spec is None:
            logger.warning("工具 %s 没有声明，已跳过", tool_id)
            continue
        merged = dict(spec)
        merged["description"] = (spec.get("description") or "") + TOOL_USAGE.get(tool_id, "")
        specs.append({"type": "function",
                      "function": {"name": tool_id, **merged}})
    return specs


def parse_args(raw: str) -> dict:
    """模型偶尔给出空串或带注释的 JSON；解析失败按空参数处理，由服务端校验兜底。"""
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        logger.warning("工具参数不是合法 JSON：%s", text[:120])
        return {}
    return data if isinstance(data, dict) else {}


def clip(value, limit: int) -> str:
    """超长结果截断成合法 JSON：模型仍能读，知道要翻页或换聚合口径。

    预览本身是 JSON 文本，再包进 JSON 时其中的引号会被转义变长；这里按
    实际序列化后的长度回退预览长度，保证回灌结果不超过 limit。
    """
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= limit:
        return text
    note = "工具结果过长，已截断预览；请用 offset / limit 翻页，或改用聚合工具缩小范围"
    head = max(0, limit - 140)
    while True:
        wrapped = json.dumps({"truncated": True, "note": note,
                              "preview": text[:head]}, ensure_ascii=False)
        if len(wrapped) <= limit or head == 0:
            return wrapped
        head = head * 3 // 4


def fit_note(result: dict, max_chars: int) -> dict:
    """按回灌预算收缩 get_note：先尾部链接、再尾部引用、附件名，最后正文尾部。

    收缩过的部件与数量写进 trimmed，避免模型把「被预算收掉」误当成「本来就没有」。
    """
    if _fits(result, max_chars):
        return result
    out = {**result, "trimmed": {}}
    for key in ("links", "refs", "attachment_names"):
        if isinstance(out.get(key), list):
            out[key] = list(out[key])
    _trim_links(out, max_chars)
    _trim_refs(out, max_chars)
    _trim_names(out, max_chars)
    _trim_content(out, max_chars)
    return out


def fit_page(page: dict, max_chars: int) -> dict:
    """按回灌预算从尾部收 items，并在页信息里说明本页被预算收掉多少。"""
    planned = len(page["items"])
    page["returned"] = planned
    page["dropped"] = 0
    page["has_more"] = page["offset"] + planned < page["total"]
    page["next_offset"] = page["offset"] + planned if page["has_more"] else None
    while page["items"] and not _fits(page, max_chars):
        page["items"].pop()
        page["returned"] -= 1
        page["dropped"] += 1
        page["has_more"] = page["offset"] + page["returned"] < page["total"]
        page["next_offset"] = (page["offset"] + page["returned"]
                               if page["has_more"] else None)
    return page


def _fits(obj: dict, max_chars: int) -> bool:
    return len(json.dumps(obj, ensure_ascii=False)) <= max_chars


def _trim_links(out: dict, max_chars: int) -> None:
    while out.get("links") and not _fits(out, max_chars):
        out["links"].pop()
        out["links_truncated"] = True
        out["trimmed"]["links"] = out["trimmed"].get("links", 0) + 1


def _trim_refs(out: dict, max_chars: int) -> None:
    while out.get("refs") and not _fits(out, max_chars):
        out["refs"].pop()
        out["ref_more"] = int(out.get("ref_more") or 0) + 1
        out["trimmed"]["refs"] = out["trimmed"].get("refs", 0) + 1


def _trim_names(out: dict, max_chars: int) -> None:
    while out.get("attachment_names") and not _fits(out, max_chars):
        out["attachment_names"].pop()
        out["attachment_names_omitted"] = int(out.get("attachment_names_omitted") or 0) + 1
        out["trimmed"]["attachment_names"] = out["trimmed"].get("attachment_names", 0) + 1
    if not out.get("attachment_names"):
        out.pop("attachment_names", None)


def _trim_content(out: dict, max_chars: int) -> None:
    """最后才收正文尾部；limit / truncated / next_offset 随每次收字同步更新。"""
    before = len(out.get("content") or "")
    while out.get("content") and not _fits(out, max_chars):
        excess = len(json.dumps(out, ensure_ascii=False)) - max_chars
        out["content"] = out["content"][:-max(1, excess)]
        out["trimmed"]["content"] = before - len(out["content"])
        _sync_window(out)


def _sync_window(out: dict) -> None:
    out["limit"] = len(out.get("content") or "")
    end = int(out.get("offset") or 0) + out["limit"]
    out["truncated"] = end < int(out.get("content_len") or 0)
    out["next_offset"] = end if out["truncated"] else None
