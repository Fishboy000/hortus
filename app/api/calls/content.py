"""节点、图谱、搜索、引用：API 方法按域拆在这里，Api 只负责拼装。

没有 import、没有状态——每个方法只把参数交给对应 handler，统一信封由 handler 返回。
拆文件只为把 bridge.py 压回 300 行红线内，方法名必须保持扁平（pywebview 靠 dir() 暴露）。
"""

from __future__ import annotations


class ContentCalls:
    # ---------------- 节点 ----------------
    def nodes_get_tree(self, params: dict | None = None) -> dict:
        return self._nodes.get_tree(params or {})

    def nodes_get(self, params: dict | None = None) -> dict:
        return self._nodes.get(params or {})

    def nodes_stats(self, params: dict | None = None) -> dict:
        return self._nodes.get_stats(params or {})

    def nodes_recent(self, params: dict | None = None) -> dict:
        return self._nodes.recent(params or {})

    def nodes_touch_recent(self, params: dict | None = None) -> dict:
        # 前端每打开一篇就调一次；写盘节流在 service 里做，接口层不管
        return self._nodes.touch_recent(params or {})

    def nodes_create(self, params: dict | None = None) -> dict:
        return self._nodes.create(params or {})

    def nodes_update(self, params: dict | None = None) -> dict:
        return self._nodes.update(params or {})

    def nodes_save_content(self, params: dict | None = None) -> dict:
        return self._nodes.save_content(params or {})

    def nodes_move(self, params: dict | None = None) -> dict:
        return self._nodes.move(params or {})

    def nodes_delete(self, params: dict | None = None) -> dict:
        return self._nodes.delete(params or {})

    def nodes_star(self, params: dict | None = None) -> dict:
        return self._nodes.star(params or {})

    def nodes_set_tags(self, params: dict | None = None) -> dict:
        return self._nodes.set_tags(params or {})

    # ---------------- 批量（多选态） ----------------
    def nodes_move_many(self, params: dict | None = None) -> dict:
        return self._nodes.move_many(params or {})

    def nodes_delete_many(self, params: dict | None = None) -> dict:
        return self._nodes.delete_many(params or {})

    def nodes_star_many(self, params: dict | None = None) -> dict:
        return self._nodes.star_many(params or {})

    # ---------------- 快捷记录 ----------------
    def quicknote_open(self, params: dict | None = None) -> dict:
        return self._quicknote.open(params or {})

    def quicknote_templates(self, params: dict | None = None) -> dict:
        return self._quicknote.templates(params or {})

    def quicknote_submit(self, params: dict | None = None) -> dict:
        return self._quicknote.submit(params or {})

    def quicknote_template_save(self, params: dict | None = None) -> dict:
        return self._quicknote.template_save(params or {})

    def quicknote_template_set_target(self, params: dict | None = None) -> dict:
        return self._quicknote.template_set_target(params or {})

    def quicknote_template_delete(self, params: dict | None = None) -> dict:
        return self._quicknote.template_delete(params or {})

    def graph_data(self, params: dict | None = None) -> dict:
        return self._graph.data(params or {})

    # ---------------- 搜索 ----------------
    def search_query(self, params: dict | None = None) -> dict:
        return self._search.query(params or {})

    # ---------------- 引用与反链 ----------------
    # 名字带 ref_ 前缀避免和 Python 内建/前端习惯混淆；前端调 ref_backlinks 等
    def ref_backlinks(self, params: dict | None = None) -> dict:
        return self._ref.backlinks(params or {})

    def ref_outlinks(self, params: dict | None = None) -> dict:
        return self._ref.outlinks(params or {})

    def ref_dangling(self, params: dict | None = None) -> dict:
        return self._ref.dangling(params or {})

    def ref_stats(self, params: dict | None = None) -> dict:
        return self._ref.stats(params or {})

    def ref_add(self, params: dict | None = None) -> dict:
        return self._ref.add(params or {})

    def ref_remove(self, params: dict | None = None) -> dict:
        return self._ref.remove(params or {})
