"""工具「何时不该用」的一句话指引。

单独放一份是为了让 ai_tools 的声明保持紧凑（文件体量有硬上限），
`tool_specs` 会把这里的一句话拼到对应工具的 description 末尾。

写法约定：只写「选择哪一件」——同一件事有多个入口时指明该用哪个，
不复述参数（参数在声明里），不写「请务必」这类空话。
"""

from __future__ import annotations

TOOL_USAGE = {
    "search_notes": "找候选。统计 / 分布用 library_stats / scope_overview；"
                    "加摘标签前看行内 tags，别凭记忆猜。",
    "get_note": "只读单篇；要通读大量正文先 search_notes 缩小范围。",
    "list_tree": "看结构；精确找节点用 search_notes / find_nodes，别靠它猜 id。",
    "list_tags": "只看标签清单；筛节点用 find_by_tag，别自己拼标签串。",
    "find_by_tag": "只按标签筛；正文或名称关键词用 search_notes。",
    "list_attachments": "拿 att id / 看归属；全库分布用 attachment_overview，不要逐页翻。",
    "read_attachment": "先 list_attachments 拿 att id；它是读正文的入口，"
                       "不是找附件的入口。",
    "attachment_overview": "只看分布；重复候选用 find_duplicate_attachments，它不做内容比对。",
    "find_duplicate_attachments": "只读候选不能删；大库先别传 deep，避免整库读盘。",
    "get_links": "看单节点链接；全库断链体检用 link_health。",
    "library_stats": "只给全库规模；列具体节点用 list_tree / search_notes，"
                     "看范围分布用 scope_overview。",
    "find_nodes": "按指标区间筛；找名字用 search_notes，它没有名称参数。",
    "list_descendants": "列子孙；看整棵结构用 list_tree，不要拿它拼层级。",
    "scope_overview": "看范围汇总；单节点详情用 get_note，全库规模用 library_stats。",
    "link_health": "只读体检；修断链出 fix_link 计划，不要直接改正文。",
    "check_scope": "只校验 id 与范围；不要拿它当存在性 / 全文检索的替代。",
    "recall_history": "只翻这段对话；找库里的内容用 search_notes，"
                      "它读不到任何笔记正文。",
    "board_read": "只读用户此刻开着的那块白板；关系方向按 dir 说，"
                  "连线只有 label、别推断语义，分组是几何派生不是边。"
                  "没开白板时它会报错，不要拿它替代读笔记。",
    "propose_plan": "只在用户要改数据时用；整段重写用 replace_content，"
                    "patch_content 只做定点小改；"
                    "remove_link 只删 [[名字]]：保留文字改指向用 fix_link，"
                    "删段落用 patch_content，不要伪装成 remove_link。",
    "discard_plan": "只扔还没执行的计划；已执行的计划要回退用卡片上的撤销，"
                    "不要用这个工具，也不要假装执行过。"
                    "用户只是问「那个计划呢」时先答状态，别顺手删。",
}
